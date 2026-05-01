"""
YTGRAB - Backend Server
========================
Requirements:
    pip install yt-dlp flask flask-cors

Run:
    python server.py

Server starts at: http://localhost:5000
"""

import os
import re
import json
import threading
import traceback
from pathlib import Path
from flask import Flask, request, jsonify, Response, stream_with_context
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app)  # Allow frontend to talk to this server

# ── In-memory job tracker ──────────────────────────────────────────────────────
jobs = {}        # job_id -> { status, progress, speed, eta, filename, error }
job_lock = threading.Lock()

def new_job(job_id):
    with job_lock:
        jobs[job_id] = {
            "status":   "pending",
            "progress": 0,
            "speed":    "",
            "eta":      "",
            "filename": "",
            "error":    ""
        }

def update_job(job_id, **kwargs):
    with job_lock:
        if job_id in jobs:
            jobs[job_id].update(kwargs)


# ── yt-dlp progress hook ───────────────────────────────────────────────────────
def make_progress_hook(job_id):
    def hook(d):
        if d["status"] == "downloading":
            pct_str = d.get("_percent_str", "0%").strip().replace("%", "")
            try:
                pct = float(pct_str)
            except ValueError:
                pct = 0
            update_job(job_id,
                status="downloading",
                progress=round(pct, 1),
                speed=d.get("_speed_str", "").strip(),
                eta=d.get("_eta_str", "").strip()
            )
        elif d["status"] == "finished":
            update_job(job_id,
                status="processing",
                progress=99,
                filename=os.path.basename(d.get("filename", ""))
            )
    return hook


# ── Helpers ────────────────────────────────────────────────────────────────────
def safe_filename(name):
    """Remove characters that are invalid in filenames."""
    return re.sub(r'[\\/*?:"<>|]', "", name)

def build_ydl_opts(fmt, quality, output_folder, filename_tmpl, auto_rename,
                   subtitle, sub_fmt, proxy, speed_limit, job_id):
    """Build yt-dlp options dict from user settings."""

    os.makedirs(output_folder, exist_ok=True)

    # Filename template
    outtmpl = os.path.join(output_folder, filename_tmpl + ".%(ext)s")

    # Format selection
    if fmt == "mp3":
        format_sel = "bestaudio/best"
        postprocessors = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
    else:
        # Map quality label to height
        height_map = {"2160p": 2160, "1080p": 1080, "720p": 720, "480p": 480, "360p": 360}
        h = height_map.get(quality, 1080)
        format_sel = f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<={h}]+bestaudio/best[height<={h}]"
        postprocessors = [{"key": "FFmpegVideoConvertor", "preferedformat": "mp4"}]

    opts = {
        "format":           format_sel,
        "outtmpl":          outtmpl,
        "progress_hooks":   [make_progress_hook(job_id)],
        "postprocessors":   postprocessors,
        "quiet":            True,
        "no_warnings":      True,
        "merge_output_format": "mp4" if fmt == "mp4" else None,
    }

    # Auto-rename: yt-dlp uses autonumber/overwrites. We handle it simply:
    if not auto_rename:
        opts["overwrites"] = True
    # (if auto_rename=True, yt-dlp default behaviour keeps existing files safe)

    # Subtitles
    if subtitle:
        opts["writesubtitles"]  = True
        opts["subtitlesformat"] = sub_fmt      # srt or vtt
        opts["subtitleslangs"]  = ["en"]

    # Proxy
    if proxy:
        opts["proxy"] = proxy

    # Speed limit (yt-dlp uses bytes/s; user gives MB/s)
    if speed_limit and speed_limit > 0:
        opts["ratelimit"] = int(speed_limit * 1024 * 1024)

    return opts


def do_download(job_id, url, fmt, quality, output_folder,
                filename_tmpl, auto_rename, subtitle, sub_fmt,
                proxy, speed_limit):
    try:
        update_job(job_id, status="downloading")
        ydl_opts = build_ydl_opts(
            fmt, quality, output_folder, filename_tmpl,
            auto_rename, subtitle, sub_fmt, proxy, speed_limit, job_id
        )
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        update_job(job_id, status="done", progress=100)
    except Exception as e:
        update_job(job_id, status="failed", error=str(e))
        traceback.print_exc()


# ══════════════════════════════════════════════════════════════════════════════
#  ROUTES
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/info", methods=["GET"])
def get_info():
    """
    Fetch real video metadata (title, duration, thumbnail, available qualities).
    Query param: url
    """
    url = request.args.get("url", "").strip()
    if not url:
        return jsonify({"error": "No URL provided"}), 400

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)

        # Collect available video heights
        formats = info.get("formats", [])
        heights = set()
        for f in formats:
            h = f.get("height")
            if h and f.get("vcodec") not in (None, "none"):
                heights.add(h)

        quality_labels = []
        for label, h in [("4K (2160p)", 2160), ("1080p", 1080), ("720p", 720), ("480p", 480), ("360p", 360)]:
            if any(fh >= h for fh in heights):
                quality_labels.append({"label": label, "value": f"{h}p"})

        # Duration formatting
        dur = info.get("duration", 0) or 0
        mins, secs = divmod(int(dur), 60)
        hrs, mins = divmod(mins, 60)
        duration_str = f"{hrs}:{mins:02d}:{secs:02d}" if hrs else f"{mins}:{secs:02d}"

        return jsonify({
            "title":      info.get("title", "Unknown Title"),
            "duration":   duration_str,
            "thumbnail":  info.get("thumbnail", ""),
            "uploader":   info.get("uploader", ""),
            "view_count": f"{info.get('view_count', 0):,}",
            "qualities":  quality_labels,
            "is_playlist": "entries" in info,
            "playlist_count": len(list(info.get("entries", []))) if "entries" in info else 1,
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/download", methods=["POST"])
def start_download():
    """
    Start a download job. Returns a job_id immediately.
    Body JSON: { url, format, quality, output_folder, filename_template,
                 auto_rename, subtitle, sub_format, proxy, speed_limit }
    """
    data = request.json or {}
    url             = data.get("url", "").strip()
    fmt             = data.get("format", "mp4")          # mp4 | mp3
    quality         = data.get("quality", "1080p")
    output_folder   = data.get("output_folder", str(Path.home() / "Downloads" / "YTGrab"))
    filename_tmpl   = safe_filename(data.get("filename_template", "%(title)s"))
    auto_rename     = data.get("auto_rename", True)
    subtitle        = data.get("subtitle", False)
    sub_fmt         = data.get("sub_format", "srt")
    proxy           = data.get("proxy", "")
    speed_limit     = float(data.get("speed_limit", 0) or 0)   # MB/s, 0 = unlimited

    if not url:
        return jsonify({"error": "No URL provided"}), 400

    import uuid
    job_id = str(uuid.uuid4())[:8]
    new_job(job_id)

    t = threading.Thread(
        target=do_download,
        args=(job_id, url, fmt, quality, output_folder,
              filename_tmpl, auto_rename, subtitle, sub_fmt, proxy, speed_limit),
        daemon=True
    )
    t.start()

    return jsonify({"job_id": job_id})


@app.route("/progress/<job_id>", methods=["GET"])
def get_progress(job_id):
    """Poll progress for a given job_id."""
    with job_lock:
        job = jobs.get(job_id)
    if not job:
        return jsonify({"error": "Job not found"}), 404
    return jsonify(job)


@app.route("/batch", methods=["POST"])
def start_batch():
    """
    Start multiple downloads at once.
    Body JSON: { urls: [...], ...same options as /download... }
    Returns: { jobs: [ {url, job_id}, ... ] }
    """
    data = request.json or {}
    urls = data.get("urls", [])
    if not urls:
        return jsonify({"error": "No URLs provided"}), 400

    import uuid
    result = []
    for url in urls:
        if not url.strip():
            continue
        job_id = str(uuid.uuid4())[:8]
        new_job(job_id)
        t = threading.Thread(
            target=do_download,
            args=(job_id, url.strip(),
                  data.get("format", "mp4"),
                  data.get("quality", "1080p"),
                  data.get("output_folder", str(Path.home() / "Downloads" / "YTGrab")),
                  safe_filename(data.get("filename_template", "%(title)s")),
                  data.get("auto_rename", True),
                  data.get("subtitle", False),
                  data.get("sub_format", "srt"),
                  data.get("proxy", ""),
                  float(data.get("speed_limit", 0) or 0)),
            daemon=True
        )
        t.start()
        result.append({"url": url, "job_id": job_id})

    return jsonify({"jobs": result})


@app.route("/ping", methods=["GET"])
def ping():
    return jsonify({"status": "ok", "message": "YTGRAB server running"})


# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 50)
    print("  YTGRAB Backend Server")
    print("  http://localhost:5000")
    print("=" * 50)
    print("  Make sure ffmpeg is installed:")
    print("  Windows : choco install ffmpeg")
    print("  Mac     : brew install ffmpeg")
    print("  Linux   : sudo apt install ffmpeg")
    print("=" * 50)
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
