from __future__ import annotations

import datetime as dt
import ipaddress
import logging
import re
import socket
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

logger = logging.getLogger("humon.notifier")

_SECRET_QUERY_RE = re.compile(
    r"((?:key|access_token|token|secret|password|sign)=)([^&\s'\"]+)",
    re.IGNORECASE,
)
_HOOK_PATH_RE = re.compile(r"(/hook/)([^/?&\s'\"]+)", re.IGNORECASE)


def sanitize_url_secrets(text: str) -> str:
    """脱敏 URL 或异常报文中的密钥参数与 Hook Token，防止泄露到告警审计表与日志。"""
    if not text:
        return ""
    masked = _SECRET_QUERY_RE.sub(
        lambda m: f"{m.group(1)}{m.group(2)[:4]}****" if len(m.group(2)) > 4 else f"{m.group(1)}****",
        text,
    )
    masked = _HOOK_PATH_RE.sub(
        lambda m: f"{m.group(1)}{m.group(2)[:4]}****" if len(m.group(2)) > 4 else f"{m.group(1)}****",
        masked,
    )
    return masked


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, allow_private: bool) -> bool:
    # 云元数据地址 169.254.169.254 / link-local 始终禁止
    if ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
        return True
    if allow_private:
        return False
    return ip_obj.is_loopback or ip_obj.is_private or ip_obj.is_reserved


def validate_webhook_url(url: str, allow_private: bool = False) -> Tuple[bool, str]:
    """校验 Webhook URL 合法性并阻断 SSRF（默认拦截环回、内网及云元数据网段）。"""
    raw = (url or "").strip()
    if not raw:
        return False, "Webhook URL is required"
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        return False, "Webhook URL must use http or https scheme"
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Webhook URL must include a valid hostname"
    if not allow_private and host in ("localhost", "localhost.localdomain", "metadata.google.internal"):
        return False, "Webhook URL targeting loopback/metadata host is blocked"

    # 先判断字面 IP
    try:
        ip_obj = ipaddress.ip_address(host)
        if _is_forbidden_ip(ip_obj, allow_private):
            return False, f"Webhook URL targeting restricted IP ({host}) is blocked"
        return True, ""
    except ValueError:
        pass

    # 若域名可解析，对全部解析结果做 IP 网段校验（离线/DNS 不可达时放行给外发层处理）
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        for info in infos:
            addr_str = info[4][0]
            try:
                ip_obj = ipaddress.ip_address(addr_str)
            except ValueError:
                continue
            if _is_forbidden_ip(ip_obj, allow_private):
                return False, f"Webhook host '{host}' resolves to restricted IP ({addr_str})"
    except OSError:
        pass

    return True, ""


def _resolve_tz(timezone_name: str) -> dt.tzinfo:
    name = (timezone_name or "Asia/Shanghai").strip()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        if name.lower() in ("asia/shanghai", "asia/chongqing", "cst", "utc+8", "+08:00"):
            return dt.timezone(dt.timedelta(hours=8), name="CST")
        return dt.timezone.utc


def format_alert_time(ts: dt.datetime, timezone_name: str = "Asia/Shanghai") -> str:
    """将内部 UTC 时间格式化为面向运维值班的本地时区时间（默认 Asia/Shanghai）。"""
    aware_utc = ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)
    local_dt = aware_utc.astimezone(_resolve_tz(timezone_name))
    tz_label = local_dt.tzname() or timezone_name
    return f"{local_dt.strftime('%Y-%m-%d %H:%M:%S')} {tz_label}"


@dataclass
class AlertNotificationItem:
    event_id: int
    event_type: str  # firing | resolved
    severity: str
    env_code: str
    asset_id: int
    asset_name: str
    asset_target: str
    rule_name: str
    metric_name: str
    operator: str
    value: float
    threshold: float
    labels: Dict[str, str]
    occurred_at: dt.datetime


def _severity_badge(severity: str) -> str:
    mapping = {
        "critical": '<font color="warning">CRITICAL</font>',
        "warning": '<font color="comment">WARNING</font>',
        "info": '<font color="info">INFO</font>',
    }
    return mapping.get(severity.lower(), severity.upper())


def format_wecom_markdown(
    items: List[AlertNotificationItem],
    public_base_url: str,
    timezone_name: str = "Asia/Shanghai",
) -> str:
    """将单条或多条合并事件格式化为企业微信 Markdown 卡片。"""
    base = public_base_url.rstrip("/")
    first = items[0]
    is_resolved = first.event_type == "resolved"
    title_prefix = "✅ [恢复]" if is_resolved else "🚨 [告警]"

    if len(items) == 1:
        labels_str = ", ".join(f"`{k}={v}`" for k, v in sorted(first.labels.items())) or "-"
        ts_str = format_alert_time(first.occurred_at, timezone_name)
        return (
            f"### {title_prefix} Humon · {first.rule_name}\n"
            f"> **级别**：{_severity_badge(first.severity)}  |  **环境**：`{first.env_code}`\n"
            f"> **资产**：{first.asset_name} (`{first.asset_target or '-'}`)\n"
            f"> **指标**：`{first.metric_name}` 当前值 **{first.value:.2f}** (阈值 `{first.operator} {first.threshold}`)\n"
            f"> **标签**：{labels_str}\n"
            f"> **时间**：{ts_str}\n"
            f"> [查看 Humon 监控面板]({base}/?tab=alerts&asset={first.asset_id})"
        )

    crit_cnt = sum(1 for i in items if i.severity == "critical")
    warn_cnt = sum(1 for i in items if i.severity == "warning")
    lines = [
        f"### {title_prefix} Humon 合并通知（共 {len(items)} 条 · 环境 `{first.env_code}`）",
        f"> 级别汇总：Critical **{crit_cnt}** · Warning **{warn_cnt}**",
        "",
    ]
    for item in items[:8]:
        lines.append(
            f"- **{item.asset_name}** · {item.rule_name}: `{item.metric_name}` = **{item.value:.2f}** (`{item.operator} {item.threshold}`)"
        )
    if len(items) > 8:
        lines.append(f"- ... 其余 {len(items) - 8} 条请前往面板查看")
    lines.append(f"\n> [前往 Humon 告警中心排查]({base}/?tab=alerts)")
    return "\n".join(lines)


def format_plain_markdown(
    items: List[AlertNotificationItem],
    public_base_url: str,
    timezone_name: str = "Asia/Shanghai",
) -> Tuple[str, str]:
    """生成适用于钉钉 / 飞书的标题与纯 Markdown 文本（不含企微专属 font 标签）。"""
    base = public_base_url.rstrip("/")
    first = items[0]
    is_resolved = first.event_type == "resolved"
    prefix = "✅ [恢复]" if is_resolved else "🚨 [告警]"

    if len(items) == 1:
        title = f"{prefix} Humon · {first.rule_name}"
        labels_str = ", ".join(f"{k}={v}" for k, v in sorted(first.labels.items())) or "-"
        ts_str = format_alert_time(first.occurred_at, timezone_name)
        body = (
            f"### {title}\n"
            f"- **级别**：{first.severity.upper()} | **环境**：{first.env_code}\n"
            f"- **资产**：{first.asset_name} ({first.asset_target or '-'})\n"
            f"- **指标**：{first.metric_name} = **{first.value:.2f}** (阈值 `{first.operator} {first.threshold}`)\n"
            f"- **标签**：{labels_str}\n"
            f"- **时间**：{ts_str}\n"
            f"- [查看 Humon 监控面板]({base}/?tab=alerts&asset={first.asset_id})"
        )
        return title, body

    title = f"{prefix} Humon 合并通知（{len(items)} 条 · {first.env_code}）"
    crit_cnt = sum(1 for i in items if i.severity == "critical")
    warn_cnt = sum(1 for i in items if i.severity == "warning")
    lines = [
        f"### {title}",
        f"- 级别汇总：Critical **{crit_cnt}** · Warning **{warn_cnt}**",
    ]
    for item in items[:8]:
        lines.append(
            f"- **{item.asset_name}** · {item.rule_name}: `{item.metric_name}` = **{item.value:.2f}** (`{item.operator} {item.threshold}`)"
        )
    if len(items) > 8:
        lines.append(f"- ... 其余 {len(items) - 8} 条请前往面板查看")
    lines.append(f"- [前往 Humon 告警中心]({base}/?tab=alerts)")
    return title, "\n".join(lines)


def format_webhook_payload(
    items: List[AlertNotificationItem], public_base_url: str
) -> Dict[str, object]:
    first = items[0]
    return {
        "source": "humon",
        "event_type": first.event_type,
        "env": first.env_code,
        "count": len(items),
        "dashboard_url": f"{public_base_url.rstrip('/')}/?tab=alerts",
        "items": [
            {
                "event_id": i.event_id,
                "severity": i.severity,
                "asset_id": i.asset_id,
                "asset_name": i.asset_name,
                "asset_target": i.asset_target,
                "rule_name": i.rule_name,
                "metric_name": i.metric_name,
                "operator": i.operator,
                "value": round(i.value, 2),
                "threshold": i.threshold,
                "labels": i.labels,
                "occurred_at": i.occurred_at.isoformat() + "Z",
            }
            for i in items
        ],
    }


class WeComNotifier:
    """多渠道 Webhook 推送客户端，统一支持企业微信、钉钉、飞书与通用 JSON Webhook。"""

    def __init__(
        self,
        timeout_seconds: float = 8.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        timezone_name: str = "Asia/Shanghai",
        allow_private_webhooks: bool = False,
    ) -> None:
        self._timeout = timeout_seconds
        self._transport = transport
        self._timezone_name = timezone_name
        self._allow_private_webhooks = allow_private_webhooks

    def set_timezone(self, timezone_name: str) -> None:
        if timezone_name:
            self._timezone_name = timezone_name

    async def _post_payload(
        self, webhook_url: str, payload: Dict[str, object], channel_type: str
    ) -> Tuple[bool, str]:
        if not webhook_url.strip():
            return False, "Empty webhook URL"
        if self._transport is None:
            ok_url, reason = validate_webhook_url(
                webhook_url, allow_private=self._allow_private_webhooks
            )
            if not ok_url:
                logger.warning("[Humon] Blocked unsafe webhook URL (%s): %s", channel_type, reason)
                return False, reason
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
                trust_env=False,
                follow_redirects=False,
            ) as client:
                resp = await client.post(webhook_url, json=payload)
                resp.raise_for_status()
                if channel_type == "webhook":
                    return True, ""
                try:
                    body = resp.json()
                except ValueError:
                    return True, ""
                if isinstance(body, dict):
                    if channel_type in ("wecom", "dingtalk") and body.get("errcode", 0) != 0:
                        err = f"{channel_type} error {body.get('errcode')}: {body.get('errmsg', '')}"
                        logger.warning("[Humon] Notification rejected: %s", sanitize_url_secrets(err))
                        return False, sanitize_url_secrets(err)
                    if channel_type == "feishu":
                        code = body.get("code", body.get("StatusCode", 0))
                        if code != 0:
                            msg = body.get("msg", body.get("StatusMessage", ""))
                            err = f"feishu error {code}: {msg}"
                            logger.warning("[Humon] Notification rejected: %s", sanitize_url_secrets(err))
                            return False, sanitize_url_secrets(err)
                return True, ""
        except Exception as exc:
            safe_err = sanitize_url_secrets(str(exc))
            logger.warning("[Humon] Notification delivery failed (%s): %s", channel_type, safe_err)
            return False, safe_err

    async def send_markdown(self, webhook_url: str, content: str) -> Tuple[bool, str]:
        payload: Dict[str, object] = {"msgtype": "markdown", "markdown": {"content": content}}
        return await self._post_payload(webhook_url, payload, "wecom")

    async def send_alert(
        self,
        channel_type: str,
        webhook_url: str,
        items: List[AlertNotificationItem],
        public_base_url: str,
    ) -> Tuple[bool, str]:
        ctype = (channel_type or "wecom").lower()
        if ctype == "wecom":
            md = format_wecom_markdown(items, public_base_url, self._timezone_name)
            return await self.send_markdown(webhook_url, md)
        if ctype == "dingtalk":
            title, text = format_plain_markdown(items, public_base_url, self._timezone_name)
            payload: Dict[str, object] = {
                "msgtype": "markdown",
                "markdown": {"title": title, "text": text},
            }
            return await self._post_payload(webhook_url, payload, "dingtalk")
        if ctype == "feishu":
            title, text = format_plain_markdown(items, public_base_url, self._timezone_name)
            first = items[0]
            header_color = (
                "green"
                if first.event_type == "resolved"
                else ("red" if first.severity == "critical" else "orange")
            )
            payload = {
                "msg_type": "interactive",
                "card": {
                    "header": {
                        "title": {"tag": "plain_text", "content": title},
                        "template": header_color,
                    },
                    "elements": [{"tag": "markdown", "content": text}],
                },
            }
            return await self._post_payload(webhook_url, payload, "feishu")
        payload = format_webhook_payload(items, public_base_url)
        return await self._post_payload(webhook_url, payload, "webhook")

    async def send_test(
        self,
        webhook_url: str,
        channel_name: str,
        public_base_url: str,
        channel_type: str = "wecom",
    ) -> Tuple[bool, str]:
        now_str = format_alert_time(dt.datetime.now(dt.timezone.utc), self._timezone_name)
        ctype = (channel_type or "wecom").lower()
        base = public_base_url.rstrip("/")

        if ctype == "wecom":
            md = (
                f"### 🐾 Humon 告警通道测试\n"
                f"> **通道名称**：{channel_name}\n"
                f'> **状态**：<font color="info">连通性正常</font>\n'
                f"> **时间**：{now_str}\n"
                f"> [打开 Humon 监控面板]({base})"
            )
            return await self.send_markdown(webhook_url, md)

        if ctype == "dingtalk":
            text = (
                f"### 🐾 Humon 告警通道测试\n"
                f"- **通道名称**：{channel_name}\n"
                f"- **状态**：连通性正常\n"
                f"- **时间**：{now_str}\n"
                f"- [打开 Humon 监控面板]({base})"
            )
            return await self._post_payload(
                webhook_url,
                {"msgtype": "markdown", "markdown": {"title": "Humon 告警通道测试", "text": text}},
                "dingtalk",
            )

        if ctype == "feishu":
            text = (
                f"- **通道名称**：{channel_name}\n"
                f"- **状态**：连通性正常\n"
                f"- **时间**：{now_str}\n"
                f"- [打开 Humon 监控面板]({base})"
            )
            return await self._post_payload(
                webhook_url,
                {
                    "msg_type": "interactive",
                    "card": {
                        "header": {
                            "title": {"tag": "plain_text", "content": "🐾 Humon 告警通道测试"},
                            "template": "green",
                        },
                        "elements": [{"tag": "markdown", "content": text}],
                    },
                },
                "feishu",
            )

        return await self._post_payload(
            webhook_url,
            {
                "source": "humon",
                "event_type": "test",
                "channel_name": channel_name,
                "status": "ok",
                "sent_at": now_str,
                "dashboard_url": base,
            },
            "webhook",
        )
