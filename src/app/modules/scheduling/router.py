import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.modules.auth.services import CurrentTenantId
from app.modules.scheduling.domain.schemas import (
    AppointmentCancelRequest,
    AppointmentCreateRequest,
    AppointmentRescheduleRequest,
    AppointmentResponse,
    AvailabilityQueryRequest,
    AvailableSlotResponse,
)
from app.modules.scheduling.services import SchedulingService
from app.shared.db import DbSession

scheduling_router = APIRouter(prefix="/scheduling", tags=["scheduling"])


@scheduling_router.post("/availability", response_model=list[AvailableSlotResponse])
async def query_availability(
    payload: AvailabilityQueryRequest,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> list[AvailableSlotResponse]:
    return await SchedulingService(db).get_availability(tenant_id, payload)


@scheduling_router.get("/appointments", response_model=list[AppointmentResponse])
async def list_appointments(
    tenant_id: CurrentTenantId,
    db: DbSession,
    customer_id: Annotated[uuid.UUID | None, Query()] = None,
    appointment_status: Annotated[str | None, Query(alias="status")] = None,
    from_dt: Annotated[datetime | None, Query()] = None,
    to_dt: Annotated[datetime | None, Query()] = None,
) -> list[AppointmentResponse]:
    return await SchedulingService(db).list_appointments(
        tenant_id,
        customer_id=customer_id,
        status=appointment_status,
        from_dt=from_dt,
        to_dt=to_dt,
    )


@scheduling_router.post(
    "/appointments",
    response_model=AppointmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_appointment(
    payload: AppointmentCreateRequest,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> AppointmentResponse:
    return await SchedulingService(db).create_appointment(tenant_id, payload)


@scheduling_router.post(
    "/appointments/{appointment_id}/confirm",
    response_model=AppointmentResponse,
)
async def confirm_appointment(
    appointment_id: uuid.UUID,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> AppointmentResponse:
    return await SchedulingService(db).confirm_appointment(tenant_id, appointment_id)


@scheduling_router.post(
    "/appointments/{appointment_id}/cancel",
    response_model=AppointmentResponse,
)
async def cancel_appointment(
    appointment_id: uuid.UUID,
    payload: AppointmentCancelRequest,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> AppointmentResponse:
    return await SchedulingService(db).cancel_appointment(
        tenant_id,
        appointment_id,
        payload,
    )


@scheduling_router.post(
    "/appointments/{appointment_id}/reschedule",
    response_model=AppointmentResponse,
)
async def reschedule_appointment(
    appointment_id: uuid.UUID,
    payload: AppointmentRescheduleRequest,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> AppointmentResponse:
    return await SchedulingService(db).reschedule_appointment(
        tenant_id,
        appointment_id,
        payload,
    )
