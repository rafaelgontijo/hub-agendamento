from typing import Annotated

import httpx2
from fastapi import Depends, Request


def create_http_client(*, timeout_seconds: float = 30.0) -> httpx2.AsyncClient:
    """Create a configured async httpx2 client for external HTTP calls."""
    return httpx2.AsyncClient(
        timeout=httpx2.Timeout(timeout_seconds),
        limits=httpx2.Limits(max_connections=100, max_keepalive_connections=20),
    )


async def get_http_client(request: Request) -> httpx2.AsyncClient:
    """FastAPI & Taskiq dependency providing the shared httpx2.AsyncClient."""
    client: httpx2.AsyncClient = request.app.state.http_client
    return client


HttpClient = Annotated[httpx2.AsyncClient, Depends(get_http_client)]
