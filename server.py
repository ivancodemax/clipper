"""Serbina Clipper - local app. Run:  python server.py   then open http://localhost:8765
Reads the original footage only; writes plans.json and output/."""
import json, os, re, sys, threading, traceback, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, unquote

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import render  # noqa: E402

PORT = 8765
PLANS = os.path.join(ROOT, "plans.json")
jobs = {}            # clip id -> {"state", "msg", "frac", "result"|"error"}
render_lock = threading.Lock()   # one render at a time: 4K decode is CPU-heavy


def load_transcripts():
    out, d = {}, os.path.join(ROOT, "transcripts_v2")
    for c in json.load(open(os.path.join(ROOT, "clips.json"))):
        k = c["file"][:-4]; p = os.path.join(d, k + ".json")
        t = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        out[k] = {"dur": c["dur"], "folder": c["folder"], "created": c["created"],
                  "en": [[s["start"], s["end"], s["text"]] for s in t.get("en", [])],
                  "zh": [[s["start"], s["end"], s["text"]] for s in t.get("zh", [])],
                  "proxy": os.path.exists(os.path.join(ROOT, "proxies", k + ".mp4"))}
    return out


def run_job(plan, burn):
    with render_lock:
        jobs[plan["id"]] = {"state": "running", "msg": "Starting", "frac": 0}
        try:
            res = render.render(plan, burn=burn, progress=lambda m, f: jobs[plan["id"]].update(msg=m, frac=f))
            jobs[plan["id"]] = {"state": "done", "msg": "Done", "frac": 1, "result": res}
        except Exception as e:
            traceback.print_exc()
            jobs[plan["id"]] = {"state": "error", "msg": str(e)[-600:], "frac": 0}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send_json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def send_file(self, path, ctype, download=False):
        if not os.path.isfile(path): return self.send_error(404)
        size = os.path.getsize(path); start, end = 0, size - 1
        rng = self.headers.get("Range")
        m = re.match(r"bytes=(\d*)-(\d*)", rng or "")
        if m:
            if m.group(1): start = int(m.group(1))
            if m.group(2): end = min(int(m.group(2)), size - 1)
            elif not m.group(1): start = size - int(m.group(2) or 0)
            self.send_response(206); self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype); self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if download: self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(path)}"')
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start); left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk: break
                    self.wfile.write(chunk); left -= len(chunk)
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                pass

    def safe(self, base, rel):
        p = os.path.realpath(os.path.join(base, rel))
        return p if p.startswith(os.path.realpath(base) + os.sep) else None

    def do_GET(self):
        u = urlparse(self.path); p = unquote(u.path)
        if p in ("/", "/index.html"):
            return self.send_file(os.path.join(ROOT, "app.html"), "text/html; charset=utf-8")
        if p == "/api/state":
            return self.send_json({"plans": json.load(open(PLANS, encoding="utf-8")), "sources": load_transcripts(), "jobs": jobs})
        if p == "/api/jobs":
            return self.send_json(jobs)
        if p.startswith("/proxy/"):
            f = self.safe(os.path.join(ROOT, "proxies"), p[len("/proxy/"):])
            return self.send_file(f, "video/mp4") if f else self.send_error(404)
        if p.startswith("/out/"):
            f = self.safe(os.path.join(ROOT, "output"), p[len("/out/"):])
            if not f: return self.send_error(404)
            ctype = "video/mp4" if f.endswith(".mp4") else "text/plain; charset=utf-8"
            return self.send_file(f, ctype, download="dl=1" in (u.query or ""))
        self.send_error(404)

    def do_POST(self):
        p = urlparse(self.path).path
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if p == "/api/plans":
            tmp = PLANS + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f: json.dump(body, f, ensure_ascii=False, indent=2)
            os.replace(tmp, PLANS)
            return self.send_json({"ok": True})
        if p == "/api/render":
            plan = body["plan"]
            if jobs.get(plan["id"], {}).get("state") in ("running", "queued"):
                return self.send_json({"ok": False, "error": "already rendering"}, 409)
            jobs[plan["id"]] = {"state": "queued", "msg": "Waiting for the previous render", "frac": 0}
            threading.Thread(target=run_job, args=(plan, bool(body.get("burn"))), daemon=True).start()
            return self.send_json({"ok": True})
        if p == "/api/open-output":
            os.startfile(os.path.join(ROOT, "output"))
            return self.send_json({"ok": True})
        self.send_error(404)


def remember_existing_renders():
    """Show clips rendered in earlier sessions as done."""
    out = os.path.join(ROOT, "output")
    for p in json.load(open(PLANS, encoding="utf-8"))["clips"]:
        mp4 = os.path.join(out, p["id"], p["id"] + ".mp4")
        if os.path.exists(mp4):
            files = [f"{p['id']}/{n}" for n in (f"{p['id']}.mp4", f"{p['id']}.srt", f"{p['id']}_captioned.mp4")
                     if os.path.exists(os.path.join(out, p["id"], n))]
            jobs[p["id"]] = {"state": "done", "msg": "Done (earlier session)", "frac": 1,
                             "result": {"files": files, "duration": round(render.timeline(p)[1], 1)}}


if __name__ == "__main__":
    os.makedirs(os.path.join(ROOT, "output"), exist_ok=True)
    remember_existing_renders()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"Serbina Clipper running at http://localhost:{PORT}  (Ctrl+C to stop)", flush=True)
    if "--no-browser" not in sys.argv: webbrowser.open(f"http://localhost:{PORT}")
    srv.serve_forever()
