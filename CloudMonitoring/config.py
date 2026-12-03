"""Application configuration loaded from environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("MONITORING_DB_PATH", str(BASE_DIR / "monitoring.db"))).expanduser()
MONITOR_INTERVAL = max(1, int(os.getenv("MONITOR_INTERVAL", "5")))
HISTORY_LIMIT = max(10, int(os.getenv("HISTORY_LIMIT", "360")))
HOSTNAME = os.getenv("MONITOR_HOSTNAME", __import__("socket").gethostname())

THRESHOLDS = {
    "cpu_usage": float(os.getenv("CPU_THRESHOLD", "80")),
    "ram_usage": float(os.getenv("RAM_THRESHOLD", "85")),
    "disk_usage": float(os.getenv("DISK_THRESHOLD", "90")),
    "gpu_usage": float(os.getenv("GPU_THRESHOLD", "90")),
    "gpu_temperature": float(os.getenv("GPU_TEMP_THRESHOLD", "85")),
}
CLOUD_API_URL = os.getenv("CLOUD_API_URL", "https://cloud-monitoring-sphinxs.fly.dev/api/agent")
AGENT_TOKEN_PATH = BASE_DIR / ".agent_token"
