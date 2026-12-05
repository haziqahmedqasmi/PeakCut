"""Watching the gameplay: where is the action?

PeakCut used to find moments by reading words. A silent boss fight has no words,
so this module looks at the picture instead. It is the first, cheap stage: frames
are read small (160x90) and often enough to see a burst of action, a flash, or a
victory screen settle over the game. No model is loaded and nothing leaves the
machine.

What is measured, per frame:
  motion  - how much the picture changed since the last frame
  edge    - how much fine detail is on screen (HUD text, menus, busy scenes)
  colour  - how colourful the frame is (explosions, effects, damage flashes)
  bright  - overall lightness
  red     - how much redder than everything else the frame is (damage, fire)
  white   - how much of the frame is near-white (a flash, a bright impact)
  cut     - how much the picture jumped (a scene change)
and the same four measurements for each of nine regions of the frame, so text
changing in a HUD corner can be told apart from action in the middle.

From that curve the module finds bursts of action and the quiet, detailed screens
that follow them (victory and results screens). A burst is a candidate moment; it
is not called a kill, a parry or a boss unless stronger evidence says so. Those
labels come from the optional vision pass in studio/visionai.py.

The thresholds are deliberately conservative: a missed quiet moment is better than
a stream of clips of menus. Every number here is a starting point for future
tuning, and the tests use synthetic signals rather than claiming accuracy on real
games.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

from . import tools

SAMPLE_W, SAMPLE_H = 160, 90
DEFAULT_FPS = 2.0
MAX_SAMPLES = 14000          # about two hours at 2 fps; longer videos are sampled more sparsely
BURST_Z = 1.0                # how far above its own normal a stretch must be
MIN_BURST = 1.2              # seconds
MERGE_GAP = 2.5              # bursts closer than this are one moment
FLASH_Z = 2.4                # a flash this far above normal is real
STATIC_MOTION = 3.0          # mean picture change below this over a burst is a still screen
GRID = 3


# ------------------------------------------------------------------ reading the picture
_SETUP = False


def _ffmpeg() -> str:
    """ffmpeg, wherever it is on this computer. The server sets it up at startup; a direct
    call from a script (or a test) gets the same search here."""
    global _SETUP
    if not _SETUP:
        tools.setup()
        _SETUP = True
    return "ffmpeg"


def sample(path: str | Path, duration: float | None = None, fps: float | None = None,
           width: int = SAMPLE_W, height: int = SAMPLE_H, progress=None) -> dict | None:
    """The video as a stream of small RGB frames, measured as they arrive.

    Returns the signal arrays, or None when the video cannot be read. Nothing is
    stored: a two-hour video is turned into a few megabytes of numbers."""
    if fps is None:
        if duration and duration > 0:
            fps = min(4.0, max(0.5, MAX_SAMPLES / duration))
        else:
            fps = DEFAULT_FPS
    cmd = [_ffmpeg(), "-v", "error", "-i", str(path),
           "-vf", f"fps={fps:.4f},scale={width}:{height},format=rgb24",
           "-an", "-f", "rawvideo", "-"]
    size = width * height * 3
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001 - no ffmpeg or an unreadable file: no visual analysis, not a failure
        return None
    total = int(duration * fps) if duration and duration > 0 else 0
    acc = _Signals()
    try:
        while True:
            buf = proc.stdout.read(size)
            if not buf or len(buf) < size:
                break
            acc.add(np.frombuffer(buf, dtype=np.uint8).reshape(height, width, 3))
            if progress and acc.n % 25 == 0:
                progress(acc.n, total)
    finally:
        try:
            proc.stdout.close()
        except Exception:  # noqa: BLE001
            pass
        proc.kill()
        proc.wait(timeout=5)
    if acc.n < 2:
        return None
    sig = acc.finish(fps)
    sig["duration"] = float(duration or (acc.n / fps))
    sig["width"], sig["height"] = width, height
    if progress:
        progress(acc.n, total or acc.n)
    return sig


class _Signals:
    """Measures frames as they arrive, keeping only numbers, so a two-hour video does not stay in memory."""

    def __init__(self):
        self.n = 0
        self.prev_gray = None
        self.prev_bins = None
        self.motion, self.edge, self.colour = [], [], []
        self.bright, self.red, self.white, self.cut = [], [], [], []
        self.cells = {k: [] for k in ("motion", "edge", "colour", "white")}

    def add(self, frame):
        rgb = np.asarray(frame).astype(np.int16)
        gray = rgb.mean(axis=2, dtype=np.float32)
        if self.prev_gray is None:
            motion = edge = cut = 0.0
        else:
            motion = float(np.abs(gray - self.prev_gray).mean(axis=(0, 1)))
            edge = float((np.abs(np.diff(gray, axis=1)).mean()
                          + np.abs(np.diff(gray, axis=0)).mean()) / 2.0)
            bins = np.clip((gray / 16).astype(np.int16), 0, 15)
            h0 = np.bincount(self.prev_bins.ravel(), minlength=16).astype(np.float32)
            h1 = np.bincount(bins.ravel(), minlength=16).astype(np.float32)
            h0 /= max(1.0, h0.sum())
            h1 /= max(1.0, h1.sum())
            cut = float(0.5 * np.abs(h0 - h1).sum())
            self.prev_bins = bins
        if self.prev_bins is None:
            self.prev_bins = np.clip((gray / 16).astype(np.int16), 0, 15)
        colour = float((rgb.max(axis=2) - rgb.min(axis=2)).mean())
        bright = float(gray.mean())
        red = float((rgb[:, :, 0] - np.maximum(rgb[:, :, 1], rgb[:, :, 2])).clip(0).mean())
        white = float((gray > 232).mean())
        self.motion.append(motion)
        self.edge.append(edge)
        self.colour.append(colour)
        self.bright.append(bright)
        self.red.append(red)
        self.white.append(white)
        self.cut.append(cut)
        bh, bw = gray.shape[0] // GRID, gray.shape[1] // GRID
        for gy in range(GRID):
            for gx in range(GRID):
                ys, xs = slice(gy * bh, (gy + 1) * bh), slice(gx * bw, (gx + 1) * bw)
                g = gray[ys, xs]
                if self.prev_gray is None:
                    cm = ce = 0.0
                else:
                    cm = float(np.abs(g - self.prev_gray[ys, xs]).mean())
                    ce = float((np.abs(np.diff(g, axis=1)).mean()
                                + np.abs(np.diff(g, axis=0)).mean()) / 2.0)
                sub = rgb[ys, xs]
                self.cells["motion"].append(cm)
                self.cells["edge"].append(ce)
                self.cells["colour"].append(float((sub.max(axis=2) - sub.min(axis=2)).mean()))
                self.cells["white"].append(float((g > 232).mean()))
        self.prev_gray = gray
        self.n += 1

    def finish(self, fps: float) -> dict:
        return {"frames": self.n, "fps": float(fps),
                "motion": np.asarray(self.motion, dtype=np.float32),
                "edge": np.asarray(self.edge, dtype=np.float32),
                "colour": np.asarray(self.colour, dtype=np.float32),
                "bright": np.asarray(self.bright, dtype=np.float32),
                "red": np.asarray(self.red, dtype=np.float32),
                "white": np.asarray(self.white, dtype=np.float32),
                "cut": np.asarray(self.cut, dtype=np.float32),
                "cells": {k: np.asarray(v, dtype=np.float32).reshape(self.n, GRID, GRID)
                          for k, v in self.cells.items()}}


def signals_from_frames(frames, fps: float) -> dict:
    """Measure a stack of RGB frames. Kept separate from ffmpeg so it can be tested exactly."""
    f = np.asarray(frames)
    if f.ndim != 4 or f.shape[0] < 2 or f.shape[3] != 3:
        raise ValueError("frames must be (count, height, width, 3)")
    acc = _Signals()
    for frame in f:
        acc.add(frame)
    return acc.finish(fps)


# ------------------------------------------------------------------ from numbers to moments
def _rolling_median(v: np.ndarray, width: int) -> np.ndarray:
    if len(v) < 3:
        return v.copy()
    width = max(3, width | 1)
    pad = width // 2
    padded = np.pad(v, pad, mode="reflect")      # reflect, not edge: a still start is not counted many times
    return np.median(np.lib.stride_tricks.sliding_window_view(padded, width), axis=1)


def _local_z(v: np.ndarray, width: int, floor: float = 0.05) -> np.ndarray:
    """How unusual each value is for its own part of the video, so a quiet game and a loud one both work.
    `floor` is the smallest spread believed; without it, a nearly flat stretch divides by almost zero and
    every tiny flicker looks like an explosion."""
    med = _rolling_median(v, width)
    dev = np.maximum(_rolling_median(np.abs(v - med), width) * 1.4826, floor)
    return np.clip((v - med) / dev, -20.0, 20.0)


def _global_z(v: np.ndarray) -> np.ndarray:
    sd = float(np.std(v))
    return np.clip((v - float(np.mean(v))) / (sd + 1e-6), -10.0, 20.0)


def _runs(hot: np.ndarray, gap: int) -> list[tuple[int, int]]:
    idx = np.where(hot)[0]
    if not len(idx):
        return []
    out = [[int(idx[0]), int(idx[0])]]
    for i in idx[1:]:
        if i - out[-1][1] <= gap:
            out[-1][1] = int(i)
        else:
            out.append([int(i), int(i)])
    return [(a, b) for a, b in out]


def _smooth(v: np.ndarray, k: int = 3) -> np.ndarray:
    if len(v) < k:
        return v.copy()
    kernel = np.ones(k, dtype=np.float32) / k
    return np.convolve(v, kernel, mode="same")


def _victory_after(sig: dict, i: int, j: int, fps: float) -> tuple[float, float] | None:
    """A quiet, detailed screen settling after the action: a victory or results screen."""
    motion = sig["motion"].astype(np.float32)
    edge = sig["edge"].astype(np.float32)
    base_m = float(np.median(motion)) + 1e-6
    base_e = float(np.median(edge)) + 1e-6
    a = j + int(0.5 * fps)
    b = min(len(motion), j + int(16 * fps))
    if b - a < int(1.2 * fps):
        return None
    quiet = motion[a:b] < base_m * 0.8
    detailed = (edge[a:b] > base_e * 1.05) | (sig["white"][a:b] > float(np.median(sig["white"])) + 0.02)
    hot = quiet & detailed
    runs = _runs(hot, int(1.0 * fps))
    for x, y in runs:
        if (y - x + 1) / fps >= 1.2:
            return ((a + x) / fps, (a + y + 1) / fps)
    return None


def events_from_signals(sig: dict, duration: float | None = None) -> list[dict]:
    """The bursts of action, with the evidence that made each one."""
    fps = float(sig.get("fps") or DEFAULT_FPS)
    n = int(sig.get("frames") or len(sig["motion"]))
    if n < 3:
        return []
    span = max(1, int(round(30 * fps)))
    zm = _local_z(sig["motion"], span, 0.02)
    ze = _local_z(sig["edge"], span, 0.05)
    zc = _local_z(sig["colour"], span, 0.05)
    activity = 0.45 * zm + 0.30 * ze + 0.25 * zc
    blend = _smooth(0.65 * activity + 0.35 * _global_z(activity))
    # Something has to move in more than one corner to be action: text changing in a HUD corner, a cursor,
    # or a single flickering pixel is not a moment. The middle of the frame also counts on its own, because
    # aiming and fighting happen there while the rest of the picture can stay still.
    cell_motion = sig["cells"]["motion"]
    base_cell = float(np.median(cell_motion)) + 1e-6
    cell_moving = cell_motion > max(0.10, base_cell * 2.0)
    center = cell_motion[:, GRID // 2, GRID // 2] > max(0.35, float(np.median(cell_motion[:, GRID // 2, GRID // 2])) * 4.0)
    moving = (cell_moving.sum(axis=(1, 2)) >= 3) | center
    gap = max(1, int(round(MERGE_GAP * fps)))
    hot = (blend >= BURST_Z) & moving
    runs = [(a, b) for a, b in _runs(hot, gap) if (b - a + 1) / fps >= MIN_BURST]
    if not runs and float(blend.max()) >= 2.0 and bool(moving.any()):
        # a short or very even video: one strong peak is still a moment
        p = int(np.argmax(blend * moving))
        runs = [(max(0, p - int(1.0 * fps)), min(n - 1, p + int(1.0 * fps)))]
    white_z = _local_z(sig["white"], span, 0.0015)
    red_z = _local_z(sig["red"], span, 0.05)
    cut = sig["cut"].astype(np.float32)
    cell_edge = sig["cells"]["edge"]
    cell_top_right = _local_z(cell_edge[:, 0, GRID - 1], span, 0.05)
    out: list[dict] = []
    for a, b in runs:
        if b - a < 2:
            continue
        peak_i = a + int(np.argmax(blend[a:b + 1]))
        peak = float(blend[peak_i])
        dur = (b - a + 1) / fps
        evidence = []
        white_here = sig["white"][a:b + 1]
        red_here = sig["red"][a:b + 1]
        impact = bool((np.any(white_z[a:b + 1] >= FLASH_Z) and float(white_here.max()) >= 0.03)
                      or (np.any(red_z[a:b + 1] >= FLASH_Z) and float(red_here.max()) >= 1.5))
        if impact:
            evidence.append("bright flash")
        hud = bool(np.any(cell_top_right[a:b + 1] >= 2.0)
                   and float(cell_edge[a:b + 1, 0, GRID - 1].max()) >= 1.0
                   and np.max(ze[a:b + 1]) < np.max(cell_top_right[a:b + 1]) + 1.0)
        if hud:
            evidence.append("on-screen text changed")
        if float(cut[a:b + 1].max()) >= 0.45 and dur < 4:
            evidence.append("scene cut")
        victory = _victory_after(sig, peak_i, b, fps)
        if victory:
            evidence.append("quiet results screen")
        kind = "victory" if victory else ("impact" if impact and dur < 4 else "combat")
        strength = float(np.clip(peak / 5.0, 0.0, 1.0))
        score = 52 + 22 * strength + 8 * (1 if impact else 0) + 12 * (1 if victory else 0)
        score += 4 * (1 if hud else 0) + 4 * min(dur / 15.0, 1.0)
        if dur > 25:
            score -= 4
        # A still screen — a map, a menu, a loading card — can flash and change its text while the
        # picture itself never moves. Recording that honestly keeps a map from reading as a fight.
        quiet = bool(np.median(sig["motion"][a:b + 1]) < STATIC_MOTION)
        out.append({
            "kind": kind,
            "start": round(a / fps, 2),
            "end": round((b + 1) / fps, 2),
            "peak": round(peak_i / fps, 2),
            "strength": round(strength, 3),
            "score": int(np.clip(score, 40, 96)),
            "hud": hud,
            "impact": impact,
            "victory": bool(victory),
            "quiet": quiet,
            "evidence": evidence or ["sustained action"],
            "source": "picture",
        })
    _merge_overlaps(out)
    if duration:
        for e in out:
            e["start"] = max(0.0, min(e["start"], duration))
            e["end"] = max(e["start"] + 0.5, min(e["end"], duration))
    return out


def _merge_overlaps(events: list[dict]) -> None:
    events.sort(key=lambda e: e["start"])
    i = 0
    while i + 1 < len(events):
        a, b = events[i], events[i + 1]
        overlap = min(a["end"], b["end"]) - max(a["start"], b["start"])
        if overlap > 0.4 * max(0.5, min(a["end"] - a["start"], b["end"] - b["start"])):
            a["end"] = max(a["end"], b["end"])
            a["score"] = max(a["score"], b["score"])
            a["impact"] = a["impact"] or b["impact"]
            a["victory"] = a["victory"] or b["victory"]
            a["hud"] = a["hud"] or b["hud"]
            a["quiet"] = bool(a.get("quiet")) and bool(b.get("quiet"))
            if b["strength"] > a["strength"]:
                a["peak"], a["strength"] = b["peak"], b["strength"]
            a["evidence"] = list(dict.fromkeys(a["evidence"] + b["evidence"]))
            if b["victory"]:
                a["kind"] = "victory"
            events.pop(i + 1)
        else:
            i += 1


def analyze(path: str | Path, duration: float | None = None, fps: float | None = None, progress=None) -> dict:
    """Read a video and return its candidate moments. Never raises for an unreadable video."""
    try:
        sig = sample(path, duration, fps, progress=progress)
    except Exception:  # noqa: BLE001
        sig = None
    if not sig:
        return {"ok": False, "events": [], "note": "The gameplay could not be watched."}
    events = events_from_signals(sig, duration or sig.get("duration"))
    return {
        "ok": True,
        "fps": round(float(sig["fps"]), 3),
        "frames": int(sig["frames"]),
        "duration": round(float(duration or sig.get("duration") or 0), 2),
        "events": events,
        # The measured signals themselves, kept only in this object (never saved): the gaming engine uses them for
        # honest, evidence-stamped read of the picture (a screen fading to black, a lasting red damage tint).
        "signals": {k: v for k, v in sig.items() if k in
                    ("motion", "edge", "colour", "bright", "red", "white", "cut", "fps", "duration", "width", "height")
                    or (isinstance(v, dict))},
        "summary": {
            "moments": len(events),
            "victories": sum(1 for e in events if e.get("victory")),
            "flashes": sum(1 for e in events if e.get("impact")),
            "hud_changes": sum(1 for e in events if e.get("hud")),
        },
    }


# ------------------------------------------------------------------ frames for the vision pass
def frame_jpegs(path: str | Path, times, width: int = 768, quality: int = 4) -> list[tuple[float, bytes]]:
    """A JPEG for each moment asked for, at a size a vision model can read. Failures are skipped."""
    out = []
    for t in times:
        try:
            proc = subprocess.run(
                [_ffmpeg(), "-v", "error", "-ss", f"{max(0.0, float(t)):.2f}", "-i", str(path),
                 "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", str(quality),
                 "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                capture_output=True, timeout=60)
            if proc.stdout and len(proc.stdout) > 1000:
                out.append((float(t), proc.stdout))
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ cache
def cache_path(job_dir: str | Path) -> Path:
    return Path(job_dir) / "visual.json"


def save_cache(job_dir: str | Path, result: dict) -> None:
    try:
        data = {k: v for k, v in result.items() if k not in ("signals",)}
        cache_path(job_dir).write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


def load_cache(job_dir: str | Path, source: str | Path | None = None) -> dict | None:
    """The analysis already made for this video, if it is newer than the file it was made from."""
    p = cache_path(job_dir)
    try:
        if source and p.stat().st_mtime < Path(source).stat().st_mtime:
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("events") is not None else None
    except (OSError, ValueError):
        return None
