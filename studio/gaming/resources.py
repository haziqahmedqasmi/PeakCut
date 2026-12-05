"""One central resource policy for the new work.

`studio/load.py` measures the machine. This module decides how much of it the gaming pass may use. It
does not kill other apps and it does not promise hard CPU limits on Windows; it bounds concurrency and
defers optional work while the machine is busy.
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager

from .. import config, load

MODES = {
    "eco": {"cpu": (20, 30), "ram_gb": 4, "scan": 1, "ocr": 1, "asr": 2, "render": 1, "ai": 1, "ffmpeg": 2},
    "balanced": {"cpu": (40, 55), "ram_gb": 7, "scan": 2, "ocr": 2, "asr": 3, "render": 3, "ai": 2, "ffmpeg": 4},
    "performance": {"cpu": (60, 75), "ram_gb": 10, "scan": 3, "ocr": 3, "asr": 4, "render": 4, "ai": 3, "ffmpeg": 6},
}

QUALITY = {
    # fps is the picture sampling rate; ocr_every is seconds between OCR looks when OCR is on.
    "standard": {"fps": 1.5, "ocr_every": 30.0, "width": 160, "height": 90},
    "high": {"fps": 2.5, "ocr_every": 15.0, "width": 256, "height": 144},
    "thorough": {"fps": 4.0, "ocr_every": 8.0, "width": 320, "height": 180},
}

_sem: dict[str, threading.BoundedSemaphore] = {}
_sem_lock = threading.Lock()
_paused = threading.Event()


def mode() -> str:
    m = str(getattr(config, "GAMING_MODE", "balanced") or "balanced").strip().lower()
    return m if m in MODES else "balanced"


def quality() -> str:
    q = str(getattr(config, "GAMING_QUALITY", "standard") or "standard").strip().lower()
    return q if q in QUALITY else "standard"


def budget() -> dict:
    return dict(MODES[mode()])


def quality_settings() -> dict:
    return dict(QUALITY[quality()])


def _semaphore(kind: str) -> threading.BoundedSemaphore:
    with _sem_lock:
        if kind not in _sem:
            n = int(budget().get(kind, 1))
            _sem[kind] = threading.BoundedSemaphore(max(1, n))
        return _sem[kind]


@contextmanager
def slot(kind: str, timeout: float = 120.0):
    """Hold one slot for scan/ocr/asr/render/ai. Waits while the machine is busy, then gives up."""
    sem = _semaphore(kind)
    end = time.time() + max(0.1, timeout)
    got = False
    try:
        while time.time() < end:
            if _paused.is_set():
                time.sleep(0.25)
                continue
            if sem.acquire(timeout=min(1.0, max(0.05, end - time.time()))):
                got = True
                break
            if load.busy():
                time.sleep(0.25)
        if not got:
            raise TimeoutError(f"The {kind} worker is busy.")
        yield
    finally:
        if got:
            sem.release()


def defer() -> bool:
    """Should optional work (OCR, an AI look) wait until the machine is quieter?"""
    return bool(_paused.is_set() or load.busy())


def ffmpeg_args() -> list:
    """Thread cap for a new ffmpeg process; the audio decoder also gets a filter-thread cap."""
    n = max(1, int(budget().get("ffmpeg", 2)))
    return ["-threads", str(n), "-filter_threads", str(n)]


def set_paused(value: bool) -> None:
    if value:
        _paused.set()
    else:
        _paused.clear()


def paused() -> bool:
    return _paused.is_set()


def state() -> dict:
    return {"mode": mode(), "quality": quality(), "budget": budget(), "quality_settings": quality_settings(),
            "machine": load.state(), "defer": defer(), "paused": paused()}
