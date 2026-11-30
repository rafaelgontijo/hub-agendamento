import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.auth.adapters.sqlalchemy_repo import SqlAlchemyUserRepository
from app.modules.auth.domain.models import User
from app.modules.auth.domain.schemas import UserResponse
from app.modules.scheduling.domain.models import Appointment
from app.modules.tenants.adapters.sqlalchemy_repo import (
    SqlAlchemyTenantChannelRepository,
    SqlAlchemyTenantRepository,
)
from app.modules.tenants.admin_schemas import (
    AdminMetricsResponse,
    AdminTenantCreateResponse,
    AdminTenantSummary,
    AdminTenantUpdateRequest,
    AdminWhatsAppConfigRequest,
    AdminWhatsAppSummary,
)
from app.modules.tenants.domain.models import Tenant, TenantChannel
from app.modules.tenants.domain.schemas import TenantChannelResponse, TenantCreateRequest
from app.shared.models import BusinessRuleError, ConflictError, NotFoundError
from app.shared.security import encrypt_secret, hash_password


def _to_whatsapp_summary(channel: TenantChannel | None) -> AdminWhatsAppSummary | None:
    if channel is None:
        return None
    return AdminWhatsAppSummary(
        phone_number_id=channel.external_account_id,
        display_name=channel.display_name,
        whatsapp_flow_id=channel.whatsapp_flow_id,
        has_custom_access_token=channel.access_token_encrypted is not None,
        is_active=channel.is_active,
    )


def _to_tenant_summary(
    tenant: Tenant,
    whatsapp_channel: TenantChannel | None,
) -> AdminTenantSummary:
    return AdminTenantSummary(
        id=tenant.id,
        name=tenant.name,
        slug=tenant.slug,
        business_type=tenant.business_type,
        plan=tenant.plan,
        max_professionals=tenant.max_professionals,
        max_monthly_appointments=tenant.max_monthly_appointments,
        phone=tenant.phone,
        address=tenant.address,
        timezone=tenant.timezone,
        is_active=tenant.is_active,
        created_at=tenant.created_at,
        whatsapp=_to_whatsapp_summary(whatsapp_channel),
    )


class AdminService:
    """Super-admin SaaS operations: tenant onboarding, plan limits, WhatsApp & metrics."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._tenants = SqlAlchemyTenantRepository(session)
        self._users = SqlAlchemyUserRepository(session)
        self._channels = SqlAlchemyTenantChannelRepository(session)

    async def list_tenants(
        self,
        *,
        search: str | None = None,
        is_active: bool | None = None,
        plan: str | None = None,
    ) -> list[AdminTenantSummary]:
        tenants = await self._tenants.list_tenants(
            search=search,
            is_active=is_active,
            plan=plan,
        )
        if not tenants:
            return []

        tenant_ids = [t.id for t in tenants]
        stmt = select(TenantChannel).where(
            TenantChannel.tenant_id.in_(tenant_ids),
            TenantChannel.channel_type == "whatsapp",
        )
        wa_channels = list((await self._session.execute(stmt)).scalars().all())
        wa_by_tenant = {ch.tenant_id: ch for ch in wa_channels}

        return [_to_tenant_summary(t, wa_by_tenant.get(t.id)) for t in tenants]

    async def create_tenant_with_owner(
        self,
        payload: TenantCreateRequest,
    ) -> AdminTenantCreateResponse:
        """Create a tenant and its initial owner user inside a single atomic transaction."""
        if await self._tenants.get_by_slug(payload.slug) is not None:
            raise ConflictError("Tenant slug is already in use")
        normalized_email = payload.owner_email.lower().strip()
        if await self._users.get_by_email(normalized_email) is not None:
            raise ConflictError("Owner email is already registered")

        tenant = Tenant(
            name=payload.name,
            slug=payload.slug,
            business_type=payload.business_type,
            plan=payload.plan,
            max_professionals=payload.max_professionals,
            max_monthly_appointments=payload.max_monthly_appointments,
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
            full_name=payload.owner_full_name,
            password_hash=hash_password(payload.owner_password),
            role="owner",
            is_active=True,
        )
        await self._users.create(owner)
        await self._session.commit()
        await self._session.refresh(tenant)
        await self._session.refresh(owner)

        return AdminTenantCreateResponse(
            tenant=_to_tenant_summary(tenant, None),
            owner=UserResponse.model_validate(owner),
        )

    async def update_tenant(
        self,
        tenant_id: uuid.UUID,
        payload: AdminTenantUpdateRequest,
    ) -> AdminTenantSummary:
        tenant = await self._tenants.get_by_id(tenant_id)
        if tenant is None:
            raise NotFoundError("Tenant not found")

        updates = payload.model_dump(exclude_unset=True)
        for field, value in updates.items():
            setattr(tenant, field, value)

        await self._session.commit()
        await self._session.refresh(tenant)
        wa = await self._channels.get_by_tenant_and_type(tenant.id, "whatsapp")
        return _to_tenant_summary(tenant, wa)

    def _encrypt_optional(self, plaintext: str | None) -> str | None:
        if not plaintext:
            return None
        if self._settings.channel_encryption_key is None:
            raise BusinessRuleError(
                "CHANNEL_ENCRYPTION_KEY must be configured to store custom access tokens"
            )
        return encrypt_secret(
            plaintext,
            self._settings.channel_encryption_key.get_secret_value(),
        )

    async def configure_whatsapp(
        self,
        tenant_id: uuid.UUID,
        payload: AdminWhatsAppConfigRequest,
    ) -> TenantChannelResponse:
        tenant = await self._tenants.get_by_id(tenant_id)
        if tenant is None:
            raise NotFoundError("Tenant not found")

        channel = await self._channels.get_by_tenant_and_type(tenant_id, "whatsapp")
        if channel is None:
            channel = TenantChannel(
                tenant_id=tenant_id,
                channel_type="whatsapp",
                external_account_id=payload.phone_number_id.strip(),
                display_name=payload.display_name,
                access_token_encrypted=self._encrypt_optional(payload.access_token),
                whatsapp_flow_id=payload.whatsapp_flow_id,
                is_active=payload.is_active,
            )
            self._session.add(channel)
        else:
            channel.external_account_id = payload.phone_number_id.strip()
            channel.display_name = payload.display_name
            if payload.access_token is not None:
                channel.access_token_encrypted = self._encrypt_optional(payload.access_token)
            channel.whatsapp_flow_id = payload.whatsapp_flow_id
            channel.is_active = payload.is_active

        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            raise ConflictError("phone_number_id is already bound to another tenant") from exc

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

    async def get_metrics(self, redis: Redis) -> AdminMetricsResponse:
        total_tenants = await self._session.scalar(select(func.count(Tenant.id))) or 0
        active_tenants = (
            await self._session.scalar(
                select(func.count(Tenant.id)).where(Tenant.is_active.is_(True))
            )
            or 0
        )

        now = datetime.now(tz=UTC)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        monthly_appointments = (
            await self._session.scalar(
                select(func.count(Appointment.id)).where(
                    Appointment.created_at >= month_start,
                    Appointment.status != "cancelled",
                )
            )
            or 0
        )

        redis_status: str = "ok"
        queue_pending = 0
        try:
            pong = await redis.ping()  # type: ignore[misc]
            if not pong:
                redis_status = "error"
            else:
                queue_pending = await redis.xlen("taskiq")
        except Exception:
            redis_status = "error"

        return AdminMetricsResponse(
            total_tenants=total_tenants,
            active_tenants=active_tenants,
            suspended_tenants=max(total_tenants - active_tenants, 0),
            monthly_appointments=monthly_appointments,
            queue_pending_messages=queue_pending,
            redis_status="ok" if redis_status == "ok" else "error",
        )
