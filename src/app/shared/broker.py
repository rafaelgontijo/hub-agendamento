import taskiq_fastapi
from taskiq import AsyncBroker, InMemoryBroker, TaskiqScheduler
from taskiq.schedule_sources import LabelScheduleSource
from taskiq.serializers import ORJSONSerializer
from taskiq_redis import RedisStreamBroker

from app.config import Settings, get_settings


def create_broker(settings: Settings | None = None) -> AsyncBroker:
    """Build the Taskiq broker (InMemoryBroker for tests, RedisStreamBroker otherwise)."""
    resolved = settings or get_settings()
    if resolved.is_testing:
        return InMemoryBroker()

    return RedisStreamBroker(url=resolved.redis_url).with_serializer(ORJSONSerializer())


broker: AsyncBroker = create_broker()
scheduler = TaskiqScheduler(
    broker=broker,
    sources=[LabelScheduleSource(broker)],
)

taskiq_fastapi.init(broker, "app.main:app")
