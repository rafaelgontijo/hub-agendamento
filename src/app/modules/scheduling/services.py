import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.adapters.sqlalchemy_repo import SqlAlchemyCatalogRepository
from app.modules.catalog.domain.models import Service
from app.modules.scheduling.adapters.sqlalchemy_repo import SqlAlchemySchedulingRepository
from app.modules.scheduling.domain.models import Appointment, AppointmentItem, Reminder
from app.modules.scheduling.domain.schemas import (
    AppointmentCancelRequest,
    AppointmentCreateRequest,
    AppointmentItemResponse,
    AppointmentRescheduleRequest,
    AppointmentResponse,
    AssignedSlotResponse,
    AvailabilityQueryRequest,
    AvailableSlotResponse,
    RequestedItemInput,
)
from app.modules.scheduling.domain.slot_engine import (
    ProfessionalAvailabilityInput,
    RequestedServiceSpec,
    TimeInterval,
    TimeWindow,
    compute_available_slots,
    intersect_interval_lists,
    resolve_local_windows_to_intervals,
    validate_requested_booking_slot,
)
from app.modules.tenants.adapters.sqlalchemy_repo import (
    SqlAlchemyCustomerRepository,
    SqlAlchemyTenantRepository,
)
from app.modules.tenants.domain.models import Tenant
from app.shared.models import BusinessRuleError, NotFoundError, SlotConflictError


def _is_exclusion_violation(exc: IntegrityError) -> bool:
    """Detect PostgreSQL SQLSTATE 23P01 (exclusion_violation) from asyncpg/SQLAlchemy."""
    orig = exc.orig
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    if sqlstate == "23P01":
        return True
    return "excl_appointment_items_no_overlap" in str(exc)


def _to_appointment_response(appointment: Appointment) -> AppointmentResponse:
    items: list[AppointmentItemResponse] = []
    for item in appointment.items:
        lower = item.time_slot.lower
        upper = item.time_slot.upper
        assert lower is not None and upper is not None
        items.append(
            AppointmentItemResponse(
                id=item.id,
                service_id=item.service_id,
                professional_id=item.professional_id,
                sequence_order=item.sequence_order,
                price_cents=item.price_cents,
                duration_minutes=item.duration_minutes,
                buffer_minutes=item.buffer_minutes,
                starts_at=lower,
                slot_ends_at=upper,
                status=item.status,
            )
        )
    return AppointmentResponse(
        id=appointment.id,
        tenant_id=appointment.tenant_id,
        customer_id=appointment.customer_id,
        status=appointment.status,
        starts_at=appointment.starts_at,
        ends_at=appointment.ends_at,
        total_price_cents=appointment.total_price_cents,
        rescheduled_from_id=appointment.rescheduled_from_id,
        cancellation_reason=appointment.cancellation_reason,
        notes=appointment.notes,
        items=items,
        created_at=appointment.created_at,
    )


class SchedulingService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._tenants = SqlAlchemyTenantRepository(session)
        self._customers = SqlAlchemyCustomerRepository(session)
        self._catalog = SqlAlchemyCatalogRepository(session)
        self._scheduling = SqlAlchemySchedulingRepository(session)

    async def _get_tenant(self, tenant_id: uuid.UUID) -> Tenant:
        tenant = await self._tenants.get_by_id(tenant_id)
        if tenant is None or not tenant.is_active:
            raise NotFoundError("Tenant not found")
        return tenant

    async def _resolve_requested_specs(
        self,
        tenant_id: uuid.UUID,
        items: Sequence[RequestedItemInput],
    ) -> tuple[list[RequestedServiceSpec], dict[uuid.UUID, Service]]:
        service_ids = list({item.service_id for item in items})
        services = await self._catalog.get_services_by_ids(tenant_id, service_ids)
        service_map = {s.id: s for s in services if s.is_active}

        specs: list[RequestedServiceSpec] = []
        for item in items:
            service = service_map.get(item.service_id)
            if service is None:
                raise NotFoundError(f"Active service {item.service_id} not found")
            specs.append(
                RequestedServiceSpec(
                    service_id=service.id,
                    duration_minutes=service.duration_minutes,
                    buffer_minutes=service.buffer_minutes,
                    preferred_professional_id=item.professional_id,
                )
            )
        return specs, service_map

    async def _resolve_tenant_windows(
        self,
        tenant_id: uuid.UUID,
        target_date: date,
    ) -> list[TimeWindow]:
        holiday = await self._tenants.get_holiday_by_date(tenant_id, target_date)
        if holiday is not None:
            if holiday.is_closed:
                return []
            if holiday.custom_start_time is not None and holiday.custom_end_time is not None:
                return [TimeWindow(start=holiday.custom_start_time, end=holiday.custom_end_time)]
            return []

        business_hours = await self._tenants.list_business_hours(tenant_id)
        weekday = target_date.weekday()
        return [
            TimeWindow(start=h.start_time, end=h.end_time)
            for h in business_hours
            if h.day_of_week == weekday
        ]

    async def _load_professional_inputs(
        self,
        *,
        tenant: Tenant,
        target_date: date,
        tenant_windows: Sequence[TimeWindow],
        lock_for_update: bool = False,
    ) -> list[ProfessionalAvailabilityInput]:
        if not tenant_windows:
            return []

        tz = ZoneInfo(tenant.timezone)
        day_start = datetime.combine(target_date, time.min, tzinfo=tz)
        day_end = day_start + timedelta(days=1)
        tenant_intervals = resolve_local_windows_to_intervals(target_date, tenant_windows, tz)

        professionals = await self._catalog.list_professionals(tenant.id, active_only=True)
        if not professionals:
            return []
        prof_ids = [p.id for p in professionals]

        if lock_for_update:
            await self._scheduling.lock_professionals(tenant.id, prof_ids)

        service_map = await self._catalog.get_service_map_for_professionals(tenant.id, prof_ids)
        all_schedules = await self._catalog.list_professional_schedules(tenant.id, prof_ids)
        blocks = await self._catalog.list_professional_blocks(
            tenant.id,
            prof_ids,
            window_start=day_start,
            window_end=day_end,
        )
        booked_items = await self._scheduling.list_active_items_for_professionals(
            tenant.id,
            prof_ids,
            window_start=day_start,
            window_end=day_end,
        )

        schedules_by_prof: dict[uuid.UUID, list[TimeWindow]] = defaultdict(list)
        profs_with_custom_schedule: set[uuid.UUID] = set()
        weekday = target_date.weekday()
        for sched in all_schedules:
            profs_with_custom_schedule.add(sched.professional_id)
            if sched.day_of_week == weekday:
                schedules_by_prof[sched.professional_id].append(
                    TimeWindow(start=sched.start_time, end=sched.end_time)
                )

        busy_by_prof: dict[uuid.UUID, list[TimeInterval]] = defaultdict(list)
        for blk in blocks:
            busy_by_prof[blk.professional_id].append(
                TimeInterval(start=blk.starts_at.astimezone(tz), end=blk.ends_at.astimezone(tz))
            )
        for item in booked_items:
            if item.time_slot.lower is not None and item.time_slot.upper is not None:
                busy_by_prof[item.professional_id].append(
                    TimeInterval(
                        start=item.time_slot.lower.astimezone(tz),
                        end=item.time_slot.upper.astimezone(tz),
                    )
                )

        inputs: list[ProfessionalAvailabilityInput] = []
        for prof in professionals:
            if prof.id in profs_with_custom_schedule:
                prof_intervals = resolve_local_windows_to_intervals(
                    target_date,
                    schedules_by_prof.get(prof.id, []),
                    tz,
                )
                working = intersect_interval_lists(tenant_intervals, prof_intervals)
            else:
                working = tenant_intervals

            inputs.append(
                ProfessionalAvailabilityInput(
                    professional_id=prof.id,
                    name=prof.name,
                    service_ids=frozenset(service_map.get(prof.id, set())),
                    working_windows=working,
                    busy_intervals=tuple(busy_by_prof.get(prof.id, [])),
                )
            )
        return inputs

    async def get_availability(
        self,
        tenant_id: uuid.UUID,
        query: AvailabilityQueryRequest,
        *,
        now: datetime | None = None,
    ) -> list[AvailableSlotResponse]:
        tenant = await self._get_tenant(tenant_id)
        specs, _ = await self._resolve_requested_specs(tenant_id, query.items)
        tenant_windows = await self._resolve_tenant_windows(tenant_id, query.target_date)
        prof_inputs = await self._load_professional_inputs(
            tenant=tenant,
            target_date=query.target_date,
            tenant_windows=tenant_windows,
            lock_for_update=False,
        )

        slots = compute_available_slots(
            target_date=query.target_date,
            tenant_timezone=tenant.timezone,
            slot_step_minutes=tenant.slot_step_minutes,
            now=now or datetime.now(tz=UTC),
            tenant_windows=tenant_windows,
            requested_items=specs,
            professionals=prof_inputs,
        )
        return [
            AvailableSlotResponse(
                starts_at=s.starts_at,
                ends_at=s.ends_at,
                assignments=[
                    AssignedSlotResponse(
                        service_id=a.service_id,
                        professional_id=a.professional_id,
                        sequence_order=a.sequence_order,
                        starts_at=a.starts_at,
                        service_ends_at=a.service_ends_at,
                        slot_ends_at=a.slot_ends_at,
                        applied_buffer_minutes=a.applied_buffer_minutes,
                    )
                    for a in s.assignments
                ],
            )
            for s in slots
        ]

    def _build_reminders(
        self,
        tenant: Tenant,
        starts_at: datetime,
        now: datetime,
    ) -> list[Reminder]:
        reminders: list[Reminder] = []
        for offset in tenant.reminder_offsets_minutes:
            scheduled_for = starts_at - timedelta(minutes=offset)
            if scheduled_for > now:
                reminders.append(
                    Reminder(
                        tenant_id=tenant.id,
                        offset_minutes=offset,
                        scheduled_for=scheduled_for,
                        status="pending",
                    )
                )
        return reminders

    async def _book_within_transaction(
        self,
        *,
        tenant: Tenant,
        customer_id: uuid.UUID,
        starts_at: datetime,
        items: Sequence[RequestedItemInput],
        notes: str | None,
        rescheduled_from_id: uuid.UUID | None,
        now: datetime,
    ) -> Appointment:
        tz = ZoneInfo(tenant.timezone)
        local_start = starts_at.astimezone(tz)
        target_date = local_start.date()

        specs, service_map = await self._resolve_requested_specs(tenant.id, items)
        tenant_windows = await self._resolve_tenant_windows(tenant.id, target_date)
        prof_inputs = await self._load_professional_inputs(
            tenant=tenant,
            target_date=target_date,
            tenant_windows=tenant_windows,
            lock_for_update=True,
        )

        assignments = validate_requested_booking_slot(
            starts_at=local_start,
            requested_items=specs,
            professionals=prof_inputs,
            now=now.astimezone(tz),
        )
        if assignments is None:
            raise SlotConflictError("Selected time slot is unavailable")

        total_price = sum(service_map[a.service_id].price_cents for a in assignments)
        appointment = Appointment(
            tenant_id=tenant.id,
            customer_id=customer_id,
            status="scheduled",
            starts_at=assignments[0].starts_at,
            ends_at=assignments[-1].service_ends_at,
            total_price_cents=total_price,
            rescheduled_from_id=rescheduled_from_id,
            notes=notes,
        )
        item_models = [
            AppointmentItem(
                tenant_id=tenant.id,
                service_id=a.service_id,
                professional_id=a.professional_id,
                sequence_order=a.sequence_order,
                price_cents=service_map[a.service_id].price_cents,
                duration_minutes=service_map[a.service_id].duration_minutes,
                buffer_minutes=a.applied_buffer_minutes,
                time_slot=Range(a.starts_at, a.slot_ends_at, bounds="[)"),
                status="scheduled",
            )
            for a in assignments
        ]
        reminders = self._build_reminders(tenant, appointment.starts_at, now)

        return await self._scheduling.create_appointment(appointment, item_models, reminders)

    async def create_appointment(
        self,
        tenant_id: uuid.UUID,
        payload: AppointmentCreateRequest,
        *,
        now: datetime | None = None,
    ) -> AppointmentResponse:
        tenant = await self._get_tenant(tenant_id)
        customer = await self._customers.get_by_id(tenant_id, payload.customer_id)
        if customer is None:
            raise NotFoundError("Customer not found")

        resolved_now = now or datetime.now(tz=UTC)
        try:
            appointment = await self._book_within_transaction(
                tenant=tenant,
                customer_id=customer.id,
                starts_at=payload.starts_at,
                items=payload.items,
                notes=payload.notes,
                rescheduled_from_id=None,
                now=resolved_now,
            )
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            if _is_exclusion_violation(exc):
                raise SlotConflictError() from exc
            raise

        loaded = await self._scheduling.get_appointment(tenant_id, appointment.id)
        assert loaded is not None
        return _to_appointment_response(loaded)

    def _assert_cancellation_policy(
        self,
        tenant: Tenant,
        appointment: Appointment,
        *,
        now: datetime,
    ) -> None:
        if tenant.min_cancellation_hours <= 0:
            return
        min_deadline = appointment.starts_at - timedelta(hours=tenant.min_cancellation_hours)
        if now > min_deadline:
            raise BusinessRuleError(
                "Appointments can only be changed at least "
                f"{tenant.min_cancellation_hours}h in advance"
            )

    def _mark_cancelled(self, appointment: Appointment, reason: str | None) -> None:
        appointment.status = "cancelled"
        appointment.cancellation_reason = reason
        for item in appointment.items:
            item.status = "cancelled"
        for reminder in appointment.reminders:
            if reminder.status == "pending":
                reminder.status = "cancelled"

    async def cancel_appointment(
        self,
        tenant_id: uuid.UUID,
        appointment_id: uuid.UUID,
        payload: AppointmentCancelRequest,
        *,
        now: datetime | None = None,
    ) -> AppointmentResponse:
        tenant = await self._get_tenant(tenant_id)
        appointment = await self._scheduling.get_appointment(
            tenant_id,
            appointment_id,
            for_update=True,
        )
        if appointment is None:
            raise NotFoundError("Appointment not found")
        if appointment.status == "cancelled":
            return _to_appointment_response(appointment)
        if appointment.status in {"completed", "no_show"}:
            raise BusinessRuleError("Completed or no-show appointments cannot be cancelled")

        resolved_now = now or datetime.now(tz=UTC)
        if payload.enforce_policy:
            self._assert_cancellation_policy(tenant, appointment, now=resolved_now)

        self._mark_cancelled(appointment, payload.reason)
        await self._session.commit()

        loaded = await self._scheduling.get_appointment(tenant_id, appointment.id)
        assert loaded is not None
        return _to_appointment_response(loaded)

    async def confirm_appointment(
        self,
        tenant_id: uuid.UUID,
        appointment_id: uuid.UUID,
    ) -> AppointmentResponse:
        appointment = await self._scheduling.get_appointment(
            tenant_id,
            appointment_id,
            for_update=True,
        )
        if appointment is None:
            raise NotFoundError("Appointment not found")
        if appointment.status not in {"scheduled", "confirmed"}:
            raise BusinessRuleError("Only scheduled appointments can be confirmed")
        appointment.status = "confirmed"
        for item in appointment.items:
            item.status = "confirmed"
        await self._session.commit()

        loaded = await self._scheduling.get_appointment(tenant_id, appointment.id)
        assert loaded is not None
        return _to_appointment_response(loaded)

    async def reschedule_appointment(
        self,
        tenant_id: uuid.UUID,
        appointment_id: uuid.UUID,
        payload: AppointmentRescheduleRequest,
        *,
        now: datetime | None = None,
    ) -> AppointmentResponse:
        """Atomically cancel the existing appointment and book the replacement."""
        tenant = await self._get_tenant(tenant_id)
        existing = await self._scheduling.get_appointment(
            tenant_id,
            appointment_id,
            for_update=True,
        )
        if existing is None:
            raise NotFoundError("Appointment not found")
        if existing.status not in {"scheduled", "confirmed"}:
            raise BusinessRuleError("Only scheduled or confirmed appointments can be rescheduled")

        resolved_now = now or datetime.now(tz=UTC)
        if payload.enforce_policy:
            self._assert_cancellation_policy(tenant, existing, now=resolved_now)

        requested_items = payload.items or [
            RequestedItemInput(
                service_id=item.service_id,
                professional_id=item.professional_id,
            )
            for item in existing.items
        ]

        try:
            self._mark_cancelled(existing, payload.reason or "Rescheduled")
            await self._session.flush()

            replacement = await self._book_within_transaction(
                tenant=tenant,
                customer_id=existing.customer_id,
                starts_at=payload.new_starts_at,
                items=requested_items,
                notes=existing.notes,
                rescheduled_from_id=existing.id,
                now=resolved_now,
            )
            await self._session.commit()
        except (IntegrityError, SlotConflictError) as exc:
            await self._session.rollback()
            if isinstance(exc, SlotConflictError):
                raise
            if _is_exclusion_violation(exc):
                raise SlotConflictError() from exc
            raise

        loaded = await self._scheduling.get_appointment(tenant_id, replacement.id)
        assert loaded is not None
        return _to_appointment_response(loaded)

    async def list_appointments(
        self,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID | None = None,
        status: str | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
    ) -> list[AppointmentResponse]:
        appointments = await self._scheduling.list_appointments(
            tenant_id,
            customer_id=customer_id,
            status=status,
            from_dt=from_dt,
            to_dt=to_dt,
        )
        return [_to_appointment_response(a) for a in appointments]
