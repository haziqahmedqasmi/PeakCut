"""Picture and sound of a clip cut from a recording stay together. A recording is kept as .ts, with a full picture only
every few seconds; a clip almost never starts exactly on one. Here the picture turns white at the same moment a tone
starts, and both must come at the same moment in the clip. Real ffmpeg on a made-up video; no AI is called."""
import array, os, subprocess, sys, tempfile
from pathlib import Path
os.environ["PEAKCUT_DATA"] = tempfile.mkdtemp(prefix="pc-sync-"); os.environ["DATABASE_URL"] = ""
sys.path.insert(0, ".")
from studio import render, templates   # noqa: E402
fails = []


def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x and not ok else "")); ok or fails.append(n)


def out(*cmd):
    return subprocess.run(["ffmpeg", "-v", "error", *cmd, "-"], check=True, capture_output=True).stdout


root = Path(tempfile.mkdtemp(prefix="pc-sync-job-"))
AT = 17.0                 # the second both change
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=black:s=640x360:r=30,drawbox=c=white:t=fill:enable='gte(t,{AT})'",
                "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000,volume='gte(t,{AT})':eval=frame", "-t", "30",
                "-c:v", "libx264", "-preset", "ultrafast", "-g", "120", "-keyint_min", "120", "-sc_threshold", "0",
                "-c:a", "aac", str(root / "rec.ts")], check=True)
look = templates.pick(None)[1]
for start in (8.0, 9.7, 11.9):       # on a full picture, and between two of them
    clip = {"start": start, "end": start + 12, "hook": "", "title": "t", "description": "", "look": look, "captions": False}
    render.render_clip(root / "rec.ts", root / "clips", "c", clip, [], 640, 360)
    f = str(root / "clips" / "c.mp4")
    seen = out("-i", f, "-vf", "crop=200:200,scale=1:1,format=gray", "-f", "rawvideo")
    light = next((i / render.config.OUT_FPS for i, v in enumerate(seen) if v > 128), -99)
    pcm = array.array("h", out("-i", f, "-ac", "1", "-ar", "8000", "-f", "s16le"))
    tone = next((i / 8000 for i, v in enumerate(pcm) if abs(v) > 1500), -99)
    check(f"a clip from {start} s: picture and sound change together", abs(light - tone) < 0.12, f"picture {light:.2f}, sound {tone:.2f}")
    check("...at the right second", abs(light - (AT - start)) < 0.12, f"{light:.2f}, not {AT - start:.2f}")
check("no working file is left behind", not list((root / "clips").glob("seek-*")))

print("\nALL PASS" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
