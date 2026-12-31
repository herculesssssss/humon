from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.main import create_app


@pytest.mark.anyio
async def test_full_log_search_agent_long_poll_roundtrip(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'search.db'}",
        config_path=str(tmp_path / "none.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        agent_token="search-agent-token",
        collector_mode="real",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. 注册一个服务资产
        ingest_resp = await client.post(
            "/api/ingest/logs",
            headers={"Authorization": "Bearer search-agent-token"},
            json={
                "asset_key": "prod:arrangework@10.1.60.15",
                "name": "arrangework",
                "env": "prod",
                "category": "service",
                "asset_type": "java",
                "target": "10.1.60.15:9087",
                "entries": [
                    {"level": "INFO", "source": "arrangework-3.0.log", "message": "boot ok"},
                ],
            },
        )
        assert ingest_resp.status_code == 200
        asset_id = ingest_resp.json()["asset_id"]

        login = await client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "secret-password"},
        )
        assert login.status_code == 200
        user_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        agent_headers = {"Authorization": "Bearer search-agent-token"}

        # 2. 未连接支持全文检索的 Agent 时，remote_search_ready=False 且搜索返回 503
        logs_before = await client.get(f"/api/assets/{asset_id}/logs", headers=user_headers)
        assert logs_before.status_code == 200
        assert logs_before.json()["remote_search_ready"] is False

        no_agent = await client.post(
            f"/api/assets/{asset_id}/logs/search",
            headers=user_headers,
            json={"date": "2026-12-30", "keyword": "ORD-888"},
        )
        assert no_agent.status_code == 503

        # 3. 校验非法参数（空条件、非法正则、结束时间早于开始时间）
        bad_empty = await client.post(
            f"/api/assets/{asset_id}/logs/search",
            headers=user_headers,
            json={"date": "", "keyword": "", "level": "all"},
        )
        assert bad_empty.status_code == 422

        bad_regex = await client.post(
            f"/api/assets/{asset_id}/logs/search",
            headers=user_headers,
            json={"date": "2026-12-30", "keyword": "[unclosed", "is_regex": True},
        )
        assert bad_regex.status_code == 422

        bad_window = await client.post(
            f"/api/assets/{asset_id}/logs/search",
            headers=user_headers,
            json={"date": "2026-12-30", "start_time": "15:00", "end_time": "14:00", "keyword": "x"},
        )
        assert bad_window.status_code == 422

        bad_date_order = await client.post(
            f"/api/assets/{asset_id}/logs/search",
            headers=user_headers,
            json={"date": "2026-12-30", "end_date": "2026-12-29", "keyword": "x"},
        )
        assert bad_date_order.status_code == 422

        # 4. 模拟 Agent 开启反向长轮询 + 前端并发触发检索 + Agent 回传结果
        async def fake_agent_worker() -> dict:
            poll_resp = await client.post(
                "/api/agent/tasks/poll",
                headers=agent_headers,
                json={
                    "agent_key": "host-10.1.60.15",
                    "asset_keys": ["prod:arrangework@10.1.60.15"],
                    "wait_seconds": 5,
                    "agent_version": "0.3.0",
                },
            )
            assert poll_resp.status_code == 200
            task = poll_resp.json()["task"]
            assert task is not None
            assert task["task_type"] == "log_search"
            assert task["payload"]["keyword"] == "ORD-20261230-888"
            assert task["payload"]["date"] == "2026-12-29"
            assert task["payload"]["end_date"] == "2026-12-30"
            assert task["payload"]["start_offset"] == 4096
            assert task["payload"]["scan_end_offset"] == 15_000_000_000

            # 冒充其他 agent_key 提交结果应被拒绝
            spoof = await client.post(
                f"/api/agent/tasks/{task['task_id']}/result",
                headers=agent_headers,
                json={"agent_key": "evil-agent", "result": {"entries": []}},
            )
            assert spoof.status_code == 200
            assert spoof.json()["accepted"] is False

            submit = await client.post(
                f"/api/agent/tasks/{task['task_id']}/result",
                headers=agent_headers,
                json={
                    "agent_key": "host-10.1.60.15",
                    "result": {
                        "source_file": "arrangework-3.0.log",
                        "file_size_bytes": 15_000_000_000,
                        "scanned_bytes": 24_000_000,
                        "seek_used": True,
                        "duration_ms": 318,
                        "total_matched": 1,
                        "truncated": False,
                        "truncated_reason": "",
                        "command_preview": "awk '...' '/data/arrangework-3.0.log' | grep -iF 'ORD-20261230-888'",
                        "entries": [
                            {
                                "logged_at": "2026-12-30T06:05:11.200Z",
                                "level": "ERROR",
                                "logger": "c.e.OrderService",
                                "source": "arrangework-3.0.log",
                                "message": "failed order ORD-20261230-888",
                                "stack_trace": "java.sql.SQLException: timeout",
                                "stack_lines": 1,
                                "byte_offset": 8_123_456_789,
                                "context_before": ["before line"],
                                "context_after": ["after line"],
                            }
                        ],
                    },
                },
            )
            assert submit.status_code == 200
            assert submit.json()["accepted"] is True
            return task

        agent_coro = asyncio.create_task(fake_agent_worker())
        # 等待 Agent 完成注册
        await asyncio.sleep(0.05)

        logs_ready = await client.get(f"/api/assets/{asset_id}/logs", headers=user_headers)
        assert logs_ready.json()["remote_search_ready"] is True

        search_resp = await client.post(
            f"/api/assets/{asset_id}/logs/search",
            headers=user_headers,
            json={
                "date": "2026-12-29",
                "end_date": "2026-12-30",
                "start_time": "22:00:00",
                "end_time": "02:00:00",
                "level": "ERROR",
                "keyword": "ORD-20261230-888",
                "context_lines": 1,
                "limit": 100,
                "start_offset": 4096,
                "scan_end_offset": 15_000_000_000,
            },
        )
        await agent_coro

        assert search_resp.status_code == 200
        body = search_resp.json()
        assert body["execution_mode"] == "agent_file"
        assert body["seek_used"] is True
        assert body["total_matched"] == 1
        assert body["entries"][0]["message"] == "failed order ORD-20261230-888"
        assert body["entries"][0]["context_before"] == ["before line"]


@pytest.mark.anyio
async def test_full_log_search_mock_fallback(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'mock_search.db'}",
        config_path=str(tmp_path / "none.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        agent_token="mock-agent-token",
        collector_mode="mock",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "secret-password"},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        assets = (await client.get("/api/assets?env=all&category=service", headers=headers)).json()
        assert len(assets) > 0
        asset_id = assets[0]["id"]

        resp = await client.post(
            f"/api/assets/{asset_id}/logs/search",
            headers=headers,
            json={"level": "ERROR", "limit": 50, "order": "desc"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["execution_mode"] == "mock"
        assert data["completed"] is True
        assert "command_preview" in data
        assert isinstance(data["entries"], list)
        if len(data["entries"]) >= 2:
            assert data["entries"][0]["logged_at"] >= data["entries"][1]["logged_at"]

        resp_asc = await client.post(
            f"/api/assets/{asset_id}/logs/search",
            headers=headers,
            json={"level": "ERROR", "limit": 50, "order": "asc"},
        )
        assert resp_asc.status_code == 200
        asc_entries = resp_asc.json()["entries"]
        if len(asc_entries) >= 2:
            assert asc_entries[0]["logged_at"] <= asc_entries[1]["logged_at"]
