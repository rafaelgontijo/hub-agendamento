import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any

from app.modules.conversation.debounce import MessageDebouncer
from app.shared.schemas import MensagemCanonica


class _FakeAsyncRedis:
    """Minimal in-memory Redis emulator supporting pipeline + Lua eval for MessageDebouncer."""

    def __init__(self) -> None:
        self._kv: dict[str, str] = {}
        self._lists: dict[str, list[str]] = {}

    def pipeline(self, *, transaction: bool = True) -> _FakePipeline:
        return _FakePipeline(self)

    async def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> list[str] | None:
        ver_key = str(keys_and_args[0])
        buf_key = str(keys_and_args[1])
        args = keys_and_args[numkeys:]

        if "ARGV[1]" in script:
            expected_ver = str(args[0])
            if self._kv.get(ver_key) == expected_ver:
                items = list(self._lists.pop(buf_key, []))
                self._kv.pop(ver_key, None)
                return items
            return None

        items = list(self._lists.pop(buf_key, []))
        self._kv.pop(ver_key, None)
        return items


class _FakePipeline:
    def __init__(self, redis: _FakeAsyncRedis) -> None:
        self._redis = redis
        self._ops: list[tuple[str, tuple[Any, ...]]] = []

    def rpush(self, key: str, value: str) -> _FakePipeline:
        self._ops.append(("rpush", (key, value)))
        return self

    def expire(self, key: str, ttl: int) -> _FakePipeline:
        self._ops.append(("expire", (key, ttl)))
        return self

    def incr(self, key: str) -> _FakePipeline:
        self._ops.append(("incr", (key,)))
        return self

    async def execute(self) -> list[Any]:
        results: list[Any] = []
        for op, args in self._ops:
            if op == "rpush":
                key, val = args
                lst = self._redis._lists.setdefault(key, [])
                lst.append(val)
                results.append(len(lst))
            elif op == "expire":
                results.append(True)
            elif op == "incr":
                (key,) = args
                new_val = int(self._redis._kv.get(key, "0")) + 1
                self._redis._kv[key] = str(new_val)
                results.append(new_val)
        return results


def _msg(
    *,
    tenant_id: uuid.UUID,
    phone: str = "5511988887777",
    text: str | None = "Oi",
    kind: str = "text",
    action_id: str | None = None,
) -> MensagemCanonica:
    return MensagemCanonica(
        message_id=f"wamid.{uuid.uuid4().hex[:8]}",
        tenant_id=tenant_id,
        channel="whatsapp",
        channel_account_id="100200",
        customer_phone=phone,
        kind=kind,  # type: ignore[arg-type]
        text=text,
        action_id=action_id,
        timestamp=datetime.now(tz=UTC),
    )


async def test_debounce_groups_rapid_consecutive_messages_into_single_batch() -> None:
    fake_redis = _FakeAsyncRedis()
    debouncer = MessageDebouncer(fake_redis, window_seconds=0.12)  # type: ignore[arg-type]
    tenant_id = uuid.uuid4()

    t1 = asyncio.create_task(debouncer.collect(_msg(tenant_id=tenant_id, text="Oi")))
    await asyncio.sleep(0.03)
    t2 = asyncio.create_task(debouncer.collect(_msg(tenant_id=tenant_id, text="Quero agendar")))
    await asyncio.sleep(0.03)
    t3 = asyncio.create_task(
        debouncer.collect(_msg(tenant_id=tenant_id, text="Corte amanhã às 14h"))
    )

    r1, r2, r3 = await asyncio.gather(t1, t2, t3)
    assert r1 is None
    assert r2 is None
    assert r3 is not None
    assert len(r3.messages) == 3
    assert r3.combined_text == "Oi\nQuero agendar\nCorte amanhã às 14h"


async def test_debounce_isolates_different_customers() -> None:
    fake_redis = _FakeAsyncRedis()
    debouncer = MessageDebouncer(fake_redis, window_seconds=0.05)  # type: ignore[arg-type]
    tenant_id = uuid.uuid4()

    r_a, r_b = await asyncio.gather(
        debouncer.collect(_msg(tenant_id=tenant_id, phone="5511900000001", text="Cliente A")),
        debouncer.collect(_msg(tenant_id=tenant_id, phone="5511900000002", text="Cliente B")),
    )
    assert r_a is not None and r_a.combined_text == "Cliente A"
    assert r_b is not None and r_b.combined_text == "Cliente B"


async def test_interactive_button_flushes_immediately_with_prior_text() -> None:
    fake_redis = _FakeAsyncRedis()
    debouncer = MessageDebouncer(fake_redis, window_seconds=0.3)  # type: ignore[arg-type]
    tenant_id = uuid.uuid4()

    t_text = asyncio.create_task(debouncer.collect(_msg(tenant_id=tenant_id, text="Vou clicar")))
    await asyncio.sleep(0.02)
    t_btn = asyncio.create_task(
        debouncer.collect(
            _msg(
                tenant_id=tenant_id,
                text="Confirmar",
                kind="interactive_button",
                action_id="btn_confirm",
            )
        )
    )

    btn_batch = await t_btn
    text_batch = await t_text
    assert btn_batch is not None
    assert len(btn_batch.messages) == 2
    assert btn_batch.primary.kind == "interactive_button"
    assert btn_batch.primary.action_id == "btn_confirm"
    assert text_batch is None
