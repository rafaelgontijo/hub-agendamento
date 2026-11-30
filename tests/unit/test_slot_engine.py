import uuid
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from app.modules.scheduling.domain.slot_engine import (
    ProfessionalAvailabilityInput,
    RequestedServiceSpec,
    TimeInterval,
    TimeWindow,
    build_assigned_slots,
    compute_available_slots,
    resolve_local_windows_to_intervals,
)

TZ_NAME = "America/Sao_Paulo"
TZ = ZoneInfo(TZ_NAME)
TARGET_DAY = date(2026, 12, 7)  # Monday


def _dt(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 7, hour, minute, tzinfo=TZ)


def test_single_service_respects_existing_booking_with_buffer() -> None:
    svc_cut = uuid.uuid4()
    prof_a = uuid.uuid4()
    windows = [TimeWindow(start=time(9, 0), end=time(12, 0))]
    working = resolve_local_windows_to_intervals(TARGET_DAY, windows, TZ)

    # Prof A is booked 10:00..10:40 (e.g. 30m service + 10m buffer)
    profs = [
        ProfessionalAvailabilityInput(
            professional_id=prof_a,
            name="João",
            service_ids=frozenset({svc_cut}),
            working_windows=working,
            busy_intervals=(TimeInterval(start=_dt(10, 0), end=_dt(10, 40)),),
        )
    ]

    slots = compute_available_slots(
        target_date=TARGET_DAY,
        tenant_timezone=TZ_NAME,
        slot_step_minutes=30,
        now=_dt(8, 0),
        tenant_windows=windows,
        requested_items=[
            RequestedServiceSpec(service_id=svc_cut, duration_minutes=30, buffer_minutes=10)
        ],
        professionals=profs,
    )

    starts = [(s.starts_at.hour, s.starts_at.minute) for s in slots]
    # 09:00 -> [09:00, 09:40) OK
    # 09:30 -> [09:30, 10:10) overlaps 10:00..10:40 due to buffer -> EXCLUDED
    # 10:00, 10:30 -> overlap -> EXCLUDED
    # 11:00 -> [11:00, 11:40) OK
    # 11:30 -> service ends 12:00 (inside window), buffer 12:00..12:10 has no conflict -> OK
    assert starts == [(9, 0), (11, 0), (11, 30)]


def test_multi_service_same_professional_applies_buffer_once_at_end() -> None:
    svc_cut = uuid.uuid4()
    svc_beard = uuid.uuid4()
    prof_a = uuid.uuid4()

    assignments = build_assigned_slots(
        starts_at=_dt(14, 0),
        requested_items=[
            RequestedServiceSpec(service_id=svc_cut, duration_minutes=30, buffer_minutes=5),
            RequestedServiceSpec(service_id=svc_beard, duration_minutes=20, buffer_minutes=10),
        ],
        professional_ids=[prof_a, prof_a],
    )

    assert len(assignments) == 2
    # Item 0: Corte 14:00..14:30, zero internal gap
    assert assignments[0].starts_at == _dt(14, 0)
    assert assignments[0].service_ends_at == _dt(14, 30)
    assert assignments[0].slot_ends_at == _dt(14, 30)
    assert assignments[0].applied_buffer_minutes == 0

    # Item 1: Barba 14:30..14:50 + max(5, 10) = 10m buffer -> 15:00
    assert assignments[1].starts_at == _dt(14, 30)
    assert assignments[1].service_ends_at == _dt(14, 50)
    assert assignments[1].slot_ends_at == _dt(15, 0)
    assert assignments[1].applied_buffer_minutes == 10


def test_multi_service_different_professionals_allows_immediate_customer_handoff() -> None:
    svc_hair = uuid.uuid4()
    svc_nails = uuid.uuid4()
    prof_a = uuid.uuid4()
    prof_b = uuid.uuid4()

    assignments = build_assigned_slots(
        starts_at=_dt(14, 0),
        requested_items=[
            RequestedServiceSpec(service_id=svc_hair, duration_minutes=30, buffer_minutes=10),
            RequestedServiceSpec(service_id=svc_nails, duration_minutes=40, buffer_minutes=5),
        ],
        professional_ids=[prof_a, prof_b],
    )

    # Prof A's slot includes 10m cleanup: [14:00, 14:40)
    assert assignments[0].professional_id == prof_a
    assert assignments[0].starts_at == _dt(14, 0)
    assert assignments[0].service_ends_at == _dt(14, 30)
    assert assignments[0].slot_ends_at == _dt(14, 40)
    assert assignments[0].applied_buffer_minutes == 10

    # Customer immediately starts with Prof B at 14:30 while Prof A cleans up 14:30..14:40
    assert assignments[1].professional_id == prof_b
    assert assignments[1].starts_at == _dt(14, 30)
    assert assignments[1].service_ends_at == _dt(15, 10)
    assert assignments[1].slot_ends_at == _dt(15, 15)
    assert assignments[1].applied_buffer_minutes == 5


def test_any_professional_prefers_single_pro_and_falls_back_to_multi_pro() -> None:
    svc_hair = uuid.uuid4()
    svc_nails = uuid.uuid4()
    prof_all = uuid.uuid4()
    prof_hair_only = uuid.uuid4()
    prof_nails_only = uuid.uuid4()

    windows = [TimeWindow(start=time(9, 0), end=time(11, 0))]
    working = resolve_local_windows_to_intervals(TARGET_DAY, windows, TZ)

    # prof_all is busy 09:00..10:00, free 10:00..11:00
    # prof_hair_only & prof_nails_only are free all morning
    profs = [
        ProfessionalAvailabilityInput(
            professional_id=prof_all,
            name="Ana (Tudo)",
            service_ids=frozenset({svc_hair, svc_nails}),
            working_windows=working,
            busy_intervals=(TimeInterval(start=_dt(9, 0), end=_dt(10, 0)),),
        ),
        ProfessionalAvailabilityInput(
            professional_id=prof_hair_only,
            name="Bia (Cabelo)",
            service_ids=frozenset({svc_hair}),
            working_windows=working,
            busy_intervals=(),
        ),
        ProfessionalAvailabilityInput(
            professional_id=prof_nails_only,
            name="Carla (Unhas)",
            service_ids=frozenset({svc_nails}),
            working_windows=working,
            busy_intervals=(),
        ),
    ]

    slots = compute_available_slots(
        target_date=TARGET_DAY,
        tenant_timezone=TZ_NAME,
        slot_step_minutes=60,
        now=_dt(8, 0),
        tenant_windows=windows,
        requested_items=[
            RequestedServiceSpec(service_id=svc_hair, duration_minutes=30, buffer_minutes=0),
            RequestedServiceSpec(service_id=svc_nails, duration_minutes=30, buffer_minutes=0),
        ],
        professionals=profs,
    )

    by_hour = {s.starts_at.hour: s for s in slots}
    assert set(by_hour.keys()) == {9, 10}

    # At 09:00, prof_all is busy -> falls back to Bia (hair) + Carla (nails)
    assert [a.professional_id for a in by_hour[9].assignments] == [
        prof_hair_only,
        prof_nails_only,
    ]
    # At 10:00, prof_all is free -> prioritized as single professional for both!
    assert [a.professional_id for a in by_hour[10].assignments] == [prof_all, prof_all]


def test_past_slots_and_closed_holidays_are_excluded() -> None:
    svc = uuid.uuid4()
    prof = uuid.uuid4()
    windows = [TimeWindow(start=time(9, 0), end=time(11, 0))]
    working = resolve_local_windows_to_intervals(TARGET_DAY, windows, TZ)
    profs = [
        ProfessionalAvailabilityInput(
            professional_id=prof,
            name="Pedro",
            service_ids=frozenset({svc}),
            working_windows=working,
            busy_intervals=(),
        )
    ]

    # Current time is 10:15 -> only 10:30 remains
    slots = compute_available_slots(
        target_date=TARGET_DAY,
        tenant_timezone=TZ_NAME,
        slot_step_minutes=30,
        now=_dt(10, 15),
        tenant_windows=windows,
        requested_items=[
            RequestedServiceSpec(service_id=svc, duration_minutes=30, buffer_minutes=0)
        ],
        professionals=profs,
    )
    assert [(s.starts_at.hour, s.starts_at.minute) for s in slots] == [(10, 30)]

    # Holiday closed -> empty tenant_windows -> no slots
    closed_slots = compute_available_slots(
        target_date=TARGET_DAY,
        tenant_timezone=TZ_NAME,
        slot_step_minutes=30,
        now=_dt(8, 0),
        tenant_windows=[],
        requested_items=[
            RequestedServiceSpec(service_id=svc, duration_minutes=30, buffer_minutes=0)
        ],
        professionals=profs,
    )
    assert closed_slots == []
