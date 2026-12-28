"""Live Linux system telemetry collector for the Mountain Media Dock."""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import psutil


@dataclass(frozen=True)
class TelemetrySnapshot:
    """Single point-in-time snapshot of system stats."""

    cpu_pct: int
    cpu_temp_c: int
    gpu_pct: int
    gpu_temp_c: int
    ram_pct: int
    disk_pct: int
    net_pct: int
    volume_pct: int
    muted: bool
    kpm: int = 0


def read_cpu_temp_c(hwmon_root: Path = Path("/sys/class/hwmon")) -> int:
    """Read CPU temperature in Celsius from k10temp or coretemp hwmon."""
    if not hwmon_root.exists():
        return 0
    for chip in sorted(hwmon_root.iterdir()):
        try:
            name = (chip / "name").read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if name not in ("k10temp", "coretemp", "zenpower"):
            continue
        temp_file = chip / "temp1_input"
        try:
            raw = int(temp_file.read_text(encoding="utf-8").strip())
            return max(0, min(150, raw // 1000))
        except (OSError, ValueError):
            continue
    return 0


def parse_nvidia_smi_output(text: str) -> tuple[int, int]:
    """Parse ``utilization.gpu,temperature.gpu`` CSV line."""
    first = text.strip().splitlines()[0] if text.strip() else ""
    parts = [p.strip() for p in first.split(",")]
    if len(parts) < 2:
        return (0, 0)
    try:
        util = max(0, min(100, int(float(parts[0]))))
        temp = max(0, min(150, int(float(parts[1]))))
        return (util, temp)
    except ValueError:
        return (0, 0)


def parse_wpctl_volume(text: str) -> tuple[int, bool]:
    """Parse ``wpctl get-volume @DEFAULT_AUDIO_SINK@`` output."""
    match = re.search(r"Volume:\s*([0-9]+(?:\.[0-9]+)?)", text)
    if not match:
        return (0, False)
    pct = max(0, min(150, round(float(match.group(1)) * 100)))
    muted = "MUTED" in text.upper()
    return (min(100, pct), muted)


class TelemetryCollector:
    """Collects CPU, GPU, RAM, Disk, Network, and PipeWire volume safely."""

    def __init__(self, net_max_mbps: float = 1000.0) -> None:
        self.net_max_mbps = max(1.0, float(net_max_mbps))
        self._nvidia_smi = shutil.which("nvidia-smi")
        self._wpctl = shutil.which("wpctl")
        self._last_gpu_poll = 0.0
        self._cached_gpu: tuple[int, int] = (0, 0)
        self._last_net_ts = time.monotonic()
        self._last_net_bytes = self._total_net_bytes()
        psutil.cpu_percent(interval=None)

    @staticmethod
    def _total_net_bytes() -> int:
        counters = psutil.net_io_counters()
        if counters is None:
            return 0
        return int(counters.bytes_sent + counters.bytes_recv)

    def _poll_gpu(self) -> tuple[int, int]:
        if not self._nvidia_smi:
            return (0, 0)
        now = time.monotonic()
        if now - self._last_gpu_poll < 2.0:
            return self._cached_gpu
        self._last_gpu_poll = now
        try:
            proc = subprocess.run(
                [
                    self._nvidia_smi,
                    "--query-gpu=utilization.gpu,temperature.gpu",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if proc.returncode == 0:
                self._cached_gpu = parse_nvidia_smi_output(proc.stdout)
        except (OSError, subprocess.SubprocessError):
            pass
        return self._cached_gpu

    def _poll_volume(self) -> tuple[int, bool]:
        if not self._wpctl:
            return (0, False)
        try:
            proc = subprocess.run(
                [self._wpctl, "get-volume", "@DEFAULT_AUDIO_SINK@"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            if proc.returncode == 0:
                return parse_wpctl_volume(proc.stdout)
        except (OSError, subprocess.SubprocessError):
            pass
        return (0, False)

    def collect(self, kpm: int = 0) -> TelemetrySnapshot:
        cpu_pct = max(0, min(100, round(psutil.cpu_percent(interval=None))))
        cpu_temp = read_cpu_temp_c()
        gpu_pct, gpu_temp = self._poll_gpu()
        ram_pct = max(0, min(100, round(psutil.virtual_memory().percent)))
        try:
            disk_pct = max(0, min(100, round(psutil.disk_usage("/").percent)))
        except OSError:
            disk_pct = 0

        now = time.monotonic()
        elapsed = max(0.05, now - self._last_net_ts)
        cur_bytes = self._total_net_bytes()
        delta_bytes = max(0, cur_bytes - self._last_net_bytes)
        self._last_net_ts = now
        self._last_net_bytes = cur_bytes
        mbps = (delta_bytes * 8.0) / (elapsed * 1_000_000.0)
        net_pct = max(0, min(100, round((mbps / self.net_max_mbps) * 100.0)))

        vol_pct, muted = self._poll_volume()
        return TelemetrySnapshot(
            cpu_pct=cpu_pct,
            cpu_temp_c=cpu_temp,
            gpu_pct=gpu_pct,
            gpu_temp_c=gpu_temp,
            ram_pct=ram_pct,
            disk_pct=disk_pct,
            net_pct=net_pct,
            volume_pct=vol_pct,
            muted=muted,
            kpm=max(0, min(999, int(kpm))),
        )
