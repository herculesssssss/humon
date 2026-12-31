from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _login_headers(client: TestClient) -> dict:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "secret-password"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_service_logs_ingest_query_stack_and_ring_buffer(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'logs.db'}",
        config_path=str(tmp_path / "none.yaml"),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        agent_token="log-agent-token",
        collector_mode="real",
        max_logs_per_asset=100,
    )
    app = create_app(settings=settings, enable_scheduler=False)

    with TestClient(app) as client:
        # 1. 非法 Token 被拒绝
        bad = client.post(
            "/api/ingest/logs",
            headers={"Authorization": "Bearer invalid"},
            json={"asset_key": "order-svc", "entries": []},
        )
        assert bad.status_code == 401

        # 2. 推送全量级别 Java 日志（含多行堆栈），自动注册 service 资产
        stack = (
            "java.lang.IllegalStateException: Order already paid\n"
            "\tat com.humon.order.OrderService.pay(OrderService.java:91)\n"
            "\tat com.humon.order.OrderController.pay(OrderController.java:48)"
        )
        resp = client.post(
            "/api/ingest/logs",
            headers={"Authorization": "Bearer log-agent-token"},
            json={
                "asset_key": "java-order-svc",
                "name": "order-service",
                "env": "prod",
                "category": "service",
                "asset_type": "java",
                "target": "10.0.0.35",
                "labels": {"runtime": "java"},
                "entries": [
                    {
                        "level": "DEBUG",
                        "logger": "c.h.order.Mapper",
                        "source": "app.log",
                        "message": "SQL select order 1001",
                    },
                    {
                        "level": "INFO",
                        "logger": "c.h.order.OrderController",
                        "source": "app.log",
                        "message": "Received order request",
                    },
                    {
                        "level": "WARN",
                        "logger": "c.z.hikari.HikariPool",
                        "source": "app.log",
                        "message": "Pool nearly exhausted",
                    },
                    {
                        "level": "ERROR",
                        "logger": "c.h.order.OrderService",
                        "source": "app.log",
                        "message": "Failed to pay order 1001",
                        "stack_trace": stack,
                    },
                ],
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["accepted_logs"] == 4
        asset_id = body["asset_id"]

        headers = _login_headers(client)

        # 3. 查询全部日志及各级别统计
        all_logs = client.get(f"/api/assets/{asset_id}/logs?range=1h", headers=headers).json()
        assert all_logs["total"] == 4
        assert all_logs["counts"] == {"ERROR": 1, "WARN": 1, "INFO": 1, "DEBUG": 1}

        # 4. 按级别 + 堆栈关键字检索
        err_logs = client.get(
            f"/api/assets/{asset_id}/logs?level=ERROR&q=IllegalStateException&range=1h",
            headers=headers,
        ).json()
        assert err_logs["total"] == 1
        entry = err_logs["entries"][0]
        assert entry["level"] == "ERROR"
        assert entry["stack_lines"] == 3
        assert "OrderService.java:91" in entry["stack_trace"]

        # 5. 验证单资产环形条数上限（max_logs_per_asset=100）：再灌 120 条后总数不超过 100
        batch = [
            {"level": "INFO", "source": "app.log", "message": f"heartbeat log #{idx}"}
            for idx in range(120)
        ]
        bulk = client.post(
            "/api/ingest/logs",
            headers={"Authorization": "Bearer log-agent-token"},
            json={"asset_key": "java-order-svc", "env": "prod", "entries": batch},
        )
        assert bulk.status_code == 200
        after = client.get(f"/api/assets/{asset_id}/logs?range=all&limit=500", headers=headers).json()
        assert after["total"] == 100
        # 最新的第 119 条保留，最早的旧日志已被环形清理
        assert after["entries"][0]["message"] == "heartbeat log #119"

        # 6. 验证超长单行报文（>8192 字符）与超长堆栈自动安全截断，不再返回 422 丢弃整批日志
        oversized_msg = "BIG_JSON=" + ("x" * 15000)
        oversized_stack = "java.lang.RuntimeException: boom\n" + ("  at com.demo.Svc.run(Svc.java:10)\n" * 1200)
        oversized_logger = "com.example." + ("deep." * 40) + "Service"
        long_resp = client.post(
            "/api/ingest/logs",
            headers={"Authorization": "Bearer log-agent-token"},
            json={
                "asset_key": "java-order-svc",
                "env": "prod",
                "entries": [
                    {
                        "level": "INFO",
                        "logger": oversized_logger,
                        "source": "app.log",
                        "message": oversized_msg,
                        "stack_trace": oversized_stack,
                    },
                    {
                        "level": "WARN",
                        "source": "app.log",
                        "message": "companion normal log in same batch",
                    },
                ],
            },
        )
        assert long_resp.status_code == 200
        assert long_resp.json()["accepted_logs"] == 2
        latest = client.get(f"/api/assets/{asset_id}/logs?range=all&limit=5", headers=headers).json()
        msgs = {e["message"]: e for e in latest["entries"]}
        assert "companion normal log in same batch" in msgs
        truncated = [e for e in latest["entries"] if e["message"].startswith("BIG_JSON=")][0]
        assert len(truncated["message"]) <= 4000
        assert truncated["message"].endswith("... [truncated]")
        assert len(truncated["stack_trace"]) <= 16000
        assert truncated["stack_trace"].endswith("... [truncated]")
        assert len(truncated["logger"]) <= 128
