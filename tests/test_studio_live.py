"""Studio on a live clip: a clip cut from a recorded piece of a stream (its times are on the stream's clock, the piece
starts at src_offset) gets music and pictures, both when asked for by hand and when made again. Real ffmpeg, no network."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
os.environ.update(PEAKCUT_DATA=tempfile.mkdtemp(prefix="pc-stl-"), DATABASE_URL="", PEAKCUT_HW_ENCODE="0", PEAKCUT_VERIFY_EMAIL="0")
sys.path.insert(0, ".")
from studio import addons, ctx, jobs  # noqa: E402
ctx.set_uid("u_local")
fails = []
def check(n, got, want=True):
    ok = want(got) if callable(want) else got == want
    print(("PASS " if ok else "FAIL ") + n + ("" if ok else f"   got {got!r}")); ok or fails.append(n)
def ff(*a): subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)

d = Path(tempfile.mkdtemp(dir=os.environ["PEAKCUT_DATA"]))
(d / "clips").mkdir()
ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=12", "-f", "lavfi", "-i", "sine=f=440:d=12", "-c:v", "libx264", "-pix_fmt", "yuv420p",
   "-c:a", "aac", "-shortest", str(d / "clips" / "c1.src.mp4"))
ff("-f", "lavfi", "-i", "sine=f=330:d=3", str(d / "m.mp3"))
ff("-f", "lavfi", "-i", "color=c=red:s=64x64:d=1", "-frames:v", "1", str(d / "p.png"))
files = {}
for kind, src in (("music", "m.mp3"), ("pictures", "p.png")):
    name = addons.new_name(kind, Path(src).suffix)
    addons.folder(kind).mkdir(parents=True, exist_ok=True)
    (addons.folder(kind) / name).write_bytes((d / src).read_bytes())
    files[kind] = name

# a live clip: the stream's seconds 103 to 109, cut from a piece that holds seconds 100 to 112
clip = {"id": "c1", "start": 103.0, "end": 109.0, "score": 0, "hook": "LIVE", "title": "t", "description": "", "hashtags": [],
        "src": str(d / "clips" / "c1.src.mp4"), "src_offset": 100.0, "src_end": 112.0, "status": "done", "version": 1,
        "style": "bounce", "layout": "blur", "captions": True}
job = {"id": "jl", "dir": str(d), "kind": "live", "duration": 0, "clips": [clip], "creator": None, "options": {"quality": 1080},
       "lang": "en", "title": "a stream", "uploader": "x", "width": 640, "height": 360, "status": "done"}
words = [{"w": "hello", "s": 103.5, "e": 104.0}, {"w": "chat", "s": 104.1, "e": 104.6}]
jobs.save = lambda j: None
queued = []
jobs._q.put = lambda item: queued.append(item)
jobs._jobs["jl"] = job

jobs.request_render("jl", "c1", {"music": {"file": files["music"], "volume": 40},
                                 "pictures": [{"file": files["pictures"], "start": 1, "end": 99, "pos": "tr", "size": 30},
                                              {"file": "p-0000000000.png", "start": 0, "end": 2}]})
check("the request keeps a real track and a real picture, and drops a missing one",
      (clip["music"]["file"] == files["music"], len(clip["pictures"]), clip["status"], queued), (True, 1, "queued", [("clip", "jl", "c1")]))
check("the stream clock times are not touched", (clip["start"], clip["end"]), (103.0, 109.0))

jobs.render_one(job, clip, words)
out = d / "clips" / "c1.mp4"
info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-show_entries", "stream=codec_type", "-of", "json", str(out)], capture_output=True, text=True).stdout)
check("the live clip is made with sound and picture, 6 seconds long", (clip["status"], round(float(info["format"]["duration"])), sorted(s["codec_type"] for s in info["streams"])), ("done", 6, ["audio", "video"]))
raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "3", "-i", str(out), "-frames:v", "1", "-vf", "crop=300:300:740:60,scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
check("the picture is drawn on it (red)", raw[0] > 200 and raw[1] < 60 and raw[2] < 60, True)
raw0 = subprocess.run(["ffmpeg", "-v", "error", "-ss", "0.3", "-i", str(out), "-frames:v", "1", "-vf", "crop=300:300:740:60,scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
check("...and only from its second on", raw0[0] < 100, True)

# made again without them: back to a plain clip
jobs.request_render("jl", "c1", {"music": None, "pictures": []})
check("taking them off clears them", (clip["music"], clip["pictures"]), (None, []))
jobs.render_one(job, clip, words)
raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "3", "-i", str(out), "-frames:v", "1", "-vf", "crop=300:300:740:60,scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
check("...and the picture is gone from the new video", raw[0] < 100, True)
print("ALL PASSED" if not fails else f"{len(fails)} failed"); sys.exit(1 if fails else 0)
