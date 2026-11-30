import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.conversation.models import (
    Conversation,
    Message,
    MessageDirection,
    MessageSenderType,
)
from app.modules.tenants.domain.models import Customer


class SqlAlchemyConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(
        self,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
    ) -> Conversation | None:
        stmt = select(Conversation).where(
            Conversation.tenant_id == tenant_id,
            Conversation.id == conversation_id,
        )
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_or_create_conversation(
        self,
        tenant_id: uuid.UUID,
        *,
        customer_id: uuid.UUID,
        channel: str = "whatsapp",
    ) -> Conversation:
        stmt = select(Conversation).where(
            Conversation.tenant_id == tenant_id,
            Conversation.customer_id == customer_id,
            Conversation.channel == channel,
        )
        existing = (await self._session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            return existing

        conversation = Conversation(
            tenant_id=tenant_id,
            customer_id=customer_id,
            channel=channel,
            status="active",
            last_message_at=datetime.now(tz=UTC),
        )
        self._session.add(conversation)
        await self._session.flush()
        return conversation

    async def get_by_customer_phone(
        self,
        tenant_id: uuid.UUID,
        customer_phone: str,
        *,
        channel: str = "whatsapp",
    ) -> tuple[Customer, Conversation] | None:
        stmt = (
            select(Customer, Conversation)
            .join(Conversation, Conversation.customer_id == Customer.id)
            .where(
                Customer.tenant_id == tenant_id,
                Customer.phone == customer_phone,
                Conversation.tenant_id == tenant_id,
                Conversation.channel == channel,
            )
        )
        row = (await self._session.execute(stmt)).first()
        if row is None:
            return None
        return row[0], row[1]

    async def list_conversations(
        self,
        tenant_id: uuid.UUID,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> Sequence[Conversation]:
        stmt = select(Conversation).where(Conversation.tenant_id == tenant_id)
        if status is not None:
            stmt = stmt.where(Conversation.status == status)
        stmt = stmt.order_by(Conversation.last_message_at.desc()).limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    async def add_message(
        self,
        tenant_id: uuid.UUID,
        conversation: Conversation,
        *,
        direction: MessageDirection,
        sender_type: MessageSenderType,
        kind: str,
        content: str | None,
        external_message_id: str | None = None,
        payload_json: dict[str, Any] | None = None,
    ) -> Message:
        now = datetime.now(tz=UTC)
        msg = Message(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            direction=direction,
            sender_type=sender_type,
            kind=kind,
            content=content,
            external_message_id=external_message_id,
            payload_json=payload_json,
        )
        conversation.last_message_at = now
        self._session.add(msg)
        await self._session.flush()
        return msg

    async def list_recent_messages(
        self,
        tenant_id: uuid.UUID,
        conversation_id: uuid.UUID,
        *,
        limit: int = 12,
    ) -> list[Message]:
        stmt = (
            select(Message)
            .where(
                Message.tenant_id == tenant_id,
                Message.conversation_id == conversation_id,
            )
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        rows = list((await self._session.execute(stmt)).scalars().all())
        rows.reverse()
        return rows
