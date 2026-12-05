"""Long-render profiles: source-compatible audio, output verification, wide/source sizes."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")
_root = Path(__file__).resolve().parent.parent
_bin = _root / "ffmpeg" / "bin"
if _bin.is_dir():
    os.environ["PATH"] = str(_bin) + os.pathsep + os.environ.get("PATH", "")

from studio import render

fails = []


def check(name, ok, x=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  {x}" if x and not ok else ""))
    ok or fails.append(name)


def ffmpeg(name):
    p = _bin / (name + (".exe" if os.name == "nt" else ""))
    return str(p) if p.is_file() else name


check("1080p remains the default long-render profile", render.profile_size(3840, 2160, "1080") == (1920, 1080))
check("a 1440p profile is available", render.profile_size(3840, 2160, "1440") == (2560, 1440))
check("a source profile preserves 4K", render.profile_size(3840, 2160, "source") == (3840, 2160))

tmp = Path(tempfile.mkdtemp(prefix="pc-render-"))
src = tmp / "src.mp4"
subprocess.run([ffmpeg("ffmpeg"), "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc2=s=640x360:d=2:r=30",
                "-f", "lavfi", "-i", "sine=frequency=440:d=2",
                "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "44100", str(src)], capture_output=True, text=True, check=True)
out = tmp / "out"
info = render.render_full(src, out, "story01", 0, 2, audio_mode="copy", verify=True,
                          title="Story – test", description="a story sequence")
check("a wide render is written with a cover", (out / "story01.mp4").is_file() and (out / "story01.jpg").is_file(), info)
probe = render.verify_output(out / "story01.mp4", expected_duration=2, width=1920, height=1080, expect_audio=True)
check("the output is verified as 1920x1080 with audio", probe.get("width") == 1920 and probe.get("height") == 1080
      and probe.get("audio") is True, probe)
check("compatible AAC audio is copied, not resampled to 48 kHz", probe.get("sample_rate") == "44100", probe)
try:
    render.verify_output(out / "story01.mp4", expected_duration=20, width=1920, height=1080)
    bad = False
except ValueError:
    bad = True
check("duration verification rejects a wrong span", bad)
try:
    render.verify_output(out / "story01.mp4", expected_duration=2, width=1280, height=720)
    bad = False
except ValueError:
    bad = True
check("size verification rejects a wrong resolution", bad)

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED: {fails}")
sys.exit(1 if fails else 0)
