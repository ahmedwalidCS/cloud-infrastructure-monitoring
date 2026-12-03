# Infrastructure Monitor

A local host-monitoring dashboard built with Python, Flask, SQLite and psutil. The existing SQLite database is migrated in place; existing measurements are preserved.

## Features

- CPU, RAM, disk, optional NVIDIA GPU/VRAM/temperature metrics.
- Network throughput and cumulative traffic across active interfaces.
- Cross-platform disk selection (Windows system drive / Unix root filesystem).
- Live dashboard updates without a full page reload.
- Historical resource charts (15 minutes, 1 hour, 6 hours, 24 hours, 7 days).
- Threshold alerts and a collector freshness/health indicator.
- JSON endpoints: `/api/metrics`, `/api/history`, `/api/health`.
- SQLite WAL mode, busy timeout, schema migration and timestamp index.

## Setup

Python 3.10+ is recommended.

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

## Run

Open two terminals in this directory:

```bash
python monitor.py
```

```bash
python app.py
```

Open http://127.0.0.1:5000. The collector and dashboard use the same database file beside the application by default.

## Configuration

Copy `.env.example` as a reference and set the listed environment variables in your shell. The application does not automatically load `.env` files; export the variables before starting the processes.

## Notes and limitations

- NVIDIA metrics require a supported NVIDIA driver and NVML. CPU/RAM/disk/network collection continues if GPU monitoring is unavailable.
- The chart library and web fonts are loaded from CDNs, so the dashboard's charts/fonts need internet access. The metrics API and collector remain local.
- This release is intended for trusted local use. Before exposing it to a LAN or the internet, add authentication, CSRF/security headers as appropriate, HTTPS, and a production WSGI server. Flask's built-in development server is not for production.
- Network counters aggregate active non-loopback interfaces; they are host-level counters, not packet inspection or intrusion detection.
- The health endpoint considers samples older than 30 seconds stale. Increase that threshold if you configure a much longer collection interval.
