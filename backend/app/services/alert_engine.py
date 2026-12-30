from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.models import (
    AlertEvent,
    AlertRule,
    AlertState,
    Asset,
    Environment,
    MaintenanceWindow,
    NotificationChannel,
    utcnow,
)
from app.services.wecom import AlertNotificationItem, WeComNotifier, format_wecom_markdown
from app.store.base import MetricStore

logger = logging.getLogger("humon.alerts")


def compare_threshold(value: float, operator: str, threshold: float) -> bool:
    if operator == ">":
        return value > threshold
    if operator == ">=":
        return value >= threshold
    if operator == "<":
        return value < threshold
    if operator == "<=":
        return value <= threshold
    if operator == "==":
        return abs(value - threshold) < 1e-9
    return False


def asset_effective_labels(asset: Asset, env_code: str) -> Dict[str, str]:
    """合并资产自定义标签与内置维度标签，供 Label Selector 统一匹配。"""
    labels = dict(asset.labels)
    labels.update(
        {
            "env": env_code,
            "category": asset.category,
            "asset_type": asset.asset_type,
            "asset_key": asset.asset_key,
            "collector_type": asset.collector_type,
        }
    )
    return labels


def matches_selector(effective_labels: Dict[str, str], selector: Dict[str, str]) -> bool:
    for k, v in selector.items():
        if effective_labels.get(k) != v:
            return False
    return True


@dataclass
class _PendingBatch:
    channel_id: Optional[int]
    group_key: str
    flush_after: dt.datetime
    items: List[AlertNotificationItem] = field(default_factory=list)


class AlertEngine:
    """精简版 Alertmanager 引擎：Label Selector、防抖、冷却、静默、恢复与短窗口分组合并。"""

    def __init__(
        self,
        notifier: WeComNotifier,
        public_base_url: str,
        default_group_window_seconds: int = 20,
    ) -> None:
        self._notifier = notifier
        self._public_base_url = public_base_url
        self._default_group_window = max(1, default_group_window_seconds)
        self._batches: Dict[str, _PendingBatch] = {}

    def set_default_group_window(self, seconds: int) -> None:
        self._default_group_window = max(1, int(seconds))

    def _enqueue(
        self,
        channel_id: Optional[int],
        item: AlertNotificationItem,
        group_window_seconds: int,
        now: dt.datetime,
    ) -> str:
        group_key = f"{channel_id or 0}:{item.env_code}:{item.event_type}"
        batch = self._batches.get(group_key)
        if batch is None:
            window = max(1, group_window_seconds or self._default_group_window)
            batch = _PendingBatch(
                channel_id=channel_id,
                group_key=group_key,
                flush_after=now + dt.timedelta(seconds=window),
            )
            self._batches[group_key] = batch
        batch.items.append(item)
        return group_key

    def evaluate(
        self, db: Session, store: MetricStore, now: Optional[dt.datetime] = None
    ) -> Dict[str, int]:
        """按所有启用规则评估最新指标，推进状态机并入队待推送事件。"""
        current = now or utcnow()
        rules = db.query(AlertRule).filter(AlertRule.is_enabled.is_(True)).all()
        assets = db.query(Asset).all()
        existing_states: Dict[Tuple[int, int], AlertState] = {
            (st.rule_id, st.asset_id): st for st in db.query(AlertState).all()
        }
        if not rules or not assets:
            cleaned = False
            for st in existing_states.values():
                if st.status in ("firing", "pending"):
                    st.status = "ok"
                    st.consecutive_hits = 0
                    st.acked_by = None
                    st.acked_at = None
                    st.updated_at = current
                    cleaned = True
            if cleaned:
                db.commit()
            return {"evaluated": 0, "fired": 0, "resolved": 0}

        env_map = {e.id: e.code for e in db.query(Environment).all()}
        latest_map = store.query_latest_by_assets(db, [a.id for a in assets])
        default_channel = (
            db.query(NotificationChannel)
            .filter(NotificationChannel.is_enabled.is_(True))
            .order_by(NotificationChannel.id.asc())
            .first()
        )
        active_windows = (
            db.query(MaintenanceWindow)
            .filter(
                MaintenanceWindow.is_active.is_(True),
                MaintenanceWindow.starts_at <= current,
                MaintenanceWindow.ends_at > current,
            )
            .all()
        )

        stats = {"evaluated": 0, "fired": 0, "resolved": 0}
        active_pairs: Set[Tuple[int, int]] = set()
        for rule in rules:
            selector = rule.selector
            for asset in assets:
                env_code = env_map.get(asset.env_id, "unknown")
                eff_labels = asset_effective_labels(asset, env_code)
                if not matches_selector(eff_labels, selector):
                    continue

                asset_metrics = latest_map.get(asset.id, {})
                metric_entry = asset_metrics.get(rule.metric_name)
                if metric_entry is None:
                    continue

                active_pairs.add((rule.id, asset.id))
                stats["evaluated"] += 1
                val = float(metric_entry["value"])
                hit = compare_threshold(val, rule.operator, rule.threshold)

                state = existing_states.get((rule.id, asset.id))
                if state is None:
                    state = AlertState(
                        rule_id=rule.id,
                        asset_id=asset.id,
                        status="ok",
                        consecutive_hits=0,
                    )
                    db.add(state)
                    db.flush()
                    existing_states[(rule.id, asset.id)] = state

                state.last_value = val
                state.updated_at = current

                matched_window = next(
                    (w for w in active_windows if matches_selector(eff_labels, w.selector)),
                    None,
                )
                silenced = (
                    state.silenced_until is not None and state.silenced_until > current
                ) or matched_window is not None
                suppress_reason = (
                    f"maintenance: {matched_window.name}"
                    if matched_window is not None
                    else ("silenced" if silenced else "")
                )
                target_channel_id = rule.channel_id or (
                    default_channel.id if default_channel is not None else None
                )

                if hit:
                    state.consecutive_hits = int(state.consecutive_hits or 0) + 1
                    if state.status in ("ok", "pending"):
                        if state.consecutive_hits >= max(1, rule.for_count):
                            state.status = "firing"
                            state.fired_at = current
                            stats["fired"] += 1
                            should_notify = not silenced
                            notify_status = "pending" if (should_notify and target_channel_id) else "skipped"
                            ev = AlertEvent(
                                rule_id=rule.id,
                                asset_id=asset.id,
                                env_id=asset.env_id,
                                rule_name=rule.name,
                                asset_name=asset.name,
                                env_code=env_code,
                                event_type="firing",
                                severity=rule.severity,
                                metric_name=rule.metric_name,
                                value=val,
                                threshold=rule.threshold,
                                message=f"{rule.metric_name} = {val:.2f} ({rule.operator} {rule.threshold})",
                                notify_status=notify_status,
                                notify_error=suppress_reason,
                                created_at=current,
                            )
                            db.add(ev)
                            db.flush()
                            if should_notify and target_channel_id:
                                state.last_notified_at = current
                                ev.group_key = self._enqueue(
                                    channel_id=target_channel_id,
                                    item=AlertNotificationItem(
                                        event_id=ev.id,
                                        event_type="firing",
                                        severity=rule.severity,
                                        env_code=env_code,
                                        asset_id=asset.id,
                                        asset_name=asset.name,
                                        asset_target=asset.target,
                                        rule_name=rule.name,
                                        metric_name=rule.metric_name,
                                        operator=rule.operator,
                                        value=val,
                                        threshold=rule.threshold,
                                        labels=asset.labels,
                                        occurred_at=current,
                                    ),
                                    group_window_seconds=rule.group_window_seconds,
                                    now=current,
                                )
                        else:
                            state.status = "pending"
                    elif state.status == "firing":
                        # 冷却期检查：仅当未静默且已过冷却时间才再次入队提醒
                        last_sent = state.last_notified_at or state.fired_at or current
                        elapsed = (current - last_sent).total_seconds()
                        if not silenced and elapsed >= max(10, rule.cooldown_seconds):
                            notify_status = "pending" if target_channel_id else "skipped"
                            ev = AlertEvent(
                                rule_id=rule.id,
                                asset_id=asset.id,
                                env_id=asset.env_id,
                                rule_name=rule.name,
                                asset_name=asset.name,
                                env_code=env_code,
                                event_type="firing",
                                severity=rule.severity,
                                metric_name=rule.metric_name,
                                value=val,
                                threshold=rule.threshold,
                                message=f"[Repeat] {rule.metric_name} = {val:.2f} ({rule.operator} {rule.threshold})",
                                notify_status=notify_status,
                                created_at=current,
                            )
                            db.add(ev)
                            db.flush()
                            if target_channel_id:
                                state.last_notified_at = current
                                ev.group_key = self._enqueue(
                                    channel_id=target_channel_id,
                                    item=AlertNotificationItem(
                                        event_id=ev.id,
                                        event_type="firing",
                                        severity=rule.severity,
                                        env_code=env_code,
                                        asset_id=asset.id,
                                        asset_name=asset.name,
                                        asset_target=asset.target,
                                        rule_name=rule.name,
                                        metric_name=rule.metric_name,
                                        operator=rule.operator,
                                        value=val,
                                        threshold=rule.threshold,
                                        labels=asset.labels,
                                        occurred_at=current,
                                    ),
                                    group_window_seconds=rule.group_window_seconds,
                                    now=current,
                                )
                else:
                    prev_status = state.status
                    state.consecutive_hits = 0
                    state.status = "ok"
                    if prev_status == "firing":
                        stats["resolved"] += 1
                        state.fired_at = None
                        state.acked_by = None
                        state.acked_at = None
                        should_notify = not silenced
                        notify_status = "pending" if (should_notify and target_channel_id) else "skipped"
                        ev = AlertEvent(
                            rule_id=rule.id,
                            asset_id=asset.id,
                            env_id=asset.env_id,
                            rule_name=rule.name,
                            asset_name=asset.name,
                            env_code=env_code,
                            event_type="resolved",
                            severity=rule.severity,
                            metric_name=rule.metric_name,
                            value=val,
                            threshold=rule.threshold,
                            message=f"Resolved: {rule.metric_name} = {val:.2f}",
                            notify_status=notify_status,
                            notify_error=suppress_reason,
                            created_at=current,
                        )
                        db.add(ev)
                        db.flush()
                        if should_notify and target_channel_id:
                            ev.group_key = self._enqueue(
                                channel_id=target_channel_id,
                                item=AlertNotificationItem(
                                    event_id=ev.id,
                                    event_type="resolved",
                                    severity=rule.severity,
                                    env_code=env_code,
                                    asset_id=asset.id,
                                    asset_name=asset.name,
                                    asset_target=asset.target,
                                    rule_name=rule.name,
                                    metric_name=rule.metric_name,
                                    operator=rule.operator,
                                    value=val,
                                    threshold=rule.threshold,
                                    labels=asset.labels,
                                    occurred_at=current,
                                ),
                                group_window_seconds=rule.group_window_seconds,
                                now=current,
                            )

        # 清理已禁用规则或已不再匹配 selector 的僵尸告警状态（防 Ghost Alerts 长期滞留）
        for pair, st in existing_states.items():
            if pair not in active_pairs and st.status in ("firing", "pending"):
                st.status = "ok"
                st.consecutive_hits = 0
                st.acked_by = None
                st.acked_at = None
                st.updated_at = current

        db.commit()
        if stats["fired"] or stats["resolved"]:
            logger.info(
                "[Humon] Alert evaluation complete: evaluated=%d fired=%d resolved=%d",
                stats["evaluated"],
                stats["fired"],
                stats["resolved"],
            )
        return stats

    async def flush_due_batches(
        self, db: Session, now: Optional[dt.datetime] = None, force: bool = False
    ) -> int:
        """刷出已到分组合并窗口的批次，合并推送至企业微信并更新审计记录。"""
        current = now or utcnow()
        due_keys = [
            key
            for key, batch in self._batches.items()
            if force or batch.flush_after <= current
        ]
        sent_batches = 0
        for key in due_keys:
            batch = self._batches.pop(key, None)
            if batch is None or not batch.items:
                continue

            channel = (
                db.query(NotificationChannel)
                .filter(
                    NotificationChannel.id == batch.channel_id,
                    NotificationChannel.is_enabled.is_(True),
                )
                .first()
                if batch.channel_id
                else None
            )
            event_ids = [item.event_id for item in batch.items]
            events = db.query(AlertEvent).filter(AlertEvent.id.in_(event_ids)).all()

            if channel is None:
                for ev in events:
                    ev.notify_status = "skipped"
                    ev.notify_error = "No active notification channel"
                continue

            if hasattr(self._notifier, "send_alert"):
                ok, err = await self._notifier.send_alert(
                    channel.channel_type,
                    channel.webhook_url,
                    batch.items,
                    self._public_base_url,
                )
            else:
                markdown = format_wecom_markdown(batch.items, self._public_base_url)
                ok, err = await self._notifier.send_markdown(channel.webhook_url, markdown)
            for ev in events:
                ev.notify_status = "sent" if ok else "failed"
                ev.notify_error = err
            if ok:
                sent_batches += 1

        if due_keys:
            db.commit()
        return sent_batches
