import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, status

from app.modules.auth.services import CurrentTenant, CurrentTenantId
from app.modules.catalog.domain.schemas import (
    ProfessionalBlockCreateRequest,
    ProfessionalBlockResponse,
)
from app.modules.catalog.services import CatalogService
from app.modules.scheduling.domain.schemas import (
    AppAppointmentCreateRequest,
    AppointmentRescheduleRequest,
    AppointmentResponse,
    AppointmentStatusUpdateRequest,
    AvailabilityQueryRequest,
    AvailableSlotResponse,
    QuickBlockCreateRequest,
)
from app.modules.scheduling.services import SchedulingService
from app.shared.db import DbSession

scheduling_router = APIRouter(prefix="/app", tags=["app-agenda"])


@scheduling_router.post("/availability", response_model=list[AvailableSlotResponse])
async def query_availability(
    payload: AvailabilityQueryRequest,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> list[AvailableSlotResponse]:
    """Query available time slots for one or more services on a target date."""
    return await SchedulingService(db).get_availability(tenant_id, payload)


@scheduling_router.get("/appointments", response_model=list[AppointmentResponse])
async def list_appointments(
    tenant_id: CurrentTenantId,
    db: DbSession,
    target_date: Annotated[date | None, Query(alias="date")] = None,
    professional_id: Annotated[uuid.UUID | None, Query()] = None,
    customer_id: Annotated[uuid.UUID | None, Query()] = None,
    appointment_status: Annotated[str | None, Query(alias="status")] = None,
    from_dt: Annotated[datetime | None, Query()] = None,
    to_dt: Annotated[datetime | None, Query()] = None,
) -> list[AppointmentResponse]:
    """List appointments (filtered by day/professional for the mobile agenda)."""
    return await SchedulingService(db).list_appointments(
        tenant_id,
        target_date=target_date,
        professional_id=professional_id,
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
    payload: AppAppointmentCreateRequest,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> AppointmentResponse:
    """Create a manual walk-in appointment with anti-double-booking enforcement."""
    return await SchedulingService(db).create_walkin_appointment(tenant_id, payload)


@scheduling_router.patch(
    "/appointments/{appointment_id}/status",
    response_model=AppointmentResponse,
)
async def update_appointment_status(
    appointment_id: uuid.UUID,
    payload: AppointmentStatusUpdateRequest,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> AppointmentResponse:
    """Confirm, complete, cancel, or mark an appointment as no-show."""
    return await SchedulingService(db).update_appointment_status(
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
    """Atomically reschedule an appointment to a new time slot."""
    return await SchedulingService(db).reschedule_appointment(
        tenant_id,
        appointment_id,
        payload,
    )


@scheduling_router.get("/blocks", response_model=list[ProfessionalBlockResponse])
async def list_blocks(
    tenant: CurrentTenant,
    db: DbSession,
    target_date: Annotated[date | None, Query(alias="date")] = None,
    professional_id: Annotated[uuid.UUID | None, Query()] = None,
) -> list[ProfessionalBlockResponse]:
    """List professional time blocks for a given day (defaults to today in tenant timezone)."""
    tz = ZoneInfo(tenant.timezone)
    day = target_date or datetime.now(tz=UTC).astimezone(tz).date()
    day_start = datetime.combine(day, time.min, tzinfo=tz)
    day_end = day_start + timedelta(days=1)

    blocks = await CatalogService(db).list_tenant_blocks(
        tenant.id,
        window_start=day_start,
        window_end=day_end,
        professional_id=professional_id,
    )
    return [ProfessionalBlockResponse.model_validate(b) for b in blocks]


@scheduling_router.post(
    "/blocks",
    response_model=ProfessionalBlockResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_quick_block(
    payload: QuickBlockCreateRequest,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> ProfessionalBlockResponse:
    """Quickly block a time interval (lunch, time off, unexpected break) for a professional."""
    block = await CatalogService(db).create_professional_block(
        tenant_id,
        payload.professional_id,
        ProfessionalBlockCreateRequest(
            starts_at=payload.starts_at,
            ends_at=payload.ends_at,
            reason=payload.reason,
        ),
    )
    return ProfessionalBlockResponse.model_validate(block)


@scheduling_router.delete("/blocks/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_block(
    block_id: uuid.UUID,
    tenant_id: CurrentTenantId,
    db: DbSession,
) -> None:
    """Remove a professional time block."""
    await CatalogService(db).delete_professional_block(tenant_id, block_id)
