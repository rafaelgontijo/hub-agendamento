import uuid
from collections.abc import Sequence
from typing import Protocol

from app.modules.auth.domain.models import User


class UserRepositoryPort(Protocol):
    async def get_by_id(self, user_id: uuid.UUID) -> User | None: ...
    async def get_by_tenant_and_id(
        self,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> User | None: ...
    async def get_by_email(self, email: str) -> User | None: ...
    async def list_by_tenant(self, tenant_id: uuid.UUID) -> Sequence[User]: ...
    async def create(self, user: User) -> User: ...
