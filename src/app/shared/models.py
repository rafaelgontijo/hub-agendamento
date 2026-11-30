import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column


class UUIDPrimaryKeyMixin:
    """Time-ordered UUIDv7 primary key mixin (Python 3.14 + PostgreSQL 18 uuidv7())."""

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid7,
        server_default=text("uuidv7()"),
    )


class TimestampMixin:
    """Timezone-aware created_at and updated_at audit columns."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class TenantScopedMixin:
    """Strict multi-tenancy mixin enforcing a non-null indexed tenant_id FK."""

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


class DomainError(Exception):
    """Base application domain exception."""

    def __init__(self, message: str, *, code: str = "domain_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class NotFoundError(DomainError):
    """Raised when a requested resource does not exist within the tenant scope."""

    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(message, code="not_found")


class ConflictError(DomainError):
    """Raised on uniqueness violations or double-booking slot conflicts."""

    def __init__(self, message: str = "Resource conflict") -> None:
        super().__init__(message, code="conflict")


class SlotConflictError(ConflictError):
    """Raised specifically when a professional's time slot is already booked."""

    def __init__(self, message: str = "Selected time slot is no longer available") -> None:
        super().__init__(message)
        self.code = "slot_conflict"


class BusinessRuleError(DomainError):
    """Raised when a domain invariant or business policy is violated."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="business_rule_violation")


class UnauthorizedError(DomainError):
    """Raised on invalid credentials or expired/malformed JWT tokens."""

    def __init__(self, message: str = "Invalid authentication credentials") -> None:
        super().__init__(message, code="unauthorized")


class ForbiddenError(DomainError):
    """Raised when an authenticated user lacks required RBAC permissions."""

    def __init__(self, message: str = "Insufficient permissions") -> None:
        super().__init__(message, code="forbidden")
