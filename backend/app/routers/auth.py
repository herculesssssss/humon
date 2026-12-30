from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Deque, Dict, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import create_access_token, get_current_user, get_db, hash_password, verify_password
from app.models import User
from app.schemas import LoginRequest, LoginResponse, UserOut

logger = logging.getLogger("humon.auth")

router = APIRouter(prefix="/api/auth", tags=["auth"])

_LOGIN_WINDOW_SECONDS = 60.0
_LOGIN_MAX_FAILURES = 10
_MAX_TRACKED_IPS = 10_000


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


def _get_client_ip(request: Request) -> str:
    # 仅在显式信任反向代理时读取 X-Forwarded-For，并取可信代理追加在最右侧的真实来源 IP，防止伪造头绕过限流
    trust_proxy = bool(getattr(request.app.state.settings, "trust_proxy", False))
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "").strip()
        if forwarded:
            parts = [p.strip() for p in forwarded.split(",") if p.strip()]
            if parts:
                return parts[-1]
    return request.client.host if request.client else "unknown"


def _get_fail_state(request: Request) -> Tuple[threading.Lock, Dict[str, Deque[float]]]:
    lock = getattr(request.app.state, "_login_fail_lock", None)
    buckets = getattr(request.app.state, "_login_fail_buckets", None)
    if lock is None or buckets is None:
        lock = threading.Lock()
        buckets = {}
        request.app.state._login_fail_lock = lock
        request.app.state._login_fail_buckets = buckets
    return lock, buckets


def _evict_expired_buckets(buckets: Dict[str, Deque[float]], now_mono: float) -> None:
    """清理过期 IP 记录并限制字典总规模，防止长期运行或爆破扫描造成内存泄漏。"""
    stale_keys = [
        ip
        for ip, dq in buckets.items()
        if not dq or (now_mono - dq[-1]) > _LOGIN_WINDOW_SECONDS
    ]
    for k in stale_keys:
        buckets.pop(k, None)
    while len(buckets) >= _MAX_TRACKED_IPS:
        oldest_key = next(iter(buckets))
        buckets.pop(oldest_key, None)


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> LoginResponse:
    client_ip = _get_client_ip(request)
    lock, buckets = _get_fail_state(request)
    now_mono = time.monotonic()

    with lock:
        if len(buckets) > 1000:
            _evict_expired_buckets(buckets, now_mono)
        q = buckets.get(client_ip)
        if q is not None:
            while q and (now_mono - q[0]) > _LOGIN_WINDOW_SECONDS:
                q.popleft()
            if not q:
                buckets.pop(client_ip, None)
            elif len(q) >= _LOGIN_MAX_FAILURES:
                logger.warning("[Humon] Login rate-limited for ip=%s user=%s", client_ip, payload.username)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many failed login attempts, please retry in 1 minute",
                )

    user = db.query(User).filter(User.username == payload.username).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        with lock:
            if len(buckets) >= _MAX_TRACKED_IPS:
                _evict_expired_buckets(buckets, now_mono)
            q = buckets.setdefault(client_ip, deque())
            q.append(now_mono)
            fail_count = len(q)
        logger.warning(
            "[Humon] Failed login attempt ip=%s user=%s recent_failures=%d",
            client_ip,
            payload.username,
            fail_count,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    with lock:
        buckets.pop(client_ip, None)

    settings = request.app.state.settings
    token = create_access_token(
        username=user.username,
        secret=settings.jwt_secret,
        expire_minutes=settings.jwt_expire_minutes,
        token_version=int(user.token_version or 1),
    )
    return LoginResponse(
        access_token=token,
        user=UserOut(id=user.id, username=user.username, display_name=user.display_name),
    )


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if not verify_password(payload.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    if not payload.new_password.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must not be blank",
        )
    if payload.new_password == payload.current_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must differ from current password",
        )

    current_user.password_hash = hash_password(payload.new_password)
    # 递增 token_version 使所有已签发的历史 JWT 立即失效，同时返回新 Token 保障当前会话平滑续期
    current_user.token_version = int(current_user.token_version or 1) + 1
    db.commit()

    settings = request.app.state.settings
    fresh_token = create_access_token(
        username=current_user.username,
        secret=settings.jwt_secret,
        expire_minutes=settings.jwt_expire_minutes,
        token_version=current_user.token_version,
    )
    logger.info("[Humon] Password updated and old tokens revoked for user=%s", current_user.username)
    return {"status": "updated", "access_token": fresh_token}


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut(
        id=current_user.id,
        username=current_user.username,
        display_name=current_user.display_name,
    )
