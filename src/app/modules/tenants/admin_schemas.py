import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.auth.domain.schemas import UserResponse
from app.modules.tenants.domain.models import TenantPlan


class AdminWhatsAppSummary(BaseModel):
    phone_number_id: str
    display_name: str | None = None
    whatsapp_flow_id: str | None = None
    has_custom_access_token: bool = False
    is_active: bool = True


class AdminTenantSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    business_type: str
    plan: str
    max_professionals: int
    max_monthly_appointments: int | None
    phone: str | None
    address: str | None
    timezone: str
    is_active: bool
    created_at: datetime
    whatsapp: AdminWhatsAppSummary | None = None


class AdminTenantCreateResponse(BaseModel):
    tenant: AdminTenantSummary
    owner: UserResponse


class AdminTenantUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    business_type: str | None = Field(default=None, max_length=60)
    plan: TenantPlan | None = None
    max_professionals: int | None = Field(default=None, ge=1, le=500)
    max_monthly_appointments: int | None = Field(default=None, ge=1)
    is_active: bool | None = None
    phone: str | None = Field(default=None, max_length=32)
    address: str | None = None


class AdminWhatsAppConfigRequest(BaseModel):
    phone_number_id: str = Field(min_length=1, max_length=128)
    display_name: str | None = Field(default=None, max_length=160)
    access_token: str | None = None
    whatsapp_flow_id: str | None = Field(default=None, max_length=128)
    is_active: bool = True


class AdminMetricsResponse(BaseModel):
    total_tenants: int
    active_tenants: int
    suspended_tenants: int
    monthly_appointments: int
    queue_pending_messages: int
    redis_status: Literal["ok", "error"]
