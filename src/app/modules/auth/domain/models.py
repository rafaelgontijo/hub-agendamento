import uuid
from typing import Literal

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base
from app.shared.models import TimestampMixin, UUIDPrimaryKeyMixin

UserRole = Literal["super_admin", "owner", "staff"]
TenantUserRole = Literal["owner", "staff"]


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Authenticated platform or tenant user with RBAC (`super_admin` | `owner` | `staff`)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('super_admin', 'owner', 'staff')",
            name="valid_user_role",
        ),
        CheckConstraint(
            "(role = 'super_admin' AND tenant_id IS NULL) OR "
            "(role IN ('owner', 'staff') AND tenant_id IS NOT NULL)",
            name="user_role_tenant_consistency",
        ),
    )

    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="staff")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
