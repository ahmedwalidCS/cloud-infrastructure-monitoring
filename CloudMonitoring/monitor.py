
"""Cross-platform system metrics collector. Run with: python monitor.py"""

import platform
import os
import signal
import sys
import time
import json
import urllib.request
import urllib.error

from datetime import datetime, timezone

import psutil

from config import (
    HOSTNAME,
    MONITOR_INTERVAL,
    CLOUD_API_URL,
    AGENT_TOKEN_PATH,
)

from database import init_db, insert_metric

try:
    import pynvml
except ImportError:
    pynvml = None


# --------------------------------------------------
# GPU Monitoring
# --------------------------------------------------

class GPUMonitor:

    def __init__(self):
        self.handle = None
        self.initialized = False
        self.name = None

        if pynvml is None:
            print(
                "[INFO] NVIDIA monitoring unavailable "
                "(nvidia-ml-py is not installed)."
            )
            return

        try:
            pynvml.nvmlInit()
            self.initialized = True

            if pynvml.nvmlDeviceGetCount() > 0:
                self.handle = pynvml.nvmlDeviceGetHandleByIndex(0)

                raw_name = pynvml.nvmlDeviceGetName(self.handle)

                self.name = (
                    raw_name.decode(errors="replace")
                    if isinstance(raw_name, bytes)
                    else str(raw_name)
                )

                print(f"[INFO] NVIDIA GPU detected: {self.name}")

            else:
                print("[INFO] No NVIDIA GPU detected.")

        except Exception as error:
            print(f"[INFO] GPU monitoring unavailable: {error}")
            self.shutdown()

    def read(self):

        result = {
            "gpu_usage": None,
            "gpu_temperature": None,
            "gpu_memory_used": None,
            "gpu_memory_total": None,
        }

        if self.handle is None:
            return result

        try:
            utilization = pynvml.nvmlDeviceGetUtilizationRates(
                self.handle
            )

            temperature = pynvml.nvmlDeviceGetTemperature(
                self.handle,
                pynvml.NVML_TEMPERATURE_GPU
            )

            memory = pynvml.nvmlDeviceGetMemoryInfo(
                self.handle
            )

            result.update({
                "gpu_usage": float(utilization.gpu),

                "gpu_temperature": float(temperature),

                "gpu_memory_used": round(
                    memory.used / (1024 ** 2), 2
                ),

                "gpu_memory_total": round(
                    memory.total / (1024 ** 2), 2
                ),
            })

        except Exception as error:
            print(f"[WARN] Could not read GPU metrics: {error}")

        return result

    def shutdown(self):

        if self.initialized:
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass

            self.initialized = False


# --------------------------------------------------
# Cloud Authentication
# --------------------------------------------------

def load_agent_token():
    """Read the cloud authentication token from the local file."""

    try:
        token = AGENT_TOKEN_PATH.read_text(
            encoding="utf-8"
        ).strip()

        if not token:
            print("[WARN] Agent token file is empty.")
            return None

        return token

    except OSError as error:
        print(f"[WARN] Could not read agent token: {error}")
        return None


# --------------------------------------------------
# Cloud Upload
# --------------------------------------------------

def send_to_cloud(metric, token):
    """Send collected metrics to the remote cloud API."""

    if not token:
        return False

    if metric["disk_usage"] is None:
        print("[WARN] Cloud upload skipped: disk usage unavailable.")
        return False

    payload = {
        "hostname": metric["hostname"],
        "os": metric["os_name"],

        "cpu": metric["cpu_usage"],
        "ram": metric["ram_usage"],
        "disk": metric["disk_usage"],

        "gpu_usage": metric["gpu_usage"],
        "gpu_temperature": metric["gpu_temperature"],
        "gpu_memory_used": metric["gpu_memory_used"],
        "gpu_memory_total": metric["gpu_memory_total"],

        "network_download": metric["network_download"],
        "network_upload": metric["network_upload"],

        "network_sent": metric["network_bytes_sent"],
        "network_received": metric["network_bytes_recv"],
    }

    try:
        request_data = json.dumps(payload).encode("utf-8")

        request = urllib.request.Request(
            CLOUD_API_URL,
            data=request_data,
            headers={
                "Content-Type": "application/json",
                "X-Agent-Token": token,
            },
            method="POST",
        )

        with urllib.request.urlopen(
            request,
            timeout=10
        ) as response:

            if response.status == 201:
                print("[CLOUD] Metrics uploaded successfully.")
                return True

            print(
                f"[CLOUD] Unexpected HTTP status: {response.status}"
            )

            return False

    except urllib.error.HTTPError as error:

        print(
            f"[CLOUD ERROR] HTTP {error.code}: "
            f"{error.read().decode('utf-8', errors='replace')}"
        )

    except urllib.error.URLError as error:

        print(f"[CLOUD ERROR] Connection failed: {error.reason}")

    except Exception as error:

        print(f"[CLOUD ERROR] Upload failed: {error}")

    return False


# --------------------------------------------------
# Disk Monitoring
# --------------------------------------------------

def get_disk_usage():
    """Use the system drive on Windows and root filesystem on Unix-like OSes."""

    path = (
        os.environ.get("SystemDrive", "C:") + "\\"
        if platform.system() == "Windows"
        else "/"
    )

    try:
        return psutil.disk_usage(path).percent

    except (OSError, PermissionError):

        partitions = [
            p for p in psutil.disk_partitions(all=False)
            if p.fstype
        ]

        for partition in partitions:

            try:
                return psutil.disk_usage(
                    partition.mountpoint
                ).percent

            except (OSError, PermissionError):
                continue

        return None


# --------------------------------------------------
# Network Monitoring
# --------------------------------------------------

def get_network_snapshot():
    """Aggregate non-loopback interfaces and return the contributing interface names."""

    per_interface = psutil.net_io_counters(
        pernic=True
    ) or {}

    stats = psutil.net_if_stats()

    selected = {
        name: counters
        for name, counters in per_interface.items()
        if not name.lower().startswith(("lo", "loopback"))
        and (name not in stats or stats[name].isup)
    }

    if not selected:
        selected = per_interface

    sent = sum(
        item.bytes_sent for item in selected.values()
    )

    received = sum(
        item.bytes_recv for item in selected.values()
    )

    return (
        sent,
        received,
        ", ".join(sorted(selected)) or "N/A"
    )


# --------------------------------------------------
# Metrics Collection
# --------------------------------------------------

def collect_once(gpu_monitor, previous_network, previous_time):

    cpu = psutil.cpu_percent(interval=None)

    ram = psutil.virtual_memory().percent

    disk = get_disk_usage()

    gpu = gpu_monitor.read()

    sent, received, interface = get_network_snapshot()

    now = time.monotonic()

    elapsed = max(now - previous_time, 0.001)

    download = max(
        0,
        (received - previous_network[1]) / elapsed / 1024
    )

    upload = max(
        0,
        (sent - previous_network[0]) / elapsed / 1024
    )

    metric = {
        "timestamp": datetime.now(
            timezone.utc
        ).astimezone().isoformat(timespec="seconds"),

        "cpu_usage": round(cpu, 2),

        "ram_usage": round(ram, 2),

        "disk_usage": (
            round(disk, 2)
            if disk is not None
            else None
        ),

        "network_download": round(download, 2),

        "network_upload": round(upload, 2),

        "network_bytes_sent": sent,

        "network_bytes_recv": received,

        "network_interface": interface,

        "hostname": HOSTNAME,

        "os_name": f"{platform.system()} {platform.release()}",

        **gpu,
    }

    return metric, (sent, received), now


# --------------------------------------------------
# Main Agent
# --------------------------------------------------

def main():

    init_db()

    # Read the cloud authentication token.
    agent_token = load_agent_token()

    if agent_token:
        print("[INFO] Cloud agent authentication loaded.")
    else:
        print(
            "[WARN] Cloud upload disabled. "
            "Local monitoring will continue."
        )

    psutil.cpu_percent(interval=None)

    gpu_monitor = GPUMonitor()

    previous_network = get_network_snapshot()[:2]

    previous_time = time.monotonic()

    stopping = False

    def request_stop(_signum, _frame):

        nonlocal stopping

        stopping = True

    signal.signal(signal.SIGINT, request_stop)

    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_stop)

    print("\n=== Infrastructure Monitoring Agent ===")

    print(
        f"Host: {HOSTNAME} | "
        f"OS: {platform.system()} | "
        f"Interval: {MONITOR_INTERVAL}s"
    )

    print(f"Cloud API: {CLOUD_API_URL}")

    print("Monitoring started. Press Ctrl+C to stop.\n")

    try:

        while not stopping:

            started = time.monotonic()

            metric, previous_network, previous_time = collect_once(
                gpu_monitor,
                previous_network,
                previous_time
            )

            # Save metrics locally first.
            insert_metric(metric)

            print("[LOCAL] Metrics saved successfully.")

            # Upload all supported metrics to the cloud.
            send_to_cloud(metric, agent_token)

            gpu_text = (
                "N/A"
                if metric["gpu_usage"] is None
                else f"{metric['gpu_usage']:.0f}%"
            )

            disk_text = (
                "N/A"
                if metric["disk_usage"] is None
                else f"{metric['disk_usage']:.1f}%"
            )

            print(
                f"[{metric['timestamp']}] "
                f"CPU {metric['cpu_usage']:.1f}% | "
                f"RAM {metric['ram_usage']:.1f}% | "
                f"Disk {disk_text} | "
                f"GPU {gpu_text} | "
                f"↓ {metric['network_download']:.1f} KB/s "
                f"↑ {metric['network_upload']:.1f} KB/s"
            )

            remaining = MONITOR_INTERVAL - (
                time.monotonic() - started
            )

            if remaining > 0:
                time.sleep(remaining)

    except Exception as error:

        print(
            f"[ERROR] Monitoring stopped due to an unexpected error: {error}",
            file=sys.stderr
        )

        raise

    finally:

        gpu_monitor.shutdown()

        print("\nMonitoring stopped cleanly.")


if __name__ == "__main__":
    main()
