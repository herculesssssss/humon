from __future__ import annotations

import asyncio
import datetime as dt
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.models import Asset, LogEntry, utcnow
from app.services.logs import normalize_log_level


class AgentUnavailableError(RuntimeError):
    """目标资产所属的 humon-agent 未连接或尚未升级到支持远程全文检索的版本。"""


class AgentBusyError(RuntimeError):
    """目标主机的待执行检索任务队列已满。"""


@dataclass
class _PendingTask:
    task_id: str
    agent_key: str
    future: asyncio.Future
    created_at: dt.datetime


class AgentTaskBroker:
    """管理 humon-agent 反向长轮询与一次性按需任务（如大日志文件全文检索）的异步派发。"""

    def __init__(self, stale_seconds: int = 75) -> None:
        self._stale_seconds = stale_seconds
        self._asset_to_agent: Dict[str, str] = {}
        self._agent_assets: Dict[str, Set[str]] = {}
        self._agent_last_seen: Dict[str, dt.datetime] = {}
        self._agent_version: Dict[str, str] = {}
        self._agent_queues: Dict[str, asyncio.Queue] = {}
        self._pending: Dict[str, _PendingTask] = {}

    def register_poller(
        self,
        agent_key: str,
        asset_keys: List[str],
        agent_version: str = "",
    ) -> asyncio.Queue:
        now = utcnow()
        clean_keys = {k.strip() for k in asset_keys if k and k.strip()}
        prev_keys = self._agent_assets.get(agent_key, set())
        for removed in prev_keys - clean_keys:
            if self._asset_to_agent.get(removed) == agent_key:
                self._asset_to_agent.pop(removed, None)
        for ak in clean_keys:
            self._asset_to_agent[ak] = agent_key
        self._agent_assets[agent_key] = clean_keys
        self._agent_last_seen[agent_key] = now
        if agent_version:
            self._agent_version[agent_key] = agent_version

        queue = self._agent_queues.get(agent_key)
        if queue is None:
            queue = asyncio.Queue(maxsize=16)
            self._agent_queues[agent_key] = queue
        return queue

    async def poll(
        self,
        agent_key: str,
        asset_keys: List[str],
        wait_seconds: int = 25,
        agent_version: str = "",
    ) -> Optional[Dict[str, Any]]:
        queue = self.register_poller(agent_key, asset_keys, agent_version=agent_version)
        timeout = max(1, min(30, int(wait_seconds)))
        try:
            task = await asyncio.wait_for(queue.get(), timeout=timeout)
            self._agent_last_seen[agent_key] = utcnow()
            return task
        except asyncio.TimeoutError:
            self._agent_last_seen[agent_key] = utcnow()
            return None

    def resolve_live_agent(self, asset_key: str) -> Optional[str]:
        agent_key = self._asset_to_agent.get(asset_key)
        if not agent_key:
            return None
        last_seen = self._agent_last_seen.get(agent_key)
        if last_seen is None:
            return None
        if (utcnow() - last_seen).total_seconds() > self._stale_seconds:
            return None
        return agent_key

    def is_asset_searchable(self, asset_key: str) -> bool:
        return self.resolve_live_agent(asset_key) is not None

    async def dispatch_and_wait(
        self,
        asset_key: str,
        task_type: str,
        payload: Dict[str, Any],
        timeout_seconds: float = 28.0,
    ) -> Dict[str, Any]:
        agent_key = self.resolve_live_agent(asset_key)
        if not agent_key:
            raise AgentUnavailableError(
                "该服务所在节点暂未连接支持全文检索的 humon-agent（请升级 Agent 至 v0.3.0+ 并确认已配置该服务的 log 路径）"
            )

        queue = self._agent_queues.get(agent_key)
        if queue is None:
            raise AgentUnavailableError("目标节点任务通道尚未就绪，请稍后重试")

        loop = asyncio.get_running_loop()
        task_id = uuid.uuid4().hex
        fut: asyncio.Future = loop.create_future()
        self._pending[task_id] = _PendingTask(
            task_id=task_id,
            agent_key=agent_key,
            future=fut,
            created_at=utcnow(),
        )
        task_msg = {
            "task_id": task_id,
            "task_type": task_type,
            "payload": payload,
        }
        try:
            try:
                queue.put_nowait(task_msg)
            except asyncio.QueueFull as exc:
                raise AgentBusyError("目标节点待执行日志检索任务过多，请稍后重试") from exc

            return await asyncio.wait_for(fut, timeout=timeout_seconds)
        finally:
            self._pending.pop(task_id, None)

    def submit_result(self, task_id: str, agent_key: str, result: Dict[str, Any]) -> bool:
        pending = self._pending.get(task_id)
        if pending is None or pending.agent_key != agent_key:
            return False
        if not pending.future.done():
            pending.future.set_result(result)
            return True
        return False


def _shell_quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def _norm_time_str(raw: str, is_end: bool) -> str:
    s = (raw or "").strip()
    if not s:
        return "23:59:59" if is_end else "00:00:00"
    if len(s) == 5 and s[2] == ":":
        return f"{s}:59" if is_end else f"{s}:00"
    return s


def build_command_preview(
    source_file: str,
    date: str,
    start_time: str,
    end_time: str,
    level: str,
    keyword: str,
    is_regex: bool,
    case_sensitive: bool,
    context_lines: int,
    limit: int,
    timezone_name: str = "Asia/Shanghai",
    end_date: str = "",
    order: str = "desc",
) -> str:
    parts: List[str] = []
    safe_path = _shell_quote(source_file)
    d = (date or "").strip()
    ed = (end_date or "").strip()
    st = (start_time or "").strip()
    et = (end_time or "").strip()
    if d or ed or st or et:
        if not d and ed:
            d = ed
        if not d:
            try:
                d = dt.datetime.now(ZoneInfo(timezone_name)).strftime("%Y-%m-%d")
            except Exception:
                d = utcnow().strftime("%Y-%m-%d")
        if not ed:
            ed = d
        ns = _norm_time_str(st, False)
        ne = _norm_time_str(et, True)
        parts.append(f"awk '$0 >= \"{d} {ns}\" && $0 <= \"{ed} {ne}.999\"' {safe_path}")

    lv = (level or "").strip().upper()
    if lv and lv != "ALL":
        level_pat = r"\b" + lv + r"\b"
        cmd = f"grep -E {_shell_quote(level_pat)}"
        parts.append(f"{cmd} {safe_path}" if not parts else cmd)

    kw = (keyword or "").strip()
    if kw:
        flags = "-" + ("" if case_sensitive else "i") + ("E" if is_regex else "F")
        if context_lines > 0:
            flags += f" -C {context_lines}"
        cmd = f"grep {flags} {_shell_quote(kw)}"
        parts.append(f"{cmd} {safe_path}" if not parts else cmd)

    is_asc = (order or "desc").strip().lower() == "asc"
    if not parts:
        parts.append(
            f"head -n {limit} {safe_path}" if is_asc else f"tail -n {limit} {safe_path} | tac"
        )
    else:
        parts.append(f"head -n {limit}" if is_asc else f"tail -n {limit} | tac")
    return " | ".join(parts)


def search_mock_logs_fallback(
    db: Session,
    asset: Asset,
    *,
    date: str,
    end_date: str = "",
    start_time: str,
    end_time: str,
    level: str,
    keyword: str,
    is_regex: bool,
    case_sensitive: bool,
    context_lines: int,
    limit: int,
    order: str = "desc",
    timezone_name: str = "Asia/Shanghai",
) -> Dict[str, Any]:
    """仅在 mock 演示模式下对 SQLite 演示日志执行全文检索，方便本地直观体验界面。"""
    started = time.perf_counter()
    try:
        tz = ZoneInfo(timezone_name)
    except Exception:
        tz = dt.timezone.utc

    q = db.query(LogEntry).filter(LogEntry.asset_id == asset.id)
    d = (date or "").strip()
    ed = (end_date or "").strip()
    st = (start_time or "").strip()
    et = (end_time or "").strip()
    if d or ed or st or et:
        if not d and ed:
            d = ed
        if not d:
            d = dt.datetime.now(tz).strftime("%Y-%m-%d")
        if not ed:
            ed = d
        ns = _norm_time_str(st, False)
        ne = _norm_time_str(et, True)
        start_local = dt.datetime.strptime(f"{d} {ns}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=tz)
        end_local = dt.datetime.strptime(f"{ed} {ne}", "%Y-%m-%d %H:%M:%S").replace(
            microsecond=999999, tzinfo=tz
        )
        start_utc = start_local.astimezone(dt.timezone.utc).replace(tzinfo=None)
        end_utc = end_local.astimezone(dt.timezone.utc).replace(tzinfo=None)
        q = q.filter(LogEntry.logged_at >= start_utc, LogEntry.logged_at <= end_utc)

    rows = q.order_by(LogEntry.logged_at.asc(), LogEntry.id.asc()).limit(5000).all()
    source_file = rows[0].source if rows else f"{asset.name}.log"

    lv = (level or "").strip().upper()
    norm_level = normalize_log_level(lv) if lv and lv != "ALL" else ""

    kw = (keyword or "").strip()
    pattern: Optional[re.Pattern[str]] = None
    if kw and is_regex:
        flags = 0 if case_sensitive else re.IGNORECASE
        pattern = re.compile(kw, flags)

    def _matches(row: LogEntry) -> bool:
        if norm_level and row.level != norm_level:
            return False
        if not kw:
            return True
        hay = "\n".join(x for x in (row.logger_name, row.message, row.stack_trace) if x)
        if pattern is not None:
            return bool(pattern.search(hay))
        if case_sensitive:
            return kw in hay
        return kw.lower() in hay.lower()

    entries: List[Dict[str, Any]] = []
    truncated = False
    truncated_reason = ""
    approx_bytes = 0
    is_asc = (order or "desc").strip().lower() == "asc"

    indices = range(len(rows)) if is_asc else range(len(rows) - 1, -1, -1)
    for idx in indices:
        row = rows[idx]
        approx_bytes += len(row.message or "") + len(row.stack_trace or "") + 64
        if not _matches(row):
            continue
        if len(entries) >= limit:
            truncated = True
            truncated_reason = "limit_reached"
            break
        before = [
            f"{r.logged_at.isoformat()}Z {r.level} {r.message}"
            for r in rows[max(0, idx - context_lines) : idx]
        ] if context_lines > 0 else []
        after = [
            f"{r.logged_at.isoformat()}Z {r.level} {r.message}"
            for r in rows[idx + 1 : min(len(rows), idx + 1 + context_lines)]
        ] if context_lines > 0 else []

        entries.append(
            {
                "logged_at": row.logged_at.isoformat() + "Z",
                "level": row.level,
                "logger": row.logger_name,
                "source": row.source,
                "message": row.message,
                "stack_trace": row.stack_trace,
                "stack_lines": len(row.stack_trace.splitlines()) if row.stack_trace else 0,
                "byte_offset": idx,
                "context_before": before,
                "context_after": after,
            }
        )

    duration_ms = int((time.perf_counter() - started) * 1000)
    return {
        "execution_mode": "mock",
        "source_file": source_file,
        "file_size_bytes": approx_bytes,
        "scan_start_offset": 0,
        "scan_end_offset": approx_bytes,
        "next_offset": approx_bytes if is_asc else 0,
        "completed": True,
        "scanned_bytes": approx_bytes,
        "seek_used": False,
        "duration_ms": duration_ms,
        "total_matched": len(entries),
        "truncated": truncated,
        "truncated_reason": truncated_reason,
        "command_preview": build_command_preview(
            source_file=source_file,
            date=date,
            end_date=end_date,
            start_time=start_time,
            end_time=end_time,
            level=level,
            keyword=keyword,
            is_regex=is_regex,
            case_sensitive=case_sensitive,
            context_lines=context_lines,
            limit=limit,
            timezone_name=timezone_name,
            order=order,
        ),
        "entries": entries,
    }
