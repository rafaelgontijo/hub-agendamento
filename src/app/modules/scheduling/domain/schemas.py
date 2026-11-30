import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.scheduling.domain.models import AppointmentStatus


class RequestedItemInput(BaseModel):
    service_id: uuid.UUID
    professional_id: uuid.UUID | None = None


class AvailabilityQueryRequest(BaseModel):
    target_date: date
    items: list[RequestedItemInput] = Field(min_length=1, max_length=10)


class AssignedSlotResponse(BaseModel):
    service_id: uuid.UUID
    professional_id: uuid.UUID
    sequence_order: int
    starts_at: datetime
    service_ends_at: datetime
    slot_ends_at: datetime
    applied_buffer_minutes: int


class AvailableSlotResponse(BaseModel):
    starts_at: datetime
    ends_at: datetime
    assignments: list[AssignedSlotResponse]


class AppointmentCreateRequest(BaseModel):
    customer_id: uuid.UUID
    starts_at: datetime
    items: list[RequestedItemInput] = Field(min_length=1, max_length=10)
    notes: str | None = None

    @field_validator("starts_at")
    @classmethod
    def require_tz_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("starts_at must be timezone-aware")
        return value


class AppAppointmentCreateRequest(BaseModel):
    """Walk-in / shop-owner booking request accepting customer_id OR inline phone/name."""

    customer_id: uuid.UUID | None = None
    customer_phone: str | None = Field(default=None, min_length=8, max_length=32)
    customer_name: str | None = Field(default=None, max_length=160)
    starts_at: datetime
    items: list[RequestedItemInput] = Field(min_length=1, max_length=10)
    notes: str | None = None

    @field_validator("starts_at")
    @classmethod
    def require_tz_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("starts_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def require_customer_identifier(self) -> AppAppointmentCreateRequest:
        if self.customer_id is None and not (self.customer_phone and self.customer_phone.strip()):
            raise ValueError("Provide either customer_id or customer_phone")
        return self


class AppointmentStatusUpdateRequest(BaseModel):
    status: AppointmentStatus
    reason: str | None = Field(default=None, max_length=500)


class QuickBlockCreateRequest(BaseModel):
    professional_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    reason: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def check_order(self) -> QuickBlockCreateRequest:
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("starts_at and ends_at must be timezone-aware datetimes")
        if self.starts_at >= self.ends_at:
            raise ValueError("starts_at must be earlier than ends_at")
        return self


class AppointmentCancelRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)
    enforce_policy: bool = True


class AppointmentRescheduleRequest(BaseModel):
    new_starts_at: datetime
    items: list[RequestedItemInput] | None = Field(default=None, min_length=1, max_length=10)
    reason: str | None = Field(default=None, max_length=500)
    enforce_policy: bool = True

    @field_validator("new_starts_at")
    @classmethod
    def require_tz_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("new_starts_at must be timezone-aware")
        return value


class AppointmentItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    service_id: uuid.UUID
    service_name: str | None = None
    professional_id: uuid.UUID
    professional_name: str | None = None
    sequence_order: int
    price_cents: int
    duration_minutes: int
    buffer_minutes: int
    starts_at: datetime
    slot_ends_at: datetime
    status: str


class AppointmentResponse(BaseModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str | None = None
    customer_phone: str | None = None
    status: str
    starts_at: datetime
    ends_at: datetime
    total_price_cents: int
    rescheduled_from_id: uuid.UUID | None
    cancellation_reason: str | None
    notes: str | None
    items: list[AppointmentItemResponse]
    created_at: datetime
