#!/usr/bin/env python3
"""KirraEncode — safe x265 encoding queue for KirraNAS.

Originals are never modified or deleted: encoded copies land in the
output folder you pick, with the same relative names. Python standard
library only; the encoder is ffmpeg (libx265) when present — if ffmpeg
is missing the app says so plainly instead of failing silently.

Concept, idea, product vision and project management — Rasel Mahmud
(founder, KirraSyncAU). Developers: Ashi and Arizrah on his team.
Copyright contact: KirraSyncAU@gmail.com. MIT licence.

Usage: python3 app.py [--port 8765] [--home DIR]
"""
import argparse, html, json, os, shutil, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

VERSION = "0.1.0"
VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi", ".m4v", ".webm", ".mpg",
             ".mpeg", ".ts", ".wmv"}
ROOTS = ["/srv", "/home", "/mnt"]
HOME = Path(os.environ.get("KIRRAENCODE_HOME", ".")).resolve()
JOBS = []
LOCK = threading.Lock()
_seq = [0]


def state_path():
    return HOME / "kirraencode-jobs.json"


def save_jobs():
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        state_path().write_text(json.dumps(JOBS[-50:], indent=2))
    except Exception:
        pass


def load_jobs():
    try:
        data = json.loads(state_path().read_text())
        if isinstance(data, list):
            JOBS[:] = [j for j in data if isinstance(j, dict)]
            for j in JOBS:
                if j.get("status") == "running":
                    j["status"] = "interrupted"
            _seq[0] = max([int(j.get("id", 0)) for j in JOBS] + [0])
    except Exception:
        pass


def safe_dir(raw):
    """A directory under the NAS roots (pools/homes/mounts) or None."""
    try:
        p = Path(unquote(str(raw or ""))).resolve()
    except Exception:
        return None
    if not p.is_dir():
        return None
    if any(str(p) == r or str(p).startswith(r + "/") for r in ROOTS):
        return p
    return None


def list_dirs(raw):
    base = safe_dir(raw) if raw else None
    out = []
    starts = [base] if base else [Path(r) for r in ROOTS if Path(r).is_dir()]
    for s in starts:
        try:
            for child in sorted(s.iterdir(), key=lambda x: x.name.lower()):
                if child.is_dir() and not child.name.startswith("."):
                    out.append({"name": child.name, "path": str(child)})
        except Exception:
            pass
    return {"path": str(base) if base else "", "dirs": out[:200]}


def find_videos(src):
    return sorted(p for p in src.rglob("*")
                  if p.is_file() and p.suffix.lower() in VIDEO_EXT
                  and ".kirraencode" not in p.parts)


def run_job(job):
    src, dst = Path(job["source"]), Path(job["output"])
    job["status"] = "running"
    job["started"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_jobs()
    if not shutil.which("ffmpeg"):
        job["status"] = "failed"
        job["error"] = ("ffmpeg is not installed on this machine — "
                        "reinstall KirraEncode (Docker or native) so the "
                        "encoder is included, then Retry.")
        save_jobs()
        return
    videos = find_videos(src)
    job["total"] = len(videos)
    done = skipped = failed = 0
    for i, video in enumerate(videos):
        rel = video.relative_to(src)
        out = dst / rel.with_suffix(".mkv")
        job["current"] = str(rel)
        job["done"] = done + skipped + failed
        save_jobs()
        if out.exists() and out.stat().st_size > 0:
            skipped += 1
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".part.mkv")
        cmd = ["ffmpeg", "-y", "-i", str(video),
               "-c:v", "libx265", "-crf", str(job["crf"]),
               "-preset", job["preset"], "-c:a", "copy",
               "-c:s", "copy", str(tmp)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
            tmp.replace(out)
            done += 1
        else:
            tmp.unlink(missing_ok=True)
            failed += 1
            job["error"] = (r.stderr or "ffmpeg failed").strip()[-300:]
    job.update({"done": done + skipped + failed, "encoded": done,
                "skipped": skipped, "failed": failed, "current": "",
                "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
                "status": "failed" if failed and not done else "done"})
    save_jobs()


PAGE = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>KirraEncode</title><style>
body{font-family:system-ui;background:#17102b;color:#f3efff;margin:0;padding:24px}
.card{background:#241a45;border-radius:16px;padding:20px;max-width:860px;margin:0 auto 16px}
button{background:#e8b64c;color:#241a45;border:0;border-radius:10px;padding:10px 16px;font-weight:700;cursor:pointer}
select,input{background:#17102b;color:#f3efff;border:1px solid #7c5cff;border-radius:8px;padding:9px}
.muted{color:#cbbcff}.bar{height:10px;background:#17102b;border-radius:99px;overflow:hidden}
.bar div{height:10px;background:#e8b64c}</style></head><body>
<div class=card><h1>🎬 KirraEncode</h1>
<p><a href="#help" title="Help → About" style="font-size:12px;color:#e8b64c">KirraEncode 0.1.0</a> · <a href="#help" style="color:#e8b64c">❓ Help</a></p>
<p class=muted>Safe x265 encoding — originals untouched, encoded copies
go to the output folder. No subscription.</p>
<p id=health class=muted>Checking encoder…</p>
<label>Source folder<br><select id=source size=6 style="width:100%"></select></label>
<p><button onclick="browse('source')">Browse source…</button>
<span id=sourcePath class=muted></span></p>
<label>Output folder<br><select id=output size=6 style="width:100%"></select></label>
<p><button onclick="browse('output')">Browse output…</button>
<span id=outputPath class=muted></span></p>
<p>Quality (CRF, lower = better) <input id=crf type=number value=24 min=16 max=36>
Preset <select id=preset><option>medium</option><option>fast</option>
<option>slow</option><option>veryfast</option></select></p>
<button onclick="start()">▶ Start encoding</button> <span id=msg></span></div>
<div class=card><h2>Jobs</h2><div id=jobs class=muted>Loading…</div></div>
<div class=card id=help><h2>❓ Help</h2>
<p>Pick a source and output folder, then Start encoding. Originals are never
modified; encoded copies land in the output folder. Stuck? Help → ⭐ About →
Copy system info, then Report an issue (no passwords or tokens).</p>
<h3 id=about>⭐ About KirraEncode</h3>
<p>Version <b>0.1.0</b> · Build 0.1.0 · Open source, no limitations, no subscription.
Embedded in KirraNAS; standalone repo below.</p>
<p>Concept, idea and project management — <b>Rasel Mahmud</b> (founder). Developers: <b>Ashi and Arizrah</b> on his team.</p><p>🌐 Repository: <a href="https://github.com/KirraSyncAU/kirraencode" target=_blank rel=noopener>github.com/KirraSyncAU/kirraencode</a> · Organisation: <a href="https://github.com/KirraSyncAU" target=_blank rel=noopener>github.com/KirraSyncAU</a><br>⬇️ <a href="https://github.com/KirraSyncAU/kirraencode/releases" target=_blank rel=noopener>Releases / updates</a> · 📜 <a href="https://github.com/KirraSyncAU/kirraencode/blob/main/CHANGELOG.md" target=_blank rel=noopener>Changelog</a> · 🐛 <a href="https://github.com/KirraSyncAU/kirraencode/issues" target=_blank rel=noopener>Report an issue</a></p>
<p>MIT licence. Copyright contact: KirraSyncAU@gmail.com.</p>
<p><button onclick="copySysInfo(this)">📋 Copy system info</button>
<span class=muted>For issue reports — version + browser only, no passwords or tokens.</span></p></div>
<footer style="text-align:center;padding:14px"><a href="#about" title="Help → About" style="color:#e8b64c">KirraEncode 0.1.0 · KirraSyncAU</a></footer>
<script>
function copySysInfo(btn){const t=['App: KirraEncode','Version: '+'0.1.0','Build: '+'0.1.0','Browser: '+navigator.userAgent,'Language: '+navigator.language,'Platform: '+(navigator.platform||'')].join('\n');(navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).then(()=>{if(btn)btn.textContent='✓ Copied — no passwords or tokens'}).catch(()=>{const p=document.createElement('pre');p.textContent=t;if(btn)btn.after(p)})}
let picked={source:'',output:''};
async function browse(which,path){
 const r=await fetch('/api/dirs'+(path?'?path='+encodeURIComponent(path):''));
 const d=await r.json();const sel=document.getElementById(which);
 sel.innerHTML=d.dirs.map(x=>`<option value="${x.path}">${x.path}</option>`).join('');
 sel.ondblclick=()=>browse(which,sel.value);
 sel.onchange=()=>{picked[which]=sel.value;
  document.getElementById(which+'Path').textContent=sel.value;};}
async function start(){
 const r=await fetch('/api/jobs',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({source:picked.source,output:picked.output,
   crf:+document.getElementById('crf').value,
   preset:document.getElementById('preset').value})});
 const d=await r.json();
 document.getElementById('msg').textContent=d.ok?'Started ✓':(d.error||'Failed');
 refresh();}
async function refresh(){
 const h=await (await fetch('/api/status')).json();
 document.getElementById('health').textContent=h.ffmpeg?
  '✅ ffmpeg encoder ready':'⚠️ ffmpeg not installed — reinstall KirraEncode';
 const d=await (await fetch('/api/jobs')).json();
 document.getElementById('jobs').innerHTML=d.jobs.length?d.jobs.map(j=>{
  const pct=j.total?Math.round(100*(j.done||0)/j.total):0;
  return `<p><b>${j.status}</b> ${j.source} → ${j.output}<br>
  <span class=muted>${j.done||0}/${j.total||0} files · encoded ${j.encoded||0}
  · skipped ${j.skipped||0} · failed ${j.failed||0} ${j.current||''}
  ${j.error?'· '+j.error:''}</span></p><div class=bar><div style="width:${pct}%"></div></div>`;}).join('')
  :'No jobs yet — pick folders above and Start.';}
browse('source');browse('output');refresh();setInterval(refresh,4000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path in ("/health", "/api/status"):
            self.send_json({"ok": True, "app": "KirraEncode",
                            "version": VERSION,
                            "ffmpeg": bool(shutil.which("ffmpeg"))})
        elif u.path == "/api/dirs":
            self.send_json(list_dirs(parse_qs(u.query).get("path", [""])[0]))
        elif u.path == "/api/jobs":
            with LOCK:
                self.send_json({"jobs": list(reversed(JOBS))})
        else:
            self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        if urlparse(self.path).path != "/api/jobs":
            return self.send_json({"error": "not found"}, 404)
        try:
            data = json.loads(self.rfile.read(
                int(self.headers.get("Content-Length") or 0)) or b"{}")
        except Exception:
            data = {}
        src, dst = safe_dir(data.get("source")), safe_dir(data.get("output"))
        if not src:
            return self.send_json(
                {"ok": False, "error": "Pick a source folder first "
                 "(browse pools, homes or mounts)."}, 400)
        if not dst:
            return self.send_json(
                {"ok": False, "error": "Pick an output folder first."}, 400)
        if src == dst or str(dst).startswith(str(src) + "/"):
            return self.send_json(
                {"ok": False, "error": "Output must be outside the source "
                 "folder so originals stay untouched."}, 400)
        preset = data.get("preset") if data.get("preset") in (
            "veryfast", "fast", "medium", "slow") else "medium"
        try:
            crf = min(36, max(16, int(data.get("crf", 24))))
        except Exception:
            crf = 24
        with LOCK:
            _seq[0] += 1
            job = {"id": _seq[0], "source": str(src), "output": str(dst),
                   "crf": crf, "preset": preset, "status": "queued",
                   "total": 0, "done": 0, "encoded": 0, "skipped": 0,
                   "failed": 0, "current": "", "error": ""}
            JOBS.append(job)
            save_jobs()
        threading.Thread(target=run_job, args=(job,), daemon=True).start()
        self.send_json({"ok": True, "job": job})


def main():
    global HOME
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--home", default=os.environ.get("KIRRAENCODE_HOME", "."))
    a = ap.parse_args()
    HOME = Path(a.home).resolve()
    HOME.mkdir(parents=True, exist_ok=True)
    load_jobs()
    print(f"KirraEncode {VERSION} on http://0.0.0.0:{a.port}/", flush=True)
    ThreadingHTTPServer(("0.0.0.0", a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
