"""
YouTube Trimmer & Downloader
----------------------------
A tiny local web app: paste a YouTube link, pick a from/to time window,
and download that slice as MP4 video or MP3 audio.

Under the hood it uses yt-dlp (download) + ffmpeg (trim/convert) with
exact, re-encoded cuts via --force-keyframes-at-cuts.

Run:  python app.py   ->  open http://127.0.0.1:5000
"""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from urllib.parse import quote

from flask import (
    Flask,
    Response,
    jsonify,
    render_template,
    request,
    send_file,
)

app = Flask(__name__)

# The front-end may be served from a different origin (e.g. Cloudflare Pages)
# while this backend runs elsewhere. ALLOWED_ORIGIN restricts who may call the
# API; default "*" is convenient but set it to your Cloudflare URL in prod.
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "*")


@app.after_request
def add_cors_headers(resp):
    resp.headers["Access-Control-Allow-Origin"] = ALLOWED_ORIGIN
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    # Let the browser read the filename we attach on the download response.
    existing = resp.headers.get("Access-Control-Expose-Headers")
    resp.headers["Access-Control-Expose-Headers"] = existing or "X-Filename"
    return resp


@app.before_request
def short_circuit_preflight():
    # Browsers send an OPTIONS preflight before cross-origin JSON POSTs.
    if request.method == "OPTIONS":
        return ("", 204)


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)


# --------------------------------------------------------------------------
# Tool discovery
# --------------------------------------------------------------------------
def find_ffmpeg_dir():
    """Return the directory containing ffmpeg.exe, or None if not found."""
    exe = shutil.which("ffmpeg")
    if exe:
        return os.path.dirname(exe)
    # Fall back to the WinGet install location (PATH may not be refreshed yet).
    base = os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages"
    )
    matches = glob.glob(
        os.path.join(base, "Gyan.FFmpeg*", "**", "ffmpeg.exe"), recursive=True
    )
    if matches:
        return os.path.dirname(matches[0])
    return None


def find_deno_dir():
    """Return the directory containing deno.exe, or None.

    yt-dlp needs a JavaScript runtime (deno) for reliable YouTube extraction;
    without one it falls back to clients that hand out heavily throttled
    download URLs.
    """
    exe = shutil.which("deno")
    if exe:
        return os.path.dirname(exe)
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links"),
        os.path.join(os.environ.get("ProgramFiles", ""), "deno"),
    ]
    base = os.path.join(
        os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages"
    )
    candidates += [os.path.dirname(m) for m in glob.glob(
        os.path.join(base, "DenoLand.Deno*", "**", "deno.exe"), recursive=True
    )]
    for d in candidates:
        if d and os.path.exists(os.path.join(d, "deno.exe")):
            return d
    return None


FFMPEG_DIR = find_ffmpeg_dir()
DENO_DIR = find_deno_dir()

# Make ffmpeg and deno visible to the yt-dlp subprocess even if the system
# PATH hasn't been refreshed since they were installed.
for _d in (FFMPEG_DIR, DENO_DIR):
    if _d and _d not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")


def ytdlp_base_cmd():
    """yt-dlp invocation that works whether or not the .exe is on PATH.

    --remote-components ejs:github lets yt-dlp fetch its official JavaScript
    challenge-solver scripts so YouTube doesn't throttle download speeds.
    """
    return [sys.executable, "-m", "yt_dlp", "--remote-components", "ejs:github"]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
YT_URL_RE = re.compile(
    r"^(https?://)?(www\.)?(youtube\.com|youtu\.be|m\.youtube\.com)/", re.IGNORECASE
)


def parse_time(value):
    """Accept 'HH:MM:SS', 'MM:SS', 'SS' or plain seconds. Return float seconds."""
    if value is None:
        return None
    s = str(value).strip()
    if s == "":
        return None
    if ":" in s:
        seconds = 0.0
        for part in s.split(":"):
            seconds = seconds * 60 + float(part)
        return seconds
    return float(s)


def cleanup_old_downloads(max_age_seconds=2 * 60 * 60):
    """Delete download folders older than max_age to avoid disk buildup."""
    now = time.time()
    for name in os.listdir(DOWNLOAD_DIR):
        path = os.path.join(DOWNLOAD_DIR, name)
        try:
            if os.path.isdir(path) and now - os.path.getmtime(path) > max_age_seconds:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------
# A small clapperboard/play logo used for the browser tab and the header.
FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#7c5cff"/><stop offset="1" stop-color="#ff4757"/>
  </linearGradient></defs>
  <rect width="64" height="64" rx="15" fill="url(#g)"/>
  <path d="M25 19 L48 32 L25 45 Z" fill="#fff"/>
</svg>"""


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health")
def health():
    """Lightweight status the front-end polls to show the ffmpeg warning."""
    return jsonify(ok=True, ffmpeg_ok=bool(FFMPEG_DIR), deno_ok=bool(DENO_DIR))


@app.route("/config.js")
def config_js():
    """Serve the front-end's API_BASE config.

    Locally this returns an empty base so the page calls this same Flask
    server. On Cloudflare the static templates/config.js (with the real
    backend URL) is served instead, so the page reaches this backend.
    """
    return send_file(os.path.join(BASE_DIR, "templates", "config.js"))


@app.route("/favicon.ico")
@app.route("/favicon.svg")
def favicon():
    return Response(FAVICON_SVG, mimetype="image/svg+xml")


@app.route("/info", methods=["POST"])
def info():
    """Fetch the video title, duration and thumbnail for display/validation."""
    url = (request.json or {}).get("url", "").strip()
    if not YT_URL_RE.match(url):
        return jsonify(error="Please enter a valid YouTube URL."), 400

    cmd = ytdlp_base_cmd() + [
        "--no-playlist",
        "--dump-single-json",
        "--skip-download",
        url,
    ]
    try:
        out = subprocess.run(
            cmd, capture_output=True, text=True, timeout=60, encoding="utf-8"
        )
    except subprocess.TimeoutExpired:
        return jsonify(error="Timed out fetching video info."), 504

    if out.returncode != 0:
        msg = (out.stderr or "Could not read this video.").strip().splitlines()
        return jsonify(error=msg[-1] if msg else "Could not read this video."), 400

    import json

    data = json.loads(out.stdout)
    # Distinct video heights available, descending (e.g. [2160, 1440, 1080, ...]).
    heights = sorted(
        {
            f["height"]
            for f in (data.get("formats") or [])
            if f.get("height") and f.get("vcodec") not in (None, "none")
        },
        reverse=True,
    )
    return jsonify(
        title=data.get("title"),
        duration=data.get("duration"),
        thumbnail=data.get("thumbnail"),
        uploader=data.get("uploader"),
        view_count=data.get("view_count"),
        heights=heights,
    )


# --------------------------------------------------------------------------
# Download jobs (run in the background; progress streamed over SSE)
# --------------------------------------------------------------------------
JOBS = {}
JOBS_LOCK = threading.Lock()
PERCENT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)%")


def _set(job_id, **kw):
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(kw)


def build_cmd(url, start, end, payload, job_dir):
    """Assemble the yt-dlp command for this job."""
    fast = bool(payload.get("fast"))
    out_template = os.path.join(job_dir, "%(title).80B.%(ext)s")
    cmd = ytdlp_base_cmd() + [
        "--no-playlist",
        "--newline",  # print progress on its own lines so we can parse it
        "--download-sections",
        f"*{start}-{end}",
        "--ffmpeg-location",
        FFMPEG_DIR,
        "--restrict-filenames",
        "-o",
        out_template,
    ]
    if not fast:
        # Exact, re-encoded cut points. Omitting this = fast keyframe copy.
        cmd.append("--force-keyframes-at-cuts")

    if payload.get("format", "mp4").lower() == "mp3":
        br = str(payload.get("audio_bitrate", "")).strip()
        aq = f"{br}K" if br.isdigit() else "0"
        cmd += ["-x", "--audio-format", "mp3", "--audio-quality", aq]
    else:
        quality = str(payload.get("quality", "1080")).lower()
        if quality == "best" or not quality.isdigit():
            fmt_str = "bv*+ba/b"
        else:
            h = int(quality)
            fmt_str = f"bv*[height<={h}]+ba/b[height<={h}]/b"
        cmd += ["-f", fmt_str, "--merge-output-format", "mp4"]
    cmd.append(url)
    return cmd


def _run_job(job_id, cmd, job_dir):
    """Run yt-dlp, parse its output, and update the job's progress state."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as e:
        _set(job_id, status="error", error=str(e))
        shutil.rmtree(job_dir, ignore_errors=True)
        return

    tail = []
    for line in proc.stdout:
        line = line.rstrip()
        if not line:
            continue
        tail.append(line)
        del tail[:-10]
        if "[download]" in line:
            m = PERCENT_RE.search(line)
            if m:
                _set(job_id, percent=float(m.group(1)), phase="Downloading")
        elif any(
            k in line
            for k in ("[Merger]", "[ExtractAudio]", "[VideoConvertor]",
                      "[VideoRemuxer]", "[Fixup", "Merging formats")
        ):
            _set(job_id, percent=100.0, phase="Processing")
    proc.wait()

    if proc.returncode != 0:
        err = next(
            (l for l in reversed(tail) if "error" in l.lower()),
            tail[-1] if tail else "Download failed.",
        )
        _set(job_id, status="error", error=err.replace("ERROR:", "").strip())
        shutil.rmtree(job_dir, ignore_errors=True)
        return

    files = [f for f in glob.glob(os.path.join(job_dir, "*")) if os.path.isfile(f)]
    if not files:
        _set(job_id, status="error", error="No output file was produced.")
        shutil.rmtree(job_dir, ignore_errors=True)
        return
    out_file = max(files, key=os.path.getsize)  # the final muxed/converted file
    _set(job_id, status="done", percent=100.0, phase="Done", file=out_file)


@app.route("/start", methods=["POST"])
def start():
    cleanup_old_downloads()
    payload = request.json or {}
    url = payload.get("url", "").strip()
    fmt = payload.get("format", "mp4").lower()

    if not YT_URL_RE.match(url):
        return jsonify(error="Please enter a valid YouTube URL."), 400
    if fmt not in ("mp4", "mp3"):
        return jsonify(error="Format must be mp4 or mp3."), 400
    try:
        start_s = parse_time(payload.get("start"))
        end_s = parse_time(payload.get("end"))
    except ValueError:
        return jsonify(error="Times must look like 1:23 or 0:01:23 or seconds."), 400
    if start_s is None or end_s is None:
        return jsonify(error="Please provide both a start and end time."), 400
    if start_s < 0 or end_s < 0:
        return jsonify(error="Times cannot be negative."), 400
    if end_s <= start_s:
        return jsonify(error="End time must be after the start time."), 400
    if not FFMPEG_DIR:
        return jsonify(error="ffmpeg was not found. Install it and restart."), 500

    job_id = uuid.uuid4().hex
    job_dir = os.path.join(DOWNLOAD_DIR, job_id)
    os.makedirs(job_dir, exist_ok=True)
    with JOBS_LOCK:
        JOBS[job_id] = {
            "status": "running", "percent": 0.0, "phase": "Starting",
            "file": None, "error": None, "dir": job_dir,
        }
    cmd = build_cmd(url, start_s, end_s, payload, job_dir)
    threading.Thread(target=_run_job, args=(job_id, cmd, job_dir), daemon=True).start()
    return jsonify(job_id=job_id)


@app.route("/progress/<job_id>")
def progress(job_id):
    def stream():
        while True:
            with JOBS_LOCK:
                j = JOBS.get(job_id)
                snap = None if j is None else {
                    "status": j["status"], "percent": round(j["percent"], 1),
                    "phase": j["phase"], "error": j["error"],
                }
            if snap is None:
                yield "data: " + json.dumps({"status": "error", "error": "Unknown job."}) + "\n\n"
                return
            yield "data: " + json.dumps(snap) + "\n\n"
            if snap["status"] in ("done", "error"):
                return
            time.sleep(0.3)

    return Response(
        stream(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/file/<job_id>")
def file(job_id):
    with JOBS_LOCK:
        j = JOBS.get(job_id)
    if not j or j["status"] != "done" or not j.get("file"):
        return jsonify(error="File not ready."), 404

    out_file = j["file"]
    filename = os.path.basename(out_file)
    resp = send_file(out_file, as_attachment=True, download_name=filename)
    resp.headers["X-Filename"] = quote(filename)
    resp.headers["Access-Control-Expose-Headers"] = "X-Filename"

    @resp.call_on_close
    def _cleanup():
        shutil.rmtree(j["dir"], ignore_errors=True)
        with JOBS_LOCK:
            JOBS.pop(job_id, None)

    return resp


if __name__ == "__main__":
    # PORT/HOST are set by most hosting platforms; default to a local bind.
    port = int(os.environ.get("PORT", "5000"))
    host = os.environ.get("HOST", "127.0.0.1")
    print("=" * 60)
    print(" YouTube Trimmer & Downloader")
    print(f" Open:  http://{host}:{port}")
    print(f" ffmpeg: {FFMPEG_DIR or 'NOT FOUND'}")
    print(f" deno:   {DENO_DIR or 'NOT FOUND (downloads may be throttled)'}")
    print("=" * 60)
    app.run(host=host, port=port, debug=False, threaded=True)
