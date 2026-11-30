import uuid
from collections.abc import Sequence
from datetime import date

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tenants.domain.models import (
    Customer,
    Tenant,
    TenantBusinessHour,
    TenantChannel,
    TenantHoliday,
)


class SqlAlchemyTenantRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, tenant_id: uuid.UUID) -> Tenant | None:
        result = await self._session.execute(select(Tenant).where(Tenant.id == tenant_id))
        return result.scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Tenant | None:
        result = await self._session.execute(select(Tenant).where(Tenant.slug == slug))
        return result.scalar_one_or_none()

    async def list_tenants(
        self,
        *,
        search: str | None = None,
        is_active: bool | None = None,
        plan: str | None = None,
    ) -> Sequence[Tenant]:
        stmt = select(Tenant)
        if is_active is not None:
            stmt = stmt.where(Tenant.is_active.is_(is_active))
        if plan is not None:
            stmt = stmt.where(Tenant.plan == plan)
        if search:
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(or_(Tenant.name.ilike(pattern), Tenant.slug.ilike(pattern)))
        stmt = stmt.order_by(Tenant.created_at.desc())
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create(self, tenant: Tenant) -> Tenant:
        self._session.add(tenant)
        await self._session.flush()
        return tenant

    async def list_business_hours(self, tenant_id: uuid.UUID) -> Sequence[TenantBusinessHour]:
        stmt = (
            select(TenantBusinessHour)
            .where(TenantBusinessHour.tenant_id == tenant_id)
            .order_by(TenantBusinessHour.day_of_week, TenantBusinessHour.start_time)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def replace_business_hours(
        self,
        tenant_id: uuid.UUID,
        hours: Sequence[TenantBusinessHour],
    ) -> Sequence[TenantBusinessHour]:
        await self._session.execute(
            delete(TenantBusinessHour).where(TenantBusinessHour.tenant_id == tenant_id)
        )
        for hour in hours:
            hour.tenant_id = tenant_id
            self._session.add(hour)
        await self._session.flush()
        return await self.list_business_hours(tenant_id)

    async def list_holidays(
        self,
        tenant_id: uuid.UUID,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> Sequence[TenantHoliday]:
        stmt = select(TenantHoliday).where(TenantHoliday.tenant_id == tenant_id)
        if start_date is not None:
            stmt = stmt.where(TenantHoliday.holiday_date >= start_date)
        if end_date is not None:
            stmt = stmt.where(TenantHoliday.holiday_date <= end_date)
        stmt = stmt.order_by(TenantHoliday.holiday_date)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_holiday_by_date(
        self,
        tenant_id: uuid.UUID,
        holiday_date: date,
    ) -> TenantHoliday | None:
        stmt = select(TenantHoliday).where(
            TenantHoliday.tenant_id == tenant_id,
            TenantHoliday.holiday_date == holiday_date,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_holiday(self, holiday: TenantHoliday) -> TenantHoliday:
        self._session.add(holiday)
        await self._session.flush()
        return holiday

    async def delete_holiday(self, tenant_id: uuid.UUID, holiday_id: uuid.UUID) -> bool:
        stmt = (
            delete(TenantHoliday)
            .where(TenantHoliday.tenant_id == tenant_id, TenantHoliday.id == holiday_id)
            .returning(TenantHoliday.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None


class SqlAlchemyTenantChannelRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_external_account(
        self,
        channel_type: str,
        external_account_id: str,
    ) -> TenantChannel | None:
        stmt = select(TenantChannel).where(
            TenantChannel.channel_type == channel_type,
            TenantChannel.external_account_id == external_account_id,
            TenantChannel.is_active.is_(True),
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_tenant_and_type(
        self,
        tenant_id: uuid.UUID,
        channel_type: str,
    ) -> TenantChannel | None:
        stmt = select(TenantChannel).where(
            TenantChannel.tenant_id == tenant_id,
            TenantChannel.channel_type == channel_type,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_tenant(self, tenant_id: uuid.UUID) -> Sequence[TenantChannel]:
        stmt = (
            select(TenantChannel)
            .where(TenantChannel.tenant_id == tenant_id)
            .order_by(TenantChannel.created_at)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create(self, channel: TenantChannel) -> TenantChannel:
        self._session.add(channel)
        await self._session.flush()
        return channel

    async def delete(self, tenant_id: uuid.UUID, channel_id: uuid.UUID) -> bool:
        stmt = (
            delete(TenantChannel)
            .where(TenantChannel.tenant_id == tenant_id, TenantChannel.id == channel_id)
            .returning(TenantChannel.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None


class SqlAlchemyCustomerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, tenant_id: uuid.UUID, customer_id: uuid.UUID) -> Customer | None:
        stmt = select(Customer).where(
            Customer.tenant_id == tenant_id,
            Customer.id == customer_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_phone(self, tenant_id: uuid.UUID, phone: str) -> Customer | None:
        stmt = select(Customer).where(
            Customer.tenant_id == tenant_id,
            Customer.phone == phone,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_by_tenant(self, tenant_id: uuid.UUID) -> Sequence[Customer]:
        stmt = select(Customer).where(Customer.tenant_id == tenant_id).order_by(Customer.created_at)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create(self, customer: Customer) -> Customer:
        self._session.add(customer)
        await self._session.flush()
        return customer

    async def get_or_create(
        self,
        tenant_id: uuid.UUID,
        *,
        phone: str,
        name: str | None = None,
    ) -> Customer:
        existing = await self.get_by_phone(tenant_id, phone)
        if existing is not None:
            if name and not existing.name:
                existing.name = name
                await self._session.flush()
            return existing
        customer = Customer(tenant_id=tenant_id, phone=phone, name=name)
        return await self.create(customer)
