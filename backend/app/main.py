from __future__ import annotations

import asyncio
import datetime as dt
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
import yaml

from app.auth import get_current_user, get_db, hash_password
from app.collectors.mock import MockCollector
from app.collectors.mysql import MySQLCollector, MySQLExporterCollector
from app.collectors.node_exporter import NodeExporterCollector
from app.collectors.probe import ProbeCollector, SpringActuatorCollector
from app.collectors.redis_collector import RedisCollector
from app.config import Settings, load_yaml_config
from app.db import Base, create_db_engine, create_session_factory
from app.models import AlertRule, User, utcnow
from app.routers import alerts as alerts_router
from app.routers import auth as auth_router
from app.routers import dashboard as dashboard_router
from app.routers import ingest as ingest_router
from app.services.alert_engine import AlertEngine
from app.services.config_sync import sync_declarative_config
from app.services.logs import prune_logs_older_than
from app.services.watchdog import check_agent_heartbeats
from app.services.wecom import WeComNotifier
from app.store.sqlite_store import SQLiteMetricStore

logger = logging.getLogger("humon")

DEFAULT_DEMO_RULES: List[Dict[str, Any]] = [
    {
        "name": "High CPU Usage (Prod)",
        "severity": "critical",
        "selector": {"env": "prod", "category": "infra"},
        "metric_name": "infra.cpu.usage_pct",
        "operator": ">",
        "threshold": 85.0,
        "for_count": 2,
        "cooldown_seconds": 300,
    },
    {
        "name": "High Memory Usage (Prod)",
        "severity": "warning",
        "selector": {"env": "prod", "category": "infra"},
        "metric_name": "infra.mem.usage_pct",
        "operator": ">",
        "threshold": 85.0,
        "for_count": 2,
        "cooldown_seconds": 300,
    },
    {
        "name": "Node Offline",
        "severity": "critical",
        "selector": {"category": "infra"},
        "metric_name": "infra.node.up",
        "operator": "==",
        "threshold": 0.0,
        "for_count": 1,
        "cooldown_seconds": 300,
    },
    {
        "name": "High HTTP Error Rate (Prod)",
        "severity": "critical",
        "selector": {"env": "prod", "category": "service"},
        "metric_name": "http.error.rate_pct",
        "operator": ">",
        "threshold": 5.0,
        "for_count": 2,
        "cooldown_seconds": 300,
    },
]


def ensure_default_rules(db: Session) -> None:
    if db.query(AlertRule).count() > 0:
        return
    for item in DEFAULT_DEMO_RULES:
        rule = AlertRule(
            name=item["name"],
            severity=item["severity"],
            metric_name=item["metric_name"],
            operator=item["operator"],
            threshold=item["threshold"],
            for_count=item["for_count"],
            cooldown_seconds=item["cooldown_seconds"],
            source="config",
            is_enabled=True,
        )
        rule.selector = item["selector"]
        db.add(rule)
    db.commit()


def ensure_admin_user(db: Session, settings: Settings) -> Optional[str]:
    """确保初始管理员存在；若未设置密码，则生成一次性随机密码并打印到日志。"""
    existing = db.query(User).filter(User.username == settings.admin_username).first()
    if existing is not None:
        return None

    generated_password: Optional[str] = None
    password = settings.admin_password
    if not password:
        generated_password = secrets.token_urlsafe(12)
        password = generated_password
        logger.warning(
            "[Humon] HUMON_ADMIN_PASSWORD not set. Generated initial password for '%s': %s",
            settings.admin_username,
            generated_password,
        )

    db.add(
        User(
            username=settings.admin_username,
            password_hash=hash_password(password),
            display_name="Admin",
        )
    )
    db.commit()
    return generated_password


def create_app(
    settings: Optional[Settings] = None,
    enable_scheduler: bool = True,
    wecom_notifier: Optional[WeComNotifier] = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    yaml_data = load_yaml_config(cfg.config_path)

    collector_cfg = yaml_data.get("collector") if isinstance(yaml_data, dict) else None
    if isinstance(collector_cfg, dict):
        if "mode" in collector_cfg and not cfg.collector_mode:
            cfg.collector_mode = str(collector_cfg["mode"]).lower()

    engine = create_db_engine(cfg.database_url)
    Base.metadata.create_all(bind=engine)
    session_factory = create_session_factory(engine)
    metric_store = SQLiteMetricStore()
    mock_collector = MockCollector()
    node_exporter_collector = NodeExporterCollector()
    mysql_collector = MySQLCollector.from_yaml(yaml_data)
    mysqld_exporter_collector = MySQLExporterCollector.from_yaml(yaml_data)
    redis_collector = RedisCollector.from_yaml(yaml_data)
    probe_collector = ProbeCollector.from_yaml(yaml_data)
    spring_actuator_collector = SpringActuatorCollector.from_yaml(yaml_data)
    notifier = wecom_notifier or WeComNotifier()
    alert_engine = AlertEngine(
        notifier=notifier,
        public_base_url=cfg.public_base_url,
        default_group_window_seconds=cfg.group_window_seconds,
    )

    with session_factory() as db:
        generated_pwd = ensure_admin_user(db, cfg)
        sync_declarative_config(db, yaml_data)
        if cfg.collector_mode in ("mock", "hybrid"):
            ensure_default_rules(db)
            mock_collector.seed_history(db, metric_store, minutes=30)
            mock_collector.collect_once(db, metric_store)
            alert_engine.evaluate(db, metric_store)

    async def _background_loop() -> None:
        prune_ticks = 0
        while True:
            try:
                await asyncio.sleep(cfg.collect_interval_seconds)
                with session_factory() as db:
                    if cfg.collector_mode in ("mock", "hybrid"):
                        mock_collector.collect_once(db, metric_store)
                    if cfg.collector_mode in ("real", "hybrid"):
                        await node_exporter_collector.collect_once(db, metric_store)
                        await mysql_collector.collect_once(db, metric_store)
                        await mysqld_exporter_collector.collect_once(db, metric_store)
                        await redis_collector.collect_once(db, metric_store)
                        await probe_collector.collect_once(db, metric_store)
                        await spring_actuator_collector.collect_once(db, metric_store)
                    check_agent_heartbeats(db, metric_store)
                    alert_engine.evaluate(db, metric_store)
                    await alert_engine.flush_due_batches(db)
                    prune_ticks += 1
                    if prune_ticks >= 40:
                        prune_ticks = 0
                        cutoff = utcnow() - dt.timedelta(days=cfg.retention_days)
                        metric_store.prune_older_than(db, cutoff)
                        prune_logs_older_than(db, cutoff)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("[Humon] Background loop error: %s", exc)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(_background_loop()) if enable_scheduler else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            engine.dispose()

    app = FastAPI(
        title=f"{cfg.app_name} API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.generated_admin_password = generated_pwd
    app.state.metric_store = metric_store
    app.state.mock_collector = mock_collector
    app.state.node_exporter_collector = node_exporter_collector
    app.state.mysql_collector = mysql_collector
    app.state.mysqld_exporter_collector = mysqld_exporter_collector
    app.state.redis_collector = redis_collector
    app.state.probe_collector = probe_collector
    app.state.spring_actuator_collector = spring_actuator_collector
    app.state.wecom_notifier = notifier
    app.state.alert_engine = alert_engine

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", tags=["system"])
    def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "app": cfg.app_name,
            "collector_mode": cfg.collector_mode,
        }

    @app.post("/api/system/reload", tags=["system"])
    def reload_config(
        _user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> Dict[str, Any]:
        """在线校验并热重载 config.yaml，无需重启服务端即可同步新目标与规则。"""
        try:
            fresh_yaml = load_yaml_config(cfg.config_path)
        except yaml.YAMLError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid YAML syntax: {exc}",
            )
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to read config: {exc}",
            )

        stats = sync_declarative_config(db, fresh_yaml)
        mysql_collector.reload_from_yaml(fresh_yaml)
        mysqld_exporter_collector.reload_from_yaml(fresh_yaml)
        redis_collector.reload_from_yaml(fresh_yaml)
        probe_collector.reload_from_yaml(fresh_yaml)
        spring_actuator_collector.reload_from_yaml(fresh_yaml)
        return {
            "status": "reloaded",
            "config_path": cfg.config_path,
            "stats": stats,
        }

    app.include_router(auth_router.router)
    app.include_router(ingest_router.router)
    app.include_router(dashboard_router.router)
    app.include_router(alerts_router.router)

    # 生产容器模式下支持托管构建后的静态前端 SPA
    if cfg.static_dir and Path(cfg.static_dir).is_dir():
        static_path = Path(cfg.static_dir)
        assets_dir = static_path / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            candidate = static_path / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(static_path / "index.html"))

    return app


app = create_app()
