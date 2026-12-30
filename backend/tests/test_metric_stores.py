from __future__ import annotations

import datetime as dt
import json
from typing import Any, Dict, List

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base, create_db_engine, create_session_factory
from app.main import create_app
from app.models import Asset, AssetLatestMetric, Environment, MetricSample
from app.store.base import MetricRecord
from app.store.sqlite_store import SQLiteMetricStore, backfill_latest_metrics_if_empty
from app.store.victoriametrics_store import VictoriaMetricsStore, _build_promql_selector


def _make_session(tmp_path):
    engine = create_db_engine(f"sqlite:///{tmp_path / 'store.db'}")
    Base.metadata.create_all(bind=engine)
    factory = create_session_factory(engine)
    db = factory()
    env = Environment(code="prod", name="Prod", region="az-a")
    db.add(env)
    db.flush()
    asset = Asset(
        asset_key="prod-web-01",
        env_id=env.id,
        category="infra",
        asset_type="host",
        name="web-01",
        target="10.0.0.11",
        collector_type="humon_agent",
    )
    db.add(asset)
    db.commit()
    return engine, db, asset


def test_sqlite_snapshot_monotonic_upsert_and_batch_prune(tmp_path):
    engine, db, asset = _make_session(tmp_path)
    store = SQLiteMetricStore()
    now = dt.datetime(2026, 12, 30, 12, 0, 0)

    # 先写入较新点，再写入较旧点：快照表应保持较新值不被旧历史覆盖
    store.write_batch(
        db,
        [
            MetricRecord(asset.id, "infra.cpu.usage_pct", 61.5, "%", now),
            MetricRecord(asset.id, "infra.disk.mount./data.usage_pct", 72.3, "%", now),
        ],
    )
    store.write_batch(
        db,
        [
            MetricRecord(
                asset.id,
                "infra.cpu.usage_pct",
                22.0,
                "%",
                now - dt.timedelta(minutes=5),
            ),
        ],
    )
    db.commit()

    latest = store.query_latest_by_assets(db, [asset.id])
    assert latest[asset.id]["infra.cpu.usage_pct"]["value"] == 61.5
    assert latest[asset.id]["infra.disk.mount./data.usage_pct"]["value"] == 72.3

    # 分批清理仅删过期历史点，保留最新快照与未过期点
    deleted = store.prune_older_than(db, now - dt.timedelta(minutes=1), batch_size=1)
    assert deleted == 1
    assert db.query(MetricSample).count() == 2
    assert db.query(AssetLatestMetric).count() == 2

    # 资产删除时快照表自动级联清理
    db.delete(asset)
    db.commit()
    assert db.query(AssetLatestMetric).count() == 0
    db.close()
    engine.dispose()


def test_backfill_latest_metrics_from_legacy_samples(tmp_path):
    engine, db, asset = _make_session(tmp_path)
    t1 = dt.datetime(2026, 12, 30, 10, 0, 0)
    t2 = dt.datetime(2026, 12, 30, 10, 1, 0)
    db.add_all(
        [
            MetricSample(asset_id=asset.id, metric_name="infra.cpu.usage_pct", value=30.0, unit="%", collected_at=t1),
            MetricSample(asset_id=asset.id, metric_name="infra.cpu.usage_pct", value=48.5, unit="%", collected_at=t2),
        ]
    )
    db.commit()
    assert db.query(AssetLatestMetric).count() == 0

    backfilled = backfill_latest_metrics_if_empty(db)
    assert backfilled == 1
    latest = SQLiteMetricStore().query_latest_by_assets(db, [asset.id])
    assert latest[asset.id]["infra.cpu.usage_pct"]["value"] == 48.5
    db.close()
    engine.dispose()


def test_victoriametrics_store_import_query_and_health(tmp_path):
    engine, db, asset = _make_session(tmp_path)
    captured_imports: List[Dict[str, Any]] = []
    captured_queries: List[Dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/import":
            for line in request.content.decode("utf-8").splitlines():
                if line.strip():
                    captured_imports.append(json.loads(line))
            return httpx.Response(204)
        if request.url.path == "/api/v1/query_range":
            captured_queries.append(dict(request.url.params))
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "resultType": "matrix",
                        "result": [
                            {
                                "metric": {
                                    "__name__": "humon_metric",
                                    "asset_id": str(asset.id),
                                    "metric": "infra.disk.mount./data.usage_pct",
                                    "unit": "%",
                                },
                                "values": [
                                    [1798600000, "68.42"],
                                    [1798600060, "69.10"],
                                    [1798600120, "NaN"],
                                ],
                            }
                        ],
                    },
                },
            )
        if request.url.path == "/health":
            return httpx.Response(200, text="OK")
        return httpx.Response(404)

    vm_store = VictoriaMetricsStore(
        base_url="http://vm.local:8428",
        transport=httpx.MockTransport(handler),
    )

    t1 = dt.datetime(2026, 12, 30, 11, 0, 0)
    t2 = dt.datetime(2026, 12, 30, 11, 1, 0)
    written = vm_store.write_batch(
        db,
        [
            MetricRecord(asset.id, "infra.disk.mount./data.usage_pct", 68.42, "%", t1),
            MetricRecord(asset.id, "infra.disk.mount./data.usage_pct", 69.1, "%", t2),
        ],
    )
    db.commit()
    assert written == 2

    # 同一指标的多点应聚合为单条 JSONL，且时间戳为毫秒
    assert len(captured_imports) == 1
    item = captured_imports[0]
    assert item["metric"]["__name__"] == "humon_metric"
    assert item["metric"]["asset_id"] == str(asset.id)
    assert item["metric"]["metric"] == "infra.disk.mount./data.usage_pct"
    assert item["metric"]["unit"] == "%"
    assert item["values"] == [68.42, 69.1]
    assert len(item["timestamps"]) == 2
    assert item["timestamps"][1] - item["timestamps"][0] == 60_000

    # 最新值从 SQLite 快照表读取，无需访问 VM
    latest = vm_store.query_latest_by_assets(db, [asset.id])
    assert latest[asset.id]["infra.disk.mount./data.usage_pct"]["value"] == 69.1

    # 范围查询正确构造 PromQL 转义、步长并过滤 NaN
    series = vm_store.query_series(
        db,
        asset.id,
        start=t1,
        end=t1 + dt.timedelta(hours=24),
        metric_names=["infra.disk.mount./data.usage_pct", "infra.cpu.usage_pct"],
        max_points=120,
    )
    assert len(captured_queries) == 1
    assert captured_queries[0]["step"] == "720s"
    # PromQL 双引号字符串内需对正则反斜杠二次转义（\\.)
    assert r"infra\\.disk\\.mount\\./data\\.usage_pct" in captured_queries[0]["query"]
    assert len(series["infra.disk.mount./data.usage_pct"]) == 2
    assert series["infra.disk.mount./data.usage_pct"][0]["value"] == 68.42
    assert series["infra.disk.mount./data.usage_pct"][1]["unit"] == "%"

    # prune 在 VM 模式下为 no-op
    assert vm_store.prune_older_than(db, t2) == 0

    # health check
    health = vm_store.health_check()
    assert health["ok"] is True
    assert health["backend"] == "victoriametrics"

    vm_store.close()
    db.close()
    engine.dispose()


def test_victoriametrics_selector_and_app_health_integration(tmp_path):
    assert _build_promql_selector(5) == 'humon_metric{asset_id="5"}'
    assert (
        _build_promql_selector(5, ["infra.disk.mount./data.usage_pct"])
        == 'humon_metric{asset_id="5",metric="infra.disk.mount./data.usage_pct"}'
    )

    def degraded_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(503, text="unavailable")
        if request.url.path == "/api/v1/import":
            return httpx.Response(500, text="vm restarting")
        return httpx.Response(200, json={"status": "success", "data": {"result": []}})

    vm_store = VictoriaMetricsStore(
        base_url="http://vm.local:8428",
        transport=httpx.MockTransport(degraded_handler),
    )
    cfg = Settings(
        database_url=f"sqlite:///{tmp_path / 'app.db'}",
        metric_store="victoriametrics",
        vm_url="http://vm.local:8428",
        collector_mode="mock",
        admin_password="test-password",
    )
    app = create_app(settings=cfg, enable_scheduler=False, metric_store_override=vm_store)
    with TestClient(app) as client:
        # 即使 VM 瞬时不可用，mock 初始化仍通过快照表写入不崩溃，/api/health 准确返回 degraded
        resp = client.get("/api/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "degraded"
        assert body["metric_store"]["backend"] == "victoriametrics"
        assert body["metric_store"]["ok"] is False
