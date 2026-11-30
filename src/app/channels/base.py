import uuid
from typing import Any, Protocol

from app.shared.schemas import (
    ChannelKind,
    ChannelSenderPort,
    MensagemCanonica,
)


class ChannelAdapter(ChannelSenderPort, Protocol):
    """Full hexagonal adapter contract bridging an external channel and the domain."""

    channel_type: ChannelKind

    def parse_incoming(
        self,
        *,
        payload: Any,
        tenant_id: uuid.UUID,
        channel_account_id: str,
    ) -> list[MensagemCanonica]: ...


class ChannelRegistry:
    """In-memory registry mapping channel types to their active ChannelAdapter."""

    def __init__(self) -> None:
        self._adapters: dict[ChannelKind, ChannelAdapter] = {}

    def register(self, adapter: ChannelAdapter) -> None:
        self._adapters[adapter.channel_type] = adapter

    def get(self, channel_type: ChannelKind) -> ChannelAdapter:
        adapter = self._adapters.get(channel_type)
        if adapter is None:
            raise KeyError(f"No channel adapter registered for '{channel_type}'")
        return adapter
