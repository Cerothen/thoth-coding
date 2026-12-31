"""What the machine was doing while the local model answered.

Samples GPU, CPU, memory and Ollama's loaded model every few seconds, but only
while a local request runs, so an idle machine is left alone. Each finished
request keeps a summary of the samples taken during it.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import time
from collections import deque
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger("thoth.router")

SAMPLE_EVERY_SECONDS = 2.0
KEEP_SAMPLES = 1800  # an hour of samples

_GPU_FIELDS = {
    "utilization.gpu": "gpu_util", "memory.used": "vram_used_mb", "memory.total": "vram_total_mb",
    "temperature.gpu": "gpu_temp", "power.draw": "gpu_power_w", "power.limit": "gpu_power_limit_w",
    "clocks.sm": "gpu_clock_mhz", "clocks.max.sm": "gpu_clock_max_mhz",
}


def read_gpu() -> dict[str, float]:
    """Current GPU numbers; a field the driver does not report is left out."""
    try:
        out = subprocess.run(["nvidia-smi", f"--query-gpu={','.join(_GPU_FIELDS)}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=3, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    first_gpu = (out.splitlines() or [""])[0].split(",")
    values = {}
    for name, text in zip(_GPU_FIELDS.values(), first_gpu):
        try:
            values[name] = float(text)
        except ValueError:  # "[N/A]"
            continue
    return values


def read_cpu_times(proc: Path = Path("/proc")) -> tuple[int, int] | None:
    """(busy, total) CPU ticks since boot; two readings give a percentage."""
    try:
        ticks = [int(t) for t in (proc / "stat").read_text().splitlines()[0].split()[1:9]]
    except (OSError, ValueError, IndexError):
        return None
    idle = ticks[3] + ticks[4]  # idle + iowait
    return sum(ticks) - idle, sum(ticks)


def read_memory(proc: Path = Path("/proc")) -> dict[str, float]:
    try:
        fields = {name: int(rest.split()[0]) for name, _, rest in
                  (line.partition(":") for line in (proc / "meminfo").read_text().splitlines())}
        return {"ram_free_mb": fields["MemAvailable"] // 1024,
                "swap_used_mb": (fields["SwapTotal"] - fields["SwapFree"]) // 1024}
    except (OSError, ValueError, IndexError, KeyError):
        return {}


def summarize(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Averages for load, worst case for what runs out (memory, temperature)."""
    if not samples:
        return {}

    def values(key: str) -> list[float]:
        return [s[key] for s in samples if s.get(key) is not None]

    summary: dict[str, Any] = {"samples": len(samples)}
    for key in ("gpu_util", "gpu_power_w", "gpu_clock_mhz", "cpu_util"):
        if values(key):
            summary[key] = round(sum(values(key)) / len(values(key)))
    for key in ("vram_used_mb", "gpu_temp", "swap_used_mb", "vram_total_mb", "gpu_power_limit_w", "gpu_clock_max_mhz"):
        if values(key):
            summary[key] = round(max(values(key)))
    for key in ("ram_free_mb", "model_gpu_pct"):
        if values(key):
            summary[key] = round(min(values(key)))
    if values("context"):
        summary["context"] = values("context")[-1]
    return summary


class ResourceSampler:
    def __init__(self, http: httpx.AsyncClient, ollama_url: str):
        self.http = http
        self.ollama_url = ollama_url
        self.active = 0
        self._samples: deque[dict[str, Any]] = deque(maxlen=KEEP_SAMPLES)
        self._task: asyncio.Task | None = None
        self._cpu_before: tuple[int, int] | None = None

    def start(self) -> None:
        """A local request begins. Pair every call with stop()."""
        self.active += 1
        if self._task is None or self._task.done():
            self._cpu_before = read_cpu_times()
            self._task = asyncio.create_task(self._run())

    def stop(self) -> None:
        self.active = max(0, self.active - 1)

    def close(self) -> None:
        if self._task is not None:
            self._task.cancel()

    def summary(self, since: float) -> dict[str, Any]:
        return summarize([s for s in self._samples if s["ts"] >= since])

    async def _run(self) -> None:
        while self.active:
            try:
                self._samples.append(await self._sample())
            except Exception:  # statistics must never affect requests
                log.exception("resource sample failed")
            await asyncio.sleep(SAMPLE_EVERY_SECONDS)

    async def _sample(self) -> dict[str, Any]:
        sample: dict[str, Any] = {"ts": time.time(), **await asyncio.to_thread(read_gpu), **read_memory()}
        cpu = read_cpu_times()
        if cpu and self._cpu_before and cpu[1] > self._cpu_before[1]:
            sample["cpu_util"] = 100 * (cpu[0] - self._cpu_before[0]) / (cpu[1] - self._cpu_before[1])
        self._cpu_before = cpu
        try:
            loaded = (await self.http.get(f"{self.ollama_url}/api/ps", timeout=3)).json().get("models") or []
        except (httpx.HTTPError, ValueError):
            loaded = []
        if loaded:
            model = loaded[0]  # OLLAMA_MAX_LOADED_MODELS=1
            sample["context"] = model.get("context_length")
            if model.get("size"):
                sample["model_gpu_pct"] = 100 * model.get("size_vram", 0) / model["size"]
        return sample
