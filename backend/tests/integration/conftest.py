"""Shared fixtures for integration API tests: per-role users and auth cookies."""

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User

# ---------------------------------------------------------------------------
# Shared users and auth helpers for API tests
# ---------------------------------------------------------------------------


def auth_cookies(user: User) -> dict[str, str]:
    """Return cookies carrying a valid access token for ``user``."""
    from datetime import datetime, timedelta, timezone

    from jose import jwt

    from app.config import settings
    from app.services.auth_service import ALGORITHM

    payload = {
        "sub": str(user.id),
        "exp": datetime.now(tz=timezone.utc) + timedelta(minutes=15),
        "type": "access",
    }
    return {"access_token": jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)}


async def _make_user(
    db: AsyncSession, *, email: str, role_name: str | None, superadmin: bool = False
) -> User:
    from sqlalchemy import select

    from app.models.user import Role, UserRole
    from app.services.auth_service import AuthService

    user = User(
        email=email,
        password_hash=AuthService.hash_password("password"),
        display_name=email.split("@")[0],
        is_active=True,
        is_superadmin=superadmin,
    )
    db.add(user)
    await db.flush()
    if role_name:
        role = (await db.execute(select(Role).where(Role.name == role_name))).scalar_one_or_none()
        if role is None:
            role = Role(name=role_name, description=role_name)
            db.add(role)
            await db.flush()
        db.add(UserRole(user_id=user.id, role_id=role.id))
        await db.flush()
    return user


@pytest_asyncio.fixture
async def staff(db_session: AsyncSession) -> dict[str, User]:
    """One user per role, keyed by role name (plus ``superadmin``)."""
    users = {
        name: await _make_user(db_session, email=f"{name}@staff.test", role_name=name)
        for name in ("admin", "archivist", "contributor", "viewer")
    }
    users["superadmin"] = await _make_user(
        db_session, email="superadmin@staff.test", role_name=None, superadmin=True
    )
    return users


@pytest_asyncio.fixture
async def vocab_term(db_session: AsyncSession):
    """Factory creating a vocabulary term in a (possibly new) domain."""
    from sqlalchemy import select

    from app.models.vocabulary import VocabularyDomain, VocabularyTerm

    async def _make(domain: str, term: str) -> VocabularyTerm:
        dom = (
            await db_session.execute(
                select(VocabularyDomain).where(VocabularyDomain.name == domain)
            )
        ).scalar_one_or_none()
        if dom is None:
            dom = VocabularyDomain(name=domain)
            db_session.add(dom)
            await db_session.flush()
        t = VocabularyTerm(domain_id=dom.id, term=term)
        db_session.add(t)
        await db_session.flush()
        return t

    return _make
