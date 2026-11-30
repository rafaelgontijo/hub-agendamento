import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.adapters.sqlalchemy_repo import SqlAlchemyCatalogRepository
from app.modules.catalog.domain.models import (
    FaqEntry,
    Professional,
    ProfessionalBlock,
    ProfessionalSchedule,
    Service,
)
from app.modules.catalog.domain.schemas import (
    FaqCreateRequest,
    FaqUpdateRequest,
    ProfessionalBlockCreateRequest,
    ProfessionalCreateRequest,
    ProfessionalResponse,
    ProfessionalScheduleInput,
    ProfessionalUpdateRequest,
    ServiceCreateRequest,
    ServiceUpdateRequest,
)
from app.modules.tenants.adapters.sqlalchemy_repo import SqlAlchemyTenantRepository
from app.shared.models import BusinessRuleError, NotFoundError


class CatalogService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = SqlAlchemyCatalogRepository(session)

    async def list_services(
        self,
        tenant_id: uuid.UUID,
        *,
        active_only: bool = False,
    ) -> Sequence[Service]:
        return await self._repo.list_services(tenant_id, active_only=active_only)

    async def create_service(
        self,
        tenant_id: uuid.UUID,
        payload: ServiceCreateRequest,
    ) -> Service:
        service = Service(
            tenant_id=tenant_id,
            name=payload.name,
            description=payload.description,
            price_cents=payload.price_cents,
            duration_minutes=payload.duration_minutes,
            buffer_minutes=payload.buffer_minutes,
        )
        await self._repo.create_service(service)
        await self._session.commit()
        await self._session.refresh(service)
        return service

    async def update_service(
        self,
        tenant_id: uuid.UUID,
        service_id: uuid.UUID,
        payload: ServiceUpdateRequest,
    ) -> Service:
        service = await self._repo.get_service(tenant_id, service_id)
        if service is None:
            raise NotFoundError("Service not found")
        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(service, field, value)
        await self._session.commit()
        await self._session.refresh(service)
        return service

    async def _validate_tenant_services(
        self,
        tenant_id: uuid.UUID,
        service_ids: Sequence[uuid.UUID],
    ) -> None:
        if not service_ids:
            return
        unique_ids = set(service_ids)
        found = await self._repo.get_services_by_ids(tenant_id, list(unique_ids))
        if len(found) != len(unique_ids):
            raise BusinessRuleError("One or more service_ids do not belong to this tenant")

    async def list_professionals(
        self,
        tenant_id: uuid.UUID,
        *,
        active_only: bool = False,
    ) -> list[ProfessionalResponse]:
        professionals = await self._repo.list_professionals(tenant_id, active_only=active_only)
        service_map = await self._repo.get_service_map_for_professionals(
            tenant_id,
            [p.id for p in professionals],
        )
        return [
            ProfessionalResponse(
                id=p.id,
                tenant_id=p.tenant_id,
                name=p.name,
                bio=p.bio,
                is_active=p.is_active,
                service_ids=sorted(service_map.get(p.id, set())),
                created_at=p.created_at,
            )
            for p in professionals
        ]

    async def create_professional(
        self,
        tenant_id: uuid.UUID,
        payload: ProfessionalCreateRequest,
    ) -> ProfessionalResponse:
        tenant = await SqlAlchemyTenantRepository(self._session).get_by_id(tenant_id)
        if tenant is not None:
            active_pros = await self._repo.list_professionals(tenant_id, active_only=True)
            if len(active_pros) >= tenant.max_professionals:
                raise BusinessRuleError(
                    f"Plan limit reached: maximum {tenant.max_professionals} active professionals"
                )
        await self._validate_tenant_services(tenant_id, payload.service_ids)
        professional = Professional(
            tenant_id=tenant_id,
            name=payload.name,
            bio=payload.bio,
        )
        await self._repo.create_professional(professional)
        assigned = await self._repo.replace_professional_services(
            tenant_id,
            professional.id,
            payload.service_ids,
        )
        await self._session.commit()
        await self._session.refresh(professional)
        return ProfessionalResponse(
            id=professional.id,
            tenant_id=professional.tenant_id,
            name=professional.name,
            bio=professional.bio,
            is_active=professional.is_active,
            service_ids=assigned,
            created_at=professional.created_at,
        )

    async def update_professional(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
        payload: ProfessionalUpdateRequest,
    ) -> ProfessionalResponse:
        professional = await self._repo.get_professional(tenant_id, professional_id)
        if professional is None:
            raise NotFoundError("Professional not found")
        updates = payload.model_dump(exclude_unset=True)
        service_ids = updates.pop("service_ids", None)
        for field, value in updates.items():
            setattr(professional, field, value)
        if service_ids is not None:
            await self._validate_tenant_services(tenant_id, service_ids)
            assigned = await self._repo.replace_professional_services(
                tenant_id,
                professional.id,
                service_ids,
            )
        else:
            assigned = await self._repo.get_professional_service_ids(tenant_id, professional.id)
        await self._session.commit()
        await self._session.refresh(professional)
        return ProfessionalResponse(
            id=professional.id,
            tenant_id=professional.tenant_id,
            name=professional.name,
            bio=professional.bio,
            is_active=professional.is_active,
            service_ids=assigned,
            created_at=professional.created_at,
        )

    async def list_professional_schedules(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
    ) -> Sequence[ProfessionalSchedule]:
        if await self._repo.get_professional(tenant_id, professional_id) is None:
            raise NotFoundError("Professional not found")
        return await self._repo.list_professional_schedules(tenant_id, [professional_id])

    async def replace_professional_schedules(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
        items: Sequence[ProfessionalScheduleInput],
    ) -> Sequence[ProfessionalSchedule]:
        if await self._repo.get_professional(tenant_id, professional_id) is None:
            raise NotFoundError("Professional not found")
        models = [
            ProfessionalSchedule(
                tenant_id=tenant_id,
                professional_id=professional_id,
                day_of_week=item.day_of_week,
                start_time=item.start_time,
                end_time=item.end_time,
            )
            for item in items
        ]
        result = await self._repo.replace_professional_schedules(
            tenant_id,
            professional_id,
            models,
        )
        await self._session.commit()
        return result

    async def create_professional_block(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
        payload: ProfessionalBlockCreateRequest,
    ) -> ProfessionalBlock:
        if await self._repo.get_professional(tenant_id, professional_id) is None:
            raise NotFoundError("Professional not found")
        block = ProfessionalBlock(
            tenant_id=tenant_id,
            professional_id=professional_id,
            starts_at=payload.starts_at,
            ends_at=payload.ends_at,
            reason=payload.reason,
        )
        await self._repo.create_professional_block(block)
        await self._session.commit()
        await self._session.refresh(block)
        return block

    async def list_professional_blocks(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
        *,
        window_start: datetime,
        window_end: datetime,
    ) -> Sequence[ProfessionalBlock]:
        if await self._repo.get_professional(tenant_id, professional_id) is None:
            raise NotFoundError("Professional not found")
        return await self._repo.list_professional_blocks(
            tenant_id,
            [professional_id],
            window_start=window_start,
            window_end=window_end,
        )

    async def list_tenant_blocks(
        self,
        tenant_id: uuid.UUID,
        *,
        window_start: datetime,
        window_end: datetime,
        professional_id: uuid.UUID | None = None,
    ) -> Sequence[ProfessionalBlock]:
        if professional_id is not None:
            prof_ids = [professional_id]
        else:
            pros = await self._repo.list_professionals(tenant_id, active_only=False)
            prof_ids = [p.id for p in pros]
        return await self._repo.list_professional_blocks(
            tenant_id,
            prof_ids,
            window_start=window_start,
            window_end=window_end,
        )

    async def delete_professional_block(
        self,
        tenant_id: uuid.UUID,
        block_id: uuid.UUID,
    ) -> None:
        deleted = await self._repo.delete_professional_block(tenant_id, block_id)
        if not deleted:
            raise NotFoundError("Professional block not found")
        await self._session.commit()

    async def list_faqs(
        self,
        tenant_id: uuid.UUID,
        *,
        active_only: bool = False,
    ) -> Sequence[FaqEntry]:
        return await self._repo.list_faqs(tenant_id, active_only=active_only)

    async def create_faq(self, tenant_id: uuid.UUID, payload: FaqCreateRequest) -> FaqEntry:
        faq = FaqEntry(
            tenant_id=tenant_id,
            question=payload.question,
            answer=payload.answer,
            category=payload.category,
            sort_order=payload.sort_order,
        )
        await self._repo.create_faq(faq)
        await self._session.commit()
        await self._session.refresh(faq)
        return faq

    async def update_faq(
        self,
        tenant_id: uuid.UUID,
        faq_id: uuid.UUID,
        payload: FaqUpdateRequest,
    ) -> FaqEntry:
        faq = await self._repo.get_faq(tenant_id, faq_id)
        if faq is None:
            raise NotFoundError("FAQ entry not found")
        for field, value in payload.model_dump(exclude_unset=True).items():
            setattr(faq, field, value)
        await self._session.commit()
        await self._session.refresh(faq)
        return faq

    async def delete_faq(self, tenant_id: uuid.UUID, faq_id: uuid.UUID) -> None:
        deleted = await self._repo.delete_faq(tenant_id, faq_id)
        if not deleted:
            raise NotFoundError("FAQ entry not found")
        await self._session.commit()
