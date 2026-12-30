from __future__ import annotations

import datetime as dt

from sqlalchemy.orm import Session

from app.collectors.mock import derive_asset_status
from app.models import Asset, Environment, utcnow
from app.schemas import IngestPayload, IngestResponse
from app.store.base import MetricRecord, MetricStore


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
    env = db.query(Environment).filter(Environment.code == payload.env).first()
    if env is None:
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

    now = utcnow()
    collected_at = _normalize_ts(payload.collected_at)
    timeout_seconds = max(45, payload.interval_seconds * 3)

    asset = db.query(Asset).filter(Asset.asset_key == payload.asset_key).first()
    if asset is None:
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
    else:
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
