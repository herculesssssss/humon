from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.auth import get_db, verify_agent_token
from app.schemas import IngestPayload, IngestResponse, LogIngestPayload, LogIngestResponse
from app.services.ingest import ingest_agent_payload
from app.services.logs import ingest_logs_payload

router = APIRouter(prefix="/api", tags=["ingest"])


@router.post("/ingest", response_model=IngestResponse)
def push_ingest(
    payload: IngestPayload,
    request: Request,
    _token: str = Depends(verify_agent_token),
    db: Session = Depends(get_db),
) -> IngestResponse:
    return ingest_agent_payload(db, request.app.state.metric_store, payload)


@router.post("/ingest/logs", response_model=LogIngestResponse)
def push_ingest_logs(
    payload: LogIngestPayload,
    request: Request,
    _token: str = Depends(verify_agent_token),
    db: Session = Depends(get_db),
) -> LogIngestResponse:
    max_logs = getattr(request.app.state.settings, "max_logs_per_asset", 5000)
    return ingest_logs_payload(db, payload, max_logs_per_asset=max_logs)
