import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.auth.domain.models import TenantUserRole, UserRole


class LoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class AuthUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    tenant_id: uuid.UUID | None
    tenant_name: str | None = None
    is_active: bool
    created_at: datetime


class LoginResponse(BaseModel):
    user: AuthUserResponse
    access_token: str
    token_type: str = "bearer"


class RefreshResponse(BaseModel):
    user: AuthUserResponse
    access_token: str
    token_type: str = "bearer"


class LogoutResponse(BaseModel):
    status: str = "logged_out"


class UserCreateRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=8, max_length=128)
    role: TenantUserRole = "staff"


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID | None
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime
