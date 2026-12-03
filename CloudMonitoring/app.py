
"""Flask dashboard and JSON API for multi-host infrastructure monitoring."""

import hmac
import math
import os
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, render_template, request

from config import HISTORY_LIMIT, HOSTNAME, MONITOR_INTERVAL, THRESHOLDS
from database import get_connection, init_db, insert_metric


app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

AGENT_TOKEN = os.getenv("MONITOR_AGENT_TOKEN", "")

init_db()


# --------------------------------------------------
# Database queries
# --------------------------------------------------

def get_latest_metrics(hostname=None):

    with get_connection() as connection:

        if hostname:
            row = connection.execute(
                """
                SELECT *
                FROM metrics
                WHERE hostname = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (hostname,),
            ).fetchone()

        else:
            row = connection.execute(
                """
                SELECT *
                FROM metrics
                ORDER BY id DESC
                LIMIT 1
                """
            ).fetchone()

    return dict(row) if row else None


def get_history(period="1h", hostname=None):

    periods = {
        "15m": timedelta(minutes=15),
        "1h": timedelta(hours=1),
        "6h": timedelta(hours=6),
        "24h": timedelta(hours=24),
        "7d": timedelta(days=7),
    }

    if period not in periods:
        period = "1h"

    cutoff = (
        datetime.now(timezone.utc) - periods[period]
    ).isoformat(timespec="seconds")

    with get_connection() as connection:

        if hostname:
            rows = connection.execute(
                """
                SELECT timestamp, cpu_usage, ram_usage, disk_usage,
                       gpu_usage, gpu_temperature,
                       network_download, network_upload
                FROM metrics
                WHERE datetime(timestamp) >= datetime(?)
                  AND hostname = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (cutoff, hostname, HISTORY_LIMIT),
            ).fetchall()

        else:
            rows = connection.execute(
                """
                SELECT timestamp, cpu_usage, ram_usage, disk_usage,
                       gpu_usage, gpu_temperature,
                       network_download, network_upload
                FROM metrics
                WHERE datetime(timestamp) >= datetime(?)
                ORDER BY id DESC
                LIMIT ?
                """,
                (cutoff, HISTORY_LIMIT),
            ).fetchall()

    return [dict(row) for row in reversed(rows)]


# --------------------------------------------------
# Host status and discovery
# --------------------------------------------------

def calculate_host_status(timestamp):

    try:
        parsed = datetime.fromisoformat(timestamp)

        if parsed.tzinfo is None:
            parsed = parsed.astimezone()

        age = (
            datetime.now(timezone.utc)
            - parsed.astimezone(timezone.utc)
        ).total_seconds()

    except (ValueError, TypeError):
        age = None

    online = (
        age is not None
        and age <= max(30, MONITOR_INTERVAL * 3)
    )

    return {
        "status": "online" if online else "offline",
        "age_seconds": round(age, 1) if age is not None else None,
    }


def get_hosts():

    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT m.hostname, m.os_name, m.timestamp
            FROM metrics AS m
            INNER JOIN (
                SELECT hostname, MAX(id) AS latest_id
                FROM metrics
                WHERE hostname IS NOT NULL
                  AND TRIM(hostname) != ''
                GROUP BY hostname
            ) AS latest
            ON m.id = latest.latest_id
            ORDER BY m.hostname
            """
        ).fetchall()

    hosts = []

    for row in rows:
        item = dict(row)
        item.update(calculate_host_status(item["timestamp"]))
        hosts.append(item)

    return hosts


# --------------------------------------------------
# Alerts
# --------------------------------------------------

def check_alerts(metrics):

    if not metrics:
        return []

    labels = {
        "cpu_usage": "CPU usage",
        "ram_usage": "RAM usage",
        "disk_usage": "Disk usage",
        "gpu_usage": "GPU usage",
        "gpu_temperature": "GPU temperature",
    }

    units = {"gpu_temperature": "°C"}

    alerts = []

    for key, threshold in THRESHOLDS.items():

        value = metrics.get(key)

        if value is not None and value >= threshold:

            alerts.append({
                "key": key,
                "name": labels[key],
                "value": value,
                "threshold": threshold,
                "unit": units.get(key, "%"),
                "severity": (
                    "critical"
                    if value >= threshold + 10
                    else "warning"
                ),
            })

    return alerts


# --------------------------------------------------
# Input validation
# --------------------------------------------------

def valid_number(value, minimum=0, maximum=100):

    if isinstance(value, bool):
        return False

    if not isinstance(value, (int, float)):
        return False

    return (
        math.isfinite(value)
        and minimum <= value <= maximum
    )


# --------------------------------------------------
# Dashboard
# --------------------------------------------------

@app.get("/")
def dashboard():

    return render_template(
        "dashboard.html",
        hostname=HOSTNAME,
    )


# --------------------------------------------------
# Hosts API
# --------------------------------------------------

@app.get("/api/hosts")
def hosts_api():

    hosts = get_hosts()

    return jsonify({
        "hosts": hosts,
        "total": len(hosts),
    })


# --------------------------------------------------
# Metrics API
# --------------------------------------------------

@app.get("/api/metrics")
def metrics_api():

    hostname = request.args.get("host")

    latest = get_latest_metrics(hostname)
    alerts = check_alerts(latest)

    return jsonify({
        "metrics": latest,
        "alerts": alerts,
        "thresholds": THRESHOLDS,
        "selected_host": hostname,
        "server_time": datetime.now().astimezone().isoformat(),
    })


# --------------------------------------------------
# History API
# --------------------------------------------------

@app.get("/api/history")
def history_api():

    period = request.args.get("period", "1h")
    hostname = request.args.get("host")

    return jsonify({
        "period": period,
        "host": hostname,
        "data": get_history(period, hostname),
    })


# --------------------------------------------------
# Health API
# --------------------------------------------------

@app.get("/api/health")
def health_api():

    hostname = request.args.get("host")

    latest = get_latest_metrics(hostname)

    if not latest:

        return jsonify({
            "status": "waiting",
            "message": "No measurements have been collected yet.",
            "hostname": hostname,
        }), 503

    status_data = calculate_host_status(latest["timestamp"])

    return jsonify({
        "status": status_data["status"],
        "last_seen": latest["timestamp"],
        "age_seconds": status_data["age_seconds"],
        "hostname": latest.get("hostname") or HOSTNAME,
    })


# --------------------------------------------------
# Remote Agent API
# --------------------------------------------------

@app.post("/api/agent")
def receive_agent_metrics():

    if not AGENT_TOKEN:

        return jsonify({
            "error": "Agent authentication is not configured."
        }), 503

    supplied_token = request.headers.get("X-Agent-Token", "")

    if not hmac.compare_digest(supplied_token, AGENT_TOKEN):

        return jsonify({
            "error": "Unauthorized"
        }), 401

    data = request.get_json(silent=True)

    if not isinstance(data, dict):

        return jsonify({
            "error": "Invalid JSON payload"
        }), 400

    hostname = data.get("hostname")
    os_name = data.get("os")

    if (
        not isinstance(hostname, str)
        or not hostname.strip()
        or not isinstance(os_name, str)
        or not os_name.strip()
    ):

        return jsonify({
            "error": "hostname and os are required."
        }), 400

    # Validate CPU, RAM and Disk
    for key in ("cpu", "ram", "disk"):

        if not valid_number(data.get(key)):

            return jsonify({
                "error": f"Invalid metric: {key}"
            }), 400

    # Validate optional GPU and network speed metrics
    optional_metrics = {
        "gpu_usage": (0, 100),
        "gpu_temperature": (0, 150),
        "gpu_memory_used": (0, 1_000_000_000),
        "gpu_memory_total": (0, 1_000_000_000),
        "network_download": (0, 1_000_000_000),
        "network_upload": (0, 1_000_000_000),
    }

    for key, (minimum, maximum) in optional_metrics.items():

        value = data.get(key)

        if value is not None and not valid_number(
            value, minimum, maximum
        ):

            return jsonify({
                "error": f"Invalid metric: {key}"
            }), 400

    # Validate total network bytes
    network_sent = data.get("network_sent", 0)
    network_received = data.get("network_received", 0)

    for key, value in (
        ("network_sent", network_sent),
        ("network_received", network_received),
    ):

        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
        ):

            return jsonify({
                "error": f"Invalid metric: {key}"
            }), 400

    # Build database metric
    metric = {
        "timestamp": datetime.now(timezone.utc).astimezone().isoformat(
            timespec="seconds"
        ),

        "hostname": hostname.strip(),
        "os_name": os_name.strip(),

        "cpu_usage": float(data["cpu"]),
        "ram_usage": float(data["ram"]),
        "disk_usage": float(data["disk"]),

        "gpu_usage": data.get("gpu_usage"),
        "gpu_temperature": data.get("gpu_temperature"),
        "gpu_memory_used": data.get("gpu_memory_used"),
        "gpu_memory_total": data.get("gpu_memory_total"),

        "network_download": data.get("network_download"),
        "network_upload": data.get("network_upload"),

        "network_bytes_sent": network_sent,
        "network_bytes_recv": network_received,
    }

    try:

        insert_metric(metric)

    except Exception:

        app.logger.exception(
            "Failed to save remote agent metrics"
        )

        return jsonify({
            "error": "Could not save metrics."
        }), 500

    return jsonify({
        "status": "success",
        "message": "Metrics received successfully.",
        "hostname": hostname.strip(),
    }), 201


# --------------------------------------------------
# Run application
# --------------------------------------------------

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False,
    )
