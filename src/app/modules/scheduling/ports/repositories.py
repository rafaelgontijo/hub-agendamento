import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from app.modules.scheduling.domain.models import Appointment, AppointmentItem, Reminder


class SchedulingRepositoryPort(Protocol):
    async def lock_professionals(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
    ) -> list[uuid.UUID]: ...
    async def list_active_items_for_professionals(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
        *,
        window_start: datetime,
        window_end: datetime,
    ) -> Sequence[AppointmentItem]: ...
    async def get_appointment(
        self,
        tenant_id: uuid.UUID,
        appointment_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Appointment | None: ...
    async def list_appointments(
        self,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID | None = None,
        status: str | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
    ) -> Sequence[Appointment]: ...
    async def create_appointment(
        self,
        appointment: Appointment,
        items: Sequence[AppointmentItem],
        reminders: Sequence[Reminder],
    ) -> Appointment: ...
