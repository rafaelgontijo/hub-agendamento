from datetime import date, time
from typing import Literal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base
from app.shared.models import TenantScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin

UserRole = Literal["owner", "staff"]
ChannelType = Literal["whatsapp", "instagram", "google_business"]


class Tenant(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Business establishment (barbershop, salon, clinic, etc.)."""

    __tablename__ = "tenants"
    __table_args__ = (
        CheckConstraint(
            "slot_step_minutes > 0 AND slot_step_minutes <= 120",
            name="slot_step_valid",
        ),
        CheckConstraint("min_cancellation_hours >= 0", name="min_cancellation_non_negative"),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    business_type: Mapped[str] = mapped_column(String(60), nullable=False, default="general")
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="America/Sao_Paulo")
    slot_step_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    min_cancellation_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    reminder_offsets_minutes: Mapped[list[int]] = mapped_column(
        ARRAY(Integer),
        nullable=False,
        default=lambda: [1440, 120],
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class User(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Authenticated dashboard/API user with tenant-scoped RBAC."""

    __tablename__ = "users"
    __table_args__ = (CheckConstraint("role IN ('owner', 'staff')", name="valid_user_role"),)

    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="staff")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class TenantChannel(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """External messaging channel binding (WhatsApp, Instagram, Google Business)."""

    __tablename__ = "tenant_channels"
    __table_args__ = (
        UniqueConstraint(
            "channel_type",
            "external_account_id",
            name="uq_tenant_channels_type_account",
        ),
        CheckConstraint(
            "channel_type IN ('whatsapp', 'instagram', 'google_business')",
            name="valid_channel_type",
        ),
    )

    channel_type: Mapped[str] = mapped_column(String(32), nullable=False)
    external_account_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    display_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    access_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    flows_private_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    flows_private_key_passphrase_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    whatsapp_flow_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class TenantBusinessHour(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Recurring weekly business opening intervals (0=Monday .. 6=Sunday)."""

    __tablename__ = "tenant_business_hours"
    __table_args__ = (
        CheckConstraint("day_of_week >= 0 AND day_of_week <= 6", name="valid_day_of_week"),
        CheckConstraint("start_time < end_time", name="business_hour_start_before_end"),
    )

    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)


class TenantHoliday(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """Date-specific holiday closure or special operating hours."""

    __tablename__ = "tenant_holidays"
    __table_args__ = (
        UniqueConstraint("tenant_id", "holiday_date", name="uq_tenant_holidays_tenant_date"),
        CheckConstraint(
            "(is_closed = TRUE) OR ("
            "custom_start_time IS NOT NULL AND "
            "custom_end_time IS NOT NULL AND "
            "custom_start_time < custom_end_time)",
            name="valid_holiday_hours",
        ),
    )

    holiday_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    custom_start_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    custom_end_time: Mapped[time | None] = mapped_column(Time, nullable=True)


class Customer(UUIDPrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """End customer interacting with a tenant across any channel."""

    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("tenant_id", "phone", name="uq_customers_tenant_phone"),)

    phone: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
