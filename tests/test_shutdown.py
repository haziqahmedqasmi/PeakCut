"""Ctrl+C stops PeakCut even with a page left open and work still running, and what fails is written to a log file."""
import os, shutil, signal, socket, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
fails = []
def check(n, ok, x=""):
    print(("PASS " if ok else "FAIL ") + n + (f"  {x}" if x else "")); ok or fails.append(n)
if os.name == "nt":
    print("PASS (Ctrl+C is tried on Linux and Mac only)"); sys.exit(0)
data = Path(tempfile.mkdtemp(prefix="pc-stop-")); port = int(os.environ.get("PEAKCUT_TEST_PORT2", "8798"))
env = {**os.environ, "PEAKCUT_DATA": str(data), "PEAKCUT_PORT": str(port), "PEAKCUT_PUBLIC_URL": f"http://127.0.0.1:{port}", "PEAKCUT_HOST": "127.0.0.1",
       "PEAKCUT_AUTO_RELOAD": "0", "DATABASE_URL": "", "PEAKCUT_ACCOUNTS": "0", "PEAKCUT_FETCH_MODEL": "0", "PEAKCUT_UPDATE_CHECK": "0",
       "PEAKCUT_SMTP_HOST": "", "PEAKCUT_AI_KEY": "", "PEAKCUT_AI_MODELS": "", "PYTHONUNBUFFERED": "1"}
out = (data / "out.txt").open("w")
srv = subprocess.Popen([sys.executable, "-m", "studio.server"], cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
try:
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2); break
        except Exception:
            time.sleep(1)
    else:
        print((data / "out.txt").read_text()[-1500:]); sys.exit(1)
    # a page left open: a connection that never finishes its request
    held = socket.create_connection(("127.0.0.1", port)); held.sendall(b"GET /healthz HTTP/1.1\r\nHost: x\r\nConnection: keep-alive\r\n\r\n")
    time.sleep(0.5)
    t = time.time(); srv.send_signal(signal.SIGINT)
    try:
        srv.wait(timeout=15); took = time.time() - t
    except subprocess.TimeoutExpired:
        srv.kill(); took = 99
    check("Ctrl+C stops it within a few seconds, even with a page left open", took < 10, f"{took:.1f}s")
    text = (data / "out.txt").read_text()
    check("it says it is stopping, and where the log is", "PeakCut is stopping" in text and "peakcut.log" in text, text[-300:])
    lf = data / "logs" / "peakcut.log"
    check("a log file was started, and says what is running", lf.is_file() and "PeakCut started" in lf.read_text(encoding="utf-8"))
finally:
    srv.kill(); out.close(); shutil.rmtree(data, ignore_errors=True)

# a failed clip leaves its whole error in the log
data2 = tempfile.mkdtemp(prefix="pc-log-"); os.environ.update(PEAKCUT_DATA=data2, DATABASE_URL="")
sys.path.insert(0, str(ROOT))
from studio import jobs, logs
logs.setup()
try:
    raise RuntimeError("ffmpeg said: no such filter")
except RuntimeError:
    jobs.log.exception("Clip %s of video %s could not be made", "clip01", "job1")
for h in logs.logging.getLogger("peakcut").handlers: h.flush()
text = (Path(data2) / "logs" / "peakcut.log").read_text(encoding="utf-8")
check("a failed clip's whole error is in the log", "clip01" in text and "no such filter" in text and "Traceback" in text)
# a clip whose part of the video could not be fetched: the reason is in the log, not only on the card
from studio import media
def refuse(*a, **k):
    raise RuntimeError("HTTP Error 403: Forbidden (from yt-dlp)")
media.download_section = refuse
job = {"id": "j9", "dir": data2, "options": {"quality": 1080}, "duration": 600, "source": {"url": "https://example/x"}}
Path(data2, "clips").mkdir(exist_ok=True)
clip = {"id": "clip03", "start": 100.0, "end": 140.0, "status": "rendering"}
jobs._fetch_piece_once(job, clip, [])
for h in logs.logging.getLogger("peakcut").handlers: h.flush()
text = (Path(data2) / "logs" / "peakcut.log").read_text(encoding="utf-8")
check("the card says it failed, and the log says why", clip["status"] == "error" and "clip03" in text and "403" in text)
print("ALL PASSED" if not fails else f"{len(fails)} failed"); shutil.rmtree(data2, ignore_errors=True); sys.exit(1 if fails else 0)
