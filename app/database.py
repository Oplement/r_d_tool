from __future__ import annotations

import os
from pathlib import Path
from typing import AsyncGenerator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "rd_workbench.db"


def get_database_url() -> str:
    env_url = os.getenv("RD_DATABASE_URL")
    if env_url:
        return env_url
    DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite+aiosqlite:///{DEFAULT_DB_PATH}"


class Base(DeclarativeBase):
    pass


engine = create_async_engine(
    get_database_url(),
    echo=False,
    future=True,
)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


def run_sync_migrations(sync_conn) -> None:
    """Idempotent lightweight schema upgrade for existing local SQLite files."""
    migrations = {
        "app_settings": [
            ("default_exchange_rate_kzt", "ALTER TABLE app_settings ADD COLUMN default_exchange_rate_kzt FLOAT NOT NULL DEFAULT 500.0"),
        ],
        "studies": [
            ("discount_rate_pct", "ALTER TABLE studies ADD COLUMN discount_rate_pct FLOAT NOT NULL DEFAULT 14.0"),
            ("exchange_rate_kzt", "ALTER TABLE studies ADD COLUMN exchange_rate_kzt FLOAT NOT NULL DEFAULT 500.0"),
            ("methodology", "ALTER TABLE studies ADD COLUMN methodology VARCHAR(32) NOT NULL DEFAULT 'gost_kz'"),
            ("baseline_variant_id", "ALTER TABLE studies ADD COLUMN baseline_variant_id INTEGER"),
            ("topic_code", "ALTER TABLE studies ADD COLUMN topic_code VARCHAR(120) NOT NULL DEFAULT ''"),
            ("udk_code", "ALTER TABLE studies ADD COLUMN udk_code VARCHAR(120) NOT NULL DEFAULT ''"),
            ("org_name", "ALTER TABLE studies ADD COLUMN org_name VARCHAR(255) NOT NULL DEFAULT ''"),
            ("approver_info", "ALTER TABLE studies ADD COLUMN approver_info VARCHAR(255) NOT NULL DEFAULT ''"),
            ("funding_source", "ALTER TABLE studies ADD COLUMN funding_source VARCHAR(32) NOT NULL DEFAULT 'own'"),
            ("cit_rate_pct", "ALTER TABLE studies ADD COLUMN cit_rate_pct FLOAT NOT NULL DEFAULT 20.0"),
            ("vat_rate_pct", "ALTER TABLE studies ADD COLUMN vat_rate_pct FLOAT NOT NULL DEFAULT 16.0"),
            ("vat_recoverable", "ALTER TABLE studies ADD COLUMN vat_recoverable BOOLEAN NOT NULL DEFAULT 1"),
            ("niokr_tax_incentive", "ALTER TABLE studies ADD COLUMN niokr_tax_incentive BOOLEAN NOT NULL DEFAULT 1"),
        ],
        "teo_entries": [
            ("capex_nre", "ALTER TABLE teo_entries ADD COLUMN capex_nre FLOAT NOT NULL DEFAULT 0.0"),
            ("salvage_value", "ALTER TABLE teo_entries ADD COLUMN salvage_value FLOAT NOT NULL DEFAULT 0.0"),
            ("pos_pct", "ALTER TABLE teo_entries ADD COLUMN pos_pct FLOAT NOT NULL DEFAULT 85.0"),
            ("local_content_pct", "ALTER TABLE teo_entries ADD COLUMN local_content_pct FLOAT NOT NULL DEFAULT 0.0"),
        ],
    }
    for table_name, cols in migrations.items():
        res = sync_conn.exec_driver_sql(f"PRAGMA table_info({table_name})")
        existing_cols = {row[1] for row in res.fetchall()}
        if not existing_cols:
            continue
        for col_name, ddl in cols:
            if col_name not in existing_cols:
                sync_conn.exec_driver_sql(ddl)

