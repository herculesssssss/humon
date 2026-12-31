from __future__ import annotations

import asyncio
import datetime as dt
import logging
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session
import yaml

from app.auth import get_current_user, get_db, hash_password
from app.collectors.mock import MockCollector, derive_asset_status, set_status_thresholds
from app.collectors.mysql import MySQLCollector, MySQLExporterCollector
from app.collectors.node_exporter import NodeExporterCollector
from app.collectors.probe import ProbeCollector, SpringActuatorCollector
from app.collectors.redis_collector import RedisCollector
from app.config import Settings, load_yaml_config
from app.db import Base, create_db_engine, create_session_factory, run_sqlite_maintenance
from app.migrations import run_schema_migrations
from app.models import AlertEvent, AlertRule, Asset, AssetLatestMetric, MaintenanceWindow, User, utcnow
from app.routers import alerts as alerts_router
from app.routers import auth as auth_router
from app.routers import dashboard as dashboard_router
from app.routers import ingest as ingest_router
from app.services.agent_tasks import AgentTaskBroker
from app.services.alert_engine import AlertEngine
from app.services.config_sync import sync_declarative_config
from app.services.logs import prune_logs_older_than
from app.services.watchdog import check_agent_heartbeats
from app.services.wecom import WeComNotifier
from app.store.sqlite_store import SQLiteMetricStore, backfill_latest_metrics_if_empty
from app.store.victoriametrics_store import VictoriaMetricsStore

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
        "name": "Service Down (Prod)",
        "severity": "critical",
        "selector": {"env": "prod", "category": "service"},
        "metric_name": "http.up",
        "operator": "==",
        "threshold": 0.0,
        "for_count": 2,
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
    metric_store_override: Optional[Any] = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    yaml_data = load_yaml_config(cfg.config_path)
    cfg.apply_yaml_overrides(yaml_data)
    set_status_thresholds(cfg.status_thresholds)

    def _recompute_infra_statuses(db: Session) -> None:
        infra_assets = db.query(Asset).filter(Asset.category == "infra", Asset.status != "down").all()
        if not infra_assets:
            return
        ids = [a.id for a in infra_assets]
        snaps = (
            db.query(AssetLatestMetric)
            .filter(AssetLatestMetric.asset_id.in_(ids))
            .all()
        )
        by_asset: Dict[int, Dict[str, float]] = {}
        for row in snaps:
            by_asset.setdefault(row.asset_id, {})[row.metric_name] = row.value
        changed = False
        for asset in infra_assets:
            vals = by_asset.get(asset.id)
            if not vals:
                continue
            new_status = derive_asset_status("infra", vals, cfg.status_thresholds)
            if asset.status != new_status:
                asset.status = new_status
                changed = True
        if changed:
            db.commit()

    engine = create_db_engine(cfg.database_url)
    Base.metadata.create_all(bind=engine)
    run_schema_migrations(engine)
    session_factory = create_session_factory(engine)
    if metric_store_override is not None:
        metric_store: Any = metric_store_override
    elif cfg.metric_store == "victoriametrics":
        metric_store = VictoriaMetricsStore(base_url=cfg.vm_url)
    else:
        metric_store = SQLiteMetricStore()
    mock_collector = MockCollector()
    node_exporter_collector = NodeExporterCollector()
    mysql_collector = MySQLCollector.from_yaml(yaml_data)
    mysqld_exporter_collector = MySQLExporterCollector.from_yaml(yaml_data)
    redis_collector = RedisCollector.from_yaml(yaml_data)
    probe_collector = ProbeCollector.from_yaml(yaml_data)
    spring_actuator_collector = SpringActuatorCollector.from_yaml(yaml_data)
    notifier = wecom_notifier or WeComNotifier(
        timezone_name=cfg.timezone,
        allow_private_webhooks=cfg.allow_private_webhooks,
    )
    if cfg.jwt_secret_ephemeral:
        logger.warning(
            "[Humon] HUMON_JWT_SECRET not set; using ephemeral per-process secret (set a fixed 32+ char secret in production)."
        )
    alert_engine = AlertEngine(
        notifier=notifier,
        public_base_url=cfg.public_base_url,
        default_group_window_seconds=cfg.group_window_seconds,
    )
    reload_lock = threading.Lock()
    started_at = utcnow()
    scheduler_state: Dict[str, Any] = {
        "enabled": enable_scheduler,
        "started_at": started_at,
        "last_tick_at": started_at,
        "last_error": "",
    }

    with session_factory() as db:
        generated_pwd = ensure_admin_user(db, cfg)
        backfill_latest_metrics_if_empty(db)
        sync_declarative_config(db, yaml_data)
        _recompute_infra_statuses(db)
        if cfg.collector_mode in ("mock", "hybrid"):
            ensure_default_rules(db)
            mock_collector.seed_history(db, metric_store, minutes=30)
            mock_collector.collect_once(db, metric_store)
            alert_engine.evaluate(db, metric_store)

    def _run_prune_and_maintenance() -> None:
        cutoff = utcnow() - dt.timedelta(days=cfg.retention_days)
        audit_cutoff = utcnow() - dt.timedelta(days=max(30, cfg.retention_days))
        with session_factory() as prune_db:
            metric_store.prune_older_than(prune_db, cutoff)
            prune_logs_older_than(prune_db, cutoff)
            # 清理超期告警审计记录与已结束的失活维护窗口，防 SQLite 长期只增不减
            prune_db.query(AlertEvent).filter(AlertEvent.created_at < audit_cutoff).delete(
                synchronize_session=False
            )
            prune_db.query(MaintenanceWindow).filter(
                MaintenanceWindow.ends_at < audit_cutoff
            ).delete(synchronize_session=False)
            prune_db.commit()
        run_sqlite_maintenance(engine)

    async def _safe_step(step_name: str, coro) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            scheduler_state["last_error"] = f"{step_name}: {str(exc)[:240]}"
            logger.exception("[Humon] Background step '%s' failed: %s", step_name, exc)

    async def _background_loop() -> None:
        prune_ticks = 0
        while True:
            try:
                await asyncio.sleep(cfg.collect_interval_seconds)
                with session_factory() as db:
                    if cfg.collector_mode in ("mock", "hybrid"):
                        try:
                            await asyncio.to_thread(mock_collector.collect_once, db, metric_store)
                        except Exception as exc:
                            logger.exception("[Humon] mock collector failed: %s", exc)
                    if cfg.collector_mode in ("real", "hybrid"):
                        await _safe_step("node_exporter", node_exporter_collector.collect_once(db, metric_store))
                        await _safe_step("mysql", mysql_collector.collect_once(db, metric_store))
                        await _safe_step("mysqld_exporter", mysqld_exporter_collector.collect_once(db, metric_store))
                        await _safe_step("redis", redis_collector.collect_once(db, metric_store))
                        await _safe_step("probe", probe_collector.collect_once(db, metric_store))
                        await _safe_step("spring_actuator", spring_actuator_collector.collect_once(db, metric_store))
                    try:
                        check_agent_heartbeats(db, metric_store)
                    except Exception as exc:
                        logger.exception("[Humon] watchdog failed: %s", exc)
                    try:
                        alert_engine.evaluate(db, metric_store)
                        await alert_engine.flush_due_batches(db)
                    except Exception as exc:
                        logger.exception("[Humon] alert engine failed: %s", exc)

                prune_ticks += 1
                if prune_ticks >= 40:
                    try:
                        await asyncio.to_thread(_run_prune_and_maintenance)
                        prune_ticks = 0
                    except Exception as exc:
                        logger.exception("[Humon] periodic prune/maintenance failed: %s", exc)

                scheduler_state["last_tick_at"] = utcnow()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                scheduler_state["last_error"] = str(exc)[:300]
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
            if hasattr(metric_store, "close"):
                metric_store.close()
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
    app.state.scheduler_state = scheduler_state
    app.state.agent_task_broker = AgentTaskBroker()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", tags=["system"])
    def health(response: Response) -> Dict[str, Any]:
        # 1. 数据库探活（真实执行 SELECT 1）
        db_ok = True
        db_error = ""
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception as exc:
            db_ok = False
            db_error = str(exc)[:200]

        # 2. 时序存储探活（SQLite / VictoriaMetrics）
        store_health = (
            metric_store.health_check()
            if hasattr(metric_store, "health_check")
            else {"backend": cfg.metric_store, "ok": True}
        )

        # 3. 后台采集循环心跳检查（防协程假死静默失明）
        now = utcnow()
        last_tick: dt.datetime = scheduler_state["last_tick_at"]
        stale_threshold = max(60, cfg.collect_interval_seconds * 4)
        tick_age_s = max(0.0, (now - last_tick).total_seconds())
        scheduler_ok = (not scheduler_state["enabled"]) or (tick_age_s <= stale_threshold)

        overall_status = "ok"
        if not db_ok or not scheduler_ok:
            overall_status = "unhealthy"
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        elif not store_health.get("ok", True):
            overall_status = "degraded"

        return {
            "status": overall_status,
            "app": cfg.app_name,
            "collector_mode": cfg.collector_mode,
            "timezone": cfg.timezone,
            "status_thresholds": cfg.status_thresholds.to_dict(),
            "db": {"ok": db_ok, **({"error": db_error} if db_error else {})},
            "metric_store": store_health,
            "scheduler": {
                "enabled": scheduler_state["enabled"],
                "ok": scheduler_ok,
                "last_tick_age_s": round(tick_age_s, 1),
                "stale_threshold_s": stale_threshold,
                **({"last_error": scheduler_state["last_error"]} if scheduler_state["last_error"] else {}),
            },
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

        with reload_lock:
            try:
                cfg.apply_yaml_overrides(fresh_yaml)
                set_status_thresholds(cfg.status_thresholds)
                if hasattr(notifier, "set_timezone"):
                    notifier.set_timezone(cfg.timezone)
                if hasattr(alert_engine, "set_default_group_window"):
                    alert_engine.set_default_group_window(cfg.group_window_seconds)
                stats = sync_declarative_config(db, fresh_yaml)
                _recompute_infra_statuses(db)
                mysql_collector.reload_from_yaml(fresh_yaml)
                mysqld_exporter_collector.reload_from_yaml(fresh_yaml)
                redis_collector.reload_from_yaml(fresh_yaml)
                probe_collector.reload_from_yaml(fresh_yaml)
                spring_actuator_collector.reload_from_yaml(fresh_yaml)
            except (ValueError, TypeError, KeyError) as exc:
                db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid config values: {exc}",
                )
        logger.info("[Humon] Config hot-reloaded by user=%s stats=%s", _user.username, stats)
        return {
            "status": "reloaded",
            "config_path": cfg.config_path,
            "stats": stats,
            "status_thresholds": cfg.status_thresholds.to_dict(),
        }

    app.include_router(auth_router.router)
    app.include_router(ingest_router.router)
    app.include_router(dashboard_router.router)
    app.include_router(alerts_router.router)

    # 生产容器模式下支持托管构建后的静态前端 SPA（严格防路径穿越且不吞掉 /api/* 404）
    if cfg.static_dir and Path(cfg.static_dir).is_dir():
        static_path = Path(cfg.static_dir).resolve()
        assets_dir = static_path / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            clean = full_path.lstrip("/")
            if clean == "api" or clean.startswith("api/"):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
            if clean:
                candidate = (static_path / clean).resolve()
                try:
                    candidate.relative_to(static_path)
                except ValueError:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
                if candidate.is_file():
                    return FileResponse(str(candidate))
            return FileResponse(str(static_path / "index.html"))

    return app


app = create_app()
