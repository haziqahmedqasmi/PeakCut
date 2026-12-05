"""Background music library, volume/ducking mixing, and clip re-render checks."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-music-")
os.environ["DATABASE_URL"] = ""
os.environ["PEAKCUT_VERIFY_EMAIL"] = "0"
sys.path.insert(0, ".")

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

from studio import auth, config, ctx, db, jobs, music, render  # noqa: E402

db.init()
fails = []


def check(name, ok, extra=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {extra}" if extra and not ok else ""))
    ok or fails.append(name)


def _rms_db(wav_path: Path, t0: float, t1: float) -> float:
    data, sr = sf.read(str(wav_path))
    if data.ndim > 1:
        data = data.mean(axis=1)
    seg = data[int(t0 * sr):int(t1 * sr)]
    rms = float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0
    return 20.0 * np.log10(max(rms, 1e-9))


u1, _ = auth._create("m1@example.com", "M1", password_hash="x")
u2, _ = auth._create("m2@example.com", "M2", password_hash="x")

# 1. Catalog & built-in metadata
with ctx.as_user(u1.id):
    lst = music.list_tracks(u1.id)
    cats = set(lst["categories"].keys())
    check("catalog lists Hindi/Desi, Phonk, Trap, Lo-Fi and My Audio",
          {"hindi", "phonk", "trap", "lofi", "custom"}.issubset(cats) and len(lst["tracks"]) >= 7)
    check("trending chips exist for quick search", len(lst["trending_chips"]) >= 4)

# 2. Upload validation & user isolation
tmp = Path(tempfile.mkdtemp(prefix="pc-mus-src-"))
try:
    bad = False
    try:
        music.save_upload(u1.id, "notes.txt", b"not audio" * 200)
    except ValueError:
        bad = True
    check("non-audio file extensions are rejected", bad)

    bad_content = False
    try:
        music.save_upload(u1.id, "fake.mp3", b"not real audio bytes" * 100)
    except Exception:
        bad_content = True
    check("corrupt/non-audio bytes are rejected", bad_content)

    # Create a real 5s multi-band beat (150Hz bass + 800Hz mid presence so phone speakers hear it too)
    sr = 48000
    t = np.linspace(0, 5.0, int(sr * 5.0), endpoint=False)
    bgm_wave = 0.25 * np.sin(2 * np.pi * 150 * t) + 0.25 * np.sin(2 * np.pi * 800 * t)
    bgm_wav = tmp / "bgm.wav"
    sf.write(str(bgm_wav), bgm_wave, sr)

    saved = music.save_upload(u1.id, "my_phonk_beat.wav", bgm_wav.read_bytes(), title="My Phonk Beat", category="phonk")
    check("valid audio uploads and converts to mp3 with duration",
          saved["id"].startswith("u-") and saved["category"] == "phonk" and saved["duration"] >= 4.0)
    check("uploaded track appears for owner", any(x["id"] == saved["id"] for x in music.list_tracks(u1.id)["tracks"]))
    check("uploaded track is hidden from other users", not any(x["id"] == saved["id"] for x in music.list_tracks(u2.id)["tracks"]))

    # 3. clean_music validation
    check("zero volume disables music cleanly", music.clean_music({"id": saved["id"], "volume": 0}, uid=u1.id) is None)
    cm = music.clean_music({"id": saved["id"], "volume": 15, "duck": True, "offset": 1.0}, uid=u1.id)
    check("clean_music preserves volume, duck, offset and title",
          cm and cm["volume"] == 15 and cm["duck"] is True and cm["offset"] == 1.0 and cm["title"] == "My Phonk Beat")
    check("cannot delete built-in track", not music.delete_track(u1.id, "b-ncs-montagem-india"))
    check("path traversal track id refused", music.get_meta(u1.id, "../../etc/passwd") is None)

    # 4. Real FFmpeg render + voice clarity vs low background music check
    # Source video: 4s, loud "speech" (440 Hz tone) during 0..2s, silence during 2..4s
    speech_t = np.linspace(0, 4.0, int(sr * 4.0), endpoint=False)
    voice_sig = np.where(speech_t < 2.0, 0.35 * np.sin(2 * np.pi * 440 * speech_t), 0.0)
    voice_wav = tmp / "voice.wav"
    sf.write(str(voice_wav), voice_sig, sr)
    src_vid = tmp / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=640x360:d=4:r=30",
         "-i", str(voice_wav), "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(src_vid)],
        check=True,
    )

    mpath = music.track_file(u1.id, saved["id"])
    out_dir = Path(os.environ["PEAKCUT_DATA"]) / "out_mix"
    res = render.render_clip(
        src_vid, out_dir, "mix1",
        {"start": 0.0, "end": 4.0, "hook": "TEST CLIP", "captions": False},
        [], 640, 360,
        extras={"music": {"path": str(mpath), "volume": 15, "duck": True, "offset": 0.5}},
    )
    mixed_mp4 = out_dir / res["file"]
    check("ffmpeg renders clip with low background music + sidechain ducking", mixed_mp4.is_file() and mixed_mp4.stat().st_size > 10000)

    mixed_wav = tmp / "mixed.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mixed_mp4), "-vn", str(mixed_wav)], check=True)
    speech_db = _rms_db(mixed_wav, 0.3, 1.7)
    bgm_only_db = _rms_db(mixed_wav, 2.3, 3.7)
    check(f"creator speech stays clearly louder than background music ({speech_db:.1f} dB vs {bgm_only_db:.1f} dB)",
          speech_db - bgm_only_db >= 8.0 and bgm_only_db > -50.0,
          f"speech={speech_db:.1f}, bgm={bgm_only_db:.1f}")

    # No-duck mode + silent video source
    silent_vid = tmp / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=640x360:d=3:r=30",
         "-c:v", "libx264", "-preset", "ultrafast", str(silent_vid)],
        check=True,
    )
    res_noduck = render.render_clip(
        src_vid, out_dir, "mix_noduck",
        {"start": 0.0, "end": 3.0, "hook": "", "captions": False},
        [], 640, 360,
        extras={"music": {"path": str(mpath), "volume": 20, "duck": False, "offset": 0.0}},
    )
    res_silent = render.render_clip(
        silent_vid, out_dir, "mix_silent",
        {"start": 0.0, "end": 3.0, "hook": "", "captions": False},
        [], 640, 360,
        extras={"music": {"path": str(mpath), "volume": 20, "duck": True, "offset": 0.0}},
    )
    check("no-duck mixing and silent-source mixing render cleanly",
          (out_dir / res_noduck["file"]).is_file() and (out_dir / res_silent["file"]).is_file())

    # 4b. Multi-parameter YouTube-readiness & audio quality checks
    # 4b.1 YouTube LUFS & True Peak check (integrated loudness near YouTube -14..-10 LUFS, TP <= -0.5 dBTP)
    import json as _json  # noqa: E402
    import re as _re  # noqa: E402
    ln = subprocess.run(
        ["ffmpeg", "-y", "-i", str(mixed_mp4), "-af", "loudnorm=I=-14:TP=-1.0:LRA=11:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    m_json = _re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", ln.stderr, _re.S)
    stats = _json.loads(m_json.group(0)) if m_json else {}
    in_i = float(stats.get("input_i", -99))
    in_tp = float(stats.get("input_tp", 99))
    check(f"YouTube LUFS & True Peak in target range (I={in_i:.1f} LUFS, TP={in_tp:.1f} dBTP)",
          -15.5 <= in_i <= -9.5 and in_tp <= -0.5, f"I={in_i}, TP={in_tp}")

    # 4b.2 No 0-1s volume surge on pre-normalized music
    sil_wav = tmp / "sil_mus.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(out_dir / res_silent["file"]), "-vn", str(sil_wav)], check=True)
    db_start = _rms_db(sil_wav, 0.05, 0.85)
    db_mid = _rms_db(sil_wav, 1.1, 2.0)
    check(f"no 0-1s loudnorm surge on music ({db_start:.1f} dB vs {db_mid:.1f} dB)",
          abs(db_start - db_mid) <= 2.5, f"start={db_start:.1f}, mid={db_mid:.1f}")

    # 4b.3 Monotonic volume scaling in phone-speaker band (200-4000 Hz) across 10%, 20%, 50%
    band_dbs = []
    for vol in (10, 20, 50):
        r_v = render.render_clip(
            silent_vid, out_dir, f"mix_v{vol}",
            {"start": 0.0, "end": 2.5, "hook": "", "captions": False},
            [], 640, 360,
            extras={"music": {"path": str(mpath), "volume": vol, "duck": False, "offset": 0.0}},
        )
        bw = tmp / f"band_{vol}.wav"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(out_dir / r_v["file"]),
             "-af", "highpass=f=200,lowpass=f=4000", "-vn", str(bw)],
            check=True,
        )
        band_dbs.append(_rms_db(bw, 0.2, 1.8))
    check(f"phone-speaker band scales monotonically 10% < 20% < 50% ({band_dbs[0]:.1f} < {band_dbs[1]:.1f} < {band_dbs[2]:.1f})",
          band_dbs[0] < band_dbs[1] < band_dbs[2] and band_dbs[1] > -38.0, repr(band_dbs))

    # 4b.4 Speech-band ducking ignores 80Hz game rumble while ducking on 1kHz speech
    rumble_sig = 0.25 * np.sin(2 * np.pi * 80 * speech_t)
    rumble_wav = tmp / "rumble.wav"
    sf.write(str(rumble_wav), rumble_sig, sr)
    rumble_vid = tmp / "rumble.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=640x360:d=3:r=30",
         "-i", str(rumble_wav), "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(rumble_vid)],
        check=True,
    )
    r_rum = render.render_clip(
        rumble_vid, out_dir, "mix_rumble",
        {"start": 0.0, "end": 3.0, "hook": "", "captions": False},
        [], 640, 360,
        extras={"music": {"path": str(mpath), "volume": 20, "duck": True, "offset": 0.0}},
    )
    rum_mid_wav = tmp / "rum_mid.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(out_dir / r_rum["file"]),
         "-af", "highpass=f=300", "-vn", str(rum_mid_wav)],
        check=True,
    )
    rum_mus_db = _rms_db(rum_mid_wav, 0.3, 2.0)
    check(f"80Hz low rumble does not crush 800Hz music ({rum_mus_db:.1f} dB vs {band_dbs[1]:.1f} dB)",
          abs(rum_mus_db - band_dbs[1]) <= 3.0, f"rumble_mus={rum_mus_db:.1f}, clean_mus={band_dbs[1]:.1f}")

    # 5. jobs.clean_options & request_render integration
    with ctx.as_user(u1.id):
        co = jobs.clean_options({"music": {"id": saved["id"], "volume": 20}})
        check("clean_options preserves default music for new jobs", co.get("music", {}).get("id") == saved["id"])
        j = jobs.create({"type": "file", "path": "", "name": "v.mp4"}, {}, enqueue=False)
        j["clips"] = [{"id": "c1", "start": 0, "end": 10, "hook": "H", "status": "done"}]
        jobs.save(j)
        jobs.request_render(j["id"], "c1", {"music": {"id": saved["id"], "volume": 18, "duck": True, "offset": 2}})
        c_after = jobs._jobs[j["id"]]["clips"][0]
        check("request_render stores normalized music config on clip",
              c_after.get("music", {}).get("id") == saved["id"] and c_after["music"]["volume"] == 18 and c_after["music"]["offset"] == 2.0)
        jobs.request_render(j["id"], "c1", {"music": None})
        check("request_render with music=None clears music from clip", "music" not in jobs._jobs[j["id"]]["clips"][0])

    # Delete custom track
    check("custom track deletes cleanly", music.delete_track(u1.id, saved["id"]) and not any(x["id"] == saved["id"] for x in music.list_tracks(u1.id)["tracks"]))

    # 6. HTTP routes + Gate upload size middleware (>256 KB upload allowed on /api/music/upload)
    from fastapi.testclient import TestClient  # noqa: E402
    from studio import server  # noqa: E402
    client = TestClient(server.app, base_url="http://127.0.0.1:8765")
    hdrs = {"Origin": "http://127.0.0.1:8765"}
    if config.ACCOUNTS:
        client.cookies.set(auth.COOKIE, auth.start_session(u1.id))
    r_list = client.get("/api/music")
    check("GET /api/music returns catalog", r_list.status_code == 200 and len(r_list.json().get("tracks", [])) >= 7)

    # Create a >300 KB WAV (> 256 KB general cap) to verify Gate allows /api/music/upload
    big_t = np.linspace(0, 4.0, int(sr * 4.0), endpoint=False)
    big_wav = tmp / "big_upload.wav"
    sf.write(str(big_wav), 0.3 * np.sin(2 * np.pi * 330 * big_t), sr)
    assert big_wav.stat().st_size > 300 * 1024
    r_up = client.post(
        "/api/music/upload",
        headers=hdrs,
        files={"file": ("track.wav", big_wav.read_bytes(), "audio/wav")},
        data={"title": "API Uploaded Beat", "category": "hindi"},
    )
    check("POST /api/music/upload accepts >256 KB audio through Gate",
          r_up.status_code == 200 and r_up.json()["track"]["title"] == "API Uploaded Beat")
    up_id = r_up.json()["track"]["id"]
    r_file = client.get(f"/api/music/{up_id}/file")
    check("GET /api/music/{id}/file serves audio/mpeg", r_file.status_code == 200 and len(r_file.content) > 1000)
    if config.ACCOUNTS:
        other_client = TestClient(server.app, base_url="http://127.0.0.1:8765")
        other_client.cookies.set(auth.COOKIE, auth.start_session(u2.id))
        check("other user cannot access or delete uploaded track",
              (other_client.get(f"/api/music/{up_id}/file").status_code,
               other_client.delete(f"/api/music/{up_id}", headers=hdrs).status_code) == (404, 404))
    r_del = client.delete(f"/api/music/{up_id}", headers=hdrs)
    check("DELETE /api/music/{id} removes uploaded track", r_del.status_code == 200 and r_del.json().get("ok") is True)

finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("ALL PASSED" if not fails else f"{len(fails)} failed")
db.engine.dispose()
shutil.rmtree(os.environ["PEAKCUT_DATA"], ignore_errors=True)
sys.exit(1 if fails else 0)
