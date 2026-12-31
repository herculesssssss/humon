from __future__ import annotations

from typing import Type, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.auth import get_db, verify_agent_token
from app.schemas import (
    AgentTaskPollRequest,
    AgentTaskResultRequest,
    IngestPayload,
    IngestResponse,
    LogIngestPayload,
    LogIngestResponse,
)
from app.services.ingest import ingest_agent_payload
from app.services.logs import ingest_logs_payload

router = APIRouter(prefix="/api", tags=["ingest"])

_T = TypeVar("_T", bound=BaseModel)


async def _read_bounded_json(
    request: Request,
    model_cls: Type[_T],
    max_bytes_override: int = 0,
) -> _T:
    """在鉴权通过后按流式分块读取并校验上报体，彻底阻断未鉴权缓冲与 Chunked OOM。"""
    default_max = int(getattr(request.app.state.settings, "max_ingest_bytes", 2 * 1024 * 1024))
    max_bytes = max(default_max, max_bytes_override) if max_bytes_override > 0 else default_max
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"Payload exceeds maximum allowed size ({max_bytes} bytes)",
                )
        except ValueError:
            pass

    buf = bytearray()
    async for chunk in request.stream():
        if not chunk:
            continue
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Payload exceeds maximum allowed size ({max_bytes} bytes)",
            )

    try:
        return model_cls.model_validate_json(bytes(buf))
    except ValidationError as exc:
        # 必须关闭 include_input，防止非法输入中的 NaN/Inf 回显到 422 响应触发 JSON 序列化 500
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=exc.errors(include_input=False),
        )


@router.post("/ingest", response_model=IngestResponse)
async def push_ingest(
    request: Request,
    _token: str = Depends(verify_agent_token),
    db: Session = Depends(get_db),
) -> IngestResponse:
    payload = await _read_bounded_json(request, IngestPayload)
    return ingest_agent_payload(db, request.app.state.metric_store, payload)


@router.post("/ingest/logs", response_model=LogIngestResponse)
async def push_ingest_logs(
    request: Request,
    _token: str = Depends(verify_agent_token),
    db: Session = Depends(get_db),
) -> LogIngestResponse:
    payload = await _read_bounded_json(request, LogIngestPayload)
    max_logs = getattr(request.app.state.settings, "max_logs_per_asset", 5000)
    return ingest_logs_payload(db, payload, max_logs_per_asset=max_logs)


@router.post("/agent/tasks/poll")
async def poll_agent_tasks(
    request: Request,
    _token: str = Depends(verify_agent_token),
) -> dict:
    payload = await _read_bounded_json(request, AgentTaskPollRequest)
    broker = request.app.state.agent_task_broker
    task = await broker.poll(
        agent_key=payload.agent_key,
        asset_keys=payload.asset_keys,
        wait_seconds=payload.wait_seconds,
        agent_version=payload.agent_version,
    )
    return {"task": task}


@router.post("/agent/tasks/{task_id}/result")
async def submit_agent_task_result(
    task_id: str,
    request: Request,
    _token: str = Depends(verify_agent_token),
) -> dict:
    # 日志全文检索含上下文与堆栈时体积可能大于常规指标上报，单独放宽上限至 6MB（同时受 Agent Token 鉴权保护）
    payload = await _read_bounded_json(
        request,
        AgentTaskResultRequest,
        max_bytes_override=6 * 1024 * 1024,
    )
    broker = request.app.state.agent_task_broker
    accepted = broker.submit_result(
        task_id=task_id,
        agent_key=payload.agent_key,
        result=payload.result,
    )
    return {"accepted": accepted}
