"""Tests for Alembic migrations against an isolated temporary PostgreSQL database."""

from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from app.database import Base, SQL_URL
import app.models  # noqa: F401 - register SQLAlchemy models on Base.metadata

PROJECT_ROOT = Path(__file__).resolve().parent.parent
APP_TABLES = {"user", "issue", "staff", "admin", "comments", "votes", "audit_log"}
CUSTOM_ENUMS = {"user_role", "issue_category", "issue_priority", "issue_status"}


def _build_alembic_config(db_url: str) -> Config:
    """Return an Alembic Config pointed at the given database URL."""
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    # Escape '%' so ConfigParser interpolation accepts URL-encoded passwords (e.g. %40).
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    return cfg


def _get_public_enums(conn) -> set[str]:
    rows = conn.execute(
        text(
            """
            SELECT t.typname
            FROM pg_type t
            JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE n.nspname = 'public' AND t.typtype = 'e'
            """
        )
    ).fetchall()
    return {row[0] for row in rows}


@pytest.fixture()
def isolated_alembic_db(monkeypatch):
    """Create a temporary PostgreSQL database for migration testing and drop it after."""
    monkeypatch.delenv("ALEMBIC_DATABASE_URL", raising=False)
    base_url = make_url(SQL_URL)
    test_db_name = f"{base_url.database}_alembic_test_{uuid4().hex[:8]}"
    admin_url = base_url.set(database="postgres")
    test_url = base_url.set(database=test_db_name)
    test_url_str = test_url.render_as_string(hide_password=False)
    cfg = _build_alembic_config(test_url_str)

    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{test_db_name}"'))

    test_engine = create_engine(test_url_str, poolclass=NullPool)

    try:
        yield cfg, test_engine, test_url_str
    finally:
        test_engine.dispose()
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


def test_alembic_has_single_head_and_linear_history():
    """Migration graph should have a single head with no branches."""
    cfg = _build_alembic_config(SQL_URL)
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1
    revisions = list(script.walk_revisions())
    assert len(revisions) >= 3


def test_upgrade_head_matches_models_without_drift(isolated_alembic_db):
    """Upgrading an empty DB to head produces zero schema diff vs app.models."""
    cfg, engine, _ = isolated_alembic_db
    command.upgrade(cfg, "head")

    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert APP_TABLES.issubset(tables)
        assert "alembic_version" in tables
        assert CUSTOM_ENUMS.issubset(_get_public_enums(conn))

        mc = MigrationContext.configure(conn)
        diff = compare_metadata(mc, Base.metadata)
        assert diff == [], f"Unexpected schema drift between Alembic head and models.py: {diff}"


def test_downgrade_base_cleans_tables_and_enums_and_reupgrades(isolated_alembic_db):
    """Downgrading to base drops all tables and custom enums so re-upgrading succeeds."""
    cfg, engine, _ = isolated_alembic_db
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")

    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert tables.isdisjoint(APP_TABLES)
        assert _get_public_enums(conn).isdisjoint(CUSTOM_ENUMS)

    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert APP_TABLES.issubset(tables)
        mc = MigrationContext.configure(conn)
        assert compare_metadata(mc, Base.metadata) == []


def test_downgrade_base_then_upgrade_head_wipes_all_data_at_once(isolated_alembic_db):
    """Running downgrade base + upgrade head wipes all rows and resets IDs across all tables."""
    cfg, engine, _ = isolated_alembic_db
    command.upgrade(cfg, "head")

    with engine.begin() as conn:
        student_id = conn.execute(
            text(
                """
                INSERT INTO "user" (name, email, password, role, is_verified)
                VALUES ('Student One', 's1@test.com', 'hash1', 'STUDENT', true)
                RETURNING id
                """
            )
        ).scalar_one()
        staff_id = conn.execute(
            text(
                """
                INSERT INTO "user" (name, email, password, role, is_verified)
                VALUES ('Staff One', 'st1@test.com', 'hash2', 'STAFF', true)
                RETURNING id
                """
            )
        ).scalar_one()
        admin_id = conn.execute(
            text(
                """
                INSERT INTO "user" (name, email, password, role, is_verified)
                VALUES ('Admin One', 'ad1@test.com', 'hash3', 'ADMIN', true)
                RETURNING id
                """
            )
        ).scalar_one()

        conn.execute(
            text("INSERT INTO staff (user_id, name, total_jobs) VALUES (:uid, 'Staff One', 1)"),
            {"uid": staff_id},
        )
        conn.execute(
            text("INSERT INTO admin (user_id, name) VALUES (:uid, 'Admin One')"),
            {"uid": admin_id},
        )
        issue_id = conn.execute(
            text(
                """
                INSERT INTO issue (title, description, category, priority, status, user_id, assigned_employee_id, assigned_role)
                VALUES ('Broken fan', 'Room 101', 'ELECTRICITY', 'HIGH', 'OPEN', :student_id, :staff_id, 'STAFF')
                RETURNING id
                """
            ),
            {"student_id": student_id, "staff_id": staff_id},
        ).scalar_one()
        conn.execute(
            text("INSERT INTO comments (issue_id, user_id, content) VALUES (:iid, :uid, 'Checking')"),
            {"iid": issue_id, "uid": student_id},
        )
        conn.execute(
            text("INSERT INTO votes (user_id, issue_id) VALUES (:uid, :iid)"),
            {"uid": student_id, "iid": issue_id},
        )
        conn.execute(
            text("INSERT INTO audit_log (issue_id, user_id, action) VALUES (:iid, :uid, 'CREATED')"),
            {"iid": issue_id, "uid": student_id},
        )

        for table in APP_TABLES:
            count = conn.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one()
            assert count > 0, f"Expected seeded rows in {table}"

    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")

    with engine.begin() as conn:
        for table in APP_TABLES:
            count = conn.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one()
            assert count == 0, f"Expected 0 rows in {table} after reset"

        next_user_id = conn.execute(
            text(
                """
                INSERT INTO "user" (name, email, password, role, is_verified)
                VALUES ('Fresh User', 'fresh@test.com', 'hash4', 'STUDENT', false)
                RETURNING id
                """
            )
        ).scalar_one()
        assert next_user_id == 1


def test_env_py_respects_alembic_database_url_env_override(isolated_alembic_db, monkeypatch):
    """ALEMBIC_DATABASE_URL env var overrides SQL_URL in alembic/env.py."""
    cfg, engine, test_url_str = isolated_alembic_db
    # Reset ini option back to placeholder so env var override is exercised directly.
    cfg.set_main_option("sqlalchemy.url", "driver://user:pass@localhost/dbname")
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", test_url_str)

    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        assert "alembic_version" in inspect(conn).get_table_names()


def test_env_py_respects_config_attributes_connection(isolated_alembic_db):
    """alembic/env.py uses an externally supplied connection in config.attributes."""
    cfg, engine, _ = isolated_alembic_db
    cfg.set_main_option("sqlalchemy.url", "driver://user:pass@localhost/dbname")

    with engine.connect() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
        conn.commit()
        assert APP_TABLES.issubset(set(inspect(conn).get_table_names()))


def test_stepwise_downgrade_and_reupgrade_through_every_revision(isolated_alembic_db):
    """Every revision supports stepping down and back up cleanly."""
    cfg, engine, _ = isolated_alembic_db
    command.upgrade(cfg, "head")

    command.downgrade(cfg, "cc53c52f7a4a")
    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert {"user", "issue", "staff"}.issubset(tables)
        assert {"admin", "comments", "votes", "audit_log"}.isdisjoint(tables)

    command.downgrade(cfg, "472298a734f9")
    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert "user" in tables
        assert {"issue", "staff"}.isdisjoint(tables)

    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        mc = MigrationContext.configure(conn)
        assert compare_metadata(mc, Base.metadata) == []
