"""Flask dashboard and JSON API for infrastructure metrics."""
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, render_template, request

from config import HISTORY_LIMIT, HOSTNAME, MONITOR_INTERVAL, THRESHOLDS
from database import get_connection, init_db

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False
init_db()


def get_latest_metrics():
    with get_connection() as connection:
        row = connection.execute("SELECT * FROM metrics ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def get_history(period="1h"):
    periods = {"15m": timedelta(minutes=15), "1h": timedelta(hours=1),
               "6h": timedelta(hours=6), "24h": timedelta(hours=24),
               "7d": timedelta(days=7)}
    if period not in periods:
        period = "1h"
    cutoff = (datetime.now(timezone.utc) - periods[period]).isoformat(timespec="seconds")
    with get_connection() as connection:
        rows = connection.execute(
            """SELECT timestamp, cpu_usage, ram_usage, disk_usage, gpu_usage,
                      gpu_temperature, network_download, network_upload
               FROM metrics WHERE datetime(timestamp) >= datetime(?)
               ORDER BY id DESC LIMIT ?""",
            (cutoff, HISTORY_LIMIT),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def check_alerts(metrics):
    if not metrics:
        return []
    labels = {"cpu_usage": "CPU usage", "ram_usage": "RAM usage",
              "disk_usage": "Disk usage", "gpu_usage": "GPU usage",
              "gpu_temperature": "GPU temperature"}
    units = {"gpu_temperature": "°C"}
    alerts = []
    for key, threshold in THRESHOLDS.items():
        value = metrics.get(key)
        if value is not None and value >= threshold:
            alerts.append({"key": key, "name": labels[key], "value": value,
                           "threshold": threshold, "unit": units.get(key, "%"),
                           "severity": "critical" if value >= threshold + 10 else "warning"})
    return alerts


@app.get("/")
def dashboard():
    return render_template("dashboard.html", hostname=HOSTNAME)


@app.get("/api/metrics")
def metrics_api():
    latest = get_latest_metrics()
    alerts = check_alerts(latest)
    return jsonify({"metrics": latest, "alerts": alerts,
                    "thresholds": THRESHOLDS, "server_time": datetime.now().astimezone().isoformat()})


@app.get("/api/history")
def history_api():
    period = request.args.get("period", "1h")
    return jsonify({"period": period, "data": get_history(period)})


@app.get("/api/health")
def health_api():
    latest = get_latest_metrics()
    if not latest:
        return jsonify({"status": "waiting", "message": "No measurements have been collected yet."}), 503
    try:
        timestamp = datetime.fromisoformat(latest["timestamp"])
        if timestamp.tzinfo is None:
            timestamp = timestamp.astimezone()
        age = (datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)).total_seconds()
    except (ValueError, TypeError):
        age = None
    online = age is not None and age <= max(30, MONITOR_INTERVAL * 3)
    return jsonify({"status": "online" if online else "stale", "last_seen": latest["timestamp"],
                    "age_seconds": round(age, 1) if age is not None else None,
                    "hostname": latest.get("hostname") or HOSTNAME})


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
