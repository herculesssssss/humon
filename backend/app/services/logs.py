from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Asset, Environment, LogEntry, utcnow
from app.schemas import LogIngestPayload, LogIngestResponse

_MAX_MESSAGE_LEN = 4000
_MAX_STACK_LEN = 16000


def normalize_log_level(raw: str) -> str:
    val = (raw or "INFO").strip().upper()
    if val in ("ERROR", "ERR", "FATAL", "CRITICAL", "SEVERE"):
        return "ERROR"
    if val in ("WARN", "WARNING"):
        return "WARN"
    if val in ("DEBUG", "TRACE", "FINE", "FINER", "FINEST"):
        return "DEBUG"
    return "INFO"


def _normalize_ts(ts: Optional[dt.datetime]) -> dt.datetime:
    if ts is None:
        return utcnow()
    if ts.tzinfo is not None:
        return ts.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return ts


def prune_asset_logs_ring(db: Session, asset_id: int, max_per_asset: int) -> int:
    """对单个资产执行环形条数上限清理，防止高频日志撑爆 SQLite。"""
    if max_per_asset <= 0:
        return 0
    cutoff_row = (
        db.query(LogEntry.id)
        .filter(LogEntry.asset_id == asset_id)
        .order_by(LogEntry.id.desc())
        .offset(max_per_asset - 1)
        .limit(1)
        .first()
    )
    if cutoff_row is None:
        return 0
    cutoff_id = cutoff_row[0]
    deleted = (
        db.query(LogEntry)
        .filter(LogEntry.asset_id == asset_id, LogEntry.id < cutoff_id)
        .delete(synchronize_session=False)
    )
    return int(deleted or 0)


def prune_logs_older_than(db: Session, cutoff: dt.datetime) -> int:
    deleted = (
        db.query(LogEntry)
        .filter(LogEntry.logged_at < cutoff)
        .delete(synchronize_session=False)
    )
    db.commit()
    return int(deleted or 0)


def ingest_logs_payload(
    db: Session,
    payload: LogIngestPayload,
    max_logs_per_asset: int = 5000,
) -> LogIngestResponse:
    """接收 humon-agent 批量推送的应用服务日志，自动注册服务资产并执行环形上限保护。"""
    env = db.query(Environment).filter(Environment.code == payload.env).first()
    if env is None:
        try:
            with db.begin_nested():
                env = Environment(
                    code=payload.env,
                    name=payload.env.title(),
                    region="default",
                    sort_order=50,
                    is_active=True,
                    source="agent",
                )
                db.add(env)
                db.flush()
        except IntegrityError:
            env = db.query(Environment).filter(Environment.code == payload.env).first()
            if env is None:
                raise

    now = utcnow()
    asset = db.query(Asset).filter(Asset.asset_key == payload.asset_key).first()
    if asset is None:
        try:
            with db.begin_nested():
                asset = Asset(
                    asset_key=payload.asset_key,
                    env_id=env.id,
                    category=payload.category,
                    asset_type=payload.asset_type,
                    name=payload.name or payload.asset_key,
                    target=payload.target,
                    collector_type="humon_agent",
                    heartbeat_timeout_seconds=120,
                    status="healthy",
                    source="agent",
                    last_seen_at=now,
                )
                asset.labels = payload.labels
                db.add(asset)
                db.flush()
        except IntegrityError:
            asset = db.query(Asset).filter(Asset.asset_key == payload.asset_key).first()
            if asset is None:
                raise
    else:
        asset.last_seen_at = now
        if payload.labels:
            merged = asset.labels
            merged.update(payload.labels)
            asset.labels = merged

    objs: List[LogEntry] = []
    for item in payload.entries:
        msg = item.message.strip()
        if not msg:
            continue
        objs.append(
            LogEntry(
                asset_id=asset.id,
                source=item.source[:128],
                level=normalize_log_level(item.level),
                logger_name=item.logger[:128],
                message=msg[:_MAX_MESSAGE_LEN],
                stack_trace=(item.stack_trace or "")[:_MAX_STACK_LEN],
                logged_at=_normalize_ts(item.timestamp),
            )
        )

    if objs:
        db.add_all(objs)
        db.flush()
        prune_asset_logs_ring(db, asset.id, max_logs_per_asset)

    db.commit()
    return LogIngestResponse(
        status="accepted",
        asset_id=asset.id,
        asset_key=asset.asset_key,
        accepted_logs=len(objs),
    )


def query_asset_logs(
    db: Session,
    asset: Asset,
    level: Optional[str] = None,
    q_text: Optional[str] = None,
    since: Optional[dt.datetime] = None,
    limit: int = 200,
) -> Dict[str, Any]:
    """查询指定资产的日志条目及时间窗口内各级别统计。"""
    base_q = db.query(LogEntry).filter(LogEntry.asset_id == asset.id)
    if since is not None:
        base_q = base_q.filter(LogEntry.logged_at >= since)

    counts = {"ERROR": 0, "WARN": 0, "INFO": 0, "DEBUG": 0}
    level_rows = (
        base_q.with_entities(LogEntry.level, func.count(LogEntry.id))
        .group_by(LogEntry.level)
        .all()
    )
    for lv, cnt in level_rows:
        if lv in counts:
            counts[lv] = int(cnt)

    filtered_q = base_q
    if level and level.strip().lower() != "all":
        filtered_q = filtered_q.filter(LogEntry.level == normalize_log_level(level))

    needle = (q_text or "").strip()
    if needle:
        escaped = needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        filtered_q = filtered_q.filter(
            or_(
                LogEntry.message.ilike(pattern, escape="\\"),
                LogEntry.stack_trace.ilike(pattern, escape="\\"),
                LogEntry.logger_name.ilike(pattern, escape="\\"),
                LogEntry.source.ilike(pattern, escape="\\"),
            )
        )

    total = filtered_q.count()
    rows = (
        filtered_q.order_by(LogEntry.logged_at.desc(), LogEntry.id.desc())
        .limit(max(1, min(500, limit)))
        .all()
    )

    return {
        "asset_id": asset.id,
        "asset_key": asset.asset_key,
        "total": total,
        "counts": counts,
        "entries": [
            {
                "id": r.id,
                "logged_at": r.logged_at.isoformat() + "Z",
                "level": r.level,
                "logger": r.logger_name,
                "source": r.source,
                "message": r.message,
                "stack_trace": r.stack_trace,
                "stack_lines": len(r.stack_trace.splitlines()) if r.stack_trace else 0,
            }
            for r in rows
        ],
    }
