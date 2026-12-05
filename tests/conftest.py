"""Shared pytest fixtures for CampusFix API tests.

Every test runs against a clean, temporary PostgreSQL database so your
real development database is never modified or wiped when running pytest.
"""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app import models, oAuth, utils
from app.database import Base, SQL_URL, get_db
from app.main import app


@pytest.fixture(scope="session")
def test_engine():
    """Create one temporary PostgreSQL database for the test session, then drop it."""
    base_url = make_url(SQL_URL)
    test_db_name = f"{base_url.database}_pytest_{uuid4().hex[:8]}"
    admin_url = base_url.set(database="postgres")
    test_url = base_url.set(database=test_db_name)

    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{test_db_name}"'))

    engine = create_engine(test_url.render_as_string(hide_password=False), poolclass=NullPool)
    Base.metadata.create_all(bind=engine)

    try:
        yield engine
    finally:
        engine.dispose()
        with admin_engine.connect() as conn:
            conn.execute(
                text(
                    """
                    SELECT pg_terminate_backend(pid)
                    FROM pg_stat_activity
                    WHERE datname = :db_name AND pid <> pg_backend_pid()
                    """
                ),
                {"db_name": test_db_name},
            )
            conn.execute(text(f'DROP DATABASE IF EXISTS "{test_db_name}"'))
        admin_engine.dispose()


@pytest.fixture()
def db_session(test_engine):
    """Give each test a fresh, empty database session."""
    # Clear all rows before each test so tests never interfere with each other.
    with test_engine.begin() as conn:
        conn.execute(
            text(
                'TRUNCATE TABLE "audit_log", "votes", "comments", "issue", '
                '"staff", "admin", "user" RESTART IDENTITY CASCADE'
            )
        )

    TestingSessionLocal = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def mock_email_sending(monkeypatch):
    """Prevent tests from trying to send real emails via SMTP."""

    async def fake_send_verification_email(token: str, email: str):
        return None

    async def fake_send_forget_token(email: str, token: str):
        return None

    monkeypatch.setattr(oAuth, "send_verification_email", fake_send_verification_email)
    monkeypatch.setattr(oAuth, "send_forget_token", fake_send_forget_token)


@pytest.fixture()
def client(db_session):
    """FastAPI TestClient connected to the temporary test database."""

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Simple helper functions used across test files
# ---------------------------------------------------------------------------

def make_user(
    db_session,
    name: str,
    email: str,
    role: models.UserRole,
    password: str = "secret123",
    is_verified: bool = True,
) -> models.User:
    """Create a user directly in the test database (and Staff/Admin row if needed)."""
    user = models.User(
        name=name,
        email=email,
        password=utils.hash_password(password),
        role=role,
        is_verified=is_verified,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    if role == models.UserRole.STAFF:
        db_session.add(models.Staffs(user_id=user.id, name=user.name))
        db_session.commit()
    elif role == models.UserRole.ADMIN:
        db_session.add(models.Admin(user_id=user.id, name=user.name))
        db_session.commit()

    return user


def auth_headers_for(user: models.User) -> dict:
    """Return an Authorization Bearer header for the given user."""
    token_data = oAuth.create_token({"user_id": user.id})
    return {"Authorization": f"Bearer {token_data['access_token']}"}
