from __future__ import annotations

import datetime as dt
import json
from typing import Any, Dict

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.db import Base


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    password_hash = Column(String(256), nullable=False)
    display_name = Column(String(128), nullable=False, default="Administrator")
    token_version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class Environment(Base):
    __tablename__ = "environments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(128), nullable=False)
    region = Column(String(64), nullable=False, default="default")
    sort_order = Column(Integer, nullable=False, default=100)
    is_active = Column(Boolean, nullable=False, default=True)
    source = Column(String(32), nullable=False, default="config")

    assets = relationship("Asset", back_populates="environment")


class Asset(Base):
    __tablename__ = "assets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_key = Column(String(128), unique=True, nullable=False, index=True)
    env_id = Column(Integer, ForeignKey("environments.id"), nullable=False, index=True)
    category = Column(String(32), nullable=False, index=True)  # infra | db | service
    asset_type = Column(String(32), nullable=False, default="host")
    name = Column(String(128), nullable=False)
    target = Column(String(256), nullable=False, default="")
    labels_json = Column(Text, nullable=False, default="{}")
    collector_type = Column(
        String(32), nullable=False, default="mock"
    )  # mock | humon_agent | node_exporter | mysql | mysqld_exporter
    agent_version = Column(String(32), nullable=False, default="")
    heartbeat_timeout_seconds = Column(Integer, nullable=False, default=60)
    status = Column(String(32), nullable=False, default="healthy")  # healthy | warning | critical | down
    source = Column(String(32), nullable=False, default="config")  # config | agent | ui
    last_seen_at = Column(DateTime, nullable=True, default=utcnow)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    environment = relationship("Environment", back_populates="assets")

    @property
    def labels(self) -> Dict[str, str]:
        try:
            parsed = json.loads(self.labels_json or "{}")
            return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}
        except ValueError:
            return {}

    @labels.setter
    def labels(self, value: Dict[str, Any]) -> None:
        clean = {str(k): str(v) for k, v in (value or {}).items()}
        self.labels_json = json.dumps(clean, ensure_ascii=False, sort_keys=True)


class MetricSample(Base):
    __tablename__ = "metric_samples"

    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_id = Column(Integer, ForeignKey("assets.id", ondelete="CASCADE"), nullable=False)
    metric_name = Column(String(128), nullable=False)
    value = Column(Float, nullable=False)
    unit = Column(String(32), nullable=False, default="")
    collected_at = Column(DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        Index("idx_metric_asset_name_time", "asset_id", "metric_name", "collected_at"),
        Index("idx_metric_collected_at", "collected_at"),
    )


class AssetLatestMetric(Base):
    """单资产每指标最新值快照表，供首页列表与告警引擎 O(1) 毫秒级读取。"""

    __tablename__ = "asset_latest_metrics"

    asset_id = Column(Integer, ForeignKey("assets.id", ondelete="CASCADE"), primary_key=True)
    metric_name = Column(String(128), primary_key=True)
    value = Column(Float, nullable=False)
    unit = Column(String(32), nullable=False, default="")
    collected_at = Column(DateTime, nullable=False, default=utcnow)


class LogEntry(Base):
    __tablename__ = "log_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_id = Column(Integer, ForeignKey("assets.id", ondelete="CASCADE"), nullable=False)
    source = Column(String(128), nullable=False, default="")
    level = Column(String(16), nullable=False, default="INFO")  # ERROR | WARN | INFO | DEBUG
    logger_name = Column(String(128), nullable=False, default="")
    message = Column(Text, nullable=False, default="")
    stack_trace = Column(Text, nullable=False, default="")
    logged_at = Column(DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        Index("idx_log_asset_time", "asset_id", "logged_at"),
        Index("idx_log_asset_level_time", "asset_id", "level", "logged_at"),
        Index("idx_log_logged_at", "logged_at"),
    )


class NotificationChannel(Base):
    __tablename__ = "notification_channels"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(128), nullable=False, unique=True)
    channel_type = Column(String(32), nullable=False, default="wecom")
    webhook_url = Column(String(512), nullable=False)
    is_enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)


class AlertRule(Base):
    __tablename__ = "alert_rules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(128), nullable=False, unique=True)
    severity = Column(String(32), nullable=False, default="warning")  # critical | warning | info
    selector_json = Column(Text, nullable=False, default="{}")
    metric_name = Column(String(128), nullable=False)
    operator = Column(String(8), nullable=False, default=">")  # > >= < <= ==
    threshold = Column(Float, nullable=False)
    for_count = Column(Integer, nullable=False, default=2)
    cooldown_seconds = Column(Integer, nullable=False, default=300)
    group_window_seconds = Column(Integer, nullable=False, default=20)
    channel_id = Column(Integer, ForeignKey("notification_channels.id", ondelete="SET NULL"), nullable=True)
    source = Column(String(32), nullable=False, default="ui")  # config | ui
    is_enabled = Column(Boolean, nullable=False, default=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    @property
    def selector(self) -> Dict[str, str]:
        try:
            parsed = json.loads(self.selector_json or "{}")
            return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}
        except ValueError:
            return {}

    @selector.setter
    def selector(self, value: Dict[str, Any]) -> None:
        clean = {str(k): str(v) for k, v in (value or {}).items() if str(v).strip() != ""}
        self.selector_json = json.dumps(clean, ensure_ascii=False, sort_keys=True)


class AlertState(Base):
    __tablename__ = "alert_states"

    id = Column(Integer, primary_key=True, autoincrement=True)
    rule_id = Column(Integer, ForeignKey("alert_rules.id", ondelete="CASCADE"), nullable=False)
    asset_id = Column(Integer, ForeignKey("assets.id", ondelete="CASCADE"), nullable=False)
    status = Column(String(32), nullable=False, default="ok")  # ok | pending | firing
    consecutive_hits = Column(Integer, nullable=False, default=0)
    last_value = Column(Float, nullable=True)
    fired_at = Column(DateTime, nullable=True)
    last_notified_at = Column(DateTime, nullable=True)
    silenced_until = Column(DateTime, nullable=True)
    acked_by = Column(String(64), nullable=True)
    acked_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("rule_id", "asset_id", name="uq_alert_state_rule_asset"),
    )


class AlertEvent(Base):
    __tablename__ = "alert_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    rule_id = Column(Integer, ForeignKey("alert_rules.id", ondelete="SET NULL"), nullable=True)
    asset_id = Column(Integer, ForeignKey("assets.id", ondelete="SET NULL"), nullable=True)
    env_id = Column(Integer, ForeignKey("environments.id", ondelete="SET NULL"), nullable=True)
    rule_name = Column(String(128), nullable=False, default="")
    asset_name = Column(String(128), nullable=False, default="")
    env_code = Column(String(64), nullable=False, default="")
    event_type = Column(String(32), nullable=False)  # firing | resolved | acked | silenced
    severity = Column(String(32), nullable=False, default="warning")
    metric_name = Column(String(128), nullable=False, default="")
    value = Column(Float, nullable=True)
    threshold = Column(Float, nullable=True)
    message = Column(Text, nullable=False, default="")
    group_key = Column(String(128), nullable=False, default="")
    notify_status = Column(String(32), nullable=False, default="skipped")  # sent | failed | skipped | pending
    notify_error = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)


class MaintenanceWindow(Base):
    __tablename__ = "maintenance_windows"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(128), nullable=False)
    selector_json = Column(Text, nullable=False, default="{}")
    starts_at = Column(DateTime, nullable=False, default=utcnow)
    ends_at = Column(DateTime, nullable=False, index=True)
    reason = Column(String(256), nullable=False, default="")
    created_by = Column(String(64), nullable=False, default="admin")
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    @property
    def selector(self) -> Dict[str, str]:
        try:
            parsed = json.loads(self.selector_json or "{}")
            return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}
        except ValueError:
            return {}

    @selector.setter
    def selector(self, value: Dict[str, Any]) -> None:
        clean = {str(k): str(v) for k, v in (value or {}).items() if str(v).strip() != ""}
        self.selector_json = json.dumps(clean, ensure_ascii=False, sort_keys=True)
