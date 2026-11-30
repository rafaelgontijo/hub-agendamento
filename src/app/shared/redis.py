from typing import Annotated

from fastapi import Depends, Request
from redis.asyncio import ConnectionPool, Redis


def create_redis_client(redis_url: str) -> Redis:
    """Create an async Redis client backed by a connection pool."""
    pool = ConnectionPool.from_url(redis_url, decode_responses=True)
    return Redis(connection_pool=pool)


async def get_redis(request: Request) -> Redis:
    """FastAPI & Taskiq dependency providing the shared async Redis client."""
    redis_client: Redis = request.app.state.redis
    return redis_client


RedisClient = Annotated[Redis, Depends(get_redis)]
