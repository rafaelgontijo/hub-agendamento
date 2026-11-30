import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from app.modules.catalog.domain.models import (
    FaqEntry,
    Professional,
    ProfessionalBlock,
    ProfessionalSchedule,
    Service,
)


class CatalogRepositoryPort(Protocol):
    async def list_services(
        self,
        tenant_id: uuid.UUID,
        *,
        active_only: bool = False,
    ) -> Sequence[Service]: ...
    async def get_service(self, tenant_id: uuid.UUID, service_id: uuid.UUID) -> Service | None: ...
    async def get_services_by_ids(
        self,
        tenant_id: uuid.UUID,
        service_ids: Sequence[uuid.UUID],
    ) -> Sequence[Service]: ...
    async def create_service(self, service: Service) -> Service: ...

    async def list_professionals(
        self,
        tenant_id: uuid.UUID,
        *,
        active_only: bool = False,
    ) -> Sequence[Professional]: ...
    async def get_professional(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
    ) -> Professional | None: ...
    async def create_professional(self, professional: Professional) -> Professional: ...
    async def get_professional_service_ids(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
    ) -> list[uuid.UUID]: ...
    async def get_service_map_for_professionals(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
    ) -> dict[uuid.UUID, set[uuid.UUID]]: ...
    async def replace_professional_services(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
        service_ids: Sequence[uuid.UUID],
    ) -> list[uuid.UUID]: ...

    async def list_professional_schedules(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
    ) -> Sequence[ProfessionalSchedule]: ...
    async def replace_professional_schedules(
        self,
        tenant_id: uuid.UUID,
        professional_id: uuid.UUID,
        schedules: Sequence[ProfessionalSchedule],
    ) -> Sequence[ProfessionalSchedule]: ...

    async def list_professional_blocks(
        self,
        tenant_id: uuid.UUID,
        professional_ids: Sequence[uuid.UUID],
        *,
        window_start: datetime,
        window_end: datetime,
    ) -> Sequence[ProfessionalBlock]: ...
    async def create_professional_block(
        self,
        block: ProfessionalBlock,
    ) -> ProfessionalBlock: ...
    async def delete_professional_block(
        self,
        tenant_id: uuid.UUID,
        block_id: uuid.UUID,
    ) -> bool: ...

    async def list_faqs(
        self,
        tenant_id: uuid.UUID,
        *,
        active_only: bool = False,
    ) -> Sequence[FaqEntry]: ...
    async def get_faq(self, tenant_id: uuid.UUID, faq_id: uuid.UUID) -> FaqEntry | None: ...
    async def create_faq(self, faq: FaqEntry) -> FaqEntry: ...
    async def delete_faq(self, tenant_id: uuid.UUID, faq_id: uuid.UUID) -> bool: ...
