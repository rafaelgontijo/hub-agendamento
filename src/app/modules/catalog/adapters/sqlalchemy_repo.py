import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.domain.models import (
    FaqEntry,
    Professional,
    ProfessionalBlock,
    ProfessionalSchedule,
    ProfessionalService,
    Service,
)


class SqlAlchemyCatalogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_services(
        self,
        tenant_id: uuid.UUID,
        *,
        active_only: bool = False,
    ) -> Sequence[Service]:
        stmt = select(Service).where(Service.tenant_id == tenant_id)
        if active_only:
            stmt = stmt.where(Service.is_active.is_(True))
        stmt = stmt.order_by(Service.name)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_service(self, tenant_id: uuid.UUID, service_id: uuid.UUID) -> Service | None:
        stmt = select(Service).where(Service.tenant_id == tenant_id, Service.id == service_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_services_by_ids(
        self,
        tenant_id: uuid.UUID,
        service_ids: Sequence[uuid.UUID],
    ) -> Sequence[Service]:
        if not service_ids:
            return []
        stmt = select(Service).where(
            Service.tenant_id == tenant_id,
            Service.id.in_(list(service_ids)),
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create_service(self, service: Service) -> Service:
        self._session.add(service)
        await self._session.flush()
        return service

    async def list_professionals(
        self,
        tenant_id: uuid.UUID,
        *,
        active_only: bool = False,
    ) -> Sequence[Professional]:
        stmt = select(Professional).where(Professional.tenant_id == tenant_id)
        if active_only:
            stmt = stmt.where(Professional.is_active.is_(True))
        stmt = stmt.order_by(Professional.name)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_professional(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
    ) -> Professional | None:
        stmt = select(Professional).where(
            Professional.tenant_id == tenant_id,
            Professional.id == professional_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_professional(self, professional: Professional) -> Professional:
        self._session.add(professional)
        await self._session.flush()
        return professional

    async def get_professional_service_ids(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
    ) -> list[uuid.UUID]:
        stmt = select(ProfessionalService.service_id).where(
            ProfessionalService.tenant_id == tenant_id,
            ProfessionalService.professional_id == professional_id,
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_service_map_for_professionals(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
    ) -> dict[uuid.UUID, set[uuid.UUID]]:
        mapping: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
        if not professional_ids:
            return mapping
        stmt = select(
            ProfessionalService.professional_id,
            ProfessionalService.service_id,
        ).where(
            ProfessionalService.tenant_id == tenant_id,
            ProfessionalService.professional_id.in_(list(professional_ids)),
        )
        result = await self._session.execute(stmt)
        for prof_id, svc_id in result.all():
            mapping[prof_id].add(svc_id)
        return mapping

    async def replace_professional_services(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
        service_ids: Sequence[uuid.UUID],
    ) -> list[uuid.UUID]:
        await self._session.execute(
            delete(ProfessionalService).where(
                ProfessionalService.tenant_id == tenant_id,
                ProfessionalService.professional_id == professional_id,
            )
        )
        unique_ids = list(dict.fromkeys(service_ids))
        for svc_id in unique_ids:
            self._session.add(
                ProfessionalService(
                    tenant_id=tenant_id,
                    professional_id=professional_id,
                    service_id=svc_id,
                )
            )
        await self._session.flush()
        return unique_ids

    async def list_professional_schedules(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
    ) -> Sequence[ProfessionalSchedule]:
        if not professional_ids:
            return []
        stmt = (
            select(ProfessionalSchedule)
            .where(
                ProfessionalSchedule.tenant_id == tenant_id,
                ProfessionalSchedule.professional_id.in_(list(professional_ids)),
            )
            .order_by(
                ProfessionalSchedule.professional_id,
                ProfessionalSchedule.day_of_week,
                ProfessionalSchedule.start_time,
            )
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def replace_professional_schedules(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
        schedules: Sequence[ProfessionalSchedule],
    ) -> Sequence[ProfessionalSchedule]:
        await self._session.execute(
            delete(ProfessionalSchedule).where(
                ProfessionalSchedule.tenant_id == tenant_id,
                ProfessionalSchedule.professional_id == professional_id,
            )
        )
        for schedule in schedules:
            schedule.tenant_id = tenant_id
            schedule.professional_id = professional_id
            self._session.add(schedule)
        await self._session.flush()
        return await self.list_professional_schedules(tenant_id, [professional_id])

    async def list_professional_blocks(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
        *,
        window_start: datetime,
        window_end: datetime,
    ) -> Sequence[ProfessionalBlock]:
        if not professional_ids:
            return []
        stmt = (
            select(ProfessionalBlock)
            .where(
                ProfessionalBlock.tenant_id == tenant_id,
                ProfessionalBlock.professional_id.in_(list(professional_ids)),
                ProfessionalBlock.starts_at < window_end,
                ProfessionalBlock.ends_at > window_start,
            )
            .order_by(ProfessionalBlock.starts_at)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def create_professional_block(
        self,
        block: ProfessionalBlock,
    ) -> ProfessionalBlock:
        self._session.add(block)
        await self._session.flush()
        return block

    async def delete_professional_block(
        self,
        tenant_id: uuid.UUID,
        block_id: uuid.UUID,
    ) -> bool:
        stmt = (
            delete(ProfessionalBlock)
            .where(
                ProfessionalBlock.tenant_id == tenant_id,
                ProfessionalBlock.id == block_id,
            )
            .returning(ProfessionalBlock.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def list_faqs(
        self,
        tenant_id: uuid.UUID,
        *,
        active_only: bool = False,
    ) -> Sequence[FaqEntry]:
        stmt = select(FaqEntry).where(FaqEntry.tenant_id == tenant_id)
        if active_only:
            stmt = stmt.where(FaqEntry.is_active.is_(True))
        stmt = stmt.order_by(FaqEntry.sort_order, FaqEntry.created_at)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def get_faq(self, tenant_id: uuid.UUID, faq_id: uuid.UUID) -> FaqEntry | None:
        stmt = select(FaqEntry).where(FaqEntry.tenant_id == tenant_id, FaqEntry.id == faq_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_faq(self, faq: FaqEntry) -> FaqEntry:
        self._session.add(faq)
        await self._session.flush()
        return faq

    async def delete_faq(self, tenant_id: uuid.UUID, faq_id: uuid.UUID) -> bool:
        stmt = (
            delete(FaqEntry)
            .where(FaqEntry.tenant_id == tenant_id, FaqEntry.id == faq_id)
            .returning(FaqEntry.id)
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None
