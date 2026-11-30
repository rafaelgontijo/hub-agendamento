from fastapi import APIRouter, Request, Response

from app.modules.auth.domain.schemas import (
    AuthUserResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RefreshResponse,
)
from app.modules.auth.services import AuthService, CurrentUser
from app.shared.db import DbSession
from app.shared.redis import RedisClient

auth_router = APIRouter(prefix="/auth", tags=["auth"])


@auth_router.post("/login", response_model=LoginResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    redis: RedisClient,
) -> LoginResponse:
    """Authenticate user by email/password and set HttpOnly JWT cookies."""
    service = AuthService(db, redis, request.app.state.settings)
    return await service.login(payload, response)


@auth_router.post("/refresh", response_model=RefreshResponse)
async def refresh_session(
    request: Request,
    response: Response,
    db: DbSession,
    redis: RedisClient,
) -> RefreshResponse:
    """Rotate refresh token cookie via Redis whitelist and reissue access cookie."""
    service = AuthService(db, redis, request.app.state.settings)
    return await service.refresh(request, response)


@auth_router.post("/logout", response_model=LogoutResponse)
async def logout(
    request: Request,
    response: Response,
    db: DbSession,
    redis: RedisClient,
) -> LogoutResponse:
    """Revoke refresh token in Redis and clear HttpOnly session cookies."""
    service = AuthService(db, redis, request.app.state.settings)
    return await service.logout(request, response)


@auth_router.get("/me", response_model=AuthUserResponse)
async def get_me(
    current_user: CurrentUser,
    request: Request,
    db: DbSession,
    redis: RedisClient,
) -> AuthUserResponse:
    """Return profile metadata for the currently authenticated user."""
    service = AuthService(db, redis, request.app.state.settings)
    return await service.get_profile(current_user)
