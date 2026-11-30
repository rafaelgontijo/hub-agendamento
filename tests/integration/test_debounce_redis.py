import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest

from app.modules.conversation.debounce import MessageDebouncer
from app.shared.redis import create_redis_client
from app.shared.schemas import MensagemCanonica

TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "redis://localhost:6379/15")


async def test_debounce_lua_scripts_against_live_redis() -> None:
    redis = create_redis_client(TEST_REDIS_URL)
    try:
        pong = await redis.ping()  # type: ignore[misc]
        if not pong:
            pytest.skip("Redis not responding")
    except Exception as exc:
        await redis.aclose()
        pytest.skip(f"Redis integration server unavailable: {exc}")

    try:
        tenant_id = uuid.uuid4()
        phone = f"55119{uuid.uuid4().int % 100000000:08d}"
        debouncer = MessageDebouncer(redis, window_seconds=0.15)

        def make_msg(body: str) -> MensagemCanonica:
            return MensagemCanonica(
                message_id=f"wamid.{uuid.uuid4().hex[:10]}",
                tenant_id=tenant_id,
                channel="whatsapp",
                channel_account_id="100200",
                customer_phone=phone,
                kind="text",
                text=body,
                timestamp=datetime.now(tz=UTC),
            )

        t1 = asyncio.create_task(debouncer.collect(make_msg("Boa tarde")))
        await asyncio.sleep(0.04)
        t2 = asyncio.create_task(debouncer.collect(make_msg("Tem horário hoje?")))

        r1, r2 = await asyncio.gather(t1, t2)
        assert r1 is None
        assert r2 is not None
        assert r2.combined_text == "Boa tarde\nTem horário hoje?"
    finally:
        await redis.aclose()
