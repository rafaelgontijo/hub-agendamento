import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.modules.auth.services import SuperAdminUser
from app.modules.tenants.admin_schemas import (
    AdminMetricsResponse,
    AdminTenantCreateResponse,
    AdminTenantSummary,
    AdminTenantUpdateRequest,
    AdminWhatsAppConfigRequest,
)
from app.modules.tenants.admin_service import AdminService
from app.modules.tenants.domain.schemas import TenantChannelResponse, TenantCreateRequest
from app.shared.db import DbSession
from app.shared.redis import RedisClient

admin_router = APIRouter(prefix="/admin", tags=["admin"])


@admin_router.get("/metrics", response_model=AdminMetricsResponse)
async def get_admin_metrics(
    admin: SuperAdminUser,
    request: Request,
    db: DbSession,
    redis: RedisClient,
) -> AdminMetricsResponse:
    """Return global SaaS counters and Redis queue status."""
    _ = admin
    return await AdminService(db, request.app.state.settings).get_metrics(redis)


@admin_router.get("/tenants", response_model=list[AdminTenantSummary])
async def list_admin_tenants(
    admin: SuperAdminUser,
    request: Request,
    db: DbSession,
    search: Annotated[str | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
    plan: Annotated[str | None, Query()] = None,
) -> list[AdminTenantSummary]:
    """List establishments with optional search, status, and plan filters."""
    _ = admin
    return await AdminService(db, request.app.state.settings).list_tenants(
        search=search,
        is_active=is_active,
        plan=plan,
    )


@admin_router.post(
    "/tenants",
    response_model=AdminTenantCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_admin_tenant(
    payload: TenantCreateRequest,
    admin: SuperAdminUser,
    request: Request,
    db: DbSession,
) -> AdminTenantCreateResponse:
    """Create a new establishment and its initial owner user in one transaction."""
    _ = admin
    return await AdminService(db, request.app.state.settings).create_tenant_with_owner(payload)


@admin_router.patch("/tenants/{tenant_id}", response_model=AdminTenantSummary)
async def update_admin_tenant(
    tenant_id: uuid.UUID,
    payload: AdminTenantUpdateRequest,
    admin: SuperAdminUser,
    request: Request,
    db: DbSession,
) -> AdminTenantSummary:
    """Activate/suspend an establishment or update its plan and quota limits."""
    _ = admin
    return await AdminService(db, request.app.state.settings).update_tenant(tenant_id, payload)


@admin_router.put("/tenants/{tenant_id}/whatsapp", response_model=TenantChannelResponse)
async def configure_admin_tenant_whatsapp(
    tenant_id: uuid.UUID,
    payload: AdminWhatsAppConfigRequest,
    admin: SuperAdminUser,
    request: Request,
    db: DbSession,
) -> TenantChannelResponse:
    """Configure or update WhatsApp Cloud API phone_number_id and status for a tenant."""
    _ = admin
    return await AdminService(db, request.app.state.settings).configure_whatsapp(tenant_id, payload)
