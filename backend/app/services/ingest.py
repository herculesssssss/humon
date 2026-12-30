from __future__ import annotations

import datetime as dt

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.collectors.mock import derive_asset_status
from app.models import Asset, Environment, utcnow
from app.schemas import IngestPayload, IngestResponse
from app.store.base import MetricRecord, MetricStore


def _get_or_create_env(db: Session, env_code: str) -> Environment:
    env = db.query(Environment).filter(Environment.code == env_code).first()
    if env is not None:
        return env
    try:
        with db.begin_nested():
            env = Environment(
                code=env_code,
                name=env_code.title(),
                region="default",
                sort_order=50,
                is_active=True,
                source="agent",
            )
            db.add(env)
            db.flush()
            return env
    except IntegrityError:
        env = db.query(Environment).filter(Environment.code == env_code).first()
        if env is None:
            raise
        return env


def _normalize_ts(ts: dt.datetime | None) -> dt.datetime:
    if ts is None:
        return utcnow()
    if ts.tzinfo is not None:
        return ts.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return ts


def ingest_agent_payload(
    db: Session, store: MetricStore, payload: IngestPayload
) -> IngestResponse:
    """处理 Go humon-agent 推送：自动注册环境与资产、刷新心跳与状态、批量写入指标。"""
    env = _get_or_create_env(db, payload.env)

    now = utcnow()
    collected_at = _normalize_ts(payload.collected_at)
    timeout_seconds = max(45, payload.interval_seconds * 3)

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
                    agent_version=(payload.agent_version or "").strip(),
                    heartbeat_timeout_seconds=timeout_seconds,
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
        # 避免 Agent 上报静默劫持声明式 config.yaml 的 Pull 资产类型（仅允许覆盖 agent/humon_agent 资产）
        if asset.source != "config" or asset.collector_type == "humon_agent":
            asset.env_id = env.id
            asset.category = payload.category
            asset.asset_type = payload.asset_type
            if payload.name:
                asset.name = payload.name
            if payload.target:
                asset.target = payload.target
            asset.collector_type = "humon_agent"
        if payload.agent_version:
            asset.agent_version = payload.agent_version.strip()
        asset.heartbeat_timeout_seconds = timeout_seconds
        asset.last_seen_at = now
        if payload.labels:
            merged = asset.labels
            merged.update(payload.labels)
            asset.labels = merged

    records = [
        MetricRecord(
            asset_id=asset.id,
            metric_name=m.name,
            value=m.value,
            unit=m.unit,
            collected_at=collected_at,
        )
        for m in payload.metrics
    ]
    val_map = {m.name: m.value for m in payload.metrics}
    if "infra.node.up" not in val_map and payload.category == "infra":
        records.append(
            MetricRecord(
                asset_id=asset.id,
                metric_name="infra.node.up",
                value=1.0,
                unit="",
                collected_at=collected_at,
            )
        )
        val_map["infra.node.up"] = 1.0

    asset.status = derive_asset_status(asset.category, val_map)
    written = store.write_batch(db, records)
    db.commit()

    return IngestResponse(
        status="accepted",
        asset_id=asset.id,
        asset_key=asset.asset_key,
        accepted_metrics=written,
    )
