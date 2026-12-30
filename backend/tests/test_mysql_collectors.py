from __future__ import annotations

import asyncio
import datetime as dt
from pathlib import Path

from fastapi.testclient import TestClient

from app.collectors.mock import derive_asset_status
from app.collectors.mysql import MySQLCollector, MySQLExporterCollector
from app.config import Settings, load_yaml_config
from app.main import create_app

MYSQLD_EXPORTER_T1 = """
# HELP mysql_up Whether the MySQL server is up.
mysql_up 1
mysql_version_info{innodb_version="8.0.36",version="8.0.36"} 1
mysql_global_status_threads_connected 40
mysql_global_variables_max_connections 200
mysql_global_status_threads_running 6
mysql_global_status_questions 10000
mysql_global_status_commands_total{command="commit"} 2000
mysql_global_status_commands_total{command="rollback"} 100
mysql_global_status_slow_queries 12
mysql_global_status_innodb_buffer_pool_read_requests 100000
mysql_global_status_innodb_buffer_pool_reads 1000
mysql_global_status_innodb_row_lock_current_waits 2
mysql_global_status_innodb_row_lock_time_avg 18
mysql_info_schema_innodb_metrics_lock_lock_deadlocks_total 5
mysql_slave_status_slave_io_running{channel_name="ch1"} 1
mysql_slave_status_slave_sql_running{channel_name="ch1"} 1
mysql_slave_status_seconds_behind_master{channel_name="ch1"} 0.5
"""

MYSQLD_EXPORTER_T2 = """
mysql_up 1
mysql_global_status_threads_connected 50
mysql_global_variables_max_connections 200
mysql_global_status_threads_running 9
mysql_global_status_questions 11200
mysql_global_status_commands_total{command="commit"} 2350
mysql_global_status_commands_total{command="rollback"} 150
mysql_global_status_slow_queries 14
mysql_global_status_innodb_buffer_pool_read_requests 110000
mysql_global_status_innodb_buffer_pool_reads 1100
mysql_global_status_innodb_row_lock_current_waits 6
mysql_global_status_innodb_row_lock_time_avg 45
mysql_info_schema_innodb_metrics_lock_lock_deadlocks_total 7
mysql_slave_status_slave_io_running{channel_name="ch1"} 1
mysql_slave_status_slave_sql_running{channel_name="ch1"} 1
mysql_slave_status_seconds_behind_master{channel_name="ch1"} 1.2
mysql_slave_status_slave_io_running{channel_name="ch2"} 1
mysql_slave_status_slave_sql_running{channel_name="ch2"} 0
mysql_slave_status_seconds_behind_master{channel_name="ch2"} 8.5
"""


def _login_headers(client: TestClient) -> dict:
    resp = client.post("/api/auth/login", json={"username": "admin", "password": "secret-password"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def test_yaml_env_var_expansion(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TEST_MYSQL_PASS", "s3cr3t-pass")
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
assets:
  - asset_key: prod-mysql-01
    collector_type: mysql
    target: 10.0.0.21:3306
    mysql:
      user: ${TEST_MYSQL_USER:-humon_ro}
      password: ${TEST_MYSQL_PASS}
""",
        encoding="utf-8",
    )
    data = load_yaml_config(str(cfg_file))
    mysql_cfg = data["assets"][0]["mysql"]
    assert mysql_cfg["user"] == "humon_ro"
    assert mysql_cfg["password"] == "s3cr3t-pass"


def test_mysql_collector_extract_and_replication_states() -> None:
    collector = MySQLCollector()
    t1 = dt.datetime(2026, 12, 29, 8, 0, 0)
    t2 = dt.datetime(2026, 12, 29, 8, 0, 10)

    # MySQL 5.7 风格 SHOW SLAVE STATUS（正常复制）
    m1 = dict(
        (name, val)
        for name, val, _ in collector.extract_from_snapshot(
            "db-replica-1",
            status_map={
                "Threads_connected": "60",
                "Threads_running": "5",
                "Questions": "5000",
                "Com_commit": "1000",
                "Com_rollback": "50",
                "Slow_queries": "4",
                "Innodb_buffer_pool_read_requests": "50000",
                "Innodb_buffer_pool_reads": "500",
                "Innodb_row_lock_current_waits": "1",
                "Innodb_row_lock_time_avg": "12",
                "Innodb_deadlocks": "3",
            },
            variables_map={"max_connections": "200", "version": "5.7.44"},
            replica_rows=[
                {
                    "Slave_IO_Running": "Yes",
                    "Slave_SQL_Running": "Yes",
                    "Seconds_Behind_Master": 1,
                    "Master_Host": "10.0.0.20",
                    "Master_Port": 3306,
                    "Last_IO_Error": "",
                    "Last_SQL_Error": "",
                }
            ],
            collected_at=t1,
        )
    )
    assert m1["db.up"] == 1.0
    assert m1["db.connections.active"] == 60.0
    assert m1["db.connections.usage_pct"] == 30.0
    assert m1["db.threads.running"] == 5.0
    assert m1["db.cache.hit_pct"] == 99.0
    assert m1["db.locks.waiting"] == 1.0
    assert m1["db.locks.wait_avg_ms"] == 12.0
    assert m1["db.replication.io_running"] == 1.0
    assert m1["db.replication.sql_running"] == 1.0
    assert m1["db.replication.lag_s"] == 1.0
    assert "db.qps" not in m1
    assert derive_asset_status("db", m1) == "healthy"

    # MySQL 8.0+ SHOW REPLICA STATUS（SQL 线程中断 + 报错）
    m2 = dict(
        (name, val)
        for name, val, _ in collector.extract_from_snapshot(
            "db-replica-1",
            status_map={
                "Threads_connected": "80",
                "Threads_running": "12",
                "Questions": "6500",
                "Com_commit": "1250",
                "Com_rollback": "100",
                "Slow_queries": "6",
                "Innodb_buffer_pool_read_requests": "60000",
                "Innodb_buffer_pool_reads": "700",
                "Innodb_row_lock_current_waits": "11",
                "Innodb_row_lock_time_avg": "180",
                "Innodb_deadlocks": "5",
            },
            variables_map={"max_connections": "200", "version": "8.0.36"},
            replica_rows=[
                {
                    "Replica_IO_Running": "Yes",
                    "Replica_SQL_Running": "No",
                    "Seconds_Behind_Source": None,
                    "Source_Host": "10.0.0.20",
                    "Source_Port": 3306,
                    "Last_IO_Error": "",
                    "Last_SQL_Error": "Error 'Duplicate entry' on query",
                }
            ],
            collected_at=t2,
        )
    )
    # delta_q = 1500 / 10s = 150.0; delta_t = 300 / 10s = 30.0; delta_slow = 2 / 10s * 60 = 12.0/m
    assert m2["db.qps"] == 150.0
    assert m2["db.tps"] == 30.0
    assert m2["db.slow_queries.rate"] == 12.0
    # delta_req = 10000, delta_reads = 200 => 98.0%
    assert m2["db.cache.hit_pct"] == 98.0
    assert m2["db.locks.waiting"] == 11.0
    assert m2["db.locks.wait_avg_ms"] == 180.0
    # delta_dl = 2 / 10s * 60 = 12.0/m
    assert m2["db.deadlocks.rate"] == 12.0
    assert m2["db.replication.io_running"] == 1.0
    assert m2["db.replication.sql_running"] == 0.0
    assert "db.replication.lag_s" not in m2
    assert derive_asset_status("db", m2) == "critical"

    diag = collector.get_diagnostics("db-replica-1")
    assert diag["mysql_version"] == "8.0.36"
    assert diag["source_host"] == "10.0.0.20:3306"
    assert "Duplicate entry" in diag["replication_error"]


def test_mysqld_exporter_parser_deltas_and_multichannel() -> None:
    collector = MySQLExporterCollector()
    t1 = dt.datetime(2026, 12, 29, 8, 0, 0)
    t2 = dt.datetime(2026, 12, 29, 8, 0, 10)

    m1 = dict((n, v) for n, v, _ in collector.extract_metrics("exp-db-1", MYSQLD_EXPORTER_T1, t1))
    assert m1["db.up"] == 1.0
    assert m1["db.connections.active"] == 40.0
    assert m1["db.connections.usage_pct"] == 20.0
    assert m1["db.replication.io_running"] == 1.0
    assert m1["db.replication.sql_running"] == 1.0
    assert m1["db.replication.lag_s"] == 0.5
    assert derive_asset_status("db", m1) == "healthy"
    assert collector.get_diagnostics("exp-db-1")["mysql_version"] == "8.0.36"

    m2 = dict((n, v) for n, v, _ in collector.extract_metrics("exp-db-1", MYSQLD_EXPORTER_T2, t2))
    # delta_q = 1200 / 10s = 120; delta_t = 400 / 10s = 40; delta_slow = 2 / 10s * 60 = 12/m
    assert m2["db.qps"] == 120.0
    assert m2["db.tps"] == 40.0
    assert m2["db.slow_queries.rate"] == 12.0
    assert m2["db.cache.hit_pct"] == 99.0
    assert m2["db.locks.waiting"] == 6.0
    assert m2["db.locks.wait_avg_ms"] == 45.0
    assert m2["db.deadlocks.rate"] == 12.0
    assert derive_asset_status("db", {"db.up": 1.0, "db.locks.waiting": 4.0}) == "warning"
    assert derive_asset_status("db", {"db.up": 1.0, "db.locks.waiting": 10.0}) == "critical"
    assert derive_asset_status("db", {"db.up": 1.0, "db.cache.hit_pct": 82.0}) == "warning"
    # 多通道汇总：sql_running 取 min=0, lag_s 取 max=8.5
    assert m2["db.replication.io_running"] == 1.0
    assert m2["db.replication.sql_running"] == 0.0
    assert m2["db.replication.lag_s"] == 8.5
    assert derive_asset_status("db", m2) == "critical"

    # mysql_up 0 => down
    m_down = dict((n, v) for n, v, _ in collector.extract_metrics("exp-db-1", "mysql_up 0\n", t2))
    assert m_down == {"db.up": 0.0}
    assert derive_asset_status("db", m_down) == "down"


def test_declarative_mysql_sanitizes_credentials_and_triggers_alert(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("MYSQL_TEST_SECRET", "top-secret-password-999")
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
environments:
  - code: prod
    name: Production
    region: az-1
assets:
  - asset_key: prod-mysql-replica
    env: prod
    category: db
    asset_type: mysql
    name: mysql-replica-01
    collector_type: mysql
    target: mysql://monitor_ro:${MYSQL_TEST_SECRET}@10.0.0.22:3306
    labels:
      engine: mysql
      role: replica
alert_rules:
  - name: MySQL Replication SQL Stopped
    severity: critical
    selector:
      category: db
      asset_type: mysql
    metric_name: db.replication.sql_running
    operator: "=="
    threshold: 0
    for_count: 1
    cooldown_seconds: 300
    is_enabled: true
""",
        encoding="utf-8",
    )

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'mysql.db'}",
        config_path=str(cfg_file),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        collector_mode="real",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    # Mock 底层 MySQL 查询（不访问真实网络），模拟从库 SQL 线程中断
    def _fake_query(cfg):
        assert cfg.host == "10.0.0.22"
        assert cfg.port == 3306
        assert cfg.user == "monitor_ro"
        assert cfg.password == "top-secret-password-999"
        return (
            {
                "threads_connected": "25",
                "threads_running": "2",
                "questions": "3000",
                "slow_queries": "1",
                "innodb_buffer_pool_read_requests": "20000",
                "innodb_buffer_pool_reads": "100",
            },
            {"max_connections": "100", "version": "8.0.36"},
            [
                {
                    "Replica_IO_Running": "Yes",
                    "Replica_SQL_Running": "No",
                    "Seconds_Behind_Source": None,
                    "Source_Host": "10.0.0.21",
                    "Source_Port": 3306,
                    "Last_IO_Error": "",
                    "Last_SQL_Error": "Slave SQL thread stopped due to duplicate key",
                }
            ],
            "",
        )

    monkeypatch.setattr(app.state.mysql_collector, "_query_instance", _fake_query)

    with app.state.session_factory() as db:
        written = asyncio.run(app.state.mysql_collector.collect_once(db, app.state.metric_store))
        assert written >= 6
        eval_res = app.state.alert_engine.evaluate(db, app.state.metric_store)
        assert eval_res["fired"] == 1

    with TestClient(app) as client:
        headers = _login_headers(client)
        assets = client.get("/api/assets?env=prod&category=db", headers=headers).json()
        assert len(assets) == 1
        asset = assets[0]
        # 密码绝不可泄漏到 target
        assert asset["target"] == "10.0.0.22:3306"
        assert "top-secret-password-999" not in str(asset)
        assert asset["status"] == "critical"
        assert asset["active_alerts"] == 1
        assert asset["metrics"]["db.replication.sql_running"]["value"] == 0.0

        detail = client.get(f"/api/assets/{asset['id']}?range=1h", headers=headers).json()
        assert "top-secret-password-999" not in str(detail)
        assert detail["has_replication"] is True
        assert detail["diagnostics"]["source_host"] == "10.0.0.21:3306"
        assert "duplicate key" in detail["diagnostics"]["replication_error"]


def test_standalone_mysql_has_no_replication_and_promoted_replica_clears_flag(
    tmp_path: Path, monkeypatch
) -> None:
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
environments:
  - code: prod
    name: Production
    region: az-1
assets:
  - asset_key: prod-mysql-standalone
    env: prod
    category: db
    asset_type: mysql
    name: mysql-standalone
    collector_type: mysql
    target: 10.0.0.31:3306
    mysql:
      user: monitor_ro
      password: test-password
""",
        encoding="utf-8",
    )
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'standalone.db'}",
        config_path=str(cfg_file),
        jwt_secret="test-secret-key-at-least-32-bytes-long",
        admin_username="admin",
        admin_password="secret-password",
        collector_mode="real",
    )
    app = create_app(settings=settings, enable_scheduler=False)

    def _query_standalone(_cfg):
        return (
            {"threads_connected": "15", "threads_running": "1", "questions": "1000"},
            {"max_connections": "100", "version": "8.0.36"},
            [],
            "",
        )

    monkeypatch.setattr(app.state.mysql_collector, "_query_instance", _query_standalone)
    with app.state.session_factory() as db:
        asyncio.run(app.state.mysql_collector.collect_once(db, app.state.metric_store))

    with TestClient(app) as client:
        headers = _login_headers(client)
        assets = client.get("/api/assets?env=prod&category=db", headers=headers).json()
        assert len(assets) == 1
        assert assets[0]["has_replication"] is False
        assert "db.replication.lag_s" not in assets[0]["metrics"]
        assert "db.replication.io_running" not in assets[0]["metrics"]

        detail = client.get(f"/api/assets/{assets[0]['id']}?range=1h", headers=headers).json()
        assert detail["has_replication"] is False
        assert "db.replication.lag_s" not in detail["series"]
