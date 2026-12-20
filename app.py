#!/usr/bin/env python3
"""KirraNAS v2 — NAS dashboard + app store on Debian. Python stdlib only.

Overview/storage/shares/users management (config-recorded, snippets for admin
to apply) and a Docker Compose app store. We do not recreate Immich,
Jellyfin, Nextcloud or OnlyOffice — KirraNAS installs and manages them.
"""
import argparse, hashlib, hmac, html, json, os, secrets, shutil, socket, subprocess, sys, time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state.json"
APPS_DIR = ROOT / "apps"
DEMO = False

CATALOG_PATH = ROOT / "catalog.json"
_FALLBACK = [{"id": "jellyfin", "name": "Jellyfin", "category": "Media", "port": 8096,
              "container_port": 8096, "image": "jellyfin/jellyfin:latest",
              "description": "Free media server.", "volumes": ["./config:/config", "./media:/media"]}]

def catalog():
    try:
        data = json.loads(CATALOG_PATH.read_text())
        apps = data["apps"] if isinstance(data, dict) else data
        return [a for a in apps if a.get("id") and a.get("name")]
    except Exception:
        return _FALLBACK

CATALOG = catalog()

def compose_for(app):
    """Generate docker-compose.yml text from a catalog entry."""
    lines = ["services:", f"  {app['id']}:", f"    image: {app['image']}"]
    if app.get("command"):
        lines.append(f"    command: {app['command']}")
    ports = [f"{app['port']}:{app.get('container_port', app['port'])}"] + list(app.get("extra_ports", []))
    # de-duplicate while keeping order (e.g. tailscale udp entry)
    seen = set(); ports = [x for x in ports if not (x in seen or seen.add(x))]
    lines.append("    ports:")
    lines += [f'      - "{x}"' for x in ports]
    if app.get("environment"):
        lines.append("    environment:")
        lines += [f'      - "{x}"' for x in app["environment"]]
    if app.get("volumes"):
        lines.append("    volumes:")
        lines += [f'      - "{x}"' for x in app["volumes"]]
    lines.append("    restart: unless-stopped")
    if app.get("builtin"):
        lines.append("    # Kirra built-in app: runs from the KirraNAS bundle, no separate download.")
    if app.get("note"):
        lines.append(f"    # Note: {app['note']}")
    return "\n".join(lines) + "\n"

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
    compose.write_text(f"# {app['name']} — installed by KirraNAS\n" + compose_for(app))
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
    audit("share.add",share["name"]); snippet = smb_snippet(share) if share["protocol"] == "smb" else nfs_snippet(share)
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

# --- v2: auth, audit, bundles, real shares ---
SESSIONS={}
def hash_pw(pw,salt=None):
    salt=salt or secrets.token_hex(16)
    h=hashlib.pbkdf2_hmac("sha256",pw.encode(),bytes.fromhex(salt),200000).hex()
    return {"salt":salt,"hash":h}
def check_pw(pw,rec):
    return hmac.compare_digest(hash_pw(pw,rec["salt"])["hash"],rec["hash"])
def admin_rec():
    return None if DEMO else config().get("admin")
def audit(action,detail=""):
    if DEMO: return
    cfg=config(); cfg.setdefault("audit",[]).append({"t":time.strftime("%Y-%m-%d %H:%M:%S"),"action":action,"detail":detail})
    cfg["audit"]=cfg["audit"][-500:]; save_json(CONFIG_PATH,cfg)
def bundle_compose(bundle_id):
    if bundle_id=="nextcloud-onlyoffice":
        secret=secrets.token_hex(16)
        return f"""services:
  nextcloud:
    image: nextcloud:latest
    ports: ["8080:80"]
    environment: ["NEXTCLOUD_TRUSTED_DOMAINS=*","ONLYOFFICE_URL=http://onlyoffice:80"]
    volumes: ["./nextcloud:/var/www/html"]
    depends_on: [onlyoffice]
    restart: unless-stopped
  onlyoffice:
    image: onlyoffice/documentserver:latest
    ports: ["8082:80"]
    environment: ["JWT_ENABLED=true","JWT_SECRET={secret}"]
    volumes: ["./onlyoffice-data:/var/www/onlyoffice/Data","./onlyoffice-logs:/var/log/onlyoffice"]
    restart: unless-stopped
# Prewired: in Nextcloud install ONLYOFFICE app, server http://onlyoffice:80, secret above.
"""
    if bundle_id=="immich":
        pw=secrets.token_hex(12)
        return f"""services:
  immich-server:
    image: ghcr.io/immich-app/immich-server:release
    ports: ["2283:2283"]
    environment: ["DB_HOSTNAME=immich-db","DB_USERNAME=immich","DB_PASSWORD={pw}","DB_DATABASE_NAME=immich","REDIS_HOSTNAME=immich-redis","UPLOAD_LOCATION=/data"]
    volumes: ["./library:/data"]
    depends_on: [immich-db, immich-redis]
    restart: unless-stopped
  immich-db:
    image: ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0
    environment: ["POSTGRES_USER=immich","POSTGRES_PASSWORD={pw}","POSTGRES_DB=immich"]
    volumes: ["./pgdata:/var/lib/postgresql/data"]
    restart: unless-stopped
  immich-redis:
    image: redis:7-alpine
    restart: unless-stopped
"""
    if bundle_id=="adguard":
        return """services:
  adguard:
    image: adguard/adguardhome:latest
    ports: ["53:53/tcp","53:53/udp","3000:3000","8083:80"]
    volumes: ["./work:/opt/adguardhome/work","./conf:/opt/adguardhome/conf"]
    restart: unless-stopped
"""
    return None
BUNDLES=[{"id":"nextcloud-onlyoffice","name":"Nextcloud + OnlyOffice","port":8080,"description":"Documents bundle, prewired."},
{"id":"immich","name":"Immich Photos","port":2283,"description":"Photos bundle with database + redis."},
{"id":"adguard","name":"AdGuard Home","port":8083,"description":"DNS ad/malware filtering."}]
def install_bundle(bundle_id):
    text=bundle_compose(bundle_id)
    if not text: return {"ok":False,"error":"unknown bundle"}
    folder=APPS_DIR/bundle_id; folder.mkdir(parents=True,exist_ok=True)
    compose=folder/"docker-compose.yml"; compose.write_text(text)
    audit("bundle.install",bundle_id)
    if shutil.which("docker") and not DEMO:
        r=subprocess.run(["docker","compose","-f",str(compose),"up","-d"],capture_output=True,text=True,timeout=600)
        return {"ok":r.returncode==0,"message":f"Bundle {bundle_id} {'started' if r.returncode==0 else 'compose written, docker failed: '+r.stderr.strip()[:300]}"}
    return {"ok":True,"message":f"Bundle compose written to {compose}"}
def apply_smb_shares():
    cfg=config(); shares=[x for x in cfg.get("shares",[]) if x.get("protocol")=="smb"]
    text="# KirraNAS shares\n"+"\n".join(smb_snippet(x) for x in shares)
    try:
        d=Path("/etc/samba/smb.conf.d"); d.mkdir(parents=True,exist_ok=True)
        (d/"kirranas.conf").write_text(text)
        main=Path("/etc/samba/smb.conf")
        if main.exists() and "kirranas.conf" not in main.read_text():
            main.write_text(main.read_text()+"\ninclude = /etc/samba/smb.conf.d/kirranas.conf\n")
        subprocess.run(["smbcontrol","all","reload-config"],capture_output=True,timeout=20)
        return "Samba config written and reload requested."
    except Exception as ex:
        return f"Samba apply needs root/samba: {ex}. Snippet:\n{text}"

# --- storage disk setup ---
def detect_disks():
    if DEMO:
        return [{"name":"sda","model":"Demo SSD","size":"500G","serial":"DEMO001","type":"disk","health":"OK"},
                {"name":"sdb","model":"Demo HDD","size":"4T","serial":"DEMO002","type":"disk","health":"OK"},
                {"name":"sdc","model":"Demo HDD","size":"4T","serial":"DEMO003","type":"disk","health":"OK"}]
    try:
        r=subprocess.run(["lsblk","-J","-o","NAME,MODEL,SIZE,SERIAL,TYPE,MOUNTPOINT"],capture_output=True,text=True,timeout=20)
        data=json.loads(r.stdout); out=[]
        for d in data.get("blockdevices",[]):
            if d.get("type")=="disk":
                out.append({"name":d.get("name"),"model":(d.get("model") or "").strip(),"size":d.get("size"),"serial":d.get("serial") or "","health":"unknown (smartctl pending)","mountpoint":d.get("mountpoint") or ""})
        return out
    except Exception as ex:
        return [{"name":"error","model":str(ex),"size":"","serial":"","health":""}]
def pool_commands(form):
    name=form.get("pool",[""])[0].strip(); fs=form.get("fs",["btrfs"])[0]; raid=form.get("raid",["single"])[0]
    disks=[d.strip() for d in form.get("disks",[""])[0].split(",") if d.strip()]
    mount=form.get("mountpoint",["/srv/"+name])[0].strip()
    if not name or not disks: return None,"pool name and disks required"
    devs=["/dev/"+d.lstrip("/dev/") for d in disks]
    if fs=="zfs":
        mode="" if raid=="single" else ("mirror" if raid=="mirror" else ("raidz1" if raid in("raidz1","raid5") else "mirror"))
        cmd=f"zpool create -f {name} {mode} {' '.join(devs)}".replace("  "," ")+f" && zfs set mountpoint={mount} {name}"
    elif fs=="btrfs":
        prof={"single":"single","mirror":"raid1","raid5":"raid5","raidz1":"raid5","raid10":"raid10"}.get(raid,"single")
        cmd=f"mkfs.btrfs -f -L {name} -d {prof} -m {prof} {' '.join(devs)} && mkdir -p {mount} && mount {' '.join(devs[:1])} {mount}"
    else:
        cmd=f"mkfs.ext4 -F -L {name} {devs[0]} && mkdir -p {mount} && mount {devs[0]} {mount}"
    return cmd,None
def create_pool(form):
    cmd,err=pool_commands(form)
    if err: return {"ok":False,"error":err}
    name=form.get("pool",[""])[0].strip()
    if form.get("confirm",[""])[0].strip()!=name:
        return {"ok":False,"error":f"Type pool name '{name}' to confirm destructive format"}
    audit("pool.create",cmd)
    if DEMO: return {"ok":True,"message":"DEMO simulated, nothing formatted. Command would be:\n"+cmd}
    if os.geteuid()!=0: return {"ok":False,"error":"root required. Command:\n"+cmd}
    r=subprocess.run(["bash","-c",cmd],capture_output=True,text=True,timeout=600)
    return {"ok":r.returncode==0,"message":(r.stdout+r.stderr).strip()[:2000] or cmd}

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
        search_text = e((a["name"] + " " + a.get("category", "") + " " + a.get("description", "")).lower())
        apps += (f"<div class=card data-cat=\"{e(a.get('category',''))}\" data-search=\"{search_text}\"><h3>{e(a['name'])}</h3>"
                 f"<p>{e(a.get('description',''))}</p>"
                 f"<p class=muted>{e(a.get('category',''))} · Port {a['port']} · {status}</p>{btn}</div>")
    bundles_html=''.join(f"<div class=card><h3>{b['name']}</h3><p>{b['description']}</p><p class=muted>Port {b['port']}</p><button onclick=bundle('{b['id']}')>Install bundle</button></div>" for b in BUNDLES)
    disks_html=''.join(f"<tr><td>{e(str(d['name']))}</td><td>{e(str(d['model']))}</td><td>{e(str(d['size']))}</td><td>{e(str(d['serial']))}</td><td>{e(str(d['health']))}</td></tr>" for d in detect_disks())
    cats = sorted({a.get("category", "") for a in CATALOG})
    cat_opts = "".join(f"<option>{e(c)}</option>" for c in cats)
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
<section><h2>Disk Setup</h2><table><tr><th>Disk</th><th>Model</th><th>Size</th><th>Serial</th><th>Health</th></tr>{disks_html}</table>
<form id=poolForm><input name=pool placeholder="Pool name" required> <input name=disks placeholder="Disks e.g. sdb,sdc" required>
<select name=fs><option>btrfs</option><option>zfs</option><option>ext4</option></select>
<select name=raid><option>single</option><option>mirror</option><option>raidz1</option><option>raid5</option><option>raid10</option></select>
<input name=mountpoint placeholder="/srv/pool"> <input name=confirm placeholder="Type pool name to confirm format" required>
<button>Create pool (formats disks)</button></form>
<p class=muted>RAID guide: mirror 2+ disks, raidz1/raid5 3+, raid10 4+. Formatting destroys data on selected disks.</p></section>
<section><h2>Shares</h2><table><tr><th>Name</th><th>Path</th><th>Protocol</th><th>Access</th></tr>{shares}</table>
<form id=shareForm><input name=name placeholder="Share name" required> <input name=path placeholder="/srv/photos" required>
<select name=protocol><option value=smb>SMB</option><option value=nfs>NFS</option></select>
<label><input type=checkbox name=readonly> read-only</label> <button>Add share</button></form>
<p class=muted>Adding a share records it here and generates the config snippet for the admin to apply — nothing is changed on the system automatically.</p></section>
<section><h2>Users</h2><table><tr><th>Name</th><th>Role</th></tr>{users}</table>
<form id=userForm><input name=name placeholder="Username" required>
<select name=role><option>user</option><option>admin</option></select> <button>Add user</button></form></section>
<section><h2>App Store</h2>
<p><input id=appSearch placeholder="Search apps…" oninput=filterApps()> <select id=appCat onchange=filterApps()><option value="">All categories</option>{cat_opts}</select></p>
<div class=grid id=appGrid>{apps}</div>
<p class=muted>Docker is the default install method; LXC is an advanced option; Kirra apps are built in. Install writes a docker-compose.yml under apps/&lt;name&gt;/ and starts it if Docker is available.</p></section>
<section><h2>Zero-config Bundles</h2><div class=grid>{bundles_html}</div></section><section><h2>Settings & Audit</h2><p class=muted><a href=/logout style=color:#e8b64c>Logout</a></p><pre>{e(chr(10).join(str(x) for x in config().get('audit',[])[-20:]) or 'No audit entries yet')}</pre></section><pre id=out></pre>
<script>
async function post(url, data) {{
  const r = await fetch(url, {{method:'POST', headers:{{'X-KirraNAS':'1','Content-Type':'application/x-www-form-urlencoded'}},
    body:new URLSearchParams(data)}});
  const j = await r.json(); document.getElementById('out').textContent = j.message || j.error || JSON.stringify(j);
  if (j.ok) setTimeout(()=>location.reload(), 1500);
}}
function filterApps() {{
  const q = document.getElementById('appSearch').value.toLowerCase();
  const cat = document.getElementById('appCat').value;
  document.querySelectorAll('#appGrid .card').forEach(c => {{
    c.style.display = ((!cat || c.dataset.cat === cat) && c.dataset.search.includes(q)) ? '' : 'none';
  }});
}}
function bundle(id){{ if(confirm('Install bundle '+id+'?')) post('/api/bundles/'+id+'/install',{{}}); }}
function act(id, action) {{ if (confirm(action + ' ' + id + '?')) post('/api/apps/' + id + '/' + action, {{}}); }}
document.getElementById('poolForm').onsubmit = e => {{ e.preventDefault(); if(confirm('This FORMATS selected disks. Continue?')) post('/api/pool', Object.fromEntries(new FormData(e.target))); }};
document.getElementById('shareForm').onsubmit = e => {{ e.preventDefault(); post('/api/shares', Object.fromEntries(new FormData(e.target))); }};
document.getElementById('userForm').onsubmit = e => {{ e.preventDefault(); post('/api/users', Object.fromEntries(new FormData(e.target))); }};
</script></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def authed(self):
        if DEMO: return True
        c=SimpleCookie(self.headers.get("Cookie",""))
        tok=c["kirranas_session"].value if "kirranas_session" in c else ""
        return tok in SESSIONS
    def login_page(self,setup=False,err=""):
        title="Create admin account" if setup else "KirraNAS login"
        body=f"""<!doctype html><html><head><meta charset=utf-8><title>{title}</title><style>body{{font-family:system-ui;background:#17102b;color:#f3efff;display:grid;place-items:center;height:100vh}}form{{background:#241a45;padding:28px;border-radius:16px}}input,button{{display:block;margin:10px 0;padding:10px;border-radius:8px}}button{{background:#e8b64c;border:0;font-weight:700}}</style></head><body><form method=POST action={'/setup' if setup else '/login'}><h1>{title}</h1><p>{err}</p><input name=username placeholder=Username required><input name=password type=password placeholder=Password required><button>{'Create admin' if setup else 'Login'}</button></form></body></html>""".encode()
        self.send_response(200);self.send_header("Content-Type","text/html");self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    def do_GET(self):
        path = urlparse(self.path).path
        if path=="/logout":
            c=SimpleCookie(self.headers.get("Cookie","")); tok=c["kirranas_session"].value if "kirranas_session" in c else ""; SESSIONS.pop(tok,None)
            self.send_response(302);self.send_header("Location","/login");self.end_headers();return
        if not DEMO and path not in ("/login","/setup","/icon.webp"):
            if not admin_rec(): return self.login_page(setup=True)
            if not self.authed(): return self.login_page()
        if path in ("/login","/setup"):
            return self.login_page(setup=not admin_rec() and not DEMO)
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
        elif path == "/api/disks":
            self.send_json(detect_disks())
        elif path == "/api/apps":
            st = state().get("apps", {})
            self.send_json([{**{k: a.get(k) for k in ("id", "name", "port", "category", "description", "image", "builtin")}, **st.get(a["id"], {"installed": False, "running": False})}
                            for a in CATALOG])
        else:
            self.send_json({"error": "not found"}, 404)
    def do_POST(self):
        path0=urlparse(self.path).path
        if path0 in ("/login","/setup"):
            length=int(self.headers.get("Content-Length",0)); form=parse_qs(self.rfile.read(length).decode())
            user=form.get("username",[""])[0].strip(); pw=form.get("password",[""])[0]
            cfg=config()
            if path0=="/setup" and not cfg.get("admin"):
                if len(pw)<8: return self.login_page(True,"Password at least 8 characters")
                cfg["admin"]={"username":user,**hash_pw(pw)}; save_json(CONFIG_PATH,cfg); audit("admin.setup",user)
            rec=cfg.get("admin")
            if rec and user==rec["username"] and check_pw(pw,rec):
                tok=secrets.token_urlsafe(32); SESSIONS[tok]=user; audit("login",user)
                self.send_response(302);self.send_header("Location","/");self.send_header("Set-Cookie",f"kirranas_session={tok}; HttpOnly; Path=/; SameSite=Lax");self.end_headers();return
            return self.login_page(False,"Invalid login")
        if not DEMO and not self.authed():
            return self.send_json({"ok":False,"error":"login required"},401)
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
        if parts[:2]==["api","bundles"] and len(parts)==4 and parts[3]=="install": return self.send_json(install_bundle(parts[2]))
        if path == "/api/shares":
            r=add_share(form)
            if r.get("ok"): r["message"]+="\n"+apply_smb_shares()
            return self.send_json(r)
        if path == "/api/users": return self.send_json(add_user(form))
        if path == "/api/pool": return self.send_json(create_pool(form))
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
