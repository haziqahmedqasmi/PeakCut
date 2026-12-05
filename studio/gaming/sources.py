"""Where a gaming timeline can come from.

The existing recorder already captures live streams into 6-second pieces and the job pipeline already
handles uploads and links. This module keeps the source rules in one place instead of scattering them
through the engine. Live jobs do not call `_run_job`, so their gaming timeline is not built yet; the
note says that plainly rather than pretending.
"""
from __future__ import annotations

from pathlib import Path


def kind(job: dict) -> str:
    if job.get("kind") == "live" or (job.get("source") or {}).get("type") == "live":
        return "live"
    src = job.get("source") or {}
    return str(src.get("type") or ("file" if job.get("source_path") else "unknown"))


def path(job: dict) -> str:
    p = job.get("source_path") or ""
    if not p and isinstance(job.get("source"), dict):
        p = job["source"].get("path") or ""
    return str(p)


def can_analyze(job: dict) -> bool:
    return bool(path(job) and Path(path(job)).is_file())


def describe(job: dict) -> dict:
    k = kind(job)
    ok = can_analyze(job)
    note = ""
    if k == "live":
        note = ("Live recordings are captured by the recorder; the gaming timeline is built when a finished "
                "recording is analysed. Live per-clip analysis is not wired yet.")
    elif not ok:
        note = "There is no local whole source to watch, so only the words can be used."
    return {"kind": k, "path_present": ok, "note": note}
