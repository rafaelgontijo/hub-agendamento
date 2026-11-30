import uuid
from collections.abc import Sequence
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.tenants.adapters.sqlalchemy_repo import (
    SqlAlchemyCustomerRepository,
    SqlAlchemyTenantChannelRepository,
    SqlAlchemyTenantRepository,
    SqlAlchemyUserRepository,
)
from app.modules.tenants.domain.models import (
    Customer,
    Tenant,
    TenantBusinessHour,
    TenantChannel,
    TenantHoliday,
    User,
)
from app.modules.tenants.domain.schemas import (
    BusinessHourInput,
    CustomerCreateRequest,
    HolidayCreateRequest,
    LoginRequest,
    TenantBootstrapResponse,
    TenantChannelCreateRequest,
    TenantChannelResponse,
    TenantCreateRequest,
    TenantResponse,
    TenantUpdateRequest,
    TokenResponse,
    UserCreateRequest,
    UserResponse,
)
from app.shared.db import DbSession
from app.shared.models import (
    BusinessRuleError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.shared.security import (
    create_access_token,
    decode_access_token,
    encrypt_secret,
    hash_password,
    verify_password,
)

_bearer_scheme = HTTPBearer(auto_error=False)


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._tenants = SqlAlchemyTenantRepository(session)
        self._users = SqlAlchemyUserRepository(session)

    async def register_tenant(self, payload: TenantCreateRequest) -> TenantBootstrapResponse:
        if await self._tenants.get_by_slug(payload.slug) is not None:
            raise ConflictError("Tenant slug is already in use")
        normalized_email = payload.owner_email.lower().strip()
        if await self._users.get_by_email(normalized_email) is not None:
            raise ConflictError("Email is already registered")

        tenant = Tenant(
            name=payload.name,
            slug=payload.slug,
            business_type=payload.business_type,
            phone=payload.phone,
            address=payload.address,
            timezone=payload.timezone,
            slot_step_minutes=payload.slot_step_minutes,
            min_cancellation_hours=payload.min_cancellation_hours,
            reminder_offsets_minutes=payload.reminder_offsets_minutes,
        )
        await self._tenants.create(tenant)

        owner = User(
            tenant_id=tenant.id,
            email=normalized_email,
            name=payload.owner_name,
            password_hash=hash_password(payload.owner_password),
            role="owner",
        )
        await self._users.create(owner)
        await self._session.commit()
        await self._session.refresh(tenant)
        await self._session.refresh(owner)

        token = create_access_token(
            user_id=owner.id,
            tenant_id=tenant.id,
            role=owner.role,
            settings=self._settings,
        )
        return TenantBootstrapResponse(
            tenant=TenantResponse.model_validate(tenant),
            owner=UserResponse.model_validate(owner),
            access_token=token,
        )

    async def login(self, payload: LoginRequest) -> TokenResponse:
        user = await self._users.get_by_email(payload.email)
        if user is None or not user.is_active:
            raise UnauthorizedError("Invalid email or password")
        if not verify_password(payload.password, user.password_hash):
            raise UnauthorizedError("Invalid email or password")

        token = create_access_token(
            user_id=user.id,
            tenant_id=user.tenant_id,
            role=user.role,
            settings=self._settings,
        )
        return TokenResponse(
            access_token=token,
            tenant_id=user.tenant_id,
            user_id=user.id,
            role=user.role,
        )


class TenantService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._tenants = SqlAlchemyTenantRepository(session)
        self._users = SqlAlchemyUserRepository(session)
        self._channels = SqlAlchemyTenantChannelRepository(session)
        self._customers = SqlAlchemyCustomerRepository(session)

    async def get_tenant(self, tenant_id: uuid.UUID) -> Tenant:
        tenant = await self._tenants.get_by_id(tenant_id)
        if tenant is None:
            raise NotFoundError("Tenant not found")
        return tenant

    async def update_tenant(self, tenant_id: uuid.UUID, payload: TenantUpdateRequest) -> Tenant:
        tenant = await self.get_tenant(tenant_id)
        updates = payload.model_dump(exclude_unset=True)
        for field, value in updates.items():
            setattr(tenant, field, value)
        await self._session.commit()
        await self._session.refresh(tenant)
        return tenant

    async def create_user(self, tenant_id: uuid.UUID, payload: UserCreateRequest) -> User:
        normalized_email = payload.email.lower().strip()
        if await self._users.get_by_email(normalized_email) is not None:
            raise ConflictError("Email is already registered")
        user = User(
            tenant_id=tenant_id,
            email=normalized_email,
            name=payload.name,
            password_hash=hash_password(payload.password),
            role=payload.role,
        )
        await self._users.create(user)
        await self._session.commit()
        await self._session.refresh(user)
        return user

    async def list_users(self, tenant_id: uuid.UUID) -> Sequence[User]:
        return await self._users.list_by_tenant(tenant_id)

    def _encrypt_optional(self, plaintext: str | None) -> str | None:
        if not plaintext:
            return None
        if self._settings.channel_encryption_key is None:
            raise BusinessRuleError(
                "CHANNEL_ENCRYPTION_KEY must be configured to store per-tenant channel secrets"
            )
        return encrypt_secret(
            plaintext,
            self._settings.channel_encryption_key.get_secret_value(),
        )

    async def create_channel(
        self,
        tenant_id: uuid.UUID,
        payload: TenantChannelCreateRequest,
    ) -> TenantChannelResponse:
        channel = TenantChannel(
            tenant_id=tenant_id,
            channel_type=payload.channel_type,
            external_account_id=payload.external_account_id,
            display_name=payload.display_name,
            access_token_encrypted=self._encrypt_optional(payload.access_token),
            flows_private_key_encrypted=self._encrypt_optional(payload.flows_private_key_pem),
            flows_private_key_passphrase_encrypted=self._encrypt_optional(
                payload.flows_private_key_passphrase
            ),
            whatsapp_flow_id=payload.whatsapp_flow_id,
        )
        try:
            await self._channels.create(channel)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Channel account is already bound to a tenant") from exc
        await self._session.refresh(channel)
        return TenantChannelResponse(
            id=channel.id,
            tenant_id=channel.tenant_id,
            channel_type=channel.channel_type,
            external_account_id=channel.external_account_id,
            display_name=channel.display_name,
            whatsapp_flow_id=channel.whatsapp_flow_id,
            has_custom_access_token=channel.access_token_encrypted is not None,
            is_active=channel.is_active,
            created_at=channel.created_at,
        )

    async def list_channels(self, tenant_id: uuid.UUID) -> list[TenantChannelResponse]:
        channels = await self._channels.list_by_tenant(tenant_id)
        return [
            TenantChannelResponse(
                id=ch.id,
                tenant_id=ch.tenant_id,
                channel_type=ch.channel_type,
                external_account_id=ch.external_account_id,
                display_name=ch.display_name,
                whatsapp_flow_id=ch.whatsapp_flow_id,
                has_custom_access_token=ch.access_token_encrypted is not None,
                is_active=ch.is_active,
                created_at=ch.created_at,
            )
            for ch in channels
        ]

    async def delete_channel(self, tenant_id: uuid.UUID, channel_id: uuid.UUID) -> None:
        deleted = await self._channels.delete(tenant_id, channel_id)
        if not deleted:
            raise NotFoundError("Channel not found")
        await self._session.commit()

    async def list_business_hours(self, tenant_id: uuid.UUID) -> Sequence[TenantBusinessHour]:
        return await self._tenants.list_business_hours(tenant_id)

    async def replace_business_hours(
        self,
        tenant_id: uuid.UUID,
        items: Sequence[BusinessHourInput],
    ) -> Sequence[TenantBusinessHour]:
        models = [
            TenantBusinessHour(
                tenant_id=tenant_id,
                day_of_week=item.day_of_week,
                start_time=item.start_time,
                end_time=item.end_time,
            )
            for item in items
        ]
        hours = await self._tenants.replace_business_hours(tenant_id, models)
        await self._session.commit()
        return hours

    async def list_holidays(self, tenant_id: uuid.UUID) -> Sequence[TenantHoliday]:
        return await self._tenants.list_holidays(tenant_id)

    async def create_holiday(
        self,
        tenant_id: uuid.UUID,
        payload: HolidayCreateRequest,
    ) -> TenantHoliday:
        holiday = TenantHoliday(
            tenant_id=tenant_id,
            holiday_date=payload.holiday_date,
            name=payload.name,
            is_closed=payload.is_closed,
            custom_start_time=payload.custom_start_time,
            custom_end_time=payload.custom_end_time,
        )
        try:
            await self._tenants.create_holiday(holiday)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("A holiday already exists for this date") from exc
        await self._session.refresh(holiday)
        return holiday

    async def delete_holiday(self, tenant_id: uuid.UUID, holiday_id: uuid.UUID) -> None:
        deleted = await self._tenants.delete_holiday(tenant_id, holiday_id)
        if not deleted:
            raise NotFoundError("Holiday not found")
        await self._session.commit()

    async def create_customer(
        self,
        tenant_id: uuid.UUID,
        payload: CustomerCreateRequest,
    ) -> Customer:
        customer = Customer(
            tenant_id=tenant_id,
            phone=payload.phone.strip(),
            name=payload.name,
            email=payload.email,
            notes=payload.notes,
        )
        try:
            await self._customers.create(customer)
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("Customer with this phone already exists for tenant") from exc
        await self._session.refresh(customer)
        return customer

    async def list_customers(self, tenant_id: uuid.UUID) -> Sequence[Customer]:
        return await self._customers.list_by_tenant(tenant_id)


async def get_current_user(
    request: Request,
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> User:
    """Resolve and validate the authenticated user from a Bearer JWT."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Missing Bearer token")
    settings: Settings = request.app.state.settings
    claims = decode_access_token(credentials.credentials, settings)
    user = await SqlAlchemyUserRepository(db).get_by_id(claims.tenant_id, claims.user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("User not found or inactive")
    return user


async def require_owner(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Require owner RBAC role for administrative mutations."""
    if current_user.role != "owner":
        raise ForbiddenError("Owner role is required for this action")
    return current_user


CurrentUser = Annotated[User, Depends(get_current_user)]
OwnerUser = Annotated[User, Depends(require_owner)]
