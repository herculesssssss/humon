from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import yaml


def _split_csv(value: str) -> List[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass
class Settings:
    """服务端运行时配置，支持环境变量与可选 config.yaml 覆盖。"""

    app_name: str = "Humon"
    database_url: str = "sqlite:///./data/humon.db"
    config_path: str = "./config.yaml"
    jwt_secret: str = ""
    jwt_expire_minutes: int = 720
    admin_username: str = "admin"
    admin_password: str = ""
    agent_token: str = ""
    collector_mode: str = "mock"  # mock | real | hybrid
    collect_interval_seconds: int = 15
    retention_days: int = 7
    group_window_seconds: int = 20
    public_base_url: str = "http://localhost:5173"
    cors_origins: List[str] = field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    static_dir: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        jwt_secret = os.getenv("HUMON_JWT_SECRET", "").strip()
        if not jwt_secret:
            # 未显式提供时生成进程级随机密钥，避免硬编码弱密钥
            jwt_secret = secrets.token_urlsafe(32)

        cors_raw = os.getenv(
            "HUMON_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        )
        return cls(
            app_name=os.getenv("HUMON_APP_NAME", "Humon").strip() or "Humon",
            database_url=os.getenv("HUMON_DATABASE_URL", "sqlite:///./data/humon.db").strip(),
            config_path=os.getenv("HUMON_CONFIG_PATH", "./config.yaml").strip(),
            jwt_secret=jwt_secret,
            jwt_expire_minutes=int(os.getenv("HUMON_JWT_EXPIRE_MINUTES", "720")),
            admin_username=os.getenv("HUMON_ADMIN_USERNAME", "admin").strip() or "admin",
            admin_password=os.getenv("HUMON_ADMIN_PASSWORD", "").strip(),
            agent_token=os.getenv("HUMON_AGENT_TOKEN", "").strip(),
            collector_mode=os.getenv("HUMON_COLLECTOR_MODE", "mock").strip().lower(),
            collect_interval_seconds=max(
                5, int(os.getenv("HUMON_COLLECT_INTERVAL_SECONDS", "15"))
            ),
            retention_days=max(1, int(os.getenv("HUMON_RETENTION_DAYS", "7"))),
            group_window_seconds=max(
                1, int(os.getenv("HUMON_GROUP_WINDOW_SECONDS", "20"))
            ),
            public_base_url=os.getenv("HUMON_PUBLIC_BASE_URL", "http://localhost:5173").rstrip(
                "/"
            ),
            cors_origins=_split_csv(cors_raw),
            static_dir=os.getenv("HUMON_STATIC_DIR", "").strip(),
        )


def load_yaml_config(config_path: str) -> Dict[str, Any]:
    """加载声明式 YAML 配置；若目标文件不存在则返回空字典。"""
    if not config_path:
        return {}
    path = Path(config_path)
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}
