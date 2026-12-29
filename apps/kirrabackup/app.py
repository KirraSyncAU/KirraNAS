#!/usr/bin/env python3
"""KirraBackup & Sync 0.3.8 — KirraNAS embedded entry point.

The 0.3.8 kit modules beside this file (engine.py, dashboard.py,
help_images.py, kirrabackup_service.py) are the app: backup jobs +
sync pairs, rclone option flags, UTF-8-safe shell output, edit jobs
in place, left-panel remote tree. This file is only the KirraNAS
wrapper around them (Rasel, 30 Dec 2026):

- Default-section app, NOT installed by default — installing is the
  user's choice. Docker or native, data under
  /srv/kirra-apps/kirrabackup (config.json in the data dir; the kit
  Store's KIRRABACKUP_HOME is that same dir).
- Binds 0.0.0.0:<port> plain HTTP on the LAN only, behind the
  KirraNAS Gatekeeper HTTPS front door on 8478 (Continue with
  KirraNAS SSO is portal-side). Never port-forward the plain HTTP
  port; use the KirraNAS HTTPS gate.
- First-run wizard + this app's own login (username
  case-insensitive, password case-sensitive, session cookie
  kirrabackup_session) gate the kit dashboard when an own login is
  set. Existing jobs/settings are preserved: old v1/v2 configs
  migrate losslessly on load (migration.py; original kept once as
  config.json.pre-migration.bak) into the kit config, which gains
  settings + version 2 + kirranas_embedded "0.3.8".
- Windows Backup PCs connect to KirraNAS with a scoped agent token
  from KirraNAS Settings > Integration (never an admin password).
  KirraNAS mints tokens only for agents connecting TO KirraNAS;
  KirraWatch generates its own agent token — KirraNAS only links to
  / reports KirraWatch status, it never mints KirraWatch tokens.

Concept, idea and project management — Rasel Mahmud (founder).
Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com
rclone engine credited upstream.

Usage: python3 app.py [--config config.json] [--port 8766] [--demo]
"""
import argparse, hashlib, hmac, json, os, re, secrets, sys, threading, time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VERSION = "0.3.8"
LOCK = threading.Lock()
CFG = {"jobs": [], "settings": {}}
CFG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state.json"
STATE = {"jobs": {}, "agent_actions": []}
DEMO = False
_service = None  # kit kirrabackup_service module, imported lazily


def _engine():
    import engine
    return engine


def _service_module():
    """Import the kit service once, pointed at our data dir.

    The kit creates its Store at import from KIRRABACKUP_HOME, so set
    that to the config's parent (the KirraNAS data dir) first, then
    re-point the store at CFG/STATE so wrapper and dashboard share
    one config object.
    """
    global _service
    if _service is None:
        os.environ["KIRRABACKUP_HOME"] = str(CFG_PATH.parent)
        import kirrabackup_service as svc
        _service = svc
        _sync_store()
    return _service


def _sync_store():
    if _service is None:
        return
    store = _service.store
    store.root = CFG_PATH.parent
    store.config_path = CFG_PATH
    store.state_path = STATE_PATH
    store.config = CFG
    store.state = STATE
    if DEMO:  # demo: sample data in memory/temp only, no writes
        store.save_config = lambda: None
        store.save_state = lambda: None


# ---------- config load / lossless migration ----------
_KIT_KEYS = ("servers", "sync_pairs", "shares", "theme", "device_name",
             "mode", "kirranas_url", "kirranas_token", "agent_id",
             "backup_servers")


def _ensure_job_ids(jobs):
    seen = set()
    for job in jobs:
        if not isinstance(job, dict):
            continue
        jid = str(job.get("id") or "").strip()
        if not jid or jid in seen:
            base = re.sub(r"[^a-z0-9]+", "-",
                          str(job.get("name") or "job").lower()).strip("-") or "job"
            jid, n = base, 2
            while jid in seen:
                jid = f"{base}-{n}"; n += 1
            job["id"] = jid
        seen.add(jid)
        job.setdefault("name", "Untitled job")
        job.setdefault("source", "")
        job.setdefault("destination", "")
        job.setdefault("mode", "incremental")
        job.setdefault("schedule", "daily")
        job.setdefault("time", "02:00")
        job.setdefault("enabled", True)


def _merged_config(raw):
    """Old v1/v2 or kit config -> kit config + settings/version marker.

    Lossless: every job field (id/name/source/destination/mode/
    schedule/time/enabled/legacy/custom) and every setting (auth,
    setup_done, rclone_path, ...) survives; unknown top-level keys
    are kept too. Idempotent: merging a merged config changes
    nothing.
    """
    raw = raw if isinstance(raw, dict) else {}
    defaults = _engine().default_config()
    if any(k in raw for k in _KIT_KEYS):
        cfg = {**defaults, **raw}
        cfg.setdefault("settings", {})
    else:
        from migration import migrate_config
        migrated = migrate_config(raw)  # v1 -> v2, v2 unchanged
        cfg = {**defaults, **migrated}
        # Unknown top-level keys migrate_config parked in settings
        # stay there; anything else on the raw config is kept as-is.
        for k, v in raw.items():
            if k not in cfg:
                cfg[k] = v
    cfg["version"] = 2
    cfg["kirranas_embedded"] = VERSION
    if not isinstance(cfg.get("settings"), dict):
        cfg["settings"] = {}
    for k in ("jobs", "sync_pairs", "servers", "shares"):
        if not isinstance(cfg.get(k), list):
            cfg[k] = []
    _ensure_job_ids(cfg["jobs"])
    _ensure_job_ids(cfg["sync_pairs"])
    return cfg


def load_config():
    global CFG
    raw = None
    if CFG_PATH.exists():
        try:
            raw = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        except Exception:
            raw = None
    CFG = _merged_config(raw or {})
    if raw is not None and CFG != raw and not DEMO:
        # Keep the untouched original beside the migrated file, once.
        bak = CFG_PATH.with_name(CFG_PATH.name + ".pre-migration.bak")
        if not bak.exists():
            bak.write_text(json.dumps(raw, indent=2), encoding="utf-8")
        save_config()
    _sync_store()


def save_config():
    if DEMO:
        return
    CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CFG_PATH.with_name(CFG_PATH.name + ".tmp")
    tmp.write_text(json.dumps(CFG, indent=2), encoding="utf-8")
    try:
        tmp.chmod(0o600)
    except Exception:
        pass
    os.replace(tmp, CFG_PATH)


def load_state():
    global STATE
    STATE = {"jobs": {}, "agent_actions": []}
    if STATE_PATH.exists() and not DEMO:
        try:
            raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            raw = None
        if isinstance(raw, dict) and isinstance(raw.get("jobs"), dict):
            STATE = raw
            STATE.setdefault("agent_actions", [])
        elif isinstance(raw, dict) and raw:
            # Pre-0.3.8 state was keyed by job name; keep it, don't drop.
            STATE["legacy_state"] = raw
    _sync_store()


# ---------- first-run wizard + own login ----------
# Gatekeeper offers Continue with KirraNAS (SSO front door, portal
# side) or this app's own login. First run asks once: create an own
# admin login, or explicitly continue without one on a trusted LAN
# (Gatekeeper still fronts it). Jobs/settings are never touched.
SESSIONS = {}


def _settings():
    return CFG.setdefault("settings", {})


def auth_record():
    return _settings().get("auth") or {}


def setup_done():
    return bool(_settings().get("setup_done")
                or auth_record().get("password_hash"))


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
        SESSIONS.pop(tok, None)
        return None
    return sess


def login_required(cookie_header):
    if DEMO or not auth_record().get("password_hash"):
        return False
    return session_user(cookie_header) is None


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
<title>{title}</title>
<style>body{{font-family:system-ui;background:#1a1033;color:#f3efff;margin:0;padding:20px}}
.card{{background:#2a1b52;border-radius:14px;padding:20px;margin:40px auto;max-width:520px}}
button{{background:#f5c542;border:0;border-radius:8px;padding:8px 14px;font-weight:600;cursor:pointer;margin:6px 6px 0 0}}
button.alt{{background:#4b3685;color:#fff}}
input{{background:#140a29;color:#fff;border:1px solid #4b3685;border-radius:8px;padding:8px;margin:4px;display:block;width:92%}}
.muted{{color:#b9a8e8}}</style></head><body><div class=card>
<h1>{title}</h1>{body}
<p class=muted style="font-size:12px">KirraBackup &amp; Sync {VERSION}. Concept, idea and project management — Rasel Mahmud (founder). Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com.</p>
</div></body></html>"""


_PRESETS = {
    "immich": {"type": "immich", "mode": "incremental", "schedule": "daily",
               "exclude": ["thumbs/**", "encoded-video/**", "profile/**"]},
    "documents": {"type": "folder", "mode": "incremental", "schedule": "daily",
                  "exclude": ["*.tmp", "~$*", ".DS_Store"]},
    "folder": {"type": "folder", "mode": "incremental", "schedule": "weekly",
               "exclude": []},
}


def _clean_job(d):
    """Normalise a job dict, preserving id/legacy/custom fields."""
    job = dict(_PRESETS.get((d or {}).get("preset") or "", {}))
    for k, v in (d or {}).items():
        if k != "preset" and v not in (None, ""):
            job[k] = v
    job.setdefault("name", "Untitled job")
    job.setdefault("type", "folder")
    job.setdefault("source", "")
    job.setdefault("destination", "")
    job.setdefault("mode", "incremental")
    job.setdefault("schedule", "daily")
    job.setdefault("time", "02:00")
    job.setdefault("enabled", True)
    job.setdefault("exclude", [])
    if isinstance(job["exclude"], str):
        job["exclude"] = [s.strip() for s in job["exclude"].split(",") if s.strip()]
    return job


class Handler(BaseHTTPRequestHandler):
    """KirraNAS gate in front of the kit dashboard/service Handler.

    The live server uses a subclass of the kit Handler (see
    make_handler); this class carries the shared gate logic and the
    clean_job test API.
    """
    clean_job = staticmethod(_clean_job)

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="text/html; charset=utf-8",
              extra_headers=None):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _send_json(self, code, obj, extra_headers=None):
        self._send(code, json.dumps(obj), "application/json", extra_headers)

    def _status(self):
        running = len(getattr(_service, "running", []) or [])
        return {"ok": True, "version": VERSION, "app": "kirrabackup",
                "name": "KirraBackup & Sync",
                "setup_done": setup_done(),
                "own_login": bool(auth_record().get("password_hash")),
                "jobs": len(CFG.get("jobs", [])), "running": running,
                "demo": DEMO}

    def _gate(self, path):
        """True when the request may proceed to the kit dashboard."""
        if path in ("/api/status", "/health", "/setup", "/login",
                    "/api/setup", "/api/login", "/api/logout"):
            return True
        if not setup_done() and not DEMO:
            if path == "/":
                self._send(200, _auth_page("setup"))
            else:
                self._send_json(403, {"ok": False,
                                      "error": "first-run setup required"})
            return False
        if login_required(self.headers.get("Cookie", "")):
            if path == "/":
                self._send(200, _auth_page("login"))
            else:
                self._send_json(401, {"ok": False, "error": "login required"})
            return False
        return True

    def _do_get_gate(self, path):
        """Handle wrapper GET routes; True if fully handled."""
        if path in ("/api/status", "/health"):
            self._send_json(200, self._status())
            return True
        if path == "/setup" and not setup_done() and not DEMO:
            self._send(200, _auth_page("setup"))
            return True
        if path == "/login":
            if login_required(self.headers.get("Cookie", "")):
                self._send(200, _auth_page("login"))
            else:
                self._send(302, b"", extra_headers={"Location": "/"})
            return True
        return False

    def _do_post_gate(self, path):
        """Handle wrapper POST routes; True if fully handled."""
        if path not in ("/api/setup", "/api/login", "/api/logout"):
            return False
        if self.headers.get("X-KirraBackup") != "1":
            self._send_json(403, {"ok": False,
                                  "error": "cross-site POST blocked"})
            return True
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            data = {}
        if path == "/api/setup":
            if setup_done() and not DEMO:
                self._send_json(403, {"ok": False,
                                      "error": "Setup is already done."})
                return True
            with LOCK:
                r = (setup_skip_login() if data.get("skip") else
                     setup_own_login(data.get("username", ""),
                                     data.get("password", "")))
            self._send_json(200 if r["ok"] else 400, r)
        elif path == "/api/login":
            if not check_own_login(data.get("username", ""),
                                   data.get("password", "")):
                self._send_json(401, {"ok": False, "error": "Invalid login"})
                return True
            tok = new_session(str(auth_record().get("username", "")))
            self._send_json(200, {"ok": True}, extra_headers={
                "Set-Cookie": f"kirrabackup_session={tok}; HttpOnly; "
                              "Path=/; SameSite=Lax; Max-Age=43200"})
        else:  # /api/logout
            c = SimpleCookie(self.headers.get("Cookie", ""))
            if "kirrabackup_session" in c:
                SESSIONS.pop(c["kirrabackup_session"].value, None)
            self._send_json(200, {"ok": True})
        return True


def make_handler():
    """Kit Handler subclass with the KirraNAS gate in front."""
    svc = _service_module()

    class EmbeddedHandler(Handler, svc.Handler):
        def do_GET(self):
            path = urlparse(self.path).path
            if self._do_get_gate(path):
                return
            if self._gate(path):
                svc.Handler.do_GET(self)

        def do_POST(self):
            path = urlparse(self.path).path
            if self._do_post_gate(path):
                return
            if self._gate(path):
                svc.Handler.do_POST(self)

    return EmbeddedHandler


def demo_setup():
    """Sample jobs in memory/temp only; demo never writes config."""
    import tempfile
    base = Path(tempfile.mkdtemp(prefix="kirrabackup-demo-"))
    src = base / "photos"
    (src / "2026").mkdir(parents=True)
    (src / "2026" / "example.txt").write_text("demo photo placeholder\n" * 50)
    (src / "notes.txt").write_text("hello backup\n")
    CFG["jobs"] = [
        {"id": "demo-immich", "name": "Demo Immich", "type": "immich",
         "source": str(src), "destination": str(base / "backup"),
         "mode": "incremental", "schedule": "daily", "time": "02:00",
         "enabled": True, "exclude": ["thumbs/**"], "retention_days": 90},
        {"id": "demo-documents", "name": "Demo Documents", "type": "folder",
         "source": str(src), "destination": str(base / "docs-backup"),
         "mode": "full", "schedule": "weekly", "time": "02:00",
         "enabled": True, "exclude": ["*.tmp"], "retention_days": 30},
    ]
    CFG.setdefault("settings", {})["setup_done"] = True  # demo: no wizard
    STATE["jobs"] = {
        # next_run far future: demo scheduler runs but nothing is due,
        # so demo makes no writes.
        "demo-immich": {"status": "idle", "progress": 100,
                        "last_result": "ok",
                        "next_run": "2999-01-01T02:00:00"},
        "demo-documents": {"status": "idle", "progress": 100,
                           "last_result": "ok",
                           "next_run": "2999-01-01T02:00:00"},
    }
    _sync_store()
    print(f"demo folders: {base}", flush=True)


def main():
    global CFG_PATH, STATE_PATH, DEMO
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "config.json"))
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args()
    CFG_PATH = Path(a.config)
    STATE_PATH = CFG_PATH.parent / "state.json"
    DEMO = a.demo
    # Data dir = config parent; kit Store home follows it.
    os.environ["KIRRABACKUP_HOME"] = str(CFG_PATH.parent)
    load_config()
    load_state()
    if DEMO:
        demo_setup()
    svc = _service_module()
    threading.Thread(target=svc.scheduler, daemon=True).start()
    print(f"KirraBackup & Sync {VERSION} on http://0.0.0.0:{a.port}/ "
          f"demo={DEMO} (plain HTTP, LAN only — open via the KirraNAS "
          "Gatekeeper HTTPS gate on 8478; never port-forward this port)", flush=True)
    ThreadingHTTPServer(("0.0.0.0", a.port), make_handler()).serve_forever()


if __name__ == "__main__":
    main()
