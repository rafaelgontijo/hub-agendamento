import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.catalog.domain.models import Professional
from app.modules.scheduling.domain.models import Appointment, AppointmentItem, Reminder


class SqlAlchemySchedulingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_professionals(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
    ) -> list[uuid.UUID]:
        """Acquire deterministic row-level FOR UPDATE locks on professionals to avoid deadlocks."""
        ordered_ids = sorted(set(professional_ids))
        if not ordered_ids:
            return []
        stmt = (
            select(Professional.id)
            .where(
                Professional.tenant_id == tenant_id,
                Professional.id.in_(ordered_ids),
                Professional.is_active.is_(True),
            )
            .order_by(Professional.id)
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def list_active_items_for_professionals(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
        *,
        window_start: datetime,
        window_end: datetime,
    ) -> Sequence[AppointmentItem]:
        if not professional_ids:
            return []
        window_range = Range(window_start, window_end, bounds="[)")
        stmt = select(AppointmentItem).where(
            AppointmentItem.tenant_id == tenant_id,
            AppointmentItem.professional_id.in_(list(professional_ids)),
            AppointmentItem.status != "cancelled",
            AppointmentItem.time_slot.op("&&")(window_range),
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_appointment(
        self,
        tenant_id: uuid.UUID,
        appointment_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> Appointment | None:
        stmt = (
            select(Appointment)
            .options(
                selectinload(Appointment.items),
                selectinload(Appointment.reminders),
            )
            .where(
                Appointment.tenant_id == tenant_id,
                Appointment.id == appointment_id,
            )
        )
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_appointments(
        self,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID | None = None,
        status: str | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
    ) -> Sequence[Appointment]:
        stmt = (
            select(Appointment)
            .options(selectinload(Appointment.items))
            .where(Appointment.tenant_id == tenant_id)
        )
        if customer_id is not None:
            stmt = stmt.where(Appointment.customer_id == customer_id)
        if status is not None:
            stmt = stmt.where(Appointment.status == status)
        if from_dt is not None:
            stmt = stmt.where(Appointment.starts_at >= from_dt)
        if to_dt is not None:
            stmt = stmt.where(Appointment.starts_at <= to_dt)
        stmt = stmt.order_by(Appointment.starts_at)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create_appointment(
        self,
        appointment: Appointment,
        items: Sequence[AppointmentItem],
        reminders: Sequence[Reminder],
    ) -> Appointment:
        self._session.add(appointment)
        await self._session.flush()
        for item in items:
            item.appointment_id = appointment.id
            self._session.add(item)
        for reminder in reminders:
            reminder.appointment_id = appointment.id
            self._session.add(reminder)
        await self._session.flush()
        return appointment
