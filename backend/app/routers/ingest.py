from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth import get_db, verify_agent_token
from app.schemas import IngestPayload, IngestResponse, LogIngestPayload, LogIngestResponse
from app.services.ingest import ingest_agent_payload
from app.services.logs import ingest_logs_payload

router = APIRouter(prefix="/api", tags=["ingest"])


async def _enforce_ingest_body_limit(request: Request) -> None:
    """限制单次上报请求体大小，防止异常服务日志爆发打满内存或 SQLite。"""
    max_bytes = int(getattr(request.app.state.settings, "max_ingest_bytes", 2 * 1024 * 1024))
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
    body = await request.body()
    if len(body) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Payload exceeds maximum allowed size ({max_bytes} bytes)",
        )


@router.post("/ingest", response_model=IngestResponse)
def push_ingest(
    payload: IngestPayload,
    request: Request,
    _limit: None = Depends(_enforce_ingest_body_limit),
    _token: str = Depends(verify_agent_token),
    db: Session = Depends(get_db),
) -> IngestResponse:
    return ingest_agent_payload(db, request.app.state.metric_store, payload)


@router.post("/ingest/logs", response_model=LogIngestResponse)
def push_ingest_logs(
    payload: LogIngestPayload,
    request: Request,
    _limit: None = Depends(_enforce_ingest_body_limit),
    _token: str = Depends(verify_agent_token),
    db: Session = Depends(get_db),
) -> LogIngestResponse:
    max_logs = getattr(request.app.state.settings, "max_logs_per_asset", 5000)
    return ingest_logs_payload(db, payload, max_logs_per_asset=max_logs)
