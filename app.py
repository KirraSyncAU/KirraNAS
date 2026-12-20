#!/usr/bin/env python3
"""KirraNAS v1 — NAS dashboard + app store on Debian. Python stdlib only.

Overview/storage/shares/users management (config-recorded, snippets for admin
to apply) and a Docker Compose app store. We do not recreate Immich,
Jellyfin, Nextcloud or OnlyOffice — KirraNAS installs and manages them.
"""
import argparse, html, json, os, shutil, socket, subprocess, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state.json"
APPS_DIR = ROOT / "apps"
DEMO = False

CATALOG = [
    {"id": "immich", "name": "Immich", "port": 2283, "desc": "Self-hosted photo and video backup with timeline, search and sharing.",
     "compose": "services:\n  immich-server:\n    image: ghcr.io/immich-app/immich-server:release\n    ports: [\"2283:2283\"]\n    volumes: [\"./library:/usr/src/app/upload\"]\n    restart: unless-stopped\n"},
    {"id": "jellyfin", "name": "Jellyfin", "port": 8096, "desc": "Free media server for movies, TV and music on every device.",
     "compose": "services:\n  jellyfin:\n    image: jellyfin/jellyfin:latest\n    ports: [\"8096:8096\"]\n    volumes: [\"./config:/config\", \"./media:/media\"]\n    restart: unless-stopped\n"},
    {"id": "nextcloud", "name": "Nextcloud", "port": 8080, "desc": "Files, sync, sharing and collaboration — your own cloud.",
     "compose": "services:\n  nextcloud:\n    image: nextcloud:latest\n    ports: [\"8080:80\"]\n    volumes: [\"./data:/var/www/html\"]\n    restart: unless-stopped\n"},
    {"id": "onlyoffice", "name": "OnlyOffice", "port": 8082, "desc": "Document editor for Word, Excel and PowerPoint files in the browser.",
     "compose": "services:\n  onlyoffice:\n    image: onlyoffice/documentserver:latest\n    ports: [\"8082:80\"]\n    volumes: [\"./data:/var/www/onlyoffice/Data\"]\n    restart: unless-stopped\n"},
    {"id": "kirraencode", "name": "KirraEncode", "port": 8765, "desc": "Safe multi-box x265 video encoding — originals untouched.",
     "compose": "services:\n  kirraencode:\n    image: python:3.12-alpine\n    command: python3 app.py\n    ports: [\"8765:8765\"]\n    restart: unless-stopped\n"},
    {"id": "kirrabackup", "name": "KirraBackup", "port": 8766, "desc": "Scheduled rclone backup for folders and Immich, with restore.",
     "compose": "services:\n  kirrabackup:\n    image: python:3.12-alpine\n    command: python3 app.py\n    ports: [\"8766:8766\"]\n    restart: unless-stopped\n"},
    {"id": "kirrawatch", "name": "KirraWatch", "port": 8767, "desc": "Firewall log dashboard for UDM, Sophos and generic syslog.",
     "compose": "services:\n  kirrawatch:\n    image: python:3.12-alpine\n    command: python3 app.py\n    ports: [\"8767:8767\", \"5514:5514/udp\", \"5514:5514/tcp\"]\n    restart: unless-stopped\n"},
]

def load_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return default

def save_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2))

def config():
    if DEMO:
        return {"volumes": [{"name": "System", "path": "/"}, {"name": "Data (demo)", "path": "/tmp"}],
                "shares": [{"name": "Photos", "path": "/srv/photos", "protocol": "smb", "readonly": False},
                           {"name": "Media", "path": "/srv/media", "protocol": "nfs", "readonly": True}],
                "users": [{"name": "admin", "role": "admin"}, {"name": "family", "role": "user"}]}
    return load_json(CONFIG_PATH, {"volumes": [{"name": "System", "path": "/"}], "shares": [], "users": []})

def state():
    if DEMO:
        return {"apps": {"immich": {"installed": True, "running": True}, "jellyfin": {"installed": True, "running": False}}}
    return load_json(STATE_PATH, {"apps": {}})

def save_state(s):
    if not DEMO:
        save_json(STATE_PATH, s)

def overview():
    cpu = None
    try:
        load = os.getloadavg()[0]
        cpu = round(load / (os.cpu_count() or 1) * 100, 1)
    except Exception:
        pass
    mem_total = mem_avail = None
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"): mem_total = int(line.split()[1]) * 1024
            if line.startswith("MemAvailable:"): mem_avail = int(line.split()[1]) * 1024
    except Exception:
        pass
    uptime = None
    try:
        uptime = float(Path("/proc/uptime").read_text().split()[0])
    except Exception:
        pass
    vols = []
    for v in config().get("volumes", []):
        try:
            u = shutil.disk_usage(v["path"])
            vols.append({"name": v["name"], "path": v["path"], "total": u.total, "used": u.used, "free": u.free,
                         "pct": round(u.used / u.total * 100, 1) if u.total else 0})
        except Exception:
            vols.append({"name": v["name"], "path": v["path"], "error": "unavailable"})
    return {"hostname": socket.gethostname(), "cpu_pct": cpu, "cores": os.cpu_count(),
            "mem_total": mem_total, "mem_used": (mem_total - mem_avail) if mem_total and mem_avail else None,
            "uptime_s": uptime, "volumes": vols,
            "docker": bool(shutil.which("docker")), "demo": DEMO}

def fmt_bytes(n):
    if n is None: return "—"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024: return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"

def smb_snippet(share):
    return (f"[{share['name']}]\n   path = {share['path']}\n   browseable = yes\n"
            f"   read only = {'yes' if share.get('readonly') else 'no'}\n   guest ok = no\n")

def nfs_snippet(share):
    mode = "ro" if share.get("readonly") else "rw"
    return f"{share['path']} 192.168.0.0/16({mode},sync,no_subtree_check)\n"

def install_app(app_id, apps_dir=None):
    app = next((a for a in CATALOG if a["id"] == app_id), None)
    if not app:
        return {"ok": False, "error": "unknown app"}
    base = Path(apps_dir) if apps_dir else APPS_DIR
    folder = base / app_id
    folder.mkdir(parents=True, exist_ok=True)
    compose = folder / "docker-compose.yml"
    compose.write_text(f"# {app['name']} — installed by KirraNAS\n" + app["compose"])
    s = state(); s.setdefault("apps", {})[app_id] = {"installed": True, "running": False, "compose": str(compose)}
    save_state(s)
    if shutil.which("docker") and not DEMO:
        r = subprocess.run(["docker", "compose", "-f", str(compose), "up", "-d"],
                           capture_output=True, text=True, timeout=300)
        if r.returncode == 0:
            s["apps"][app_id]["running"] = True; save_state(s)
            return {"ok": True, "message": f"{app['name']} installed and started on port {app['port']}."}
        return {"ok": True, "message": f"Compose written to {compose}; docker compose failed: {r.stderr.strip()[:200]}"}
    return {"ok": True, "message": f"Compose written to {compose}. Docker not available here — run: docker compose -f {compose} up -d"}

def app_action(app_id, action):
    app = next((a for a in CATALOG if a["id"] == app_id), None)
    if not app:
        return {"ok": False, "error": "unknown app"}
    s = state(); rec = s.setdefault("apps", {}).setdefault(app_id, {})
    compose = APPS_DIR / app_id / "docker-compose.yml"
    if shutil.which("docker") and compose.exists() and not DEMO:
        cmd = ["docker", "compose", "-f", str(compose), "up", "-d"] if action == "start" else \
              ["docker", "compose", "-f", str(compose), "stop"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        rec["running"] = (action == "start" and r.returncode == 0)
        save_state(s)
        return {"ok": r.returncode == 0, "message": f"{app['name']} {action}: {'ok' if r.returncode == 0 else r.stderr.strip()[:200]}"}
    rec["running"] = (action == "start")
    save_state(s)
    return {"ok": True, "message": f"{app['name']} marked {action}ed (demo/no-docker mode). Command: docker compose -f {compose} {'up -d' if action=='start' else 'stop'}"}

def add_share(form):
    cfg = config()
    share = {"name": form.get("name", [""])[0].strip(), "path": form.get("path", [""])[0].strip(),
             "protocol": form.get("protocol", ["smb"])[0], "readonly": form.get("readonly", [""])[0] == "on"}
    if not share["name"] or not share["path"]:
        return {"ok": False, "error": "name and path required"}
    cfg.setdefault("shares", []).append(share)
    if not DEMO: save_json(CONFIG_PATH, cfg)
    snippet = smb_snippet(share) if share["protocol"] == "smb" else nfs_snippet(share)
    where = "/etc/samba/smb.conf then: sudo systemctl restart smbd" if share["protocol"] == "smb" \
        else "/etc/exports then: sudo exportfs -ra"
    return {"ok": True, "message": f"Share recorded. Admin: add this to {where}\n\n{snippet}"}

def add_user(form):
    cfg = config()
    user = {"name": form.get("name", [""])[0].strip(), "role": form.get("role", ["user"])[0]}
    if not user["name"]:
        return {"ok": False, "error": "name required"}
    cfg.setdefault("users", []).append(user)
    if not DEMO: save_json(CONFIG_PATH, cfg)
    return {"ok": True, "message": f"User '{user['name']}' recorded ({user['role']}). Admin: create the system account with: sudo adduser {user['name']}"}

def page():
    ov = overview(); cfg = config(); st = state().get("apps", {})
    e = html.escape
    vols = "".join(f"<tr><td>{e(v['name'])}</td><td>{e(v['path'])}</td><td>{fmt_bytes(v.get('used'))} / {fmt_bytes(v.get('total'))}</td>"
                   f"<td><div class=bar><div style='width:{v.get('pct',0)}%'></div></div>{v.get('pct','—')}%</td></tr>" for v in ov["volumes"])
    shares = "".join(f"<tr><td>{e(s['name'])}</td><td>{e(s['path'])}</td><td>{e(s['protocol'].upper())}</td><td>{'read-only' if s.get('readonly') else 'read/write'}</td></tr>"
                     for s in cfg.get("shares", [])) or "<tr><td colspan=4>No shares yet</td></tr>"
    users = "".join(f"<tr><td>{e(u['name'])}</td><td>{e(u.get('role','user'))}</td></tr>" for u in cfg.get("users", [])) or "<tr><td colspan=2>No users yet</td></tr>"
    apps = ""
    for a in CATALOG:
        rec = st.get(a["id"], {})
        status = "Running" if rec.get("running") else ("Installed" if rec.get("installed") else "Not installed")
        if rec.get("installed"):
            btn = (f"<button onclick=\"act('{a['id']}','stop')\">Stop</button>" if rec.get("running")
                   else f"<button onclick=\"act('{a['id']}','start')\">Start</button>")
        else:
            btn = f"<button onclick=\"act('{a['id']}','install')\">Install</button>"
        apps += (f"<div class=card><h3>{e(a['name'])}</h3><p>{e(a['desc'])}</p>"
                 f"<p class=muted>Port {a['port']} · {status}</p>{btn}</div>")
    return f"""<!doctype html><html><head><meta charset=utf-8><title>KirraNAS</title>
<link rel=icon href=/icon.webp><style>
body{{font-family:system-ui;background:#17102b;color:#f3efff;margin:0;padding:24px}}
h1{{display:flex;gap:12px;align-items:center}} h1 img{{width:52px;height:52px;border-radius:12px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:14px}}
.card{{background:#241a45;border:1px solid #3d2d73;border-radius:14px;padding:16px}}
table{{width:100%;border-collapse:collapse}} td,th{{padding:8px;border-bottom:1px solid #3d2d73;text-align:left}}
.bar{{background:#3d2d73;border-radius:6px;height:10px;min-width:120px}} .bar div{{background:#e8b64c;height:10px;border-radius:6px}}
button{{background:#e8b64c;color:#241a45;border:0;border-radius:8px;padding:8px 14px;font-weight:600;cursor:pointer}}
input,select{{padding:8px;border-radius:8px;border:1px solid #3d2d73;background:#17102b;color:#f3efff}}
.muted{{color:#b9aede}} section{{margin:28px 0}} pre{{white-space:pre-wrap;background:#100a20;padding:12px;border-radius:10px}}
</style></head><body>
<h1><img src=/icon.webp>KirraNAS</h1>
<p class=muted>{e(ov['hostname'])} · LAN-only dashboard{' · DEMO' if DEMO else ''} · Docker {'available' if ov['docker'] else 'not found'}</p>
<section><h2>Overview</h2><div class=grid>
<div class=card><h3>CPU</h3><p>{ov['cpu_pct'] if ov['cpu_pct'] is not None else '—'}% load · {ov['cores']} cores</p></div>
<div class=card><h3>Memory</h3><p>{fmt_bytes(ov['mem_used'])} / {fmt_bytes(ov['mem_total'])}</p></div>
<div class=card><h3>Uptime</h3><p>{int(ov['uptime_s']//3600) if ov['uptime_s'] else '—'} hours</p></div>
</div></section>
<section><h2>Storage</h2><table><tr><th>Volume</th><th>Path</th><th>Used</th><th></th></tr>{vols}</table></section>
<section><h2>Shares</h2><table><tr><th>Name</th><th>Path</th><th>Protocol</th><th>Access</th></tr>{shares}</table>
<form id=shareForm><input name=name placeholder="Share name" required> <input name=path placeholder="/srv/photos" required>
<select name=protocol><option value=smb>SMB</option><option value=nfs>NFS</option></select>
<label><input type=checkbox name=readonly> read-only</label> <button>Add share</button></form>
<p class=muted>Adding a share records it here and generates the config snippet for the admin to apply — nothing is changed on the system automatically.</p></section>
<section><h2>Users</h2><table><tr><th>Name</th><th>Role</th></tr>{users}</table>
<form id=userForm><input name=name placeholder="Username" required>
<select name=role><option>user</option><option>admin</option></select> <button>Add user</button></form></section>
<section><h2>App Store</h2><div class=grid>{apps}</div>
<p class=muted>Install writes a docker-compose.yml under apps/&lt;name&gt;/ and starts it if Docker is available.</p></section>
<pre id=out></pre>
<script>
async function post(url, data) {{
  const r = await fetch(url, {{method:'POST', headers:{{'X-KirraNAS':'1','Content-Type':'application/x-www-form-urlencoded'}},
    body:new URLSearchParams(data)}});
  const j = await r.json(); document.getElementById('out').textContent = j.message || j.error || JSON.stringify(j);
  if (j.ok) setTimeout(()=>location.reload(), 1500);
}}
function act(id, action) {{ if (confirm(action + ' ' + id + '?')) post('/api/apps/' + id + '/' + action, {{}}); }}
document.getElementById('shareForm').onsubmit = e => {{ e.preventDefault(); post('/api/shares', Object.fromEntries(new FormData(e.target))); }};
document.getElementById('userForm').onsubmit = e => {{ e.preventDefault(); post('/api/users', Object.fromEntries(new FormData(e.target))); }};
</script></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            body = page().encode()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        elif path == "/icon.webp":
            icon = ROOT / "assets" / "icon.webp"
            if icon.exists():
                body = icon.read_bytes()
                self.send_response(200); self.send_header("Content-Type", "image/webp")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            else:
                self.send_json({"error": "no icon"}, 404)
        elif path == "/api/overview":
            self.send_json(overview())
        elif path == "/api/apps":
            st = state().get("apps", {})
            self.send_json([{**{k: a[k] for k in ("id", "name", "port", "desc")}, **st.get(a["id"], {"installed": False, "running": False})}
                            for a in CATALOG])
        else:
            self.send_json({"error": "not found"}, 404)
    def do_POST(self):
        if self.headers.get("X-KirraNAS") != "1":
            return self.send_json({"ok": False, "error": "cross-site POST blocked"}, 403)
        length = int(self.headers.get("Content-Length", 0))
        form = parse_qs(self.rfile.read(length).decode()) if length else {}
        path = urlparse(self.path).path
        parts = [p for p in path.split("/") if p]
        if parts[:2] == ["api", "apps"] and len(parts) == 4:
            app_id, action = parts[2], parts[3]
            if action == "install": return self.send_json(install_app(app_id))
            if action in ("start", "stop"): return self.send_json(app_action(app_id, action))
        if path == "/api/shares": return self.send_json(add_share({k: v for k, v in form.items()}))
        if path == "/api/users": return self.send_json(add_user(form))
        return self.send_json({"ok": False, "error": "not found"}, 404)

def main():
    global DEMO
    ap = argparse.ArgumentParser(description="KirraNAS dashboard")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--port", type=int, default=8768)
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()
    DEMO = args.demo
    print(f"KirraNAS on http://{args.host}:{args.port}/ {'(demo)' if DEMO else ''}")
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()

if __name__ == "__main__":
    main()
