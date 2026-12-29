# Humon

**Human-friendly Ops Monitoring — Inspired by the Vigilant Meerkat**

[中文](README.md) | [English](README.en.md)

**Humon** (named after the vigilant meerkat, *Húmēng*, combined with *Monitoring*) is a lightweight, open-source operations monitoring workbench licensed under **Apache-2.0**.  
It combines proven observability abstractions (`Asset + Labels`, Alertmanager-style debounce & grouping, and Config-as-Code) with single-container server deployment and a tiny static Go push agent.

## Key Features

- **Dark-Mode Ops Workbench**: High-contrast semantic status palette, tabular monospace metrics, Recharts drill-down drawer (USE / RED golden signals), and built-in **Chinese / English UI toggle**.
- **Unified Multi-Source Ingestion**:
  - **`humon-agent` (Go Static Push Agent)**: ~6.5MB zero-dependency binary collecting CPU, memory, disk, network throughput, and load average. Supports Bearer token auth, **automatic asset registration**, jittered push intervals, and server-side heartbeat watchdog offline detection.
  - **`MockCollector`**: Ready-to-explore demo dataset with one-click anomaly spike simulation for testing end-to-end alert flows.
  - **`NodeExporterCollector` (Pull)**: Optional compatibility with existing Prometheus `node_exporter` endpoints (`:9100/metrics`).
- **Alertmanager-Style Engine**: Label Selector matching, consecutive hit debounce (`for_count`), cooldown suppression, short-window **alert grouping**, acknowledge/silence actions, automatic recovery notifications, and **WeCom (Enterprise WeChat) Webhook** delivery with connectivity test.
- **Clean Public/Private Separation**: Keep private `.env`, `config.yaml`, and SQLite data outside Git (all gitignored).
- **Minimal Storage Footprint**: Runs on `SQLite (WAL)` out of the box behind a thin `MetricStore` interface ready for future backends such as VictoriaMetrics or PostgreSQL.

## Quick Start (Docker Compose)

```bash
cp .env.example .env
# Set strong values for HUMON_JWT_SECRET, HUMON_ADMIN_PASSWORD, and HUMON_AGENT_TOKEN
docker compose up -d --build
```

Open `http://localhost:8000` in your browser. If `HUMON_ADMIN_PASSWORD` is left blank, Humon generates a one-time random password on first boot and logs it (`docker compose logs humon`).

## Deploying `humon-agent` (Go)

1. Cross-compile a static Linux binary:
```bash
cd agent
make build-linux-amd64
```

2. Run it on any internal host (no inbound ports required on monitored nodes; assets auto-register on first push):
```bash
HUMON_SERVER=http://10.0.0.10:8000 \
HUMON_TOKEN=your-agent-token \
HUMON_ENV=prod \
HUMON_LABELS=role=api,zone=az-a \
./humon-agent-linux-amd64
```

## Local Development

```bash
# 1. Backend (Python 3.9+)
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
PYTHONPATH=backend HUMON_ADMIN_PASSWORD=dev-pass HUMON_AGENT_TOKEN=dev-token \
  backend/.venv/bin/uvicorn app.main:app --reload --port 8000

# 2. Frontend (Node 20+)
cd frontend && npm install && npm run dev

# 3. Go Agent
cd agent && go run ./cmd/humon-agent --server http://127.0.0.1:8000 --token dev-token --env prod
```

## License

Licensed under the [Apache-2.0 License](LICENSE).
