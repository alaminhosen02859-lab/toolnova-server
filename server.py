# pip install flask flask-cors yt-dlp   (MP3-এর জন্য ffmpeg লাগবে)
# চালান: python server.py  | ToolNova-তে দিন: https://আপনার-ঠিকানা/api/video/analyze
import os, glob, shutil, tempfile
from urllib.parse import urlparse, quote
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app, expose_headers=["Content-Length"])
HOSTS = ("facebook.com", "fb.watch", "fb.com", "tiktok.com")

def ok(u):
    h = (urlparse(u).hostname or "").lower()
    return u.startswith("https://") and any(h == x or h.endswith("." + x) for x in HOSTS)

@app.post("/api/video/analyze")
def analyze():
    u = (request.get_json(silent=True) or {}).get("url", "")
    if not ok(u):
        return jsonify(error="Unsupported link"), 400
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "noplaylist": True}) as y:
            d = y.extract_info(u, download=False)
    except Exception:
        return jsonify(error="ভিডিওটি পাওয়া যায়নি বা পাবলিক নয়"), 422
    base = request.host_url.rstrip("/").replace("http://", "https://") + "/dl?u=" + quote(u, safe="") + "&f="
    opts = [("HD ডাউনলোড", "hd", "mp4"), ("নরমাল ডাউনলোড", "sd", "mp4"), ("MP3 অডিও ডাউনলোড", "mp3", "mp3")]
    return jsonify(title=d.get("title"), thumbnail=d.get("thumbnail"),
                   formats=[{"quality": q, "ext": e, "url": base + f} for q, f, e in opts])

@app.get("/dl")
def dl():
    u, f = request.args.get("u", ""), request.args.get("f", "sd")
    if not ok(u):
        return "bad link", 400
    tmp = tempfile.mkdtemp()
    o = {"quiet": True, "noplaylist": True, "outtmpl": tmp + "/v.%(ext)s",
         "format": {"hd": "bv*+ba/b", "sd": "b[height<=480]/sd/worst", "mp3": "ba/b"}.get(f, "b"),
         "merge_output_format": "mp4"}
    if f == "mp3":
        o["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]
    try:
        with yt_dlp.YoutubeDL(o) as y:
            y.download([u])
        res = send_file(glob.glob(tmp + "/v.*")[0], as_attachment=True)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        return "download failed", 500
    res.call_on_close(lambda: shutil.rmtree(tmp, ignore_errors=True))
    return res

app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
