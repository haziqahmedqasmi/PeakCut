"""Background music library: built-in royalty-free tracks, user uploads, and online audio search/import."""
import json
import re
import secrets
import shutil
import tempfile
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from . import config, ctx, media

CATEGORIES = {
    "phonk": "Phonk / Montagem",
    "hindi": "Hindi / Indian",
    "trap": "Gaming / Trap",
    "lofi": "Lo-Fi / Chill",
    "custom": "My Audio",
}

TRENDING_CHIPS = [
    "Hindi Phonk",
    "Indian Drift Phonk",
    "Brazilian Montagem Phonk",
    "Aggressive Phonk",
    "Hard Gaming Beat",
    "Bollywood Trap Remix",
]

AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".webm", ".mp4"}
MAX_MUSIC_MB = 25
MAX_CUSTOM_TRACKS = 100
DOWNLOAD_TIMEOUT = 45

BUILTIN = [
    {
        "id": "b-ncs-montagem-india",
        "title": "Montagem India (Indian Phonk)",
        "artist": "GxL · NCS",
        "category": "hindi",
        "duration": 104,
        "default_offset": 8.0,
        "trending": True,
        "url": "https://www.youtube.com/watch?v=a4H23MKTVHE",
    },
    {
        "id": "b-ncs-mortals-hindi",
        "title": "Mortals (Hindi Trap)",
        "artist": "Warriyo, Panther · NCS",
        "category": "hindi",
        "duration": 147,
        "default_offset": 12.0,
        "trending": True,
        "url": "https://www.youtube.com/watch?v=JxNXkA2hhzs",
    },
    {
        "id": "b-ncs-montagem-toma",
        "title": "Montagem Toma (Phonk)",
        "artist": "MXZI · NCS",
        "category": "phonk",
        "duration": 123,
        "default_offset": 6.0,
        "trending": True,
        "url": "https://www.youtube.com/watch?v=eBaGlo1b3ZY",
    },
    {
        "id": "b-ncs-montagem-favela",
        "title": "Montagem Favela (Phonk)",
        "artist": "CHASHKAKEFIRA · NCS",
        "category": "phonk",
        "duration": 94,
        "default_offset": 5.0,
        "trending": True,
        "url": "https://www.youtube.com/watch?v=gTa7xbwcPUA",
    },
    {
        "id": "b-drift-deathcore",
        "title": "Deathcore (Dark Drift Phonk)",
        "artist": "H29 No Copyright",
        "category": "phonk",
        "duration": 180,
        "default_offset": 10.0,
        "trending": True,
        "url": "https://www.youtube.com/watch?v=Uw85IbDUfhU",
    },
    {
        "id": "b-ncs-control",
        "title": "Control (Gaming Trap)",
        "artist": "Unknown Brain · NCS",
        "category": "trap",
        "duration": 167,
        "default_offset": 14.0,
        "trending": True,
        "url": "https://www.youtube.com/watch?v=bLZHcnuqscU",
    },
    {
        "id": "b-ncs-game-over",
        "title": "Game Over (Epic Trap)",
        "artist": "Egzod & EMM · NCS",
        "category": "trap",
        "duration": 249,
        "default_offset": 12.0,
        "trending": False,
        "url": "https://www.youtube.com/watch?v=shw7xIzGX5o",
    },
    {
        "id": "b-ncs-game-time",
        "title": "Game Time (Gaming Bass)",
        "artist": "Debris & Jonth · NCS",
        "category": "trap",
        "duration": 150,
        "default_offset": 8.0,
        "trending": False,
        "url": "https://www.youtube.com/watch?v=yDTvvOTie0w",
    },
    {
        "id": "b-lofi-night",
        "title": "Late Night Lo-Fi",
        "artist": "Lo Fi Hip Hop (CC-BY 4.0)",
        "category": "lofi",
        "duration": 277,
        "trending": False,
        "url": "https://archive.org/download/"
               "gs_lo-fi-hip-hop-late-night-lofi-hiphop-focus-music-for-streaming-gaming-working/"
               + urllib.parse.quote("01 Background Lofi Music.mp3"),
    },
]
_BUILTIN_BY_ID = {t["id"]: t for t in BUILTIN}

_lock = threading.RLock()
_dl_locks: dict[str, threading.Lock] = {}


def _dl_lock(tid: str) -> threading.Lock:
    with _lock:
        return _dl_locks.setdefault(tid, threading.Lock())


def _safe_text(v, limit=80, default="") -> str:
    s = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f<>{}]+", " ", str(v or ""))).strip()[:limit]
    return s or default


def _valid_id(tid: str) -> bool:
    return bool(re.fullmatch(r"[a-zA-Z0-9_-]{3,64}", str(tid or "")))


def _builtin_dir() -> Path:
    d = config.MUSIC_DIR / "builtin"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _user_dir(uid: str) -> Path:
    d = config.user_dir(uid) / "music"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _index_file(uid: str) -> Path:
    return _user_dir(uid) / "tracks.json"


def _read_custom(uid: str) -> list:
    f = _index_file(uid)
    if not f.is_file():
        return []
    try:
        rows = json.loads(f.read_text(encoding="utf-8"))
        return [r for r in rows if isinstance(r, dict) and _valid_id(r.get("id"))] if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def _write_custom(uid: str, rows: list):
    f = _index_file(uid)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    tmp.replace(f)
    ctx.bump(uid)


def _probe_duration(path: Path) -> float:
    try:
        out = media.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            timeout=20,
        )
        val = float((out or "").strip())
        return round(max(0.0, val), 1)
    except Exception:  # noqa: BLE001
        return 0.0


def _ensure_audio_stream(src: Path) -> float:
    out = media.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type",
         "-of", "csv=p=0", str(src)],
        timeout=20,
    )
    if "audio" not in (out or ""):
        raise ValueError("That file doesn't have an audio track.")
    return _probe_duration(src)


def _transcode_mp3(src: Path, dst: Path):
    """Normalize uploaded or imported audio once to -14 LUFS stereo 48kHz MP3 so preview and mixing stay consistent."""
    tmp = dst.with_suffix(".tmp.mp3")
    try:
        media.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn",
             "-af", "loudnorm=I=-14:TP=-1.5:LRA=9",
             "-c:a", "libmp3lame", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(tmp)],
            timeout=180,
        )
        if not tmp.is_file() or tmp.stat().st_size < 1024:
            raise RuntimeError("Could not read audio from that file.")
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)


def ensure_builtin(tid: str) -> Path:
    """Download a built-in track on first use and cache it under data/music/builtin."""
    meta = _BUILTIN_BY_ID.get(tid)
    if not meta:
        raise FileNotFoundError("Unknown music track.")
    dst = _builtin_dir() / f"{tid}.mp3"
    if dst.is_file() and dst.stat().st_size > 4096:
        return dst
    with _dl_lock(tid):
        if dst.is_file() and dst.stat().st_size > 4096:
            return dst
        url = meta["url"]
        if media.is_youtube(url):
            work = Path(tempfile.mkdtemp(prefix="pkbin-"))
            try:
                def _dl(extra):
                    import yt_dlp
                    opts = {
                        "format": "bestaudio/best",
                        "outtmpl": str(work / "track.%(ext)s"),
                        "noplaylist": True,
                        "quiet": True,
                        "no_warnings": True,
                        "max_filesize": MAX_MUSIC_MB * 1024 * 1024,
                        "socket_timeout": 20,
                        **extra,
                    }
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        return ydl.extract_info(url, download=True) or {}
                media._yt(url, _dl)
                files = [p for p in work.iterdir() if p.is_file() and p.stat().st_size > 512]
                if not files:
                    raise RuntimeError(f"Could not download track '{meta['title']}'.")
                _transcode_mp3(files[0], dst)
                return dst
            finally:
                shutil.rmtree(work, ignore_errors=True)
        tmp = dst.with_suffix(".tmp.mp3")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "PeakCut/1.0"})
            with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as resp, open(tmp, "wb") as out:
                shutil.copyfileobj(resp, out, 1 << 16)
            if not tmp.is_file() or tmp.stat().st_size < 4096:
                raise RuntimeError("Downloaded track was empty.")
            tmp.replace(dst)
            return dst
        except Exception as e:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"Could not download track '{meta['title']}': {e}") from e


def list_tracks(uid: str) -> dict:
    """Return all tracks visible to this user (user uploads first, then built-in catalog)."""
    custom_dir = _user_dir(uid)
    custom = []
    for row in _read_custom(uid):
        f = custom_dir / f"{row['id']}.mp3"
        if f.is_file():
            custom.append({
                "id": row["id"],
                "title": row.get("title") or "Untitled track",
                "artist": row.get("artist") or "Custom",
                "category": row.get("category") if row.get("category") in CATEGORIES else "custom",
                "duration": row.get("duration") or 0,
                "builtin": False,
                "cached": True,
                "trending": False,
            })
    bdir = _builtin_dir()
    builtin = [{
        "id": t["id"],
        "title": t["title"],
        "artist": t["artist"],
        "category": t["category"],
        "duration": t["duration"],
        "default_offset": t.get("default_offset", 0),
        "builtin": True,
        "cached": (bdir / f"{t['id']}.mp3").is_file(),
        "trending": bool(t.get("trending")),
    } for t in BUILTIN]
    return {
        "categories": CATEGORIES,
        "trending_chips": TRENDING_CHIPS,
        "tracks": custom + builtin,
    }


def get_meta(uid: str, tid: str) -> dict | None:
    if not _valid_id(tid):
        return None
    if tid in _BUILTIN_BY_ID:
        t = _BUILTIN_BY_ID[tid]
        return {"id": t["id"], "title": t["title"], "artist": t["artist"], "category": t["category"], "duration": t["duration"], "builtin": True}
    for row in _read_custom(uid):
        if row["id"] == tid and (_user_dir(uid) / f"{tid}.mp3").is_file():
            return row
    return None


def track_file(uid: str, tid: str) -> Path:
    """Resolve a track id to an MP3 path on disk (downloading built-in tracks on demand)."""
    if not _valid_id(tid):
        raise FileNotFoundError("Bad track id.")
    if tid in _BUILTIN_BY_ID:
        return ensure_builtin(tid)
    p = _user_dir(uid) / f"{tid}.mp3"
    if not p.is_file():
        raise FileNotFoundError("Music track not found.")
    return p


def save_upload(uid: str, filename: str, raw_bytes: bytes, title: str = "", category: str = "custom", artist: str = "Uploaded") -> dict:
    """Validate and save a user-uploaded audio file as MP3 in their library."""
    ext = Path(filename or "track.mp3").suffix.lower()
    if ext not in AUDIO_EXTS:
        raise ValueError("Upload an MP3, WAV, M4A, AAC, OGG, FLAC, or WebM audio file.")
    if len(raw_bytes) > MAX_MUSIC_MB * 1024 * 1024:
        raise ValueError(f"That audio file is too large (max {MAX_MUSIC_MB} MB).")
    if len(raw_bytes) < 512:
        raise ValueError("That audio file appears empty.")
    with _lock:
        rows = _read_custom(uid)
        if len(rows) >= MAX_CUSTOM_TRACKS:
            raise ValueError(f"You can keep up to {MAX_CUSTOM_TRACKS} custom tracks. Delete one first.")
        tid = "u-" + secrets.token_hex(6)
        dst = _user_dir(uid) / f"{tid}.mp3"
        work = Path(tempfile.mkdtemp(prefix="pkmus-"))
        try:
            src = work / f"in{ext}"
            src.write_bytes(raw_bytes)
            dur = _ensure_audio_stream(src)
            if dur <= 0 or dur > 900:
                raise ValueError("Audio track must be between 1 second and 15 minutes long.")
            _transcode_mp3(src, dst)
            dur = _probe_duration(dst) or dur
        finally:
            shutil.rmtree(work, ignore_errors=True)
        cat = category if category in CATEGORIES else "custom"
        clean_title = _safe_text(title or Path(filename or "Track").stem.replace("_", " ").replace("-", " "), 60, "My Track")
        item = {
            "id": tid,
            "title": clean_title,
            "artist": _safe_text(artist, 40, "Uploaded"),
            "category": cat,
            "duration": dur,
            "builtin": False,
        }
        rows.insert(0, item)
        _write_custom(uid, rows)
        return item


def search_online(query: str, limit: int = 8) -> list:
    """Search YouTube audio tracks matching a query (for finding trending Hindi phonk, Reels songs, etc.)."""
    q = _safe_text(query, 80)
    if not q:
        raise ValueError("Type a song name, artist, or vibe to search.")
    media.check_youtube("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    limit = max(1, min(12, int(limit or 8)))
    def _run(extra):
        opts = {
            "extract_flat": True,
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "socket_timeout": 15,
            **extra,
        }
        import yt_dlp
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{q}", download=False) or {}
        out = []
        for e in info.get("entries") or []:
            if not isinstance(e, dict):
                continue
            vid = e.get("id") or ""
            url = e.get("webpage_url") or e.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else "")
            dur = float(e.get("duration") or 0)
            if not url or dur <= 0 or dur > 900:  # skip mixes/livestreams with missing or >15m duration
                continue
            out.append({
                "id": vid,
                "url": url,
                "title": _safe_text(e.get("title"), 80, "Audio track"),
                "artist": _safe_text(e.get("channel") or e.get("uploader"), 50, "YouTube"),
                "duration": round(dur, 1) if dur else 0,
            })
        return out
    return media._yt("https://www.youtube.com/watch?v=dQw4w9WgXcQ", _run)


def import_url(uid: str, url: str, title: str = "", category: str = "hindi") -> dict:
    """Download audio from an allowed video/audio link into the user's library as MP3."""
    url = str(url or "").strip()
    if not url or not media.site_allowed(url):
        raise ValueError("Paste a valid YouTube, Twitch, or Kick link.")
    with _lock:
        rows = _read_custom(uid)
        if len(rows) >= MAX_CUSTOM_TRACKS:
            raise ValueError(f"You can keep up to {MAX_CUSTOM_TRACKS} custom tracks. Delete one first.")
    work = Path(tempfile.mkdtemp(prefix="pkimp-"))
    try:
        def _dl(extra):
            import yt_dlp
            opts = {
                "format": "bestaudio/best",
                "outtmpl": str(work / "track.%(ext)s"),
                "noplaylist": True,
                "quiet": True,
                "no_warnings": True,
                "max_filesize": MAX_MUSIC_MB * 1024 * 1024,
                "socket_timeout": 20,
                **extra,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(url, download=True) or {}
        info = media._yt(url, _dl)
        files = [p for p in work.iterdir() if p.is_file() and p.stat().st_size > 512]
        if not files:
            raise RuntimeError("No audio could be downloaded from that link.")
        src = files[0]
        dur = _ensure_audio_stream(src)
        if dur <= 0 or dur > 900:
            raise ValueError("Imported track must be between 1 second and 15 minutes long.")
        tid = "u-" + secrets.token_hex(6)
        dst = _user_dir(uid) / f"{tid}.mp3"
        _transcode_mp3(src, dst)
        dur = _probe_duration(dst) or dur
        cat = category if category in CATEGORIES else "hindi"
        clean_title = _safe_text(title or info.get("title"), 60, "Imported Track")
        artist = _safe_text(info.get("uploader") or info.get("channel"), 40, "Imported")
        with _lock:
            rows = _read_custom(uid)
            item = {
                "id": tid,
                "title": clean_title,
                "artist": artist,
                "category": cat,
                "duration": dur,
                "builtin": False,
            }
            rows.insert(0, item)
            _write_custom(uid, rows)
            return item
    finally:
        shutil.rmtree(work, ignore_errors=True)


def delete_track(uid: str, tid: str) -> bool:
    if not _valid_id(tid) or tid in _BUILTIN_BY_ID:
        return False
    with _lock:
        rows = _read_custom(uid)
        kept = [r for r in rows if r.get("id") != tid]
        if len(kept) == len(rows):
            return False
        (_user_dir(uid) / f"{tid}.mp3").unlink(missing_ok=True)
        _write_custom(uid, kept)
        return True


def clean_music(raw, uid: str = None) -> dict | None:
    """Validate and normalize a clip's music setting. Returns None when music is cleared or muted."""
    if not raw or not isinstance(raw, dict):
        return None
    tid = str(raw.get("id") or "").strip()
    if not tid or not _valid_id(tid):
        return None
    try:
        vol = max(0, min(100, int(round(float(raw.get("volume", 15))))))
    except (TypeError, ValueError):
        vol = 15
    if vol <= 0:
        return None
    try:
        offset = max(0.0, min(900.0, round(float(raw.get("offset", 0) or 0), 1)))
    except (TypeError, ValueError):
        offset = 0.0
    duck = bool(raw.get("duck", True))
    title = _safe_text(raw.get("title"), 60, tid)
    if uid:
        meta = get_meta(uid, tid)
        if not meta:
            raise ValueError("Selected music track was not found.")
        title = meta.get("title") or title
        dur = float(meta.get("duration") or 0)
        if dur > 1 and offset >= dur:
            offset = 0.0
    return {"id": tid, "title": title, "volume": vol, "duck": duck, "offset": offset}
