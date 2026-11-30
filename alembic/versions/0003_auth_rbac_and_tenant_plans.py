"""Migrate users to auth RBAC (super_admin/full_name/nullable tenant_id), plans and UUIDv7 defaults.

Revision ID: 0003_auth_rbac_plans
Revises: 0002_conversations_messages
Create Date: 2026-11-29 23:06:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_auth_rbac_plans"
down_revision: str | None = "0002_conversations_messages"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUIDV7_TABLES = (
    "tenants",
    "users",
    "tenant_channels",
    "tenant_business_hours",
    "tenant_holidays",
    "customers",
    "services",
    "professionals",
    "professional_schedules",
    "professional_blocks",
    "faq_entries",
    "appointments",
    "appointment_items",
    "reminders",
    "conversations",
    "messages",
)


def upgrade() -> None:
    # 1. Users table: name -> full_name, nullable tenant_id, super_admin RBAC
    op.alter_column("users", "name", new_column_name="full_name")
    op.alter_column(
        "users",
        "tenant_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.drop_constraint("ck_users_valid_user_role", "users", type_="check")
    op.create_check_constraint(
        "ck_users_valid_user_role",
        "users",
        "role IN ('super_admin', 'owner', 'staff')",
    )
    op.create_check_constraint(
        "ck_users_user_role_tenant_consistency",
        "users",
        "(role = 'super_admin' AND tenant_id IS NULL) OR "
        "(role IN ('owner', 'staff') AND tenant_id IS NOT NULL)",
    )

    # 2. Tenants table: SaaS plan & quota limits
    op.add_column(
        "tenants",
        sa.Column("plan", sa.String(length=32), nullable=False, server_default="starter"),
    )
    op.add_column(
        "tenants",
        sa.Column("max_professionals", sa.Integer(), nullable=False, server_default="5"),
    )
    op.add_column(
        "tenants",
        sa.Column("max_monthly_appointments", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_tenants_valid_tenant_plan",
        "tenants",
        "plan IN ('starter', 'pro', 'enterprise')",
    )
    op.create_check_constraint(
        "ck_tenants_max_professionals_positive",
        "tenants",
        "max_professionals > 0",
    )
    op.create_check_constraint(
        "ck_tenants_max_monthly_appointments_positive",
        "tenants",
        "max_monthly_appointments IS NULL OR max_monthly_appointments > 0",
    )

    # 3. PostgreSQL 18 native uuidv7() server defaults for PK columns
    for table in _UUIDV7_TABLES:
        op.alter_column(
            table,
            "id",
            existing_type=postgresql.UUID(as_uuid=True),
            server_default=sa.text("uuidv7()"),
        )


def downgrade() -> None:
    for table in _UUIDV7_TABLES:
        op.alter_column(
            table,
            "id",
            existing_type=postgresql.UUID(as_uuid=True),
            server_default=None,
        )

    op.drop_constraint("ck_tenants_max_monthly_appointments_positive", "tenants", type_="check")
    op.drop_constraint("ck_tenants_max_professionals_positive", "tenants", type_="check")
    op.drop_constraint("ck_tenants_valid_tenant_plan", "tenants", type_="check")
    op.drop_column("tenants", "max_monthly_appointments")
    op.drop_column("tenants", "max_professionals")
    op.drop_column("tenants", "plan")

    op.execute("DELETE FROM users WHERE role = 'super_admin'")
    op.drop_constraint("ck_users_user_role_tenant_consistency", "users", type_="check")
    op.drop_constraint("ck_users_valid_user_role", "users", type_="check")
    op.create_check_constraint(
        "ck_users_valid_user_role",
        "users",
        "role IN ('owner', 'staff')",
    )
    op.alter_column(
        "users",
        "tenant_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
    op.alter_column("users", "full_name", new_column_name="name")
