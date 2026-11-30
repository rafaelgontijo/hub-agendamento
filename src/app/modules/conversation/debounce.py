import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

import orjson
from redis.asyncio import Redis

from app.shared.schemas import MensagemCanonica

_POP_IF_LATEST_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    local items = redis.call('LRANGE', KEYS[2], 0, -1)
    redis.call('DEL', KEYS[1], KEYS[2])
    return items
end
return nil
"""

_FLUSH_ALL_LUA = """
local items = redis.call('LRANGE', KEYS[2], 0, -1)
redis.call('DEL', KEYS[1], KEYS[2])
return items
"""

_IMMEDIATE_KINDS = frozenset(
    {
        "interactive_button",
        "interactive_list",
        "template_quick_reply",
        "flow_response",
    }
)


@dataclass(frozen=True, slots=True)
class DebouncedBatch:
    """Consolidated batch of consecutive messages from a single customer."""

    messages: tuple[MensagemCanonica, ...]
    combined_text: str | None

    @property
    def primary(self) -> MensagemCanonica:
        """Return the latest message as the primary metadata/action carrier."""
        return self.messages[-1]


def consolidate_messages(messages: Sequence[MensagemCanonica]) -> DebouncedBatch:
    """Merge consecutive messages into a single DebouncedBatch preserving order."""
    if not messages:
        raise ValueError("Cannot consolidate an empty message sequence")
    text_parts = [msg.text.strip() for msg in messages if msg.text and msg.text.strip()]
    combined = "\n".join(text_parts) if text_parts else None
    return DebouncedBatch(messages=tuple(messages), combined_text=combined)


class MessageDebouncer:
    """Groups rapid consecutive customer messages in Redis over a configurable 2-4s window."""

    def __init__(self, redis: Redis, *, window_seconds: float = 3.0) -> None:
        self._redis = redis
        self._window_seconds = window_seconds
        self._key_ttl = max(int(window_seconds * 10), 60)

    @staticmethod
    def _keys(message: MensagemCanonica) -> tuple[str, str]:
        base = f"{message.tenant_id}:{message.customer_phone}"
        return f"debounce:ver:{base}", f"debounce:buf:{base}"

    async def collect(self, message: MensagemCanonica) -> DebouncedBatch | None:
        """Buffer message and return a consolidated batch only for the winning worker.

        - Discrete UI actions (buttons, lists, template quick replies, flow responses)
          flush immediately along with any buffered text.
        - Free-text and audio messages wait `window_seconds`; if a newer message arrives
          during the window, this caller returns `None` and lets the newer caller flush
          the full batch atomically.
        """
        ver_key, buf_key = self._keys(message)
        serialized = orjson.dumps(message.model_dump(mode="json")).decode("utf-8")

        pipe = self._redis.pipeline(transaction=True)
        pipe.rpush(buf_key, serialized)
        pipe.expire(buf_key, self._key_ttl)
        pipe.incr(ver_key)
        pipe.expire(ver_key, self._key_ttl)
        results = await pipe.execute()
        version = int(results[2])

        if message.kind in _IMMEDIATE_KINDS:
            raw_items = await self._redis.eval(_FLUSH_ALL_LUA, 2, ver_key, buf_key)  # type: ignore[misc]
        else:
            await asyncio.sleep(self._window_seconds)
            raw_items = await self._redis.eval(  # type: ignore[misc]
                _POP_IF_LATEST_LUA,
                2,
                ver_key,
                buf_key,
                str(version),
            )

        if not raw_items:
            return None

        parsed = [MensagemCanonica.model_validate(orjson.loads(item)) for item in raw_items]
        return consolidate_messages(parsed)
