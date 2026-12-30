from __future__ import annotations

import logging
from typing import Callable, List, Tuple

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine

logger = logging.getLogger("humon.migrations")

MigrationFn = Callable[[Connection], None]


def _m001_add_asset_agent_version(conn: Connection) -> None:
    """为老版本 assets 表平滑补充 agent_version 字段。"""
    inspector = inspect(conn)
    if "assets" not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns("assets")}
    if "agent_version" not in cols:
        conn.execute(
            text("ALTER TABLE assets ADD COLUMN agent_version VARCHAR(32) NOT NULL DEFAULT ''")
        )


def _m002_add_user_token_version(conn: Connection) -> None:
    """为 users 表补充 token_version 字段，支持修改密码后立即吊销历史 JWT。"""
    inspector = inspect(conn)
    if "users" not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns("users")}
    if "token_version" not in cols:
        conn.execute(
            text("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1")
        )


MIGRATIONS: List[Tuple[str, MigrationFn]] = [
    ("001_add_asset_agent_version", _m001_add_asset_agent_version),
    ("002_add_user_token_version", _m002_add_user_token_version),
]


def run_schema_migrations(engine: Engine) -> List[str]:
    """幂等执行版本化表结构迁移，确保老版本 humon.db 升级镜像后平滑兼容。"""
    applied_now: List[str] = []
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version VARCHAR(64) PRIMARY KEY,
                    applied_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        rows = conn.execute(text("SELECT version FROM schema_migrations")).fetchall()
        done = {str(r[0]) for r in rows}

        for version, fn in MIGRATIONS:
            if version in done:
                continue
            logger.info("[Humon] Applying schema migration: %s", version)
            fn(conn)
            conn.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:v)"),
                {"v": version},
            )
            applied_now.append(version)

    return applied_now
