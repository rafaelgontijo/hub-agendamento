import uuid
from collections.abc import Sequence
from datetime import date
from typing import Protocol

from app.modules.tenants.domain.models import (
    Customer,
    Tenant,
    TenantBusinessHour,
    TenantChannel,
    TenantHoliday,
)


class TenantRepositoryPort(Protocol):
    async def get_by_id(self, tenant_id: uuid.UUID) -> Tenant | None: ...
    async def get_by_slug(self, slug: str) -> Tenant | None: ...
    async def list_tenants(
        self,
        *,
        search: str | None = None,
        is_active: bool | None = None,
        plan: str | None = None,
    ) -> Sequence[Tenant]: ...
    async def create(self, tenant: Tenant) -> Tenant: ...
    async def list_business_hours(self, tenant_id: uuid.UUID) -> Sequence[TenantBusinessHour]: ...
    async def replace_business_hours(
        self,
        tenant_id: uuid.UUID,
        hours: Sequence[TenantBusinessHour],
    ) -> Sequence[TenantBusinessHour]: ...
    async def list_holidays(
        self,
        tenant_id: uuid.UUID,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> Sequence[TenantHoliday]: ...
    async def get_holiday_by_date(
        self,
        tenant_id: uuid.UUID,
        holiday_date: date,
    ) -> TenantHoliday | None: ...
    async def create_holiday(self, holiday: TenantHoliday) -> TenantHoliday: ...
    async def delete_holiday(self, tenant_id: uuid.UUID, holiday_id: uuid.UUID) -> bool: ...


class TenantChannelRepositoryPort(Protocol):
    async def get_by_external_account(
        self,
        channel_type: str,
        external_account_id: str,
    ) -> TenantChannel | None: ...
    async def get_by_tenant_and_type(
        self,
        tenant_id: uuid.UUID,
        channel_type: str,
    ) -> TenantChannel | None: ...
    async def list_by_tenant(self, tenant_id: uuid.UUID) -> Sequence[TenantChannel]: ...
    async def create(self, channel: TenantChannel) -> TenantChannel: ...
    async def delete(self, tenant_id: uuid.UUID, channel_id: uuid.UUID) -> bool: ...


class CustomerRepositoryPort(Protocol):
    async def get_by_id(self, tenant_id: uuid.UUID, customer_id: uuid.UUID) -> Customer | None: ...
    async def get_by_phone(self, tenant_id: uuid.UUID, phone: str) -> Customer | None: ...
    async def list_by_tenant(self, tenant_id: uuid.UUID) -> Sequence[Customer]: ...
    async def create(self, customer: Customer) -> Customer: ...
    async def get_or_create(
        self,
        tenant_id: uuid.UUID,
        *,
        phone: str,
        name: str | None = None,
    ) -> Customer: ...
