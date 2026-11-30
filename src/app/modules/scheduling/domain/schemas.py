import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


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
    professional_id: uuid.UUID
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
    status: str
    starts_at: datetime
    ends_at: datetime
    total_price_cents: int
    rescheduled_from_id: uuid.UUID | None
    cancellation_reason: str | None
    notes: str | None
    items: list[AppointmentItemResponse]
    created_at: datetime
