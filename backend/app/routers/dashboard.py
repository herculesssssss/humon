from __future__ import annotations

import asyncio
import datetime as dt
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, get_db
from app.models import AlertEvent, AlertRule, AlertState, Asset, Environment, User, utcnow
from app.schemas import LogSearchRequest
from app.services.agent_tasks import (
    AgentBusyError,
    AgentUnavailableError,
    search_mock_logs_fallback,
)
from app.services.logs import query_asset_logs

router = APIRouter(prefix="/api", tags=["dashboard"])

RANGE_SECONDS: Dict[str, int] = {
    "15m": 15 * 60,
    "1h": 60 * 60,
    "6h": 6 * 60 * 60,
    "24h": 24 * 60 * 60,
    "7d": 7 * 24 * 60 * 60,
}


def _parse_label_filter(label_param: Optional[str]) -> Dict[str, str]:
    """解析 'key=val,key2=val2' 格式的标签筛选条件。"""
    if not label_param:
        return {}
    result: Dict[str, str] = {}
    for pair in label_param.split(","):
        if "=" not in pair:
            continue
        k, v = pair.split("=", 1)
        k, v = k.strip(), v.strip()
        if k and v:
            result[k] = v
    return result


def _match_labels(asset_labels: Dict[str, str], required: Dict[str, str]) -> bool:
    for k, v in required.items():
        if asset_labels.get(k) != v:
            return False
    return True


_REPLICATION_METRICS = {
    "db.replication.lag_s",
    "db.replication.io_running",
    "db.replication.sql_running",
}


def _normalize_db_metrics(
    category: str, latest_metrics: Dict[str, Dict[str, object]]
) -> tuple[Dict[str, Dict[str, object]], bool]:
    """区分数据库资产当前是否配置主从，并自动过滤主从解除后残留的过期复制指标。"""
    if category != "db":
        return latest_metrics, False

    up_snap = latest_metrics.get("db.up")
    up_is_alive = up_snap is not None and float(up_snap.get("value", 0)) >= 1.0
    up_ts = str(up_snap.get("collected_at") or "") if up_snap else ""

    cleaned: Dict[str, Dict[str, object]] = {}
    has_replication = False
    for name, snap in latest_metrics.items():
        if name in _REPLICATION_METRICS:
            snap_ts = str(snap.get("collected_at") or "")
            # 若实例在线且最新一轮采样未再上报复制指标，则说明当前未配置主从，忽略历史残留点
            if up_is_alive and up_ts and snap_ts and snap_ts < up_ts:
                continue
            has_replication = True
        cleaned[name] = snap
    return cleaned, has_replication


def _serialize_asset(
    asset: Asset,
    env_code: str,
    latest_metrics: Dict[str, Dict[str, object]],
    active_alerts: int = 0,
) -> Dict[str, Any]:
    metrics_out, has_replication = _normalize_db_metrics(asset.category, latest_metrics)
    return {
        "id": asset.id,
        "asset_key": asset.asset_key,
        "env": env_code,
        "category": asset.category,
        "asset_type": asset.asset_type,
        "name": asset.name,
        "target": asset.target,
        "labels": asset.labels,
        "collector_type": asset.collector_type,
        "agent_version": asset.agent_version or "",
        "source": asset.source,
        "status": asset.status,
        "has_replication": has_replication,
        "heartbeat_timeout_seconds": asset.heartbeat_timeout_seconds,
        "last_seen_at": asset.last_seen_at.isoformat() + "Z" if asset.last_seen_at else None,
        "active_alerts": active_alerts,
        "metrics": metrics_out,
    }


@router.get("/environments")
def list_environments(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    envs = (
        db.query(Environment)
        .filter(Environment.is_active.is_(True))
        .order_by(Environment.sort_order.asc(), Environment.id.asc())
        .all()
    )
    counts: Dict[int, int] = defaultdict(int)
    for asset in db.query(Asset.env_id).all():
        counts[asset[0]] += 1
    return [
        {
            "id": e.id,
            "code": e.code,
            "name": e.name,
            "region": e.region,
            "sort_order": e.sort_order,
            "asset_count": counts.get(e.id, 0),
        }
        for e in envs
    ]


@router.get("/labels")
def list_labels(
    env: Optional[str] = Query(None),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, List[str]]:
    q = db.query(Asset)
    if env and env != "all":
        env_obj = db.query(Environment).filter(Environment.code == env).first()
        if not env_obj:
            return {}
        q = q.filter(Asset.env_id == env_obj.id)
    values_by_key: Dict[str, Set[str]] = defaultdict(set)
    for asset in q.all():
        for k, v in asset.labels.items():
            values_by_key[k].add(v)
    return {k: sorted(vals) for k, vals in sorted(values_by_key.items())}


@router.get("/assets")
def list_assets(
    request: Request,
    env: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    label: Optional[str] = Query(None),
    q_text: Optional[str] = Query(None, alias="q"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    env_map = {e.id: e.code for e in db.query(Environment).all()}
    query = db.query(Asset)
    if env and env != "all":
        env_obj = db.query(Environment).filter(Environment.code == env).first()
        if env_obj is None:
            return []
        query = query.filter(Asset.env_id == env_obj.id)
    if category and category != "all":
        query = query.filter(Asset.category == category)
    if status_filter and status_filter != "all":
        query = query.filter(Asset.status == status_filter)

    assets = query.order_by(Asset.category.asc(), Asset.name.asc()).all()
    label_req = _parse_label_filter(label)
    needle = (q_text or "").strip().lower()

    filtered: List[Asset] = []
    for asset in assets:
        if label_req and not _match_labels(asset.labels, label_req):
            continue
        if needle:
            haystack = " ".join(
                [asset.name, asset.asset_key, asset.target, " ".join(asset.labels.values())]
            ).lower()
            if needle not in haystack:
                continue
        filtered.append(asset)

    asset_ids = [a.id for a in filtered]
    latest_map = request.app.state.metric_store.query_latest_by_assets(db, asset_ids)

    firing_counts: Dict[int, int] = defaultdict(int)
    if asset_ids:
        firing_states = (
            db.query(AlertState.asset_id)
            .join(AlertRule, AlertState.rule_id == AlertRule.id)
            .filter(
                AlertState.asset_id.in_(asset_ids),
                AlertState.status == "firing",
                AlertRule.is_enabled.is_(True),
            )
            .all()
        )
        for row in firing_states:
            firing_counts[row[0]] += 1

    return [
        _serialize_asset(
            asset=a,
            env_code=env_map.get(a.env_id, "unknown"),
            latest_metrics=latest_map.get(a.id, {}),
            active_alerts=firing_counts.get(a.id, 0),
        )
        for a in filtered
    ]


@router.get("/assets/{asset_id}")
def get_asset_detail(
    asset_id: int,
    request: Request,
    time_range: str = Query("1h", alias="range"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    env = db.query(Environment).filter(Environment.id == asset.env_id).first()
    env_code = env.code if env else "unknown"

    seconds = RANGE_SECONDS.get(time_range, 3600)
    end = utcnow()
    start = end - dt.timedelta(seconds=seconds)

    store = request.app.state.metric_store
    latest_map = store.query_latest_by_assets(db, [asset.id])
    series = store.query_series(db, asset.id, start=start, end=end)

    events = (
        db.query(AlertEvent)
        .filter(AlertEvent.asset_id == asset.id)
        .order_by(AlertEvent.created_at.desc())
        .limit(20)
        .all()
    )
    active_count = (
        db.query(AlertState)
        .filter(AlertState.asset_id == asset.id, AlertState.status == "firing")
        .count()
    )

    detail = _serialize_asset(
        asset=asset,
        env_code=env_code,
        latest_metrics=latest_map.get(asset.id, {}),
        active_alerts=active_count,
    )
    if asset.category == "db" and not detail["has_replication"]:
        series = {k: v for k, v in series.items() if k not in _REPLICATION_METRICS}
    diagnostics: Dict[str, str] = {}
    collector_state_map = {
        "mysql": "mysql_collector",
        "mysqld_exporter": "mysqld_exporter_collector",
        "redis": "redis_collector",
        "http_probe": "probe_collector",
        "tcp_probe": "probe_collector",
        "spring_actuator": "spring_actuator_collector",
        "node_exporter": "node_exporter_collector",
    }
    state_attr = collector_state_map.get(asset.collector_type)
    if state_attr and hasattr(request.app.state, state_attr):
        diagnostics = getattr(request.app.state, state_attr).get_diagnostics(asset.asset_key)
    if diagnostics:
        detail["diagnostics"] = diagnostics
    detail["range"] = time_range
    detail["series"] = series
    detail["events"] = [
        {
            "id": ev.id,
            "rule_name": ev.rule_name,
            "event_type": ev.event_type,
            "severity": ev.severity,
            "metric_name": ev.metric_name,
            "value": ev.value,
            "threshold": ev.threshold,
            "message": ev.message,
            "notify_status": ev.notify_status,
            "created_at": ev.created_at.isoformat() + "Z",
        }
        for ev in events
    ]
    return detail


@router.delete("/assets/{asset_id}")
def delete_asset(
    asset_id: int,
    request: Request,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, str]:
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    key = asset.asset_key
    db.delete(asset)
    db.commit()
    # 同步淘汰各采集器内存缓存，避免已删资产长期驻留内存
    for attr in (
        "mysql_collector",
        "mysqld_exporter_collector",
        "redis_collector",
        "probe_collector",
        "spring_actuator_collector",
        "node_exporter_collector",
    ):
        collector = getattr(request.app.state, attr, None)
        if collector is not None and hasattr(collector, "evict_asset"):
            collector.evict_asset(key)
    return {"status": "deleted", "asset_key": key}


@router.get("/assets/{asset_id}/logs")
def get_asset_logs(
    asset_id: int,
    request: Request,
    level: Optional[str] = Query("all"),
    q_text: Optional[str] = Query(None, alias="q"),
    time_range: str = Query("1h", alias="range"),
    limit: int = Query(200, ge=1, le=500),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")
    since: Optional[dt.datetime] = None
    if time_range != "all" and time_range in RANGE_SECONDS:
        since = utcnow() - dt.timedelta(seconds=RANGE_SECONDS[time_range])
    data = query_asset_logs(db, asset=asset, level=level, q_text=q_text, since=since, limit=limit)
    broker = getattr(request.app.state, "agent_task_broker", None)
    data["remote_search_ready"] = bool(broker and broker.is_asset_searchable(asset.asset_key))
    return data


@router.post("/assets/{asset_id}/logs/search")
async def search_asset_full_logs(
    asset_id: int,
    payload: LogSearchRequest,
    request: Request,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """向目标宿主机 humon-agent 下发结构化大日志文件全文检索任务并同步返回匹配结果。"""
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found")

    broker = request.app.state.agent_task_broker
    settings = request.app.state.settings

    if broker.is_asset_searchable(asset.asset_key):
        task_payload = {
            "asset_key": asset.asset_key,
            "date": payload.date,
            "end_date": payload.end_date,
            "start_time": payload.start_time,
            "end_time": payload.end_time,
            "level": payload.level,
            "keyword": payload.keyword.strip(),
            "is_regex": payload.is_regex,
            "case_sensitive": payload.case_sensitive,
            "context_lines": payload.context_lines,
            "limit": payload.limit,
            "max_seconds": payload.max_seconds,
            "order": payload.order,
            "start_offset": payload.start_offset,
            "scan_start_offset": payload.scan_start_offset,
            "scan_end_offset": payload.scan_end_offset,
        }
        try:
            result = await broker.dispatch_and_wait(
                asset_key=asset.asset_key,
                task_type="log_search",
                payload=task_payload,
                timeout_seconds=float(payload.max_seconds + 8),
            )
        except AgentUnavailableError as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
        except AgentBusyError as exc:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="远程日志检索超时，建议缩小时间段或精确关键字后重试",
            ) from exc

        if result.get("error"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(result["error"]),
            )
        result["execution_mode"] = "agent_file"
        return result

    # 演示模式下的模拟服务资产，降级在 SQLite 演示日志上执行同构检索以便本地体验
    if settings.collector_mode in ("mock", "hybrid") and asset.collector_type == "mock":
        return search_mock_logs_fallback(
            db,
            asset,
            date=payload.date,
            end_date=payload.end_date,
            start_time=payload.start_time,
            end_time=payload.end_time,
            level=payload.level,
            keyword=payload.keyword.strip(),
            is_regex=payload.is_regex,
            case_sensitive=payload.case_sensitive,
            context_lines=payload.context_lines,
            limit=payload.limit,
            order=payload.order,
            timezone_name=settings.timezone,
        )

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="该服务所在节点暂未连接支持全文检索的 humon-agent（请升级宿主机 Agent 至 v0.3.0+ 并确认已配置 log 路径）",
    )


@router.get("/overview")
def get_overview(
    request: Request,
    env: Optional[str] = Query(None),
    label: Optional[str] = Query(None),
    time_range: str = Query("1h", alias="range"),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    env_map = {e.id: e.code for e in db.query(Environment).all()}
    query = db.query(Asset)
    if env and env != "all":
        env_obj = db.query(Environment).filter(Environment.code == env).first()
        assets = query.filter(Asset.env_id == env_obj.id).all() if env_obj else []
    else:
        assets = query.all()

    label_req = _parse_label_filter(label)
    if label_req:
        assets = [a for a in assets if _match_labels(a.labels, label_req)]

    asset_ids = [a.id for a in assets]
    store = request.app.state.metric_store
    latest_map = store.query_latest_by_assets(db, asset_ids)

    status_counts = {"healthy": 0, "warning": 0, "critical": 0, "down": 0}
    category_summary: Dict[str, Dict[str, int]] = {
        "infra": {"total": 0, "healthy": 0, "warning": 0, "critical": 0, "down": 0},
        "db": {"total": 0, "healthy": 0, "warning": 0, "critical": 0, "down": 0},
        "service": {"total": 0, "healthy": 0, "warning": 0, "critical": 0, "down": 0},
    }

    cpu_vals: List[float] = []
    mem_vals: List[float] = []
    p95_vals: List[float] = []
    err_vals: List[float] = []

    for a in assets:
        st = a.status if a.status in status_counts else "healthy"
        status_counts[st] += 1
        cat = category_summary.get(a.category)
        if cat is not None:
            cat["total"] += 1
            cat[st] += 1

        m = latest_map.get(a.id, {})
        if "infra.cpu.usage_pct" in m:
            cpu_vals.append(float(m["infra.cpu.usage_pct"]["value"]))
        if "infra.mem.usage_pct" in m:
            mem_vals.append(float(m["infra.mem.usage_pct"]["value"]))
        if "http.latency.p95_ms" in m:
            p95_vals.append(float(m["http.latency.p95_ms"]["value"]))
        if "http.error.rate_pct" in m:
            err_vals.append(float(m["http.error.rate_pct"]["value"]))

    firing_states = (
        db.query(AlertState)
        .join(AlertRule, AlertState.rule_id == AlertRule.id)
        .filter(
            AlertState.asset_id.in_(asset_ids),
            AlertState.status == "firing",
            AlertRule.is_enabled.is_(True),
        )
        .all()
        if asset_ids
        else []
    )
    firing_by_asset: Dict[int, int] = defaultdict(int)
    for st_row in firing_states:
        firing_by_asset[st_row.asset_id] += 1

    # 选一个代表性基础设施节点和一个服务节点返回总览趋势
    seconds = RANGE_SECONDS.get(time_range, 3600)
    end = utcnow()
    start = end - dt.timedelta(seconds=seconds)
    infra_trend: List[Dict[str, Any]] = []
    service_trend: List[Dict[str, Any]] = []

    infra_assets = [a for a in assets if a.category == "infra"]
    if infra_assets:
        s = store.query_series(
            db,
            infra_assets[0].id,
            start=start,
            end=end,
            metric_names=["infra.cpu.usage_pct", "infra.mem.usage_pct"],
            max_points=60,
        )
        cpu_pts = s.get("infra.cpu.usage_pct", [])
        mem_by_ts = {p["ts"]: p["value"] for p in s.get("infra.mem.usage_pct", [])}
        infra_trend = [
            {"ts": p["ts"], "cpu": p["value"], "mem": mem_by_ts.get(p["ts"])} for p in cpu_pts
        ]

    svc_assets = [a for a in assets if a.category == "service"]
    if svc_assets:
        s = store.query_series(
            db,
            svc_assets[0].id,
            start=start,
            end=end,
            metric_names=["http.latency.p95_ms", "http.error.rate_pct"],
            max_points=60,
        )
        p95_pts = s.get("http.latency.p95_ms", [])
        err_by_ts = {p["ts"]: p["value"] for p in s.get("http.error.rate_pct", [])}
        service_trend = [
            {"ts": p["ts"], "p95_ms": p["value"], "error_rate": err_by_ts.get(p["ts"])}
            for p in p95_pts
        ]

    # 优先将异常资产排在前面返回快捷列表
    severity_rank = {"down": 0, "critical": 1, "warning": 2, "healthy": 3}
    sorted_assets = sorted(assets, key=lambda a: (severity_rank.get(a.status, 3), a.name))

    return {
        "range": time_range,
        "total_assets": len(assets),
        "status_counts": status_counts,
        "active_alerts": len(firing_states),
        "avg_cpu_pct": round(sum(cpu_vals) / len(cpu_vals), 1) if cpu_vals else 0.0,
        "avg_mem_pct": round(sum(mem_vals) / len(mem_vals), 1) if mem_vals else 0.0,
        "avg_p95_ms": round(sum(p95_vals) / len(p95_vals), 1) if p95_vals else 0.0,
        "avg_error_rate_pct": round(sum(err_vals) / len(err_vals), 2) if err_vals else 0.0,
        "categories": category_summary,
        "trends": {
            "infra_asset": infra_assets[0].name if infra_assets else None,
            "infra": infra_trend,
            "service_asset": svc_assets[0].name if svc_assets else None,
            "service": service_trend,
        },
        "assets": [
            _serialize_asset(
                asset=a,
                env_code=env_map.get(a.env_id, "unknown"),
                latest_metrics=latest_map.get(a.id, {}),
                active_alerts=firing_by_asset.get(a.id, 0),
            )
            for a in sorted_assets[:12]
        ],
    }


class SimulateAnomalyRequest(BaseModel):
    asset_key: str = Field(..., min_length=1, max_length=128)
    metric_name: str = Field(..., min_length=1, max_length=128)
    value: float = Field(..., allow_inf_nan=False)
    duration_seconds: int = Field(120, ge=10, le=3600)
    clear: bool = False


@router.post("/dev/simulate-anomaly")
async def simulate_anomaly(
    payload: SimulateAnomalyRequest,
    request: Request,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    settings = request.app.state.settings
    if settings.collector_mode not in ("mock", "hybrid"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Anomaly simulation is only available in mock or hybrid collector mode",
        )
    mock_collector = request.app.state.mock_collector
    if payload.clear:
        mock_collector.clear_anomaly(payload.asset_key, payload.metric_name)
        mock_collector.collect_once(db, request.app.state.metric_store)
        eval_stats = request.app.state.alert_engine.evaluate(db, request.app.state.metric_store)
        await request.app.state.alert_engine.flush_due_batches(db, force=True)
        return {
            "status": "cleared",
            "asset_key": payload.asset_key,
            "metric_name": payload.metric_name,
            "alert_eval": eval_stats,
        }

    expires_at = mock_collector.inject_anomaly(
        asset_key=payload.asset_key,
        metric_name=payload.metric_name,
        value=payload.value,
        duration_seconds=payload.duration_seconds,
    )
    mock_collector.collect_once(db, request.app.state.metric_store)
    eval_stats = request.app.state.alert_engine.evaluate(db, request.app.state.metric_store)
    return {
        "status": "injected",
        "asset_key": payload.asset_key,
        "metric_name": payload.metric_name,
        "value": payload.value,
        "expires_at": expires_at.isoformat() + "Z",
        "alert_eval": eval_stats,
    }
