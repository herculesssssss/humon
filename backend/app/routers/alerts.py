from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, get_db
from app.models import (
    AlertEvent,
    AlertRule,
    AlertState,
    Asset,
    Environment,
    MaintenanceWindow,
    NotificationChannel,
    User,
    utcnow,
)
from app.services.wecom import validate_webhook_url

router = APIRouter(prefix="/api/alerts", tags=["alerts"])


class AlertRuleIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    severity: str = Field("warning", pattern="^(critical|warning|info)$")
    selector: Dict[str, str] = Field(default_factory=dict)
    metric_name: str = Field(..., min_length=1, max_length=128)
    operator: str = Field(">", pattern="^(>|>=|<|<=|==)$")
    threshold: float = Field(..., allow_inf_nan=False)
    for_count: int = Field(2, ge=1, le=20)
    cooldown_seconds: int = Field(300, ge=10, le=86400)
    group_window_seconds: int = Field(20, ge=1, le=600)
    channel_id: Optional[int] = None
    is_enabled: bool = True


class ChannelIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    channel_type: str = Field("wecom", pattern="^(wecom|dingtalk|feishu|webhook)$")
    webhook_url: str = Field(..., min_length=8, max_length=512)
    is_enabled: bool = True


class ChannelUpdateIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    channel_type: str = Field("wecom", pattern="^(wecom|dingtalk|feishu|webhook)$")
    webhook_url: Optional[str] = Field(None, max_length=512)
    is_enabled: bool = True


class MaintenanceWindowIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    selector: Dict[str, str] = Field(default_factory=dict)
    duration_minutes: int = Field(60, ge=5, le=10080)
    reason: str = Field("", max_length=256)


class SilenceRequest(BaseModel):
    minutes: int = Field(60, ge=1, le=10080)


def _serialize_rule(rule: AlertRule) -> Dict[str, Any]:
    return {
        "id": rule.id,
        "name": rule.name,
        "severity": rule.severity,
        "selector": rule.selector,
        "metric_name": rule.metric_name,
        "operator": rule.operator,
        "threshold": rule.threshold,
        "for_count": rule.for_count,
        "cooldown_seconds": rule.cooldown_seconds,
        "group_window_seconds": rule.group_window_seconds,
        "channel_id": rule.channel_id,
        "source": rule.source,
        "is_enabled": rule.is_enabled,
        "updated_at": rule.updated_at.isoformat() + "Z" if rule.updated_at else None,
    }


def _mask_webhook(url: str) -> str:
    for param in ("key=", "access_token="):
        if param in url:
            prefix, secret = url.split(param, 1)
            if len(secret) > 8:
                return f"{prefix}{param}{secret[:4]}****{secret[-4:]}"
    if "/hook/" in url:
        prefix, secret = url.split("/hook/", 1)
        if len(secret) > 8:
            return f"{prefix}/hook/{secret[:4]}****{secret[-4:]}"
    return url


def _serialize_channel(ch: NotificationChannel) -> Dict[str, Any]:
    # 严禁向前端回传明文 webhook_url 密钥，仅返回脱敏预览 webhook_preview
    return {
        "id": ch.id,
        "name": ch.name,
        "channel_type": ch.channel_type,
        "webhook_preview": _mask_webhook(ch.webhook_url),
        "is_enabled": ch.is_enabled,
        "created_at": ch.created_at.isoformat() + "Z" if ch.created_at else None,
    }


@router.get("/active")
def list_active_alerts(
    env: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    states = (
        db.query(AlertState)
        .join(AlertRule, AlertState.rule_id == AlertRule.id)
        .filter(
            AlertState.status.in_(["firing", "pending"]),
            AlertRule.is_enabled.is_(True),
        )
        .order_by(AlertState.updated_at.desc())
        .all()
    )
    if not states:
        return []

    rule_ids = {s.rule_id for s in states}
    asset_ids = {s.asset_id for s in states}
    rule_map = {r.id: r for r in db.query(AlertRule).filter(AlertRule.id.in_(rule_ids)).all()}
    asset_map = {a.id: a for a in db.query(Asset).filter(Asset.id.in_(asset_ids)).all()}
    env_ids = {a.env_id for a in asset_map.values()}
    env_map = (
        {e.id: e.code for e in db.query(Environment).filter(Environment.id.in_(env_ids)).all()}
        if env_ids
        else {}
    )
    now = utcnow()

    items: List[Dict[str, Any]] = []
    for st in states:
        rule = rule_map.get(st.rule_id)
        asset = asset_map.get(st.asset_id)
        if rule is None or asset is None:
            continue
        env_code = env_map.get(asset.env_id, "unknown")
        if env and env != "all" and env_code != env:
            continue
        if severity and severity != "all" and rule.severity != severity:
            continue
        items.append(
            {
                "rule_id": rule.id,
                "rule_name": rule.name,
                "asset_id": asset.id,
                "asset_key": asset.asset_key,
                "asset_name": asset.name,
                "env": env_code,
                "category": asset.category,
                "severity": rule.severity,
                "status": st.status,
                "metric_name": rule.metric_name,
                "operator": rule.operator,
                "threshold": rule.threshold,
                "last_value": st.last_value,
                "consecutive_hits": st.consecutive_hits,
                "for_count": rule.for_count,
                "fired_at": st.fired_at.isoformat() + "Z" if st.fired_at else None,
                "acked_by": st.acked_by,
                "acked_at": st.acked_at.isoformat() + "Z" if st.acked_at else None,
                "silenced_until": st.silenced_until.isoformat() + "Z"
                if st.silenced_until and st.silenced_until > now
                else None,
            }
        )
    return items


@router.get("/events")
def list_alert_events(
    env: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    event_type: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    q = db.query(AlertEvent)
    if env and env != "all":
        q = q.filter(AlertEvent.env_code == env)
    if severity and severity != "all":
        q = q.filter(AlertEvent.severity == severity)
    if event_type and event_type != "all":
        q = q.filter(AlertEvent.event_type == event_type)
    rows = q.order_by(AlertEvent.created_at.desc(), AlertEvent.id.desc()).limit(limit).all()
    return [
        {
            "id": ev.id,
            "rule_id": ev.rule_id,
            "asset_id": ev.asset_id,
            "rule_name": ev.rule_name,
            "asset_name": ev.asset_name,
            "env": ev.env_code,
            "event_type": ev.event_type,
            "severity": ev.severity,
            "metric_name": ev.metric_name,
            "value": ev.value,
            "threshold": ev.threshold,
            "message": ev.message,
            "group_key": ev.group_key,
            "notify_status": ev.notify_status,
            "notify_error": ev.notify_error,
            "created_at": ev.created_at.isoformat() + "Z",
        }
        for ev in rows
    ]


@router.post("/states/{rule_id}/{asset_id}/ack")
def ack_alert_state(
    rule_id: int,
    asset_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    state = (
        db.query(AlertState)
        .filter(AlertState.rule_id == rule_id, AlertState.asset_id == asset_id)
        .first()
    )
    if state is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert state not found")
    now = utcnow()
    state.acked_by = current_user.username
    state.acked_at = now

    rule = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    env = (
        db.query(Environment).filter(Environment.id == asset.env_id).first()
        if asset is not None
        else None
    )
    db.add(
        AlertEvent(
            rule_id=rule_id,
            asset_id=asset_id,
            env_id=asset.env_id if asset else None,
            rule_name=rule.name if rule else "",
            asset_name=asset.name if asset else "",
            env_code=env.code if env else "",
            event_type="acked",
            severity=rule.severity if rule else "info",
            metric_name=rule.metric_name if rule else "",
            value=state.last_value,
            threshold=rule.threshold if rule else None,
            message=f"Acknowledged by {current_user.username}",
            notify_status="skipped",
            created_at=now,
        )
    )
    db.commit()
    return {"status": "acked", "acked_by": current_user.username, "acked_at": now.isoformat() + "Z"}


@router.post("/states/{rule_id}/{asset_id}/silence")
def silence_alert_state(
    rule_id: int,
    asset_id: int,
    payload: SilenceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    state = (
        db.query(AlertState)
        .filter(AlertState.rule_id == rule_id, AlertState.asset_id == asset_id)
        .first()
    )
    if state is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert state not found")
    now = utcnow()
    until = now + dt.timedelta(minutes=payload.minutes)
    state.silenced_until = until

    rule = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    asset = db.query(Asset).filter(Asset.id == asset_id).first()
    env = (
        db.query(Environment).filter(Environment.id == asset.env_id).first()
        if asset is not None
        else None
    )
    db.add(
        AlertEvent(
            rule_id=rule_id,
            asset_id=asset_id,
            env_id=asset.env_id if asset else None,
            rule_name=rule.name if rule else "",
            asset_name=asset.name if asset else "",
            env_code=env.code if env else "",
            event_type="silenced",
            severity=rule.severity if rule else "info",
            metric_name=rule.metric_name if rule else "",
            value=state.last_value,
            threshold=rule.threshold if rule else None,
            message=f"Silenced for {payload.minutes}m by {current_user.username}",
            notify_status="skipped",
            created_at=now,
        )
    )
    db.commit()
    return {"status": "silenced", "silenced_until": until.isoformat() + "Z"}


@router.get("/rules")
def list_rules(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    rules = db.query(AlertRule).order_by(AlertRule.id.desc()).all()
    return [_serialize_rule(r) for r in rules]


@router.post("/rules", status_code=status.HTTP_201_CREATED)
def create_rule(
    payload: AlertRuleIn,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    dup = db.query(AlertRule).filter(AlertRule.name == payload.name).first()
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Rule name already exists")
    if payload.channel_id is not None:
        ch = db.query(NotificationChannel).filter(NotificationChannel.id == payload.channel_id).first()
        if ch is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Notification channel {payload.channel_id} not found",
            )
    rule = AlertRule(
        name=payload.name,
        severity=payload.severity,
        metric_name=payload.metric_name,
        operator=payload.operator,
        threshold=payload.threshold,
        for_count=payload.for_count,
        cooldown_seconds=payload.cooldown_seconds,
        group_window_seconds=payload.group_window_seconds,
        channel_id=payload.channel_id,
        source="ui",
        is_enabled=payload.is_enabled,
    )
    rule.selector = payload.selector
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _serialize_rule(rule)


@router.put("/rules/{rule_id}")
def update_rule(
    rule_id: int,
    payload: AlertRuleIn,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    rule = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    dup = (
        db.query(AlertRule)
        .filter(AlertRule.name == payload.name, AlertRule.id != rule_id)
        .first()
    )
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Rule name already exists")
    if payload.channel_id is not None:
        ch = db.query(NotificationChannel).filter(NotificationChannel.id == payload.channel_id).first()
        if ch is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Notification channel {payload.channel_id} not found",
            )

    rule.name = payload.name
    rule.severity = payload.severity
    rule.selector = payload.selector
    rule.metric_name = payload.metric_name
    rule.operator = payload.operator
    rule.threshold = payload.threshold
    rule.for_count = payload.for_count
    rule.cooldown_seconds = payload.cooldown_seconds
    rule.group_window_seconds = payload.group_window_seconds
    rule.channel_id = payload.channel_id
    rule.is_enabled = payload.is_enabled
    rule.updated_at = utcnow()
    db.commit()
    db.refresh(rule)
    return _serialize_rule(rule)


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: int,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, str]:
    rule = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    db.delete(rule)
    db.commit()
    return {"status": "deleted"}


@router.get("/channels")
def list_channels(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    channels = db.query(NotificationChannel).order_by(NotificationChannel.id.asc()).all()
    return [_serialize_channel(c) for c in channels]


@router.post("/channels", status_code=status.HTTP_201_CREATED)
def create_channel(
    payload: ChannelIn,
    request: Request,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    allow_private = bool(getattr(request.app.state.settings, "allow_private_webhooks", False))
    ok_url, reason = validate_webhook_url(payload.webhook_url, allow_private=allow_private)
    if not ok_url:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
    dup = db.query(NotificationChannel).filter(NotificationChannel.name == payload.name).first()
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Channel name already exists")
    ch = NotificationChannel(
        name=payload.name,
        channel_type=payload.channel_type,
        webhook_url=payload.webhook_url.strip(),
        is_enabled=payload.is_enabled,
    )
    db.add(ch)
    db.commit()
    db.refresh(ch)
    return _serialize_channel(ch)


@router.put("/channels/{channel_id}")
def update_channel(
    channel_id: int,
    payload: ChannelUpdateIn,
    request: Request,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ch = db.query(NotificationChannel).filter(NotificationChannel.id == channel_id).first()
    if ch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    dup = (
        db.query(NotificationChannel)
        .filter(NotificationChannel.name == payload.name, NotificationChannel.id != channel_id)
        .first()
    )
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Channel name already exists")
    if payload.webhook_url is not None and payload.webhook_url.strip():
        allow_private = bool(getattr(request.app.state.settings, "allow_private_webhooks", False))
        ok_url, reason = validate_webhook_url(payload.webhook_url, allow_private=allow_private)
        if not ok_url:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)
        ch.webhook_url = payload.webhook_url.strip()
    ch.name = payload.name
    ch.channel_type = payload.channel_type
    ch.is_enabled = payload.is_enabled
    db.commit()
    db.refresh(ch)
    return _serialize_channel(ch)


@router.delete("/channels/{channel_id}")
def delete_channel(
    channel_id: int,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, str]:
    ch = db.query(NotificationChannel).filter(NotificationChannel.id == channel_id).first()
    if ch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    db.delete(ch)
    db.commit()
    return {"status": "deleted"}


@router.post("/channels/{channel_id}/test")
async def test_channel(
    channel_id: int,
    request: Request,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ch = db.query(NotificationChannel).filter(NotificationChannel.id == channel_id).first()
    if ch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Channel not found")
    ok, err = await request.app.state.wecom_notifier.send_test(
        webhook_url=ch.webhook_url,
        channel_name=ch.name,
        public_base_url=request.app.state.settings.public_base_url,
        channel_type=ch.channel_type,
    )
    return {"ok": ok, "error": err}


def _serialize_window(win: MaintenanceWindow, now: dt.datetime) -> Dict[str, Any]:
    active_now = win.is_active and win.starts_at <= now < win.ends_at
    return {
        "id": win.id,
        "name": win.name,
        "selector": win.selector,
        "starts_at": win.starts_at.isoformat() + "Z",
        "ends_at": win.ends_at.isoformat() + "Z",
        "reason": win.reason,
        "created_by": win.created_by,
        "is_active": win.is_active,
        "active_now": active_now,
        "created_at": win.created_at.isoformat() + "Z" if win.created_at else None,
    }


@router.get("/maintenance")
def list_maintenance_windows(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    now = utcnow()
    rows = (
        db.query(MaintenanceWindow)
        .filter(MaintenanceWindow.is_active.is_(True), MaintenanceWindow.ends_at > now)
        .order_by(MaintenanceWindow.ends_at.asc())
        .all()
    )
    return [_serialize_window(w, now) for w in rows]


@router.post("/maintenance", status_code=status.HTTP_201_CREATED)
def create_maintenance_window(
    payload: MaintenanceWindowIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    now = utcnow()
    win = MaintenanceWindow(
        name=payload.name.strip(),
        starts_at=now,
        ends_at=now + dt.timedelta(minutes=payload.duration_minutes),
        reason=payload.reason.strip(),
        created_by=current_user.username,
        is_active=True,
    )
    win.selector = payload.selector
    db.add(win)
    db.commit()
    db.refresh(win)
    return _serialize_window(win, now)


@router.delete("/maintenance/{window_id}")
def delete_maintenance_window(
    window_id: int,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, str]:
    win = db.query(MaintenanceWindow).filter(MaintenanceWindow.id == window_id).first()
    if win is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Maintenance window not found"
        )
    win.is_active = False
    db.commit()
    return {"status": "ended"}
