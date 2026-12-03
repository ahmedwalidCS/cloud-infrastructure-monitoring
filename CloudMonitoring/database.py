
"""SQLite helpers and backwards-compatible schema initialization."""
import sqlite3
from contextlib import contextmanager
from config import DB_PATH


@contextmanager
def get_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(DB_PATH), timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    try:
        yield connection
    finally:
        connection.close()


def init_db():
    with get_connection() as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS metrics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                cpu_usage REAL,
                ram_usage REAL,
                disk_usage REAL,
                gpu_usage REAL,
                gpu_temperature REAL,
                gpu_memory_used REAL,
                gpu_memory_total REAL,
                network_download REAL,
                network_upload REAL,
                network_bytes_sent INTEGER,
                network_bytes_recv INTEGER
            )
        """)

        existing = {
            row[1] for row in connection.execute("PRAGMA table_info(metrics)")
        }

        additions = {
            "gpu_usage": "REAL",
            "gpu_temperature": "REAL",
            "gpu_memory_used": "REAL",
            "gpu_memory_total": "REAL",
            "network_download": "REAL",
            "network_upload": "REAL",
            "network_bytes_sent": "INTEGER",
            "network_bytes_recv": "INTEGER",
            "network_interface": "TEXT",
            "hostname": "TEXT",
            "os_name": "TEXT",
        }

        for name, kind in additions.items():
            if name not in existing:
                connection.execute(
                    f"ALTER TABLE metrics ADD COLUMN {name} {kind}"
                )

        # Index for timestamp-based history queries
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_metrics_timestamp
            ON metrics(timestamp)
        """)

        # Index for filtering metrics by device and timestamp
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_metrics_hostname_timestamp
            ON metrics(hostname, timestamp)
        """)

        connection.commit()


def insert_metric(metric):
    fields = (
        "timestamp",
        "cpu_usage",
        "ram_usage",
        "disk_usage",
        "gpu_usage",
        "gpu_temperature",
        "gpu_memory_used",
        "gpu_memory_total",
        "network_download",
        "network_upload",
        "network_bytes_sent",
        "network_bytes_recv",
        "network_interface",
        "hostname",
        "os_name",
    )

    placeholders = ", ".join("?" for _ in fields)
    columns = ", ".join(fields)

    with get_connection() as connection:
        connection.execute(
            f"INSERT INTO metrics ({columns}) VALUES ({placeholders})",
            tuple(metric.get(field) for field in fields),
        )
        connection.commit()
