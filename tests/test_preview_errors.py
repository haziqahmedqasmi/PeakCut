"""Known preview errors should retain the helpful message, without exposing raw exceptions."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
work = tempfile.TemporaryDirectory(prefix="pc-preview-")
os.environ.update(PEAKCUT_DATA=work.name, DATABASE_URL="", PEAKCUT_ACCOUNTS="0", PEAKCUT_FETCH_MODEL="0", PEAKCUT_UPDATE_CHECK="0")
sys.path.insert(0, ".")
from fastapi.testclient import TestClient
from studio import server, db, media, safe
db.init()
url = "https://www.youtube.com/watch?v=fixture"
cases = [
    (RuntimeError("HTTP Error 429: Too Many Requests"), safe.DOWNLOAD["429"]),
    (RuntimeError("Requested format is not available"), safe.NO_PICTURE),
    (RuntimeError("No video formats found"), safe.NO_FORMATS),
    (RuntimeError("unrecognized failure with /private/path/token"), "Couldn't open that video. Check the link is public and complete."),
    (media.YouTubeBlocked(media.YT_BLOCKED), media.YT_BLOCKED),
]
fail = 0
with TestClient(server.app, base_url="http://localhost") as client:
    for exc, expected in cases:
        with patch.object(media,"_oembed", return_value={}), patch.object(media,"info", side_effect=exc):
            response = client.get("/api/preview", params={"url":url})
            detail = response.json().get("detail", "")
            status = 503 if isinstance(exc, media.YouTubeBlocked) else 422
            good = response.status_code == status and detail == expected
            print(("PASS " if good else "FAIL ") + str(exc), response.status_code, detail)
            fail += not good
    with patch.object(media,"_oembed",return_value={"kind":"video","title":"Synthetic fixture","uploader":"Test","duration":12,"is_live":False,"thumbnail":""}):
        response = client.get("/api/preview",params={"url":url})
        good = response.status_code==200 and response.json()["title"]=="Synthetic fixture"
        print(("PASS " if good else "FAIL ")+"successful preview unchanged")
        fail += not good
sys.exit(bool(fail))
