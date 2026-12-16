# pip install flask flask-cors yt-dlp requests   (MP3-এর জন্য ffmpeg লাগবে)
# চালান: python server.py
import os, glob, shutil, tempfile, time, base64, json, zipfile, io
from urllib.parse import urlparse, quote
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import yt_dlp
import requests

app = Flask(__name__)
CORS(app, expose_headers=["Content-Length"])
HOSTS = ("facebook.com", "fb.watch", "fb.com", "tiktok.com")

# ===== GitHub APK Builder Config =====
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
GITHUB_OWNER = os.environ.get("GITHUB_OWNER", "alaminhosen02859-lab")
GITHUB_REPO  = os.environ.get("GITHUB_REPO", "toolnova-apk-builder")
GITHUB_BRANCH = os.environ.get("GITHUB_BRANCH", "main")
GITHUB_WORKFLOW = "build-apk.yml"


def ok(u):
    h = (urlparse(u).hostname or "").lower()
    return u.startswith("https://") and any(h == x or h.endswith("." + x) for x in HOSTS)


# ===== Download Pro (আগের মতোই) =====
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


# ===== HTML To APK Builder =====
def gh_headers():
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def gh_upload_file(path, content_b64, message):
    url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/{path}"
    r = requests.get(url, headers=gh_headers(), timeout=15)
    sha = r.json().get("sha") if r.status_code == 200 else None
    body = {"message": message, "content": content_b64, "branch": GITHUB_BRANCH}
    if sha:
        body["sha"] = sha
    r = requests.put(url, headers=gh_headers(), json=body, timeout=25)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"upload {path} failed: {r.text}")


def gh_upload_bytes(path, data, message):
    gh_upload_file(path, base64.b64encode(data).decode(), message)


@app.post("/api/apk/build")
def apk_build():
    if not GITHUB_TOKEN:
        return jsonify(ok=False, error="GITHUB_TOKEN সেট করা নেই"), 500

    data = request.get_json(silent=True) or {}
    app_name = (data.get("app_name") or "MyApp").strip()
    url = (data.get("url") or "").strip()
    html = data.get("html") or ""
    zip_b64 = data.get("zip_b64") or ""
    logo_b64 = data.get("logo_b64") or ""
    pkg = (data.get("package_name") or "").strip()

    if not pkg:
        slug = "".join(c for c in app_name.lower() if c.isalnum()) or "app"
        pkg = f"com.toolnova.{slug}"

    if not html and not zip_b64 and not url:
        return jsonify(ok=False, error="HTML, ZIP বা URL দিন"), 400

    if url and not html and not zip_b64:
        html = (
            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{app_name}</title>"
            "<style>html,body{margin:0;height:100%;overflow:hidden}iframe{width:100%;height:100%;border:0}</style>"
            f"</head><body><iframe src='{url}' allowfullscreen></iframe></body></html>"
        )

    try:
        if zip_b64:
            raw = base64.b64decode(zip_b64.split(",")[-1])
            gh_upload_bytes("app-source.zip", raw, "Add app source ZIP")
            # index.html মুছে দিই যাতে পুরনোটা কাজ না করে
        else:
            gh_upload_bytes("index.html", html.encode("utf-8"), "Add index.html")

        if logo_b64:
            try:
                raw = base64.b64decode(logo_b64.split(",")[-1])
                gh_upload_bytes("icon.png", raw, "Add app icon")
            except Exception:
                pass

        gh_upload_file("app.json",
                       base64.b64encode(json.dumps({"app_name": app_name, "package_name": pkg},
                                                   ensure_ascii=False).encode("utf-8")).decode(),
                       "Add app metadata")

        r = requests.post(
            f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/actions/workflows/{GITHUB_WORKFLOW}/dispatches",
            headers=gh_headers(),
            json={"ref": GITHUB_BRANCH},
            timeout=20,
        )
        if r.status_code >= 300:
            return jsonify(ok=False, error="workflow trigger failed: " + r.text), 502

        time.sleep(3)
        r = requests.get(
            f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/actions/workflows/{GITHUB_WORKFLOW}/runs",
            headers=gh_headers(), params={"per_page": 1}, timeout=20,
        )
        runs = r.json().get("workflow_runs", [])
        run_id = runs[0]["id"] if runs else None

        return jsonify(ok=True, run_id=run_id, message="বিল্ড শুরু হয়েছে")
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 500


@app.get("/api/apk/status/<int:run_id>")
def apk_status(run_id):
    if not GITHUB_TOKEN:
        return jsonify(ok=False, error="GITHUB_TOKEN সেট করা নেই"), 500
    try:
        r = requests.get(
            f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/actions/runs/{run_id}",
            headers=gh_headers(), timeout=20,
        )
        if r.status_code != 200:
            return jsonify(ok=False, error="run not found"), 404
        run = r.json()
        status = run.get("status")
        conclusion = run.get("conclusion")

        if status == "completed":
            if conclusion != "success":
                return jsonify(ok=False, status=status, conclusion=conclusion,
                               error="বিল্ড ব্যর্থ হয়েছে"), 200
            a = requests.get(
                f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/actions/runs/{run_id}/artifacts",
                headers=gh_headers(), timeout=20,
            )
            arts = a.json().get("artifacts", [])
            if not arts:
                return jsonify(ok=False, status=status, error="কোনো আর্টিফ্যাক্ট পাওয়া যায়নি"), 200
            art = arts[0]
            return jsonify(
                ok=True, status="completed",
                apk_name="app-debug.apk",
                apk_url=f"{request.host_url.rstrip('/').replace('http://','https://')}/api/apk/download/{art['id']}",
                artifact_id=art["id"],
            )
        return jsonify(ok=True, status=status, conclusion=conclusion)
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 500


@app.get("/api/apk/download/<int:artifact_id>")
def apk_download(artifact_id):
    if not GITHUB_TOKEN:
        return jsonify(ok=False, error="GITHUB_TOKEN সেট করা নেই"), 500
    try:
        r = requests.get(
            f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/actions/artifacts/{artifact_id}/zip",
            headers=gh_headers(), timeout=60, stream=True, allow_redirects=True,
        )
        if r.status_code != 200:
            return jsonify(ok=False, error="ডাউনলোড ব্যর্থ"), 502
        buf = io.BytesIO()
        for chunk in r.iter_content(8192):
            buf.write(chunk)
        buf.seek(0)
        with zipfile.ZipFile(buf) as z:
            apk_names = [n for n in z.namelist() if n.lower().endswith(".apk")]
            if not apk_names:
                return jsonify(ok=False, error="ভেতরে APK নেই"), 502
            apk_data = z.read(apk_names[0])
        return send_file(io.BytesIO(apk_data),
                         mimetype="application/vnd.android.package-archive",
                         as_attachment=True, download_name="app.apk")
    except Exception as e:
        return jsonify(ok=False, error=str(e)), 500


@app.get("/")
def home():
    return jsonify(ok=True, service="ToolNova Server", routes=[
        "/api/video/analyze", "/dl", "/api/apk/build",
        "/api/apk/status/<run_id>", "/api/apk/download/<artifact_id>"
    ])


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
