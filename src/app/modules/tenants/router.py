import uuid

from fastapi import APIRouter, Request, status

from app.modules.auth.domain.schemas import UserCreateRequest, UserResponse
from app.modules.auth.services import CurrentTenantId, OwnerUser
from app.modules.tenants.domain.schemas import (
    BusinessHourInput,
    BusinessHourResponse,
    CustomerCreateRequest,
    CustomerResponse,
    HolidayCreateRequest,
    HolidayResponse,
    TenantChannelCreateRequest,
    TenantChannelResponse,
    TenantResponse,
    TenantUpdateRequest,
)
from app.modules.tenants.services import TenantService
from app.shared.db import DbSession

tenants_router = APIRouter(prefix="/tenants", tags=["tenants"])


@tenants_router.get("/me", response_model=TenantResponse)
async def get_my_tenant(
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> TenantResponse:
    service = TenantService(db, request.app.state.settings)
    tenant = await service.get_tenant(tenant_id)
    return TenantResponse.model_validate(tenant)


@tenants_router.patch("/me", response_model=TenantResponse)
async def update_my_tenant(
    payload: TenantUpdateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> TenantResponse:
    _ = owner
    service = TenantService(db, request.app.state.settings)
    tenant = await service.update_tenant(tenant_id, payload)
    return TenantResponse.model_validate(tenant)


@tenants_router.get("/users", response_model=list[UserResponse])
async def list_tenant_users(
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> list[UserResponse]:
    _ = owner
    service = TenantService(db, request.app.state.settings)
    users = await service.list_users(tenant_id)
    return [UserResponse.model_validate(u) for u in users]


@tenants_router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant_user(
    payload: UserCreateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> UserResponse:
    _ = owner
    service = TenantService(db, request.app.state.settings)
    user = await service.create_user(tenant_id, payload)
    return UserResponse.model_validate(user)


@tenants_router.get("/channels", response_model=list[TenantChannelResponse])
async def list_tenant_channels(
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> list[TenantChannelResponse]:
    _ = owner
    service = TenantService(db, request.app.state.settings)
    return await service.list_channels(tenant_id)


@tenants_router.post(
    "/channels",
    response_model=TenantChannelResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_tenant_channel(
    payload: TenantChannelCreateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> TenantChannelResponse:
    _ = owner
    service = TenantService(db, request.app.state.settings)
    return await service.create_channel(tenant_id, payload)


@tenants_router.delete("/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tenant_channel(
    channel_id: uuid.UUID,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> None:
    _ = owner
    service = TenantService(db, request.app.state.settings)
    await service.delete_channel(tenant_id, channel_id)


@tenants_router.get("/business-hours", response_model=list[BusinessHourResponse])
async def list_business_hours(
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> list[BusinessHourResponse]:
    service = TenantService(db, request.app.state.settings)
    hours = await service.list_business_hours(tenant_id)
    return [BusinessHourResponse.model_validate(h) for h in hours]


@tenants_router.put("/business-hours", response_model=list[BusinessHourResponse])
async def replace_business_hours(
    payload: list[BusinessHourInput],
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> list[BusinessHourResponse]:
    _ = owner
    service = TenantService(db, request.app.state.settings)
    hours = await service.replace_business_hours(tenant_id, payload)
    return [BusinessHourResponse.model_validate(h) for h in hours]


@tenants_router.get("/holidays", response_model=list[HolidayResponse])
async def list_holidays(
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> list[HolidayResponse]:
    service = TenantService(db, request.app.state.settings)
    holidays = await service.list_holidays(tenant_id)
    return [HolidayResponse.model_validate(h) for h in holidays]


@tenants_router.post(
    "/holidays",
    response_model=HolidayResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_holiday(
    payload: HolidayCreateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> HolidayResponse:
    _ = owner
    service = TenantService(db, request.app.state.settings)
    holiday = await service.create_holiday(tenant_id, payload)
    return HolidayResponse.model_validate(holiday)


@tenants_router.delete("/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_holiday(
    holiday_id: uuid.UUID,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> None:
    _ = owner
    service = TenantService(db, request.app.state.settings)
    await service.delete_holiday(tenant_id, holiday_id)


@tenants_router.get("/customers", response_model=list[CustomerResponse])
async def list_customers(
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> list[CustomerResponse]:
    service = TenantService(db, request.app.state.settings)
    customers = await service.list_customers(tenant_id)
    return [CustomerResponse.model_validate(c) for c in customers]


@tenants_router.post(
    "/customers",
    response_model=CustomerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_customer(
    payload: CustomerCreateRequest,
    tenant_id: CurrentTenantId,
    request: Request,
    db: DbSession,
) -> CustomerResponse:
    service = TenantService(db, request.app.state.settings)
    customer = await service.create_customer(tenant_id, payload)
    return CustomerResponse.model_validate(customer)
