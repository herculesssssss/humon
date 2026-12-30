from __future__ import annotations

from typing import Any, Dict, List, Set
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy.orm import Session

from app.models import AlertRule, Asset, Environment, NotificationChannel, utcnow


def sanitize_asset_target(raw_target: str, item: Dict[str, Any]) -> str:
    """脱敏目标地址，确保数据库与前端展示永远不落盘账号密码。"""
    target = (raw_target or "").strip()
    if not target:
        mysql_cfg = item.get("mysql")
        if isinstance(mysql_cfg, dict) and mysql_cfg.get("host"):
            host = str(mysql_cfg["host"]).strip()
            port = int(mysql_cfg.get("port", 3306))
            return f"{host}:{port}"
        redis_cfg = item.get("redis")
        if isinstance(redis_cfg, dict) and redis_cfg.get("host"):
            host = str(redis_cfg["host"]).strip()
            port = int(redis_cfg.get("port", 6379))
            return f"{host}:{port}"
        return ""

    if "://" in target:
        parsed = urlsplit(target)
        host = parsed.hostname or ""
        if parsed.scheme in ("mysql", "mysql+pymysql"):
            port = parsed.port or 3306
            return f"{host}:{port}" if host else ""
        if parsed.scheme in ("redis", "rediss"):
            port = parsed.port or 6379
            return f"{host}:{port}" if host else ""
        if parsed.username or parsed.password:
            netloc = f"{host}:{parsed.port}" if parsed.port else host
            return urlunsplit((parsed.scheme, netloc, parsed.path, parsed.query, ""))
    return target

DEFAULT_ENVIRONMENTS: List[Dict[str, Any]] = [
    {"code": "prod", "name": "Production", "region": "region-a", "sort_order": 1},
    {"code": "staging", "name": "Staging", "region": "region-a", "sort_order": 2},
    {"code": "dev", "name": "Development", "region": "region-b", "sort_order": 3},
]


def ensure_default_environments(db: Session) -> None:
    """在没有声明式环境配置时，初始化默认中性演示环境。"""
    existing = db.query(Environment).count()
    if existing > 0:
        return
    for item in DEFAULT_ENVIRONMENTS:
        db.add(
            Environment(
                code=item["code"],
                name=item["name"],
                region=item["region"],
                sort_order=item["sort_order"],
                is_active=True,
                source="config",
            )
        )
    db.commit()


def sync_declarative_config(db: Session, yaml_data: Dict[str, Any]) -> Dict[str, int]:
    """将 config.yaml 幂等同步到数据库，只增改删 source='config' 的条目。"""
    stats = {"environments": 0, "assets": 0, "rules": 0, "channels": 0}
    if not yaml_data:
        ensure_default_environments(db)
        return stats

    envs_cfg = yaml_data.get("environments") or DEFAULT_ENVIRONMENTS
    env_map: Dict[str, Environment] = {}
    for idx, env_item in enumerate(envs_cfg, start=1):
        code = str(env_item.get("code", "")).strip()
        if not code:
            continue
        env_obj = db.query(Environment).filter(Environment.code == code).first()
        if env_obj is None:
            env_obj = Environment(
                code=code,
                name=str(env_item.get("name") or code),
                region=str(env_item.get("region") or "default"),
                sort_order=int(env_item.get("sort_order", idx)),
                is_active=True,
                source="config",
            )
            db.add(env_obj)
            db.flush()
        else:
            env_obj.name = str(env_item.get("name") or env_obj.name)
            env_obj.region = str(env_item.get("region") or env_obj.region)
            env_obj.sort_order = int(env_item.get("sort_order", env_obj.sort_order))
            env_obj.is_active = True
        env_map[code] = env_obj
        stats["environments"] += 1

    # 同步声明式资产：仅管理 source='config'，不动 source='ui' 与 source='agent'
    assets_cfg = yaml_data.get("assets")
    if isinstance(assets_cfg, list):
        declared_keys: Set[str] = set()
        for item in assets_cfg:
            asset_key = str(item.get("asset_key", "")).strip()
            env_code = str(item.get("env", "prod")).strip()
            if not asset_key:
                continue
            declared_keys.add(asset_key)

            env_obj = env_map.get(env_code) or db.query(Environment).filter(
                Environment.code == env_code
            ).first()
            if env_obj is None:
                env_obj = Environment(
                    code=env_code, name=env_code.title(), region="default", source="config"
                )
                db.add(env_obj)
                db.flush()
                env_map[env_code] = env_obj

            asset = db.query(Asset).filter(Asset.asset_key == asset_key).first()
            safe_target = sanitize_asset_target(str(item.get("target") or ""), item)
            if asset is None:
                asset = Asset(
                    asset_key=asset_key,
                    env_id=env_obj.id,
                    category=str(item.get("category", "infra")),
                    asset_type=str(item.get("asset_type", "host")),
                    name=str(item.get("name") or asset_key),
                    target=safe_target,
                    collector_type=str(item.get("collector_type") or "node_exporter"),
                    heartbeat_timeout_seconds=int(item.get("heartbeat_timeout_seconds", 60)),
                    status="healthy",
                    source="config",
                    last_seen_at=utcnow(),
                )
                asset.labels = item.get("labels") or {}
                db.add(asset)
            elif asset.source == "config":
                asset.env_id = env_obj.id
                asset.category = str(item.get("category", asset.category))
                asset.asset_type = str(item.get("asset_type", asset.asset_type))
                asset.name = str(item.get("name") or asset.name)
                asset.target = safe_target
                asset.collector_type = str(item.get("collector_type") or asset.collector_type)
                asset.heartbeat_timeout_seconds = int(
                    item.get("heartbeat_timeout_seconds", asset.heartbeat_timeout_seconds)
                )
                asset.labels = item.get("labels") or {}
            stats["assets"] += 1

        # 清理已从 YAML 删除的旧 config 资产（不影响 ui/agent 资产）
        stale_assets = (
            db.query(Asset)
            .filter(Asset.source == "config", Asset.collector_type != "mock")
            .all()
        )
        for stale in stale_assets:
            if stale.asset_key not in declared_keys:
                db.delete(stale)

    # 同步声明式通知渠道（按 name 幂等更新，支持 wecom / dingtalk / feishu / webhook）
    channel_by_name: Dict[str, NotificationChannel] = {
        c.name: c for c in db.query(NotificationChannel).all()
    }
    channels_cfg = yaml_data.get("channels")
    if isinstance(channels_cfg, list):
        for item in channels_cfg:
            if not isinstance(item, dict):
                continue
            ch_name = str(item.get("name", "")).strip()
            webhook = str(item.get("webhook_url", "")).strip()
            ch_type = str(item.get("type") or item.get("channel_type") or "wecom").strip().lower()
            if not ch_name or not webhook or ch_type not in ("wecom", "dingtalk", "feishu", "webhook"):
                continue
            ch = channel_by_name.get(ch_name)
            if ch is None:
                ch = NotificationChannel(
                    name=ch_name,
                    channel_type=ch_type,
                    webhook_url=webhook,
                    is_enabled=bool(item.get("is_enabled", True)),
                )
                db.add(ch)
                db.flush()
                channel_by_name[ch_name] = ch
            else:
                ch.channel_type = ch_type
                ch.webhook_url = webhook
                ch.is_enabled = bool(item.get("is_enabled", ch.is_enabled))
            stats["channels"] += 1

    # 同步声明式告警规则：仅管理 source='config'，保留 UI 创建的规则
    rules_cfg = yaml_data.get("alert_rules")
    if isinstance(rules_cfg, list):
        declared_rule_names: Set[str] = set()
        for item in rules_cfg:
            rule_name = str(item.get("name", "")).strip()
            metric_name = str(item.get("metric_name", "")).strip()
            if not rule_name or not metric_name:
                continue
            declared_rule_names.add(rule_name)

            ch_ref_name = str(item.get("channel") or "").strip()
            linked_channel_id = (
                channel_by_name[ch_ref_name].id if ch_ref_name in channel_by_name else None
            )

            rule = db.query(AlertRule).filter(AlertRule.name == rule_name).first()
            if rule is None:
                rule = AlertRule(
                    name=rule_name,
                    severity=str(item.get("severity", "warning")),
                    metric_name=metric_name,
                    operator=str(item.get("operator", ">")),
                    threshold=float(item.get("threshold", 80)),
                    for_count=max(1, int(item.get("for_count", 2))),
                    cooldown_seconds=max(10, int(item.get("cooldown_seconds", 300))),
                    group_window_seconds=max(1, int(item.get("group_window_seconds", 20))),
                    channel_id=linked_channel_id,
                    source="config",
                    is_enabled=bool(item.get("is_enabled", True)),
                )
                rule.selector = item.get("selector") or {}
                db.add(rule)
            elif rule.source == "config":
                rule.severity = str(item.get("severity", rule.severity))
                rule.metric_name = metric_name
                rule.operator = str(item.get("operator", rule.operator))
                rule.threshold = float(item.get("threshold", rule.threshold))
                rule.for_count = max(1, int(item.get("for_count", rule.for_count)))
                rule.cooldown_seconds = max(
                    10, int(item.get("cooldown_seconds", rule.cooldown_seconds))
                )
                rule.group_window_seconds = max(
                    1, int(item.get("group_window_seconds", rule.group_window_seconds))
                )
                # 支持从 YAML 中清空 channel 绑定
                rule.channel_id = linked_channel_id
                rule.is_enabled = bool(item.get("is_enabled", rule.is_enabled))
                rule.selector = item.get("selector") or {}
            stats["rules"] += 1

        stale_rules = db.query(AlertRule).filter(AlertRule.source == "config").all()
        for stale_rule in stale_rules:
            if stale_rule.name not in declared_rule_names:
                db.delete(stale_rule)

    db.commit()
    return stats
