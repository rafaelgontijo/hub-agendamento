import uuid

from fastapi import APIRouter, Request, status

from app.modules.tenants.domain.schemas import (
    BusinessHourInput,
    BusinessHourResponse,
    CustomerCreateRequest,
    CustomerResponse,
    HolidayCreateRequest,
    HolidayResponse,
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
from app.modules.tenants.services import AuthService, CurrentUser, OwnerUser, TenantService
from app.shared.db import DbSession

auth_router = APIRouter(prefix="/auth", tags=["auth"])
tenants_router = APIRouter(prefix="/tenants", tags=["tenants"])


@auth_router.post(
    "/register",
    response_model=TenantBootstrapResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_tenant(
    payload: TenantCreateRequest,
    request: Request,
    db: DbSession,
) -> TenantBootstrapResponse:
    service = AuthService(db, request.app.state.settings)
    return await service.register_tenant(payload)


@auth_router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    db: DbSession,
) -> TokenResponse:
    service = AuthService(db, request.app.state.settings)
    return await service.login(payload)


@auth_router.get("/me", response_model=UserResponse)
async def get_me(current_user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(current_user)


@tenants_router.get("/me", response_model=TenantResponse)
async def get_my_tenant(
    current_user: CurrentUser,
    request: Request,
    db: DbSession,
) -> TenantResponse:
    service = TenantService(db, request.app.state.settings)
    tenant = await service.get_tenant(current_user.tenant_id)
    return TenantResponse.model_validate(tenant)


@tenants_router.patch("/me", response_model=TenantResponse)
async def update_my_tenant(
    payload: TenantUpdateRequest,
    owner: OwnerUser,
    request: Request,
    db: DbSession,
) -> TenantResponse:
    service = TenantService(db, request.app.state.settings)
    tenant = await service.update_tenant(owner.tenant_id, payload)
    return TenantResponse.model_validate(tenant)


@tenants_router.get("/users", response_model=list[UserResponse])
async def list_tenant_users(
    owner: OwnerUser,
    request: Request,
    db: DbSession,
) -> list[UserResponse]:
    service = TenantService(db, request.app.state.settings)
    users = await service.list_users(owner.tenant_id)
    return [UserResponse.model_validate(u) for u in users]


@tenants_router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant_user(
    payload: UserCreateRequest,
    owner: OwnerUser,
    request: Request,
    db: DbSession,
) -> UserResponse:
    service = TenantService(db, request.app.state.settings)
    user = await service.create_user(owner.tenant_id, payload)
    return UserResponse.model_validate(user)


@tenants_router.get("/channels", response_model=list[TenantChannelResponse])
async def list_tenant_channels(
    owner: OwnerUser,
    request: Request,
    db: DbSession,
) -> list[TenantChannelResponse]:
    service = TenantService(db, request.app.state.settings)
    return await service.list_channels(owner.tenant_id)


@tenants_router.post(
    "/channels",
    response_model=TenantChannelResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant_channel(
    payload: TenantChannelCreateRequest,
    owner: OwnerUser,
    request: Request,
    db: DbSession,
) -> TenantChannelResponse:
    service = TenantService(db, request.app.state.settings)
    return await service.create_channel(owner.tenant_id, payload)


@tenants_router.delete("/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tenant_channel(
    channel_id: uuid.UUID,
    owner: OwnerUser,
    request: Request,
    db: DbSession,
) -> None:
    service = TenantService(db, request.app.state.settings)
    await service.delete_channel(owner.tenant_id, channel_id)


@tenants_router.get("/business-hours", response_model=list[BusinessHourResponse])
async def list_business_hours(
    current_user: CurrentUser,
    request: Request,
    db: DbSession,
) -> list[BusinessHourResponse]:
    service = TenantService(db, request.app.state.settings)
    hours = await service.list_business_hours(current_user.tenant_id)
    return [BusinessHourResponse.model_validate(h) for h in hours]


@tenants_router.put("/business-hours", response_model=list[BusinessHourResponse])
async def replace_business_hours(
    payload: list[BusinessHourInput],
    owner: OwnerUser,
    request: Request,
    db: DbSession,
) -> list[BusinessHourResponse]:
    service = TenantService(db, request.app.state.settings)
    hours = await service.replace_business_hours(owner.tenant_id, payload)
    return [BusinessHourResponse.model_validate(h) for h in hours]


@tenants_router.get("/holidays", response_model=list[HolidayResponse])
async def list_holidays(
    current_user: CurrentUser,
    request: Request,
    db: DbSession,
) -> list[HolidayResponse]:
    service = TenantService(db, request.app.state.settings)
    holidays = await service.list_holidays(current_user.tenant_id)
    return [HolidayResponse.model_validate(h) for h in holidays]


@tenants_router.post(
    "/holidays",
    response_model=HolidayResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_holiday(
    payload: HolidayCreateRequest,
    owner: OwnerUser,
    request: Request,
    db: DbSession,
) -> HolidayResponse:
    service = TenantService(db, request.app.state.settings)
    holiday = await service.create_holiday(owner.tenant_id, payload)
    return HolidayResponse.model_validate(holiday)


@tenants_router.delete("/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_holiday(
    holiday_id: uuid.UUID,
    owner: OwnerUser,
    request: Request,
    db: DbSession,
) -> None:
    service = TenantService(db, request.app.state.settings)
    await service.delete_holiday(owner.tenant_id, holiday_id)


@tenants_router.get("/customers", response_model=list[CustomerResponse])
async def list_customers(
    current_user: CurrentUser,
    request: Request,
    db: DbSession,
) -> list[CustomerResponse]:
    service = TenantService(db, request.app.state.settings)
    customers = await service.list_customers(current_user.tenant_id)
    return [CustomerResponse.model_validate(c) for c in customers]


@tenants_router.post(
    "/customers",
    response_model=CustomerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_customer(
    payload: CustomerCreateRequest,
    current_user: CurrentUser,
    request: Request,
    db: DbSession,
) -> CustomerResponse:
    service = TenantService(db, request.app.state.settings)
    customer = await service.create_customer(current_user.tenant_id, payload)
    return CustomerResponse.model_validate(customer)
