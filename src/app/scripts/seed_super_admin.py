import argparse
import asyncio
import logging

from app.config import get_settings
from app.modules.auth.adapters.sqlalchemy_repo import SqlAlchemyUserRepository
from app.modules.auth.domain.models import User
from app.modules.tenants.domain import models as _tenant_models  # noqa: F401
from app.shared.db import create_db_engine, create_session_factory
from app.shared.security import hash_password

logger = logging.getLogger(__name__)


async def seed_super_admin(
    *,
    email: str,
    password: str,
    full_name: str,
    database_url: str,
) -> User:
    """Idempotently create (or verify) the initial platform super_admin user."""
    engine = create_db_engine(database_url, pool_size=2, max_overflow=0)
    session_factory = create_session_factory(engine)
    normalized_email = email.lower().strip()

    try:
        async with session_factory() as session:
            repo = SqlAlchemyUserRepository(session)
            existing = await repo.get_by_email(normalized_email)
            if existing is not None:
                logger.info("Super admin already exists: %s (id=%s)", existing.email, existing.id)
                return existing

            admin = User(
                tenant_id=None,
                email=normalized_email,
                full_name=full_name,
                password_hash=hash_password(password),
                role="super_admin",
                is_active=True,
            )
            await repo.create(admin)
            await session.commit()
            await session.refresh(admin)
            logger.info("Created super admin: %s (id=%s)", admin.email, admin.id)
            return admin
    finally:
        await engine.dispose()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    settings = get_settings()

    parser = argparse.ArgumentParser(description="Seed initial super_admin user.")
    parser.add_argument("--email", default=settings.super_admin_email)
    parser.add_argument("--password", default=settings.super_admin_password.get_secret_value())
    parser.add_argument("--full-name", default=settings.super_admin_name)
    args = parser.parse_args()

    asyncio.run(
        seed_super_admin(
            email=args.email,
            password=args.password,
            full_name=args.full_name,
            database_url=settings.database_url,
        )
    )


if __name__ == "__main__":
    main()
