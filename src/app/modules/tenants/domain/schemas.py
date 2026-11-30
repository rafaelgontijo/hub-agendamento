import uuid
from datetime import date, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.tenants.domain.models import ChannelType, UserRole


class TenantCreateRequest(BaseModel):
    """Bootstrap payload creating a new tenant together with its initial owner user."""

    name: str = Field(min_length=2, max_length=160)
    slug: str = Field(min_length=2, max_length=100, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    business_type: str = Field(default="general", max_length=60)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = None
    timezone: str = "America/Sao_Paulo"
    slot_step_minutes: int = Field(default=15, ge=5, le=120)
    min_cancellation_hours: int = Field(default=2, ge=0, le=168)
    reminder_offsets_minutes: list[int] = Field(default_factory=lambda: [1440, 120])
    owner_name: str = Field(min_length=2, max_length=160)
    owner_email: str = Field(min_length=5, max_length=255)
    owner_password: str = Field(min_length=8, max_length=128)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: {value}") from exc
        return value

    @field_validator("reminder_offsets_minutes")
    @classmethod
    def validate_reminders(cls, value: list[int]) -> list[int]:
        if any(offset <= 0 for offset in value):
            raise ValueError("Reminder offsets must be positive minutes")
        return sorted(set(value), reverse=True)


class TenantUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    business_type: str | None = Field(default=None, max_length=60)
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = None
    timezone: str | None = None
    slot_step_minutes: int | None = Field(default=None, ge=5, le=120)
    min_cancellation_hours: int | None = Field(default=None, ge=0, le=168)
    reminder_offsets_minutes: list[int] | None = None

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: {value}") from exc
        return value


class TenantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    business_type: str
    phone: str | None
    address: str | None
    timezone: str
    slot_step_minutes: int
    min_cancellation_hours: int
    reminder_offsets_minutes: list[int]
    is_active: bool
    created_at: datetime


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    role: str


class UserCreateRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = "staff"


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    email: str
    name: str
    role: str
    is_active: bool
    created_at: datetime


class TenantBootstrapResponse(BaseModel):
    tenant: TenantResponse
    owner: UserResponse
    access_token: str
    token_type: str = "bearer"


class TenantChannelCreateRequest(BaseModel):
    channel_type: ChannelType = "whatsapp"
    external_account_id: str = Field(min_length=1, max_length=128)
    display_name: str | None = Field(default=None, max_length=160)
    access_token: str | None = None
    flows_private_key_pem: str | None = None
    flows_private_key_passphrase: str | None = None
    whatsapp_flow_id: str | None = Field(default=None, max_length=128)


class TenantChannelResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    channel_type: str
    external_account_id: str
    display_name: str | None
    whatsapp_flow_id: str | None
    has_custom_access_token: bool = False
    is_active: bool
    created_at: datetime


class BusinessHourInput(BaseModel):
    day_of_week: int = Field(ge=0, le=6)
    start_time: time
    end_time: time

    @model_validator(mode="after")
    def check_order(self) -> BusinessHourInput:
        if self.start_time >= self.end_time:
            raise ValueError("start_time must be earlier than end_time")
        return self


class BusinessHourResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    day_of_week: int
    start_time: time
    end_time: time


class HolidayCreateRequest(BaseModel):
    holiday_date: date
    name: str = Field(min_length=1, max_length=160)
    is_closed: bool = True
    custom_start_time: time | None = None
    custom_end_time: time | None = None

    @model_validator(mode="after")
    def check_custom_hours(self) -> HolidayCreateRequest:
        if not self.is_closed:
            if self.custom_start_time is None or self.custom_end_time is None:
                raise ValueError("custom_start_time and custom_end_time are required when open")
            if self.custom_start_time >= self.custom_end_time:
                raise ValueError("custom_start_time must be earlier than custom_end_time")
        return self


class HolidayResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    holiday_date: date
    name: str
    is_closed: bool
    custom_start_time: time | None
    custom_end_time: time | None


class CustomerCreateRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=32)
    name: str | None = Field(default=None, max_length=160)
    email: str | None = Field(default=None, max_length=255)
    notes: str | None = None


class CustomerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    phone: str
    name: str | None
    email: str | None
    notes: str | None
    created_at: datetime
