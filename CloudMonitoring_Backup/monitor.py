"""Cross-platform system metrics collector. Run with: python monitor.py"""
import platform
import os
import signal
import sys
import time
from datetime import datetime, timezone

import psutil

from config import HOSTNAME, MONITOR_INTERVAL
from database import init_db, insert_metric

try:
    import pynvml
except ImportError:
    pynvml = None


class GPUMonitor:
    def __init__(self):
        self.handle = None
        self.initialized = False
        self.name = None
        if pynvml is None:
            print("[INFO] NVIDIA monitoring unavailable (nvidia-ml-py is not installed).")
            return
        try:
            pynvml.nvmlInit()
            self.initialized = True
            if pynvml.nvmlDeviceGetCount() > 0:
                self.handle = pynvml.nvmlDeviceGetHandleByIndex(0)
                raw_name = pynvml.nvmlDeviceGetName(self.handle)
                self.name = raw_name.decode(errors="replace") if isinstance(raw_name, bytes) else str(raw_name)
                print(f"[INFO] NVIDIA GPU detected: {self.name}")
            else:
                print("[INFO] No NVIDIA GPU detected.")
        except Exception as error:
            print(f"[INFO] GPU monitoring unavailable: {error}")
            self.shutdown()

    def read(self):
        result = {"gpu_usage": None, "gpu_temperature": None,
                  "gpu_memory_used": None, "gpu_memory_total": None}
        if self.handle is None:
            return result
        try:
            utilization = pynvml.nvmlDeviceGetUtilizationRates(self.handle)
            temperature = pynvml.nvmlDeviceGetTemperature(self.handle, pynvml.NVML_TEMPERATURE_GPU)
            memory = pynvml.nvmlDeviceGetMemoryInfo(self.handle)
            result.update({
                "gpu_usage": float(utilization.gpu),
                "gpu_temperature": float(temperature),
                "gpu_memory_used": round(memory.used / (1024 ** 2), 2),
                "gpu_memory_total": round(memory.total / (1024 ** 2), 2),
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


def get_disk_usage():
    """Use the system drive on Windows and root filesystem on Unix-like OSes."""
    path = (os.environ.get("SystemDrive", "C:") + "\\") if platform.system() == "Windows" else "/"
    try:
        return psutil.disk_usage(path).percent
    except (OSError, PermissionError):
        partitions = [p for p in psutil.disk_partitions(all=False) if p.fstype]
        for partition in partitions:
            try:
                return psutil.disk_usage(partition.mountpoint).percent
            except (OSError, PermissionError):
                continue
        return None


def get_network_snapshot():
    """Aggregate non-loopback interfaces and return the contributing interface names."""
    per_interface = psutil.net_io_counters(pernic=True) or {}
    stats = psutil.net_if_stats()
    selected = {
        name: counters for name, counters in per_interface.items()
        if not name.lower().startswith(("lo", "loopback"))
        and (name not in stats or stats[name].isup)
    }
    if not selected:
        selected = per_interface
    sent = sum(item.bytes_sent for item in selected.values())
    received = sum(item.bytes_recv for item in selected.values())
    return sent, received, ", ".join(sorted(selected)) or "N/A"


def collect_once(gpu_monitor, previous_network, previous_time):
    cpu = psutil.cpu_percent(interval=None)
    ram = psutil.virtual_memory().percent
    disk = get_disk_usage()
    gpu = gpu_monitor.read()

    sent, received, interface = get_network_snapshot()
    now = time.monotonic()
    elapsed = max(now - previous_time, 0.001)
    download = max(0, (received - previous_network[1]) / elapsed / 1024)
    upload = max(0, (sent - previous_network[0]) / elapsed / 1024)

    metric = {
        "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "cpu_usage": round(cpu, 2),
        "ram_usage": round(ram, 2),
        "disk_usage": round(disk, 2) if disk is not None else None,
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


def main():
    init_db()
    psutil.cpu_percent(interval=None)  # Prime the non-blocking CPU sampler.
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
    print(f"Host: {HOSTNAME} | OS: {platform.system()} | Interval: {MONITOR_INTERVAL}s")
    print("Monitoring started. Press Ctrl+C to stop.\n")
    try:
        while not stopping:
            started = time.monotonic()
            metric, previous_network, previous_time = collect_once(
                gpu_monitor, previous_network, previous_time
            )
            insert_metric(metric)
            gpu_text = "N/A" if metric["gpu_usage"] is None else f"{metric['gpu_usage']:.0f}%"
            disk_text = "N/A" if metric["disk_usage"] is None else f"{metric['disk_usage']:.1f}%"
            print(
                f"[{metric['timestamp']}] CPU {metric['cpu_usage']:.1f}% | "
                f"RAM {metric['ram_usage']:.1f}% | Disk {disk_text} | GPU {gpu_text} | "
                f"↓ {metric['network_download']:.1f} KB/s ↑ {metric['network_upload']:.1f} KB/s"
            )
            remaining = MONITOR_INTERVAL - (time.monotonic() - started)
            if remaining > 0:
                time.sleep(remaining)
    except Exception as error:
        print(f"[ERROR] Monitoring stopped due to an unexpected error: {error}", file=sys.stderr)
        raise
    finally:
        gpu_monitor.shutdown()
        print("\nMonitoring stopped cleanly.")


if __name__ == "__main__":
    main()
