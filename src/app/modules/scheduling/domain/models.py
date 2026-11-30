import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import TSTZRANGE, UUID, ExcludeConstraint, Range
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.db import Base
from app.shared.models import TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin

AppointmentStatus = Literal["scheduled", "confirmed", "completed", "cancelled", "no_show"]
ReminderStatus = Literal["pending", "sent", "failed", "cancelled"]


class Appointment(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Parent booking aggregating one or more sequential service items."""

    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'confirmed', 'completed', 'cancelled', 'no_show')",
            name="valid_appointment_status",
        ),
        CheckConstraint("starts_at < ends_at", name="appointment_start_before_end"),
        CheckConstraint("total_price_cents >= 0", name="appointment_price_non_negative"),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("customers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="scheduled", index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    total_price_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rescheduled_from_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("appointments.id", ondelete="SET NULL"),
        nullable=True,
    )
    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    items: Mapped[list[AppointmentItem]] = relationship(
        back_populates="appointment",
        order_by="AppointmentItem.sequence_order",
        cascade="all, delete-orphan",
    )
    reminders: Mapped[list[Reminder]] = relationship(
        back_populates="appointment",
        order_by="Reminder.scheduled_for",
        cascade="all, delete-orphan",
    )


class AppointmentItem(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Individual service segment assigned to a professional with GiST anti-double-booking."""

    __tablename__ = "appointment_items"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'confirmed', 'completed', 'cancelled', 'no_show')",
            name="valid_appointment_item_status",
        ),
        CheckConstraint("sequence_order >= 0", name="item_sequence_non_negative"),
        CheckConstraint("price_cents >= 0", name="item_price_non_negative"),
        CheckConstraint("duration_minutes > 0", name="item_duration_positive"),
        CheckConstraint("buffer_minutes >= 0", name="item_buffer_non_negative"),
        ExcludeConstraint(
            ("professional_id", "="),
            ("time_slot", "&&"),
            where=text("status NOT IN ('cancelled')"),
            using="gist",
            name="excl_appointment_items_no_overlap",
        ),
    )

    appointment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("appointments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("services.id", ondelete="RESTRICT"),
        nullable=False,
    )
    professional_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("professionals.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sequence_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    price_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    buffer_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    time_slot: Mapped[Range[datetime]] = mapped_column(TSTZRANGE, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="scheduled")

    appointment: Mapped[Appointment] = relationship(back_populates="items")


class Reminder(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Scheduled reminder entry processed by Taskiq Scheduler cron job."""

    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'sent', 'failed', 'cancelled')",
            name="valid_reminder_status",
        ),
        CheckConstraint("offset_minutes > 0", name="reminder_offset_positive"),
    )

    appointment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("appointments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    external_message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    appointment: Mapped[Appointment] = relationship(back_populates="reminders")
