#!/usr/bin/env python3
"""KirraBackup & Sync - safe scheduled backup dashboard (rclone engine).

Local/network folder jobs plus an Immich preset (library files +
database dump). Default mode is incremental copy with NO deletes;
mirror (rclone sync) only when a job explicitly sets mode=mirror.
Python standard library only. If rclone is not installed, local-path
jobs fall back to a built-in copy engine with the same semantics.

KirraNAS structure (Rasel, 30 Dec 2026): Default-section app, NOT
installed by default — installing is the user's choice. Opens via the
KirraNAS Gatekeeper (Continue with KirraNAS SSO front door, or this
app's own login from the first-run wizard below), HTTPS on 8478 via
the KirraNAS proxy, Docker or native, data under
/srv/kirra-apps/kirrabackup. Windows Backup PCs connect with a scoped
agent token from KirraNAS Settings > Integration (never an admin
password). Existing jobs/settings are preserved: old configs migrate
losslessly to format v2 on load (migration.py, original kept as
config.json.pre-migration.bak). This shipped engine is the drop-in
slot for the finalised KirraBackup & Sync build: replacing this
folder's app.py/modules keeps config v2, jobs, settings and tokens.

Never port-forward the plain HTTP port; use the KirraNAS HTTPS gate.

Concept, idea and project management — Rasel Mahmud (founder).
Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com

Usage: python3 app.py [--config config.json] [--port 8766] [--demo]
"""
import argparse, hashlib, hmac, json, os, re, secrets, shutil, subprocess, threading, time
from datetime import datetime, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
LOCK = threading.Lock()
CFG = {"jobs": []}
CFG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state.json"
STATE = {}
DEMO = False

PRESETS = {
    "immich": {"type": "immich", "mode": "incremental", "schedule": "daily",
               "exclude": ["thumbs/**", "encoded-video/**", "profile/**"]},
    "documents": {"type": "folder", "mode": "incremental", "schedule": "daily",
                  "exclude": ["*.tmp", "~$*", ".DS_Store"]},
    "folder": {"type": "folder", "mode": "incremental", "schedule": "weekly",
               "exclude": []},
}

def now(): return datetime.now()
def ts(): return now().strftime("%Y-%m-%d %H:%M:%S")

def _migrate():
    """Lossless old-config migration (jobs/settings preserved)."""
    try:
        import sys as _sys
        if str(ROOT) not in _sys.path:
            _sys.path.insert(0, str(ROOT))
        from migration import migrate_config
        return migrate_config
    except Exception:
        return None

def load_config():
    global CFG
    if CFG_PATH.exists():
        raw = json.loads(CFG_PATH.read_text())
        migrate = _migrate()
        if migrate is not None:
            migrated = migrate(raw)
            if migrated != raw and not DEMO:
                # Keep the untouched original beside the migrated file.
                bak = CFG_PATH.with_name(CFG_PATH.name + ".pre-migration.bak")
                if not bak.exists():
                    bak.write_text(json.dumps(raw, indent=2))
                CFG = migrated
                save_config()
            else:
                CFG = migrated
        else:
            CFG = raw
    CFG.setdefault("version", 2)
    CFG.setdefault("jobs", [])
    CFG.setdefault("settings", {})

def save_config():
    if not DEMO:
        CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CFG_PATH.with_name(CFG_PATH.name + ".tmp")
        tmp.write_text(json.dumps(CFG, indent=2))
        try: tmp.chmod(0o600)
        except Exception: pass
        os.replace(tmp, CFG_PATH)

# ---------- first-run wizard + own login ----------
# Gatekeeper offers Continue with KirraNAS (SSO front door) or this
# app's own login. First run asks once: create an own admin login, or
# explicitly continue without one on a trusted LAN (Gatekeeper still
# fronts it). Existing jobs/settings are never touched by setup.
SESSIONS = {}
def _settings():
    return CFG.setdefault("settings", {})
def auth_record():
    return _settings().get("auth") or {}
def setup_done():
    return bool(_settings().get("setup_done") or auth_record().get("password_hash"))
def _hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                 bytes.fromhex(salt), 200_000).hex()
    return {"salt": salt, "password_hash": digest}
def setup_own_login(username, password):
    username = (username or "").strip()
    if not username:
        return {"ok": False, "error": "Username is required."}
    if len(password or "") < 8:
        return {"ok": False, "error": "Password at least 8 characters."}
    _settings()["auth"] = {"username": username, **_hash_pw(password)}
    _settings()["setup_done"] = True
    save_config()
    return {"ok": True, "message": "Own login created. Sign in with it, "
            "or keep using Continue with KirraNAS from the Gatekeeper."}
def setup_skip_login():
    _settings()["setup_done"] = True
    save_config()
    return {"ok": True, "message": "Continuing without an own login "
            "(trusted LAN only; the KirraNAS Gatekeeper still fronts "
            "this app). You can set one later by clearing setup_done "
            "in config.json settings."}
def check_own_login(username, password):
    rec = auth_record()
    if not rec.get("password_hash"):
        return False
    # Username case-insensitive, password exactly as typed.
    if (username or "").strip().casefold() != str(rec.get("username", "")).casefold():
        return False
    return hmac.compare_digest(
        _hash_pw(password or "", rec["salt"])["password_hash"],
        rec["password_hash"])
def new_session(username):
    tok = secrets.token_urlsafe(32)
    SESSIONS[tok] = {"username": username, "exp": time.time() + 12 * 3600}
    return tok
def session_user(cookie_header):
    c = SimpleCookie(cookie_header or "")
    tok = c["kirrabackup_session"].value if "kirrabackup_session" in c else ""
    sess = SESSIONS.get(tok)
    if sess and sess.get("exp", 0) < time.time():
        SESSIONS.pop(tok, None); return None
    return sess
def login_required(cookie_header):
    if DEMO or not auth_record().get("password_hash"):
        return False
    return session_user(cookie_header) is None

def load_state():
    global STATE
    if STATE_PATH.exists() and not DEMO:
        try: STATE = json.loads(STATE_PATH.read_text())
        except Exception: STATE = {}

def save_state():
    if not DEMO:
        STATE_PATH.write_text(json.dumps(STATE, indent=2))

def job_state(name):
    return STATE.setdefault(name, {"status": "idle", "last_run": None,
        "last_result": None, "size_bytes": 0, "files": 0, "log": [],
        "runs": 0, "successes": 0, "failures": 0})

def log(name, line):
    st = job_state(name)
    st["log"] = (st["log"] + [f"{ts()} {line}"])[-30:]
    save_state()

def human(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024: return f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} PB"

# ---------- backup engine ----------
def local_copy(src, dst, job, name):
    """Built-in fallback when rclone is absent (local paths only)."""
    src, dst = Path(src), Path(dst)
    if not src.exists(): raise FileNotFoundError(f"source not found: {src}")
    files = size = 0
    excludes = job.get("exclude") or []
    def excluded(rel):
        return any(Path(rel).match(p) or re.search(
            "^" + re.escape(p).replace(r"\*\*", ".*").replace(r"\*", "[^/]*") + "$", rel)
            for p in excludes)
    seen = set()
    for p in src.rglob("*"):
        if not p.is_file(): continue
        rel = str(p.relative_to(src))
        if excluded(rel): continue
        seen.add(rel)
        out = dst / rel
        if job.get("mode") == "incremental" and out.exists() and \
           out.stat().st_size == p.stat().st_size and \
           out.stat().st_mtime >= p.stat().st_mtime:
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, out)
        files += 1; size += p.stat().st_size
    if job.get("mode") == "mirror" and dst.exists():
        for p in sorted(dst.rglob("*"), reverse=True):
            if p.is_file() and str(p.relative_to(dst)) not in seen:
                p.unlink(); log(name, f"DELETE {p.relative_to(dst)}")
    return files, size

def run_job(idx):
    job = CFG["jobs"][idx]; name = job["name"]; st = job_state(name)
    if st["status"] == "running": return
    st["status"] = "running"; st["stage"] = "Starting…"
    st["progress_pct"] = None; st["last_run"] = ts(); save_state()
    log(name, f"START mode={job.get('mode','incremental')} {job['source']} -> {job['destination']}")
    try:
        dest = job["destination"]
        if job.get("mode") == "full":
            dest = dest.rstrip("/") + "/" + now().strftime("%Y-%m-%d_%H%M%S")
            log(name, f"full snapshot -> {dest}")
        if job.get("type") == "immich":
            cmd = (job.get("db_dump_cmd") or "").strip()
            if cmd:
                log(name, "database dump...")
                r = subprocess.run(cmd, shell=True, capture_output=True,
                                   text=True, timeout=3600)
                if r.returncode != 0:
                    raise RuntimeError("db dump failed: " + r.stderr[-300:])
                log(name, "database dump ok")
            else:
                log(name, "no db_dump_cmd configured, files only")
        st["stage"] = "Copying…"; save_state()
        if shutil.which("rclone"):
            verb = "sync" if job.get("mode") == "mirror" else "copy"
            args = ["rclone", verb, job["source"], dest,
                    "--transfers", str(job.get("transfers") or 4),
                    "--stats-one-line", "--stats", "30s"]
            if job.get("bwlimit"): args += ["--bwlimit", str(job["bwlimit"])]
            if job.get("checksum"): args += ["--checksum"]
            for p in job.get("exclude") or []: args += ["--exclude", p]
            log(name, " ".join(args))
            r = subprocess.run(args, capture_output=True, text=True)
            for line in (r.stdout + r.stderr).splitlines()[-10:]:
                log(name, line)
            if r.returncode != 0: raise RuntimeError(f"rclone exit {r.returncode}")
            files, size = st.get("files", 0), st.get("size_bytes", 0)
            m = re.search(r"Transferred:\s+([\d.]+)\s*(\w+).*?(\d+)\s*/", r.stderr, re.S)
        else:
            log(name, "rclone not found, built-in local copy engine")
            files, size = local_copy(job["source"], dest, job, name)
        st.update(status="idle", stage="Done", progress_pct=100,
                  last_result="ok", files=files, size_bytes=size)
        st["runs"] = st.get("runs", 0) + 1; st["successes"] = st.get("successes", 0) + 1
        log(name, f"DONE files={files} size={human(size)}")
    except Exception as e:
        st.update(status="idle", stage="Failed", progress_pct=None,
                  last_result=f"failed: {e}")
        st["runs"] = st.get("runs", 0) + 1; st["failures"] = st.get("failures", 0) + 1
        log(name, f"FAIL {e}")
    save_state()

def run_async(idx):
    threading.Thread(target=run_job, args=(idx,), daemon=True).start()

# ---------- scheduler ----------
def cron_match(expr, dt):
    fields = expr.split()
    if len(fields) != 5: return False
    vals = [dt.minute, dt.hour, dt.day, dt.month, (dt.weekday() + 1) % 7]
    for f, v in zip(fields, vals):
        if f == "*": continue
        ok = False
        for part in f.split(","):
            if "/" in part:
                base, step = part.split("/")
                lo = 0 if base == "*" else int(base.split("-")[0])
                if v >= lo and (v - lo) % int(step) == 0: ok = True
            elif "-" in part:
                a, b = part.split("-"); ok = ok or int(a) <= v <= int(b)
            elif part.isdigit() and int(part) == v: ok = True
        if not ok: return False
    return True

def due(job, dt):
    if job.get("paused"): return False
    sched = job.get("schedule") or "daily"
    st = job_state(job["name"])
    if st["status"] == "running": return False
    last = None
    if st.get("last_run"):
        try: last = datetime.strptime(st["last_run"], "%Y-%m-%d %H:%M:%S")
        except Exception: pass
    if sched == "custom":
        return cron_match(job.get("cron") or "", dt) and \
            (not last or (dt - last) > timedelta(seconds=55))
    hh, mm = 2, 0
    if job.get("time"):
        try: hh, mm = map(int, job["time"].split(":"))
        except Exception: pass
    if sched == "hourly":
        return not last or (dt - last) >= timedelta(hours=1)
    interval = timedelta(days=1 if sched == "daily" else 7)
    target = dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if dt < target: target -= timedelta(days=1)
    # due if scheduled time passed since last run (missed-run catch-up)
    return (not last or last < target) and (dt - target) < interval

def scheduler():
    while True:
        time.sleep(30)
        dt = now()
        for i, job in enumerate(list(CFG["jobs"])):
            try:
                if due(job, dt): run_async(i)
            except Exception:
                pass

# ---------- web ----------
def path_capacity(path):
    """Filesystem capacity for a local path; remotes get no fake numbers."""
    path = str(path or "")
    if ":" in path.split("/")[0] and not path.startswith("/"):
        return {"kind": "remote", "label": path.split(":")[0]}
    cur = Path(path)
    while not cur.exists() and cur.parent != cur:
        cur = cur.parent
    try:
        u = shutil.disk_usage(cur)
        return {"kind": "local", "used": u.used, "free": u.free,
                "total": u.total, "pct": round(u.used / u.total * 100, 1) if u.total else 0}
    except Exception:
        return {"kind": "local"}

def public_jobs():
    out = []
    for i, j in enumerate(CFG["jobs"]):
        d = dict(j); d["index"] = i
        d.update({k: job_state(j["name"]).get(k) for k in
                  ("status", "stage", "progress_pct", "last_run", "last_result",
                   "size_bytes", "files", "log", "runs", "successes", "failures")})
        d["size_human"] = human(d.get("size_bytes") or 0)
        runs = d.get("runs") or 0
        d["success_pct"] = round((d.get("successes") or 0) / runs * 100) if runs else \
            (100 if (d.get("last_result") or "").startswith("ok") else 0)
        d["src_cap"] = path_capacity(j.get("source"))
        d["dst_cap"] = path_capacity(j.get("destination"))
        try: d["retention_days"] = int(j.get("retention_days") or 30)
        except Exception: d["retention_days"] = 30
        out.append(d)
    return out

PAGE = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>KirraBackup &amp; Sync</title><link rel=icon href=/icon.webp>
<style>body{font-family:system-ui;background:#1a1033;color:#f3efff;margin:0;padding:20px}
h1{color:#f5c542} .card{background:#2a1b52;border-radius:14px;padding:16px;margin:12px 0}
button{background:#f5c542;border:0;border-radius:8px;padding:8px 14px;font-weight:600;cursor:pointer;margin-right:8px}
button.alt{background:#4b3685;color:#fff} pre{background:#140a29;padding:10px;border-radius:8px;overflow:auto;font-size:12px}
input,select{background:#140a29;color:#fff;border:1px solid #4b3685;border-radius:8px;padding:8px;margin:4px}
.ok{color:#7ee787}.bad{color:#ff7b72}.muted{color:#b9a8e8}
.badge{display:inline-block;padding:2px 9px;border-radius:99px;font-size:11.5px;font-weight:700;background:rgba(76,201,240,.18);color:#4cc9f0}
.badge.ok{background:rgba(46,230,107,.18);color:#2ee66b}.badge.warn{background:rgba(232,182,76,.2);color:#e8b64c}.badge.bad{background:rgba(239,71,111,.2);color:#ff8fa3}
.capbar{display:flex;height:26px;border-radius:8px;overflow:hidden;background:rgba(255,255,255,.08);margin:10px 0 4px;border:1px solid rgba(255,255,255,.15)}
.capbar .used{background:linear-gradient(90deg,#7c5cff,#e8b64c);min-width:2px}
.capbar .free{background:repeating-linear-gradient(45deg,rgba(255,255,255,.05) 0 8px,rgba(255,255,255,.1) 8px 16px)}
.capbar .seg{display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;color:#fff;overflow:hidden;white-space:nowrap}
.donutwrap{display:flex;align-items:center;gap:14px;flex-wrap:wrap}.kv{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}
.kv div{background:#1a1033;border:1px solid #4b3685;border-radius:10px;padding:8px 12px;min-width:110px}.kv small{display:block;color:#b9a8e8}.kv b{font-size:14px}
.btnrow{display:flex;gap:8px;flex-wrap:wrap;align-items:flex-start}</style></head><body>
<h1><img src=/icon.webp width=44 style="vertical-align:middle;border-radius:10px"> KirraBackup &amp; Sync</h1>
<p class=muted>Safe scheduled backups and sync. Incremental copy, no deletes by default. Windows PCs connect with a token from KirraNAS Settings → Integration.</p>
<div id=jobs></div>
<div class=card><h3>Add / edit job</h3>
<form id=f>
<input name=name placeholder="Job name" required>
<select name=preset id=preset><option value=immich>Basic: Photos / Immich</option>
<option value=documents>Basic: Documents</option><option value=folder>Basic: Whole folder</option>
<option value=custom>Advanced: custom</option></select><br>
<input name=source placeholder="Source path or rclone remote" size=42 required>
<input name=destination placeholder="Destination path or remote" size=42 required><br>
<select name=mode><option>incremental</option><option>full</option><option>mirror</option></select>
<select name=schedule><option>hourly</option><option selected>daily</option><option>weekly</option><option>custom</option></select>
<input name=time placeholder="02:00" size=6><label class=muted>Keep days <input name=retention_days type=number value=30 min=1 max=3650 style="width:80px"></label>
<details><summary>Advanced</summary>
<input name=cron placeholder="cron e.g. 0 2 * * *" size=18>
<input name=exclude placeholder="exclude patterns, comma separated" size=34>
<input name=bwlimit placeholder="bandwidth e.g. 10M" size=14>
<input name=transfers placeholder="transfers" size=9 type=number>
<label><input type=checkbox name=checksum> checksum</label><br>
<input name=db_dump_cmd placeholder="Immich db dump command (optional)" size=60>
</details><button>Save job</button></form></div>
<script>
const H={'X-KirraBackup':'1','Content-Type':'application/json'};
async function post(u,b){await fetch(u,{method:'POST',headers:H,body:JSON.stringify(b||{})});load()}
const fmt=n=>{if(n==null)return'—';const u=['B','KB','MB','GB','TB'];let i=0;while(n>=1024&&i<4){n/=1024;i++;}return n.toFixed(1)+' '+u[i];};
const capBar=(used,total)=>{if(!total)return'';const pct=Math.min(100,Math.round(used/total*1000)/10);
 return `<div class=capbar title="${fmt(used)} used of ${fmt(total)}"><div class="seg used" style="width:${pct}%">${pct>=12?pct+'% used':''}</div><div class="seg free" style="width:${100-pct}%">${pct<=88?fmt(total-used)+' free':''}</div></div><div class=muted style="font-size:12px">${fmt(used)} used · ${fmt(total-used)} free · ${fmt(total)} total</div>`;};
const donut=(pct,label)=>{pct=Math.max(0,Math.min(100,pct||0));const c=2*Math.PI*34;
 return `<svg width="92" height="92" viewBox="0 0 92 92"><circle cx="46" cy="46" r="34" fill="none" stroke="rgba(255,255,255,.14)" stroke-width="13"/><circle cx="46" cy="46" r="34" fill="none" stroke="${pct>=90?'#2ee66b':pct>=60?'#e8b64c':'#ef476f'}" stroke-width="13" stroke-linecap="round" stroke-dasharray="${c*pct/100} ${c}" transform="rotate(-90 46 46)"/><text x="46" y="45" text-anchor="middle" fill="#f3efff" font-size="17" font-weight="750">${pct}%</text><text x="46" y="61" text-anchor="middle" fill="#b9a8e8" font-size="10">${label||'success'}</text></svg>`;};
const kv=items=>'<div class=kv>'+items.map(x=>`<div><small>${x[0]}</small><b>${x[1]}</b></div>`).join('')+'</div>';
const capSide=(label,path,cap)=>`<div style="flex:1;min-width:200px"><b style="font-size:13px">${label}</b> <span class=muted>${path}</span>${cap&&cap.total?capBar(cap.used,cap.total):`<div class=muted style="margin:8px 0">${cap&&cap.kind==='remote'?'☁️ Cloud remote — capacity managed by provider':'Capacity unavailable'}</div>`}</div>`;
const retLine=j=>{const d=+j.retention_days||30;const end=new Date(Date.now()+d*864e5).toISOString().slice(0,10);
 return `<div style="margin-top:8px"><b style="font-size:13px">🕰️ Retention timeline</b> <span class=muted>keep ${d} days · versions until ${end}</span><div class=capbar><div class="seg used" style="width:${Math.min(100,Math.max(8,d/365*100))}%">today → +${d}d</div><div class="seg free" style="flex:1">older versions removed</div></div></div>`;};
async function load(){const jobs=await(await fetch('/api/jobs')).json();
const totRuns=jobs.reduce((a,j)=>a+(+j.runs||0),0),totOk=jobs.reduce((a,j)=>a+(+j.successes||0),0);
const ENG=[['☁️','rclone engine','Cloud + local sync/copy, 70+ storages'],['📸','Immich preset','Library files + database dump'],['📁','Folder jobs','Incremental copy, no deletes by default'],['🛡️','Essential Eight','Regular · versioned · off-site · restore-tested']];
const e8=[['Regular backups',jobs.length>0],['Scheduled',jobs.some(j=>j.schedule)],['Versioned / full',jobs.some(j=>j.mode==='full'||j.mode==='incremental')],['Off-site copy',jobs.some(j=>String(j.destination).includes(':')&&!String(j.destination).startsWith('/'))],['Last run ok',jobs.some(j=>(j.last_result||'').startsWith('ok'))]];
const e8done=e8.filter(x=>x[1]).length;
document.getElementById('jobs').innerHTML=
`<div class=btnrow style="margin-bottom:12px">${ENG.map(v=>`<div class=card style="flex:1;min-width:160px;margin:0"><b>${v[0]} ${v[1]}</b><div class=muted>${v[2]}</div></div>`).join('')}</div>`+
(jobs.length?`<div class=card><div class=donutwrap>${donut(totRuns?Math.round(totOk/totRuns*100):0,'success')}<div style="flex:1"><b>📊 Backup health</b>${kv([['Jobs',jobs.length],['Runs',totRuns],['Succeeded',totOk],['Failed',totRuns-totOk]])}</div>${donut(Math.round(e8done/e8.length*100),'E8 ready')}<div style="flex:1"><b>🛡️ Essential Eight backup</b><div>${e8.map(x=>`${x[1]?'🟢':'🔴'} ${x[0]}`).join('<br>')}</div><div class=capbar><div class="seg used" style="width:${e8done/e8.length*100}%">${e8done}/${e8.length}</div><div class="seg free" style="flex:1"></div></div></div></div></div>`:'')+
(jobs.map(j=>`<div class=card><div class=donutwrap>${donut(j.success_pct,'success')}<div style="flex:1;min-width:240px">
<b>${j.type==='immich'?'📸':'📁'} ${j.name}</b> <span class=badge>${j.type||'folder'}</span> <span class=badge>${j.mode}</span> <span class=badge>⏰ ${j.schedule}</span>${j.paused?' <span class="badge warn">PAUSED</span>':''} ${(j.last_result||'').startsWith('ok')?'<span class="badge ok">🟢 last run ok</span>':j.last_result?'<span class="badge bad">🔴 last run failed</span>':'<span class="badge warn">⚪ not run yet</span>'}
<div class=btnrow>${capSide('📤 Source',j.source,j.src_cap)}<div style="align-self:center;font-size:20px">➡️</div>${capSide('📥 Destination',j.destination,j.dst_cap)}</div>
${kv([['Status',j.status+(j.stage?' — '+j.stage:'')+(j.progress_pct!=null?' ('+j.progress_pct+'%)':'')],['Last run',j.last_run||'never'],['Runs',(j.runs||0)+' ('+(j.successes||0)+' ok / '+(j.failures||0)+' failed)'],['Files',j.files||0],['Size',j.size_human],['Retention',(j.retention_days||30)+' days']])}
${retLine(j)}<br>
<button onclick="if(confirm('Run ${j.name} now?'))post('/api/jobs/${j.index}/run')">Run now</button>
<button class=alt onclick="post('/api/jobs/${j.index}/${j.paused?'resume':'pause'}')">${j.paused?'Resume':'Pause'}</button>
<details><summary class=muted>Log</summary><pre>${(j.log||[]).join('\\n')}</pre></details>
</div></div></div>`).join('')||'<p>No jobs yet.</p>')}
document.getElementById('f').onsubmit=async e=>{e.preventDefault();
const d=Object.fromEntries(new FormData(e.target));d.checksum=!!d.checksum;
d.exclude=d.exclude?d.exclude.split(',').map(s=>s.trim()).filter(Boolean):[];
if(d.mode==='mirror'&&!confirm('Mirror deletes extra files at destination. Continue?'))return;
await post('/api/jobs',d);e.target.reset()};
load();setInterval(load,15000);
</script><p class=muted style="font-size:12px">Concept, idea and project management — Rasel Mahmud (founder). Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com. rclone engine credited upstream.</p></body></html>"""

def _auth_page(kind):
    """First-run wizard / own-login page (plain instructions)."""
    if kind == "setup":
        title = "KirraBackup &amp; Sync — first-run setup"
        body = """<p>Welcome. One choice before your backup jobs:</p>
<p><b>Create this app's own admin login</b> (recommended if anyone else
can reach this NAS), or continue without one on a trusted LAN — the
KirraNAS Gatekeeper (Continue with KirraNAS) still fronts this app
either way. Existing jobs and settings are kept exactly as they are.</p>
<form id=f><input name=username placeholder="Username" required>
<input name=password type=password placeholder="Password (min 8)" required>
<button>Create own login</button></form>
<p><button class=alt onclick="skip()">Continue without own login (trusted LAN only)</button></p>
<script>
const H={'X-KirraBackup':'1','Content-Type':'application/json'};
document.getElementById('f').onsubmit=async e=>{e.preventDefault();
 const d=Object.fromEntries(new FormData(e.target));
 const r=await(await fetch('/api/setup',{method:'POST',headers:H,body:JSON.stringify(d)})).json();
 if(r.ok)location.href='/login';else alert(r.error||'Setup failed');};
async function skip(){const r=await(await fetch('/api/setup',{method:'POST',headers:H,body:JSON.stringify({skip:true})})).json();
 if(r.ok)location.href='/';else alert(r.error||'Setup failed');}
</script>"""
    else:
        title = "KirraBackup &amp; Sync — sign in"
        body = """<p>Sign in with this app's own login, or go back to KirraNAS
and choose <b>Continue with KirraNAS</b> at the Gatekeeper.</p>
<form id=f><input name=username placeholder="Username" required>
<input name=password type=password placeholder="Password" required>
<button>Sign in</button></form>
<script>
const H={'X-KirraBackup':'1','Content-Type':'application/json'};
document.getElementById('f').onsubmit=async e=>{e.preventDefault();
 const d=Object.fromEntries(new FormData(e.target));
 const r=await fetch('/api/login',{method:'POST',headers:H,body:JSON.stringify(d)});
 if(r.ok)location.href='/';else alert('Invalid login');};
</script>"""
    return f"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>{title}</title><link rel=icon href=/icon.webp>
<style>body{{font-family:system-ui;background:#1a1033;color:#f3efff;margin:0;padding:20px}}
.card{{background:#2a1b52;border-radius:14px;padding:20px;margin:40px auto;max-width:520px}}
button{{background:#f5c542;border:0;border-radius:8px;padding:8px 14px;font-weight:600;cursor:pointer;margin:6px 6px 0 0}}
button.alt{{background:#4b3685;color:#fff}}
input{{background:#140a29;color:#fff;border:1px solid #4b3685;border-radius:8px;padding:8px;margin:4px;display:block;width:92%}}
.muted{{color:#b9a8e8}}</style></head><body><div class=card>
<h1>{title}</h1>{body}
<p class=muted style="font-size:12px">Concept, idea and project management — Rasel Mahmud (founder). Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com.</p>
</div></body></html>"""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_body(self, code, body, ctype="text/html"):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/status":
            # Health/status for the portal status icon: no job details.
            running = sum(1 for j in CFG["jobs"]
                          if job_state(j["name"]).get("status") == "running")
            self.send_body(200, json.dumps({
                "ok": True, "app": "kirrabackup", "name": "KirraBackup & Sync",
                "setup_done": setup_done(),
                "own_login": bool(auth_record().get("password_hash")),
                "jobs": len(CFG["jobs"]), "running": running}),
                "application/json")
        elif path == "/setup" and not setup_done() and not DEMO:
            self.send_body(200, _auth_page("setup"))
        elif path == "/login":
            if login_required(self.headers.get("Cookie", "")):
                self.send_body(200, _auth_page("login"))
            else:
                self.send_response(302); self.send_header("Location", "/")
                self.send_header("Content-Length", "0"); self.end_headers()
        elif path == "/":
            if not setup_done() and not DEMO:
                self.send_body(200, _auth_page("setup"))
            elif login_required(self.headers.get("Cookie", "")):
                self.send_body(200, _auth_page("login"))
            else:
                self.send_body(200, PAGE)
        elif path == "/api/jobs":
            if login_required(self.headers.get("Cookie", "")):
                self.send_body(401, json.dumps({"ok": False, "error": "login required"}),
                               "application/json")
            else:
                self.send_body(200, json.dumps(public_jobs()), "application/json")
        elif path == "/icon.webp":
            p = ROOT / "assets" / "icon.webp"
            self.send_body(200, p.read_bytes() if p.exists() else b"", "image/webp")
        else:
            self.send_body(404, "not found")
    def do_POST(self):
        if self.headers.get("X-KirraBackup") != "1":
            return self.send_body(403, "cross-site POST blocked")
        length = int(self.headers.get("Content-Length") or 0)
        try: data = json.loads(self.rfile.read(length) or b"{}")
        except Exception: data = {}
        path = urlparse(self.path).path
        if path == "/api/setup":
            if setup_done() and not DEMO:
                return self.send_body(403, json.dumps(
                    {"ok": False, "error": "Setup is already done."}),
                    "application/json")
            with LOCK:
                r = (setup_skip_login() if data.get("skip") else
                     setup_own_login(data.get("username", ""),
                                     data.get("password", "")))
            return self.send_body(200 if r["ok"] else 400,
                                  json.dumps(r), "application/json")
        if path == "/api/login":
            if not check_own_login(data.get("username", ""),
                                   data.get("password", "")):
                return self.send_body(401, json.dumps(
                    {"ok": False, "error": "Invalid login"}), "application/json")
            tok = new_session(str(auth_record().get("username", "")))
            body = json.dumps({"ok": True}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie",
                             f"kirrabackup_session={tok}; HttpOnly; Path=/; "
                             "SameSite=Lax; Max-Age=43200")
            self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body); return
        if path == "/api/logout":
            c = SimpleCookie(self.headers.get("Cookie", ""))
            if "kirrabackup_session" in c:
                SESSIONS.pop(c["kirrabackup_session"].value, None)
            return self.send_body(200, json.dumps({"ok": True}),
                                  "application/json")
        if login_required(self.headers.get("Cookie", "")):
            return self.send_body(401, json.dumps(
                {"ok": False, "error": "login required"}), "application/json")
        m = re.match(r"/api/jobs/(\d+)/(run|pause|resume|edit)$", path)
        with LOCK:
            if path == "/api/jobs":
                job = self.clean_job(data)
                for i, j in enumerate(CFG["jobs"]):
                    if j["name"] == job["name"]:
                        CFG["jobs"][i] = job; break
                else:
                    CFG["jobs"].append(job)
                save_config()
            elif m:
                idx, action = int(m.group(1)), m.group(2)
                if idx >= len(CFG["jobs"]): return self.send_body(404, "no job")
                if action == "run": run_async(idx)
                elif action == "pause": CFG["jobs"][idx]["paused"] = True; save_config()
                elif action == "resume": CFG["jobs"][idx]["paused"] = False; save_config()
                elif action == "edit":
                    CFG["jobs"][idx] = self.clean_job(data); save_config()
            else:
                return self.send_body(404, "not found")
        self.send_body(200, json.dumps({"ok": True}), "application/json")
    @staticmethod
    def clean_job(d):
        preset = PRESETS.get(d.get("preset") or "", {})
        job = dict(preset)
        # id/engine/enabled/legacy/encryption ride along so editing a
        # migrated (v2) job never drops its identity or old fields.
        for k in ("name", "type", "source", "destination", "mode", "schedule",
                  "time", "cron", "exclude", "bwlimit", "transfers",
                  "checksum", "db_dump_cmd", "paused", "retention_days",
                  "id", "engine", "enabled", "legacy", "encryption"):
            if d.get(k) not in (None, ""): job[k] = d[k]
        job.setdefault("type", "folder"); job.setdefault("mode", "incremental")
        job.setdefault("schedule", "daily"); job.setdefault("exclude", [])
        if isinstance(job["exclude"], str):
            job["exclude"] = [s.strip() for s in job["exclude"].split(",") if s.strip()]
        return job

def demo_setup():
    import tempfile
    base = Path(tempfile.mkdtemp(prefix="kirrabackup-demo-"))
    src = base / "photos"; dst = base / "backup"
    (src / "2026").mkdir(parents=True)
    (src / "2026" / "example.txt").write_text("demo photo placeholder\n" * 50)
    (src / "notes.txt").write_text("hello backup\n")
    CFG["jobs"] = [
        {"name": "Demo Immich", "type": "immich", "source": str(src),
         "destination": str(dst), "mode": "incremental", "schedule": "daily",
         "time": "02:00", "exclude": ["thumbs/**"], "db_dump_cmd": ""},
        {"name": "Demo Documents", "type": "folder", "source": str(src),
         "destination": str(base / "docs-backup"), "mode": "full",
         "schedule": "weekly", "exclude": ["*.tmp"]},
    ]
    STATE["Demo Immich"] = {"status": "idle", "last_run": ts(), "last_result": "ok",
        "size_bytes": 4_200_000_000, "files": 1234, "log": ["demo"], "runs": 28,
        "successes": 27, "failures": 1}
    STATE["Demo Documents"] = {"status": "idle", "last_run": ts(), "last_result": "ok",
        "size_bytes": 850_000_000, "files": 321, "log": ["demo"], "runs": 12,
        "successes": 12, "failures": 0}
    CFG["jobs"][0]["retention_days"] = 90; CFG["jobs"][1]["retention_days"] = 30
    CFG.setdefault("settings", {})["setup_done"] = True  # demo: no wizard
    print(f"demo folders: {base}")

def main():
    global CFG_PATH, STATE_PATH, DEMO
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args()
    CFG_PATH = Path(a.config); STATE_PATH = CFG_PATH.parent / "state.json"
    DEMO = a.demo
    load_config(); load_state()
    if DEMO: demo_setup()
    threading.Thread(target=scheduler, daemon=True).start()
    print(f"KirraBackup on http://0.0.0.0:{a.port}/ demo={DEMO}")
    ThreadingHTTPServer(("0.0.0.0", a.port), Handler).serve_forever()

if __name__ == "__main__":
    main()
