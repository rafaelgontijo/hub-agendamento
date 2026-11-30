import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


@dataclass(frozen=True, slots=True)
class TimeWindow:
    """Local wall-clock open window on a specific day."""

    start: time
    end: time


@dataclass(frozen=True, slots=True)
class TimeInterval:
    """Half-open timezone-aware interval [start, end)."""

    start: datetime
    end: datetime

    def overlaps(self, other: TimeInterval) -> bool:
        return self.start < other.end and other.start < self.end

    def contains(self, other: TimeInterval) -> bool:
        return self.start <= other.start and other.end <= self.end


@dataclass(frozen=True, slots=True)
class RequestedServiceSpec:
    """A service requested as part of an ordered multi-service appointment."""

    service_id: uuid.UUID
    duration_minutes: int
    buffer_minutes: int
    preferred_professional_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class ProfessionalAvailabilityInput:
    """All availability constraints for a single active professional on a target date."""

    professional_id: uuid.UUID
    name: str
    service_ids: frozenset[uuid.UUID]
    working_windows: tuple[TimeInterval, ...]
    busy_intervals: tuple[TimeInterval, ...]


@dataclass(frozen=True, slots=True)
class AssignedServiceSlot:
    """Resolved professional assignment and exact intervals for one service item."""

    service_id: uuid.UUID
    professional_id: uuid.UUID
    sequence_order: int
    starts_at: datetime
    service_ends_at: datetime
    slot_ends_at: datetime
    applied_buffer_minutes: int


@dataclass(frozen=True, slots=True)
class AvailableSlot:
    """A valid start time with concrete professional assignments for all requested services."""

    starts_at: datetime
    ends_at: datetime
    assignments: tuple[AssignedServiceSlot, ...]


def resolve_local_windows_to_intervals(
    target_date: date,
    windows: Sequence[TimeWindow],
    tz: ZoneInfo,
) -> tuple[TimeInterval, ...]:
    """Convert local date + wall-clock TimeWindows into timezone-aware TimeIntervals."""
    intervals: list[TimeInterval] = []
    for window in windows:
        if window.start >= window.end:
            continue
        start_dt = datetime.combine(target_date, window.start, tzinfo=tz)
        end_dt = datetime.combine(target_date, window.end, tzinfo=tz)
        intervals.append(TimeInterval(start=start_dt, end=end_dt))
    intervals.sort(key=lambda item: item.start)
    return tuple(intervals)


def intersect_interval_lists(
    first: Sequence[TimeInterval],
    second: Sequence[TimeInterval],
) -> tuple[TimeInterval, ...]:
    """Return the intersection of two lists of half-open intervals."""
    result: list[TimeInterval] = []
    for a in first:
        for b in second:
            start = max(a.start, b.start)
            end = min(a.end, b.end)
            if start < end:
                result.append(TimeInterval(start=start, end=end))
    result.sort(key=lambda item: item.start)
    return tuple(result)


def build_assigned_slots(
    starts_at: datetime,
    requested_items: Sequence[RequestedServiceSpec],
    professional_ids: Sequence[uuid.UUID],
) -> tuple[AssignedServiceSlot, ...]:
    """Compute exact sequential customer & professional intervals with contiguous-run buffers.

    Rules:
    - Customer services execute sequentially back-to-back without gaps.
    - When consecutive services are performed by the SAME professional, no cleanup buffer
      is inserted between them; the maximum buffer of that contiguous run is applied once
      at the end of the run.
    - When consecutive services switch professionals (Prof A -> Prof B), Prof A's time_slot
      includes Prof A's cleanup buffer, while the customer starts immediately with Prof B.
    """
    if len(requested_items) != len(professional_ids):
        raise ValueError("requested_items and professional_ids must have the same length")

    n = len(requested_items)
    assignments: list[AssignedServiceSlot] = []
    cursor = starts_at
    run_max_buffer = 0

    for idx, (item, prof_id) in enumerate(zip(requested_items, professional_ids, strict=True)):
        service_start = cursor
        service_end = service_start + timedelta(minutes=item.duration_minutes)
        run_max_buffer = max(run_max_buffer, item.buffer_minutes)

        is_end_of_run = idx == n - 1 or professional_ids[idx + 1] != prof_id
        applied_buffer = run_max_buffer if is_end_of_run else 0
        slot_end = service_end + timedelta(minutes=applied_buffer)

        assignments.append(
            AssignedServiceSlot(
                service_id=item.service_id,
                professional_id=prof_id,
                sequence_order=idx,
                starts_at=service_start,
                service_ends_at=service_end,
                slot_ends_at=slot_end,
                applied_buffer_minutes=applied_buffer,
            )
        )

        cursor = service_end
        if is_end_of_run:
            run_max_buffer = 0

    return tuple(assignments)


def _is_assignment_valid(
    assignments: Sequence[AssignedServiceSlot],
    prof_lookup: dict[uuid.UUID, ProfessionalAvailabilityInput],
) -> bool:
    """Validate that every assigned segment fits the professional's shift and has no overlap."""
    # Group candidate intervals by professional to also guard against self-overlap
    # (e.g., if an assignment ever picked Prof A -> Prof B -> Prof A where Prof A's buffer
    # from the first block bled into Prof A's second block).
    seen_by_prof: dict[uuid.UUID, list[TimeInterval]] = {}

    for seg in assignments:
        prof = prof_lookup.get(seg.professional_id)
        if prof is None or seg.service_id not in prof.service_ids:
            return False

        service_interval = TimeInterval(start=seg.starts_at, end=seg.service_ends_at)
        if not any(window.contains(service_interval) for window in prof.working_windows):
            return False

        booked_interval = TimeInterval(start=seg.starts_at, end=seg.slot_ends_at)
        if any(busy.overlaps(booked_interval) for busy in prof.busy_intervals):
            return False

        prior = seen_by_prof.setdefault(seg.professional_id, [])
        if any(prev.overlaps(booked_interval) for prev in prior):
            return False
        prior.append(booked_interval)

    return True


def _find_valid_assignment(
    starts_at: datetime,
    requested_items: Sequence[RequestedServiceSpec],
    professionals: Sequence[ProfessionalAvailabilityInput],
    prof_lookup: dict[uuid.UUID, ProfessionalAvailabilityInput],
) -> tuple[AssignedServiceSlot, ...] | None:
    """Find a valid sequential professional assignment for starts_at.

    Preference order:
    1. A single professional handling all requested services (respecting any pinned preference).
    2. Multi-professional sequential combinations via backtracking over eligible professionals.
    """
    pinned_ids = {
        item.preferred_professional_id
        for item in requested_items
        if item.preferred_professional_id is not None
    }

    # Priority 1: Single professional for all items (when compatible with pinned preferences)
    if len(pinned_ids) <= 1:
        single_candidates = (
            [prof_lookup[next(iter(pinned_ids))]]
            if len(pinned_ids) == 1 and next(iter(pinned_ids)) in prof_lookup
            else list(professionals)
        )
        required_services = {item.service_id for item in requested_items}
        for prof in single_candidates:
            if not required_services.issubset(prof.service_ids):
                continue
            prof_ids = [prof.professional_id] * len(requested_items)
            candidate = build_assigned_slots(starts_at, requested_items, prof_ids)
            if _is_assignment_valid(candidate, prof_lookup):
                return candidate

    # Priority 2: Multi-professional backtracking
    eligible_per_item: list[list[uuid.UUID]] = []
    for item in requested_items:
        if item.preferred_professional_id is not None:
            prof = prof_lookup.get(item.preferred_professional_id)
            if prof is None or item.service_id not in prof.service_ids:
                return None
            eligible_per_item.append([prof.professional_id])
        else:
            eligible = [
                p.professional_id for p in professionals if item.service_id in p.service_ids
            ]
            if not eligible:
                return None
            eligible_per_item.append(eligible)

    chosen: list[uuid.UUID] = []

    def backtrack(idx: int) -> tuple[AssignedServiceSlot, ...] | None:
        if idx == len(requested_items):
            candidate = build_assigned_slots(starts_at, requested_items, chosen)
            if _is_assignment_valid(candidate, prof_lookup):
                return candidate
            return None

        # Quick prune: check the current item's service interval against working windows
        # and existing busy intervals before descending deeper.
        offset_minutes = sum(requested_items[i].duration_minutes for i in range(idx))
        seg_start = starts_at + timedelta(minutes=offset_minutes)
        seg_end = seg_start + timedelta(minutes=requested_items[idx].duration_minutes)
        seg_interval = TimeInterval(start=seg_start, end=seg_end)

        for prof_id in eligible_per_item[idx]:
            prof = prof_lookup[prof_id]
            if not any(w.contains(seg_interval) for w in prof.working_windows):
                continue
            if any(b.overlaps(seg_interval) for b in prof.busy_intervals):
                continue
            chosen.append(prof_id)
            found = backtrack(idx + 1)
            if found is not None:
                return found
            chosen.pop()
        return None

    return backtrack(0)


def compute_available_slots(
    *,
    target_date: date,
    tenant_timezone: str,
    slot_step_minutes: int,
    now: datetime,
    tenant_windows: Sequence[TimeWindow],
    requested_items: Sequence[RequestedServiceSpec],
    professionals: Sequence[ProfessionalAvailabilityInput],
) -> list[AvailableSlot]:
    """Compute all valid booking start slots on target_date for an ordered list of services."""
    if not requested_items or not tenant_windows or not professionals:
        return []

    tz = ZoneInfo(tenant_timezone)
    day_intervals = resolve_local_windows_to_intervals(target_date, tenant_windows, tz)
    if not day_intervals:
        return []

    prof_lookup = {p.professional_id: p for p in professionals}
    total_duration = timedelta(minutes=sum(item.duration_minutes for item in requested_items))
    step = timedelta(minutes=slot_step_minutes)
    now_local = now.astimezone(tz)

    available: list[AvailableSlot] = []
    seen_starts: set[datetime] = set()

    for window in day_intervals:
        cursor = window.start
        while cursor + total_duration <= window.end:
            if cursor >= now_local and cursor not in seen_starts:
                assignment = _find_valid_assignment(
                    starts_at=cursor,
                    requested_items=requested_items,
                    professionals=professionals,
                    prof_lookup=prof_lookup,
                )
                if assignment is not None:
                    seen_starts.add(cursor)
                    available.append(
                        AvailableSlot(
                            starts_at=cursor,
                            ends_at=assignment[-1].service_ends_at,
                            assignments=assignment,
                        )
                    )
            cursor += step

    return available


def validate_requested_booking_slot(
    *,
    starts_at: datetime,
    requested_items: Sequence[RequestedServiceSpec],
    professionals: Sequence[ProfessionalAvailabilityInput],
    now: datetime,
) -> tuple[AssignedServiceSlot, ...] | None:
    """Validate and resolve a specific requested start time into concrete professional slots."""
    if not requested_items or not professionals or starts_at < now:
        return None
    prof_lookup = {p.professional_id: p for p in professionals}
    return _find_valid_assignment(
        starts_at=starts_at,
        requested_items=requested_items,
        professionals=professionals,
        prof_lookup=prof_lookup,
    )
