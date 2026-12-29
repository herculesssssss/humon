from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import httpx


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
    items: List[AlertNotificationItem], public_base_url: str
) -> str:
    """将单条或多条合并事件格式化为企业微信 Markdown 卡片。"""
    base = public_base_url.rstrip("/")
    first = items[0]
    is_resolved = first.event_type == "resolved"
    title_prefix = "✅ [恢复]" if is_resolved else "🚨 [告警]"

    if len(items) == 1:
        labels_str = ", ".join(f"`{k}={v}`" for k, v in sorted(first.labels.items())) or "-"
        ts_str = first.occurred_at.strftime("%Y-%m-%d %H:%M:%S UTC")
        return (
            f"### {title_prefix} Humon · {first.rule_name}\n"
            f"> **级别**：{_severity_badge(first.severity)}  |  **环境**：`{first.env_code}`\n"
            f"> **资产**：{first.asset_name} (`{first.asset_target or '-'}`)\n"
            f"> **指标**：`{first.metric_name}` 当前值 **{first.value:.2f}** (阈值 `{first.operator} {first.threshold}`)\n"
            f"> **标签**：{labels_str}\n"
            f"> **时间**：{ts_str}\n"
            f"> [查看 Humon 监控面板]({base}/alerts)"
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
    lines.append(f"\n> [前往 Humon 告警中心排查]({base}/alerts)")
    return "\n".join(lines)


class WeComNotifier:
    """企业微信群机器人 Webhook 推送客户端。"""

    def __init__(
        self,
        timeout_seconds: float = 8.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._timeout = timeout_seconds
        self._transport = transport

    async def send_markdown(self, webhook_url: str, content: str) -> Tuple[bool, str]:
        if not webhook_url.strip():
            return False, "Empty webhook URL"
        payload = {"msgtype": "markdown", "markdown": {"content": content}}
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                resp = await client.post(webhook_url, json=payload)
                resp.raise_for_status()
                body = resp.json()
                if isinstance(body, dict) and body.get("errcode", 0) != 0:
                    return False, f"WeCom error {body.get('errcode')}: {body.get('errmsg', '')}"
                return True, ""
        except Exception as exc:
            return False, str(exc)

    async def send_test(self, webhook_url: str, channel_name: str, public_base_url: str) -> Tuple[bool, str]:
        now_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        md = (
            f"### 🐾 Humon 告警通道测试\n"
            f"> **通道名称**：{channel_name}\n"
            f"> **状态**：<font color=\"info\">连通性正常</font>\n"
            f"> **时间**：{now_str}\n"
            f"> [打开 Humon 监控面板]({public_base_url.rstrip('/')})"
        )
        return await self.send_markdown(webhook_url, md)
