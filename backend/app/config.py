from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import yaml

_ENV_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _expand_env_vars(value: Any) -> Any:
    """递归展开 YAML 字符串中的 ${VAR} 与 ${VAR:-default} 环境变量占位符。"""
    if isinstance(value, str):
        def _replace(match: re.Match[str]) -> str:
            var_name = match.group(1)
            default_val = match.group(2)
            env_val = os.getenv(var_name)
            if env_val is not None and env_val != "":
                return env_val
            return default_val if default_val is not None else ""

        return _ENV_VAR_RE.sub(_replace, value)
    if isinstance(value, list):
        return [_expand_env_vars(item) for item in value]
    if isinstance(value, dict):
        return {k: _expand_env_vars(v) for k, v in value.items()}
    return value


def _split_csv(value: str) -> List[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass
class StatusThresholds:
    """页面资产视觉状态阈值（仅影响健康徽标、进度条与参考线，不影响 alert_rules 告警）。"""

    infra_cpu_warning: float = 70.0
    infra_cpu_critical: float = 85.0
    infra_mem_warning: float = 80.0
    infra_mem_critical: float = 90.0
    infra_disk_warning: float = 80.0
    infra_disk_critical: float = 90.0

    @classmethod
    def from_dict(cls, raw: Any) -> "StatusThresholds":
        defaults = cls()
        if not isinstance(raw, dict):
            return defaults

        def _pct(key: str, default: float) -> float:
            if key not in raw or raw[key] is None or raw[key] == "":
                return default
            val = float(raw[key])
            if not (0.0 < val <= 100.0):
                raise ValueError(f"status_thresholds.{key} must be within (0, 100], got {val}")
            return val

        cpu_w = _pct("infra_cpu_warning", defaults.infra_cpu_warning)
        cpu_c = _pct("infra_cpu_critical", defaults.infra_cpu_critical)
        mem_w = _pct("infra_mem_warning", defaults.infra_mem_warning)
        mem_c = _pct("infra_mem_critical", defaults.infra_mem_critical)
        disk_w = _pct("infra_disk_warning", defaults.infra_disk_warning)
        disk_c = _pct("infra_disk_critical", defaults.infra_disk_critical)
        if cpu_w > cpu_c or mem_w > mem_c or disk_w > disk_c:
            raise ValueError("status_thresholds warning value cannot exceed critical value")
        return cls(
            infra_cpu_warning=cpu_w,
            infra_cpu_critical=cpu_c,
            infra_mem_warning=mem_w,
            infra_mem_critical=mem_c,
            infra_disk_warning=disk_w,
            infra_disk_critical=disk_c,
        )

    def to_dict(self) -> Dict[str, float]:
        return {
            "infra_cpu_warning": self.infra_cpu_warning,
            "infra_cpu_critical": self.infra_cpu_critical,
            "infra_mem_warning": self.infra_mem_warning,
            "infra_mem_critical": self.infra_mem_critical,
            "infra_disk_warning": self.infra_disk_warning,
            "infra_disk_critical": self.infra_disk_critical,
        }


@dataclass
class Settings:
    """服务端运行时配置，支持环境变量与可选 config.yaml 覆盖。"""

    app_name: str = "Humon"
    database_url: str = "sqlite:///./data/humon.db"
    metric_store: str = "sqlite"  # sqlite | victoriametrics
    vm_url: str = "http://127.0.0.1:8428"
    config_path: str = "./config.yaml"
    jwt_secret: str = ""
    jwt_expire_minutes: int = 720
    admin_username: str = "admin"
    admin_password: str = ""
    agent_token: str = ""
    collector_mode: str = "mock"  # mock | real | hybrid
    collect_interval_seconds: int = 15
    retention_days: int = 7
    max_logs_per_asset: int = 5000
    group_window_seconds: int = 20
    timezone: str = "Asia/Shanghai"
    trust_proxy: bool = False
    allow_private_webhooks: bool = False
    max_ingest_bytes: int = 2 * 1024 * 1024
    jwt_secret_ephemeral: bool = False
    public_base_url: str = "http://localhost:5173"
    cors_origins: List[str] = field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    static_dir: str = ""
    status_thresholds: StatusThresholds = field(default_factory=StatusThresholds)
    _explicit_env: set[str] = field(default_factory=set, repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        jwt_secret = os.getenv("HUMON_JWT_SECRET", "").strip()
        jwt_ephemeral = False
        if not jwt_secret:
            # 未显式提供时生成进程级随机密钥，避免硬编码弱密钥
            jwt_secret = secrets.token_urlsafe(32)
            jwt_ephemeral = True

        cors_raw = os.getenv(
            "HUMON_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        )
        explicit = {
            key
            for key in (
                "HUMON_COLLECTOR_MODE",
                "HUMON_COLLECT_INTERVAL_SECONDS",
                "HUMON_RETENTION_DAYS",
                "HUMON_MAX_LOGS_PER_ASSET",
                "HUMON_GROUP_WINDOW_SECONDS",
                "HUMON_TIMEZONE",
                "HUMON_METRIC_STORE",
                "HUMON_VM_URL",
            )
            if os.getenv(key, "").strip() != ""
        }
        return cls(
            app_name=os.getenv("HUMON_APP_NAME", "Humon").strip() or "Humon",
            database_url=os.getenv("HUMON_DATABASE_URL", "sqlite:///./data/humon.db").strip(),
            metric_store=os.getenv("HUMON_METRIC_STORE", "sqlite").strip().lower() or "sqlite",
            vm_url=os.getenv("HUMON_VM_URL", "http://127.0.0.1:8428").strip().rstrip("/"),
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
            max_logs_per_asset=max(100, int(os.getenv("HUMON_MAX_LOGS_PER_ASSET", "5000"))),
            group_window_seconds=max(
                1, int(os.getenv("HUMON_GROUP_WINDOW_SECONDS", "20"))
            ),
            timezone=os.getenv("HUMON_TIMEZONE", "Asia/Shanghai").strip() or "Asia/Shanghai",
            trust_proxy=os.getenv("HUMON_TRUST_PROXY", "false").strip().lower()
            in ("1", "true", "yes", "on"),
            allow_private_webhooks=os.getenv("HUMON_ALLOW_PRIVATE_WEBHOOKS", "false")
            .strip()
            .lower()
            in ("1", "true", "yes", "on"),
            max_ingest_bytes=max(
                64 * 1024, int(os.getenv("HUMON_MAX_INGEST_BYTES", str(2 * 1024 * 1024)))
            ),
            jwt_secret_ephemeral=jwt_ephemeral,
            public_base_url=os.getenv("HUMON_PUBLIC_BASE_URL", "http://localhost:5173").rstrip(
                "/"
            ),
            cors_origins=_split_csv(cors_raw),
            static_dir=os.getenv("HUMON_STATIC_DIR", "").strip(),
            _explicit_env=explicit,
        )

    def apply_yaml_overrides(self, yaml_data: Dict[str, Any]) -> None:
        """在未通过环境变量显式指定时，应用 config.yaml 中的 collector / alerting 配置。"""
        if not isinstance(yaml_data, dict):
            return
        collector_cfg = yaml_data.get("collector")
        if isinstance(collector_cfg, dict):
            if "mode" in collector_cfg and "HUMON_COLLECTOR_MODE" not in self._explicit_env:
                mode_val = str(collector_cfg["mode"]).strip().lower()
                if mode_val in ("mock", "real", "hybrid"):
                    self.collector_mode = mode_val
            if (
                "interval_seconds" in collector_cfg
                and "HUMON_COLLECT_INTERVAL_SECONDS" not in self._explicit_env
            ):
                self.collect_interval_seconds = max(5, int(collector_cfg["interval_seconds"]))
            if (
                "retention_days" in collector_cfg
                and "HUMON_RETENTION_DAYS" not in self._explicit_env
            ):
                self.retention_days = max(1, int(collector_cfg["retention_days"]))
            if (
                "max_logs_per_asset" in collector_cfg
                and "HUMON_MAX_LOGS_PER_ASSET" not in self._explicit_env
            ):
                self.max_logs_per_asset = max(100, int(collector_cfg["max_logs_per_asset"]))

        alerting_cfg = yaml_data.get("alerting")
        if isinstance(alerting_cfg, dict):
            if (
                "group_window_seconds" in alerting_cfg
                and "HUMON_GROUP_WINDOW_SECONDS" not in self._explicit_env
            ):
                self.group_window_seconds = max(1, int(alerting_cfg["group_window_seconds"]))
            if "timezone" in alerting_cfg and "HUMON_TIMEZONE" not in self._explicit_env:
                tz_val = str(alerting_cfg["timezone"]).strip()
                if tz_val:
                    self.timezone = tz_val

        storage_cfg = yaml_data.get("storage")
        if isinstance(storage_cfg, dict):
            if "metric_store" in storage_cfg and "HUMON_METRIC_STORE" not in self._explicit_env:
                store_val = str(storage_cfg["metric_store"]).strip().lower()
                if store_val in ("sqlite", "victoriametrics"):
                    self.metric_store = store_val
            if "vm_url" in storage_cfg and "HUMON_VM_URL" not in self._explicit_env:
                vm_val = str(storage_cfg["vm_url"]).strip().rstrip("/")
                if vm_val:
                    self.vm_url = vm_val

        # 未配置时恢复开源默认值（CPU 70/85，内存与磁盘 80/90）
        self.status_thresholds = StatusThresholds.from_dict(yaml_data.get("status_thresholds"))


def load_yaml_config(config_path: str) -> Dict[str, Any]:
    """加载声明式 YAML 配置并展开 ${ENV_VAR}；若目标文件不存在则返回空字典。"""
    if not config_path:
        return {}
    path = Path(config_path)
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        return {}
    return _expand_env_vars(data)
