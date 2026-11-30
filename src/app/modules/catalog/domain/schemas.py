import uuid
from datetime import datetime, time

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ServiceCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    description: str | None = None
    price_cents: int = Field(ge=0)
    duration_minutes: int = Field(gt=0, le=720)
    buffer_minutes: int = Field(default=0, ge=0, le=120)


class ServiceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = None
    price_cents: int | None = Field(default=None, ge=0)
    duration_minutes: int | None = Field(default=None, gt=0, le=720)
    buffer_minutes: int | None = Field(default=None, ge=0, le=120)
    is_active: bool | None = None


class ServiceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    description: str | None
    price_cents: int
    duration_minutes: int
    buffer_minutes: int
    is_active: bool
    created_at: datetime


class ProfessionalCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    bio: str | None = None
    service_ids: list[uuid.UUID] = Field(default_factory=list)


class ProfessionalUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    bio: str | None = None
    is_active: bool | None = None
    service_ids: list[uuid.UUID] | None = None


class ProfessionalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    bio: str | None
    is_active: bool
    service_ids: list[uuid.UUID] = Field(default_factory=list)
    created_at: datetime


class ProfessionalScheduleInput(BaseModel):
    day_of_week: int = Field(ge=0, le=6)
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def check_order(self) -> ProfessionalScheduleInput:
        if self.start_time >= self.end_time:
            raise ValueError("start_time must be earlier than end_time")
        return self


class ProfessionalScheduleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    professional_id: uuid.UUID
    day_of_week: int
    start_time: time
    end_time: time


class ProfessionalBlockCreateRequest(BaseModel):
    starts_at: datetime
    ends_at: datetime
    reason: str | None = Field(default=None, max_length=255)

    @model_validator(mode="after")
    def check_order(self) -> ProfessionalBlockCreateRequest:
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("starts_at and ends_at must be timezone-aware datetimes")
        if self.starts_at >= self.ends_at:
            raise ValueError("starts_at must be earlier than ends_at")
        return self


class ProfessionalBlockResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    professional_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    reason: str | None


class FaqCreateRequest(BaseModel):
    question: str = Field(min_length=3, max_length=300)
    answer: str = Field(min_length=1)
    category: str | None = Field(default=None, max_length=80)
    sort_order: int = 0


class FaqUpdateRequest(BaseModel):
    question: str | None = Field(default=None, min_length=3, max_length=300)
    answer: str | None = Field(default=None, min_length=1)
    category: str | None = Field(default=None, max_length=80)
    sort_order: int | None = None
    is_active: bool | None = None


class FaqResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    question: str
    answer: str
    category: str | None
    sort_order: int
    is_active: bool
    created_at: datetime
