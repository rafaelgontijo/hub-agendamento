import uuid
from typing import Annotated, cast

from fastapi import Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.modules.auth.adapters.sqlalchemy_repo import SqlAlchemyUserRepository
from app.modules.auth.domain.models import User, UserRole
from app.modules.auth.domain.schemas import (
    AuthUserResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RefreshResponse,
)
from app.modules.tenants.adapters.sqlalchemy_repo import SqlAlchemyTenantRepository
from app.modules.tenants.domain.models import Tenant
from app.shared.db import DbSession
from app.shared.models import ForbiddenError, UnauthorizedError
from app.shared.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)

_bearer_scheme = HTTPBearer(auto_error=False)


def refresh_redis_key(jti: str) -> str:
    return f"refresh:{jti}"


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    settings: Settings,
) -> None:
    """Attach HttpOnly, SameSite=Lax JWT access and refresh cookies to the HTTP response."""
    secure = settings.use_secure_cookies
    response.set_cookie(
        key=settings.auth_access_cookie_name,
        value=access_token,
        max_age=settings.jwt_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        key=settings.auth_refresh_cookie_name,
        value=refresh_token,
        max_age=settings.jwt_refresh_expire_days * 86400,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/api/v1/auth",
    )


def clear_auth_cookies(response: Response, *, settings: Settings) -> None:
    """Clear HttpOnly JWT access and refresh cookies on logout."""
    secure = settings.use_secure_cookies
    response.delete_cookie(
        key=settings.auth_access_cookie_name,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    response.delete_cookie(
        key=settings.auth_refresh_cookie_name,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/api/v1/auth",
    )


class AuthService:
    """Handles credential login, HttpOnly cookie sessions, and Redis-backed refresh rotation."""

    def __init__(
        self,
        session: AsyncSession,
        redis: Redis,
        settings: Settings,
    ) -> None:
        self._session = session
        self._redis = redis
        self._settings = settings
        self._users = SqlAlchemyUserRepository(session)
        self._tenants = SqlAlchemyTenantRepository(session)

    async def _build_user_response(self, user: User) -> AuthUserResponse:
        tenant_name: str | None = None
        if user.tenant_id is not None:
            tenant = await self._tenants.get_by_id(user.tenant_id)
            if tenant is not None:
                tenant_name = tenant.name
        return AuthUserResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            role=cast(UserRole, user.role),
            tenant_id=user.tenant_id,
            tenant_name=tenant_name,
            is_active=user.is_active,
            created_at=user.created_at,
        )

    async def _assert_tenant_active(self, user: User) -> None:
        if user.tenant_id is None:
            return
        tenant = await self._tenants.get_by_id(user.tenant_id)
        if tenant is None or not tenant.is_active:
            raise ForbiddenError("Establishment account is suspended or inactive")

    async def _issue_session(
        self,
        user: User,
        response: Response,
    ) -> tuple[AuthUserResponse, str]:
        access_token = create_access_token(
            user_id=user.id,
            tenant_id=user.tenant_id,
            role=user.role,
            settings=self._settings,
        )
        refresh_token, jti, ttl_seconds = create_refresh_token(
            user_id=user.id,
            tenant_id=user.tenant_id,
            role=user.role,
            settings=self._settings,
        )
        await self._redis.set(refresh_redis_key(jti), str(user.id), ex=ttl_seconds)
        set_auth_cookies(
            response,
            access_token=access_token,
            refresh_token=refresh_token,
            settings=self._settings,
        )
        user_resp = await self._build_user_response(user)
        return user_resp, access_token

    async def login(self, payload: LoginRequest, response: Response) -> LoginResponse:
        user = await self._users.get_by_email(payload.email)
        if user is None or not user.is_active:
            raise UnauthorizedError("Invalid email or password")
        if not verify_password(payload.password, user.password_hash):
            raise UnauthorizedError("Invalid email or password")

        await self._assert_tenant_active(user)
        user_resp, access_token = await self._issue_session(user, response)
        return LoginResponse(user=user_resp, access_token=access_token)

    async def refresh(self, request: Request, response: Response) -> RefreshResponse:
        raw_refresh = request.cookies.get(self._settings.auth_refresh_cookie_name)
        if not raw_refresh:
            raise UnauthorizedError("Missing refresh token cookie")

        claims = decode_token(raw_refresh, self._settings, expected_type="refresh")
        if not claims.jti:
            raise UnauthorizedError("Invalid refresh token identifier")

        key = refresh_redis_key(claims.jti)
        stored_user_id = await self._redis.get(key)
        if stored_user_id != str(claims.user_id):
            clear_auth_cookies(response, settings=self._settings)
            raise UnauthorizedError("Refresh token has been revoked or expired")

        # Rotate: immediately revoke previous refresh token before issuing a new pair
        await self._redis.delete(key)

        user = await self._users.get_by_id(claims.user_id)
        if user is None or not user.is_active:
            clear_auth_cookies(response, settings=self._settings)
            raise UnauthorizedError("User account is inactive")

        await self._assert_tenant_active(user)
        user_resp, access_token = await self._issue_session(user, response)
        return RefreshResponse(user=user_resp, access_token=access_token)

    async def logout(self, request: Request, response: Response) -> LogoutResponse:
        raw_refresh = request.cookies.get(self._settings.auth_refresh_cookie_name)
        if raw_refresh:
            try:
                claims = decode_token(raw_refresh, self._settings, expected_type="refresh")
                if claims.jti:
                    await self._redis.delete(refresh_redis_key(claims.jti))
            except UnauthorizedError:
                pass
        clear_auth_cookies(response, settings=self._settings)
        return LogoutResponse()

    async def get_profile(self, user: User) -> AuthUserResponse:
        return await self._build_user_response(user)


async def get_current_user(
    request: Request,
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> User:
    """Validate HttpOnly access cookie (or Bearer fallback) and return authenticated User."""
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.auth_access_cookie_name)
    if not token and credentials is not None and credentials.credentials:
        token = credentials.credentials
    if not token:
        raise UnauthorizedError("Authentication required")

    claims = decode_token(token, settings, expected_type="access")
    user = await SqlAlchemyUserRepository(db).get_by_id(claims.user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("User not found or inactive")

    if user.tenant_id is not None:
        tenant = await SqlAlchemyTenantRepository(db).get_by_id(user.tenant_id)
        if tenant is None or not tenant.is_active:
            raise ForbiddenError("Establishment account is suspended or inactive")

    return user


async def require_super_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Restrict Backoffice endpoints strictly to platform `super_admin` users."""
    if current_user.role != "super_admin" or current_user.tenant_id is not None:
        raise ForbiddenError("Super admin role is required for this action")
    return current_user


async def get_current_tenant(
    current_user: Annotated[User, Depends(get_current_user)],
    db: DbSession,
) -> Tenant:
    """Extract and validate the authenticated user's Tenant, blocking cross-tenant access."""
    if current_user.tenant_id is None:
        raise ForbiddenError("Endpoint requires a tenant-scoped account")
    tenant = await SqlAlchemyTenantRepository(db).get_by_id(current_user.tenant_id)
    if tenant is None or not tenant.is_active:
        raise ForbiddenError("Establishment account is suspended or inactive")
    return tenant


async def get_current_tenant_id(
    tenant: Annotated[Tenant, Depends(get_current_tenant)],
) -> uuid.UUID:
    """Return the validated tenant_id of the authenticated tenant user."""
    return tenant.id


async def require_owner(
    current_user: Annotated[User, Depends(get_current_user)],
    _tenant: Annotated[Tenant, Depends(get_current_tenant)],
) -> User:
    """Restrict sensitive establishment mutations strictly to `owner` role."""
    if current_user.role != "owner" or current_user.tenant_id is None:
        raise ForbiddenError("Owner role is required for this action")
    return current_user


CurrentUser = Annotated[User, Depends(get_current_user)]
SuperAdminUser = Annotated[User, Depends(require_super_admin)]
CurrentTenant = Annotated[Tenant, Depends(get_current_tenant)]
CurrentTenantId = Annotated[uuid.UUID, Depends(get_current_tenant_id)]
OwnerUser = Annotated[User, Depends(require_owner)]
