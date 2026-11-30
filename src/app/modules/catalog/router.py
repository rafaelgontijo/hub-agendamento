import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.modules.auth.services import CurrentTenantId, OwnerUser
from app.modules.catalog.domain.schemas import (
    FaqCreateRequest,
    FaqResponse,
    FaqUpdateRequest,
    ProfessionalBlockCreateRequest,
    ProfessionalBlockResponse,
    ProfessionalCreateRequest,
    ProfessionalResponse,
    ProfessionalScheduleInput,
    ProfessionalScheduleResponse,
    ProfessionalUpdateRequest,
    ServiceCreateRequest,
    ServiceResponse,
    ServiceUpdateRequest,
)
from app.modules.catalog.services import CatalogService
from app.shared.db import DbSession

catalog_router = APIRouter(prefix="/catalog", tags=["catalog"])


@catalog_router.get("/services", response_model=list[ServiceResponse])
async def list_services(
    tenant_id: CurrentTenantId,
    db: DbSession,
    active_only: Annotated[bool, Query()] = False,
) -> list[ServiceResponse]:
    services = await CatalogService(db).list_services(
        tenant_id,
        active_only=active_only,
    )
    return [ServiceResponse.model_validate(s) for s in services]


@catalog_router.post(
    "/services",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_service(
    payload: ServiceCreateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> ServiceResponse:
    service = await CatalogService(db).create_service(tenant_id, payload)
    return ServiceResponse.model_validate(service)


@catalog_router.patch("/services/{service_id}", response_model=ServiceResponse)
async def update_service(
    service_id: uuid.UUID,
    payload: ServiceUpdateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> ServiceResponse:
    service = await CatalogService(db).update_service(tenant_id, service_id, payload)
    return ServiceResponse.model_validate(service)


@catalog_router.get("/professionals", response_model=list[ProfessionalResponse])
async def list_professionals(
    tenant_id: CurrentTenantId,
    db: DbSession,
    active_only: Annotated[bool, Query()] = False,
) -> list[ProfessionalResponse]:
    return await CatalogService(db).list_professionals(
        tenant_id,
        active_only=active_only,
    )


@catalog_router.post(
    "/professionals",
    response_model=ProfessionalResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_professional(
    payload: ProfessionalCreateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> ProfessionalResponse:
    return await CatalogService(db).create_professional(tenant_id, payload)


@catalog_router.patch("/professionals/{professional_id}", response_model=ProfessionalResponse)
async def update_professional(
    professional_id: uuid.UUID,
    payload: ProfessionalUpdateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> ProfessionalResponse:
    return await CatalogService(db).update_professional(tenant_id, professional_id, payload)


@catalog_router.get(
    "/professionals/{professional_id}/schedules",
    response_model=list[ProfessionalScheduleResponse],
)
async def list_professional_schedules(
    professional_id: uuid.UUID,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> list[ProfessionalScheduleResponse]:
    schedules = await CatalogService(db).list_professional_schedules(
        tenant_id,
        professional_id,
    )
    return [ProfessionalScheduleResponse.model_validate(s) for s in schedules]


@catalog_router.put(
    "/professionals/{professional_id}/schedules",
    response_model=list[ProfessionalScheduleResponse],
)
async def replace_professional_schedules(
    professional_id: uuid.UUID,
    payload: list[ProfessionalScheduleInput],
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> list[ProfessionalScheduleResponse]:
    schedules = await CatalogService(db).replace_professional_schedules(
        tenant_id,
        professional_id,
        payload,
    )
    return [ProfessionalScheduleResponse.model_validate(s) for s in schedules]


@catalog_router.get(
    "/professionals/{professional_id}/blocks",
    response_model=list[ProfessionalBlockResponse],
)
async def list_professional_blocks(
    professional_id: uuid.UUID,
    tenant_id: CurrentTenantId,
    db: DbSession,
    window_start: Annotated[datetime, Query()],
    window_end: Annotated[datetime, Query()],
) -> list[ProfessionalBlockResponse]:
    blocks = await CatalogService(db).list_professional_blocks(
        tenant_id,
        professional_id,
        window_start=window_start,
        window_end=window_end,
    )
    return [ProfessionalBlockResponse.model_validate(b) for b in blocks]


@catalog_router.post(
    "/professionals/{professional_id}/blocks",
    response_model=ProfessionalBlockResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_professional_block(
    professional_id: uuid.UUID,
    payload: ProfessionalBlockCreateRequest,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> ProfessionalBlockResponse:
    block = await CatalogService(db).create_professional_block(
        tenant_id,
        professional_id,
        payload,
    )
    return ProfessionalBlockResponse.model_validate(block)


@catalog_router.delete("/blocks/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_professional_block(
    block_id: uuid.UUID,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> None:
    await CatalogService(db).delete_professional_block(tenant_id, block_id)


@catalog_router.get("/faqs", response_model=list[FaqResponse])
async def list_faqs(
    tenant_id: CurrentTenantId,
    db: DbSession,
    active_only: Annotated[bool, Query()] = False,
) -> list[FaqResponse]:
    faqs = await CatalogService(db).list_faqs(tenant_id, active_only=active_only)
    return [FaqResponse.model_validate(f) for f in faqs]


@catalog_router.post(
    "/faqs",
    response_model=FaqResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_faq(
    payload: FaqCreateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> FaqResponse:
    faq = await CatalogService(db).create_faq(tenant_id, payload)
    return FaqResponse.model_validate(faq)


@catalog_router.patch("/faqs/{faq_id}", response_model=FaqResponse)
async def update_faq(
    faq_id: uuid.UUID,
    payload: FaqUpdateRequest,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> FaqResponse:
    faq = await CatalogService(db).update_faq(tenant_id, faq_id, payload)
    return FaqResponse.model_validate(faq)


@catalog_router.delete("/faqs/{faq_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_faq(
    faq_id: uuid.UUID,
    owner: OwnerUser,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> None:
    await CatalogService(db).delete_faq(tenant_id, faq_id)
