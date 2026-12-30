#!/usr/bin/env python3
"""KirraBackup & Sync 0.3.8 — KirraNAS embedded entry point.

The 0.3.8 kit modules beside this file (engine.py, dashboard.py,
help_images.py, kirrabackup_service.py) are the app: backup jobs +
sync pairs, rclone option flags, UTF-8-safe shell output, edit jobs
in place, left-panel remote tree. This file is only the KirraNAS
wrapper around them (Rasel, 30 Dec 2026):

- Default-installed with KirraNAS (Rasel, 30 Dec 2026 — backup
  is a core NAS function) and in the left menu. Docker or native, data under
  /srv/kirra-apps/kirrabackup (config.json in the data dir; the kit
  Store's KIRRABACKUP_HOME is that same dir).
- Binds 0.0.0.0:<port> plain HTTP on the LAN only, behind the
  KirraNAS Gatekeeper HTTPS front door on 8478. Continue with
  KirraNAS is real OIDC SSO (/oidc/login -> KirraNAS authorize ->
  /oidc/callback, env provisioned by KirraNAS on install); first
  SSO sign-in lands straight in the dashboard. Never port-forward
  the plain HTTP port; use the KirraNAS HTTPS gate.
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
import argparse, hashlib, hmac, json, os, re, secrets, ssl, sys, threading, time, urllib.parse, urllib.request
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


# ---------- password health (set/change only; never login/token) ----------
# Checked locally in the browser as the user types and again here on
# the server. The plaintext is never logged or stored — only the
# salted hash above is saved. Very weak passwords are blocked with a
# plain reason; Fair ones are allowed with a warning.
_COMMON_PASSWORDS = frozenset("""
password passw0rd p@ssw0rd letmein welcome admin administrator root user
login guest default changeme qwerty qwertyuiop asdf asdfgh zxcvbn
abc123 abcd1234 123456 1234567 12345678 123456789 1234567890 111111
123123 654321 7777777 qazwsx 1q2w3e 1q2w3e4r q1w2e3r4 football
baseball monkey dragon master sunshine iloveyou princess superman
batman shadow michael jennifer jordan hunter charlie thomas jessica
pepper daniel access flower hottie loveme zaq1xsw2 freedom whatever
trustno1 starwars computer michelle samsung internet server backup
kirra kirranas kirrabackup nas synology qnap australia sydney melbourne
summer winter spring autumn hello123 test123 demo123 secret secret123
""".split())


def _is_common(pw):
    low = pw.casefold()
    if low in _COMMON_PASSWORDS:
        return True
    # Common word with a digit/symbol tail (password1, welcome2026!) is
    # still common — attackers try those first.
    core = re.sub(r"[\d\W_]+$", "", low)
    return len(core) >= 4 and core in _COMMON_PASSWORDS


def password_health(password, username=""):
    """Score a NEW password. Pure/local: no logging, no storage."""
    pw = password or ""
    user = (username or "").strip().casefold()
    low = pw.casefold()
    classes = sum(bool(re.search(p, pw)) for p in
                  (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    common = _is_common(pw)
    equals_user = bool(user) and low == user
    contains_user = bool(user) and len(user) >= 3 and user in low
    repeated = bool(re.search(r"(.)\1\1", pw))
    sequence = any(s in low for s in
                   ("1234", "2345", "3456", "4567", "5678", "6789",
                    "abcd", "bcde", "qwer", "wert", "asdf", "zxcv"))
    score = 0
    score += min(len(pw), 20) * 2          # length matters most
    score += classes * 8                   # mix of character types
    if len(pw) >= 14:
        score += 10                        # passphrase length
    if len(pw) >= 20:
        score += 6
    if common:
        score -= 45
    if equals_user:
        score -= 60
    elif contains_user:
        score -= 15
    if repeated:
        score -= 8
    if sequence:
        score -= 8
    if classes <= 1:
        score -= 10
    score = max(0, min(100, score))
    label = ("Weak" if score < 35 else "Fair" if score < 60
             else "Strong" if score < 82 else "Excellent")
    reasons = []
    if len(pw) < 8:
        reasons.append("Too short — use at least 8 characters "
                       "(14+ as a passphrase is much stronger).")
    if common:
        reasons.append("This is a common/weak password attackers try "
                       "first — choose something unique.")
    if equals_user:
        reasons.append("Password must not be the same as the username.")
    blocked = bool(reasons)
    if blocked:
        label = "Weak"
    warnings = []
    if not blocked and label in ("Weak", "Fair"):
        warnings.append(f"{label} only — a longer passphrase (14+ "
                        "characters) would be much stronger.")
    if contains_user and not equals_user:
        warnings.append("It contains the username — avoid that.")
    if repeated or sequence:
        warnings.append("Avoid repeats and sequences like aaa, 1234 "
                        "or qwerty.")
    return {"score": score, "label": label, "blocked": blocked,
            "reasons": reasons, "warnings": warnings,
            "checks": {"length": len(pw), "length_ok": len(pw) >= 8,
                       "passphrase": len(pw) >= 14, "classes": classes,
                       "common": common, "equals_username": equals_user,
                       "contains_username": contains_user}}


def setup_own_login(username, password, confirm=None):
    username = (username or "").strip()
    if not username:
        return {"ok": False, "error": "Username is required."}
    if confirm is not None and confirm != (password or ""):
        return {"ok": False,
                "error": "Passwords do not match — type the same "
                         "password in both boxes."}
    health = password_health(password, username)
    if health["blocked"]:
        return {"ok": False, "error": " ".join(health["reasons"]),
                "password_health": health}
    _settings()["auth"] = {"username": username, **_hash_pw(password)}
    _settings()["setup_done"] = True
    save_config()
    r = {"ok": True, "message": "Own login created. Sign in with it, "
         "or keep using Continue with KirraNAS from the Gatekeeper.",
         "password_health": health}
    if health["warnings"]:
        r["warning"] = " ".join(health["warnings"])
    return r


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


# ---------- KirraNAS OIDC SSO ----------
# Continue with KirraNAS (Gatekeeper) lands straight in the
# dashboard (Rasel 30 Dec 2026: gate wrongly said Backup does not
# support SSO). KirraNAS provisions OIDC env on Docker + native
# install; standalone installs without it keep own login/setup.
_OIDC_STATES = {}

def oidc_cfg():
    return {"issuer": os.environ.get("KIRRABACKUP_OIDC_ISSUER", "").rstrip("/"),
            "client_id": os.environ.get("KIRRABACKUP_OIDC_CLIENT_ID",
                                        "kirranas-kirrabackup"),
            "client_secret": os.environ.get(
                "KIRRABACKUP_OIDC_CLIENT_SECRET", ""),
            "ca_file": os.environ.get("KIRRABACKUP_OIDC_CA_FILE", ""),
            "redirect_uri": os.environ.get(
                "KIRRABACKUP_OIDC_REDIRECT_URI", "")}

def oidc_exchange(cfg, code, redirect_uri):
    ca = cfg.get("ca_file") or ""
    if ca and not Path(ca).exists():
        for cand in ("/opt/kirranas/ca.pem", "/kirranas-ca.pem"):
            if Path(cand).exists():
                ca = cand; break
    ctx = (ssl.create_default_context(cafile=ca)
           if ca and Path(ca).exists() else None)
    data = urllib.parse.urlencode(
        {"grant_type": "authorization_code", "code": code,
         "redirect_uri": redirect_uri, "client_id": cfg["client_id"],
         "client_secret": cfg.get("client_secret", "")}).encode()
    req = urllib.request.Request(
        cfg["issuer"] + "/oidc/token", data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=15, context=ctx) as r:
        tok = json.loads(r.read())
    req = urllib.request.Request(
        cfg["issuer"] + "/oidc/userinfo",
        headers={"Authorization": "Bearer " + tok["access_token"]})
    with urllib.request.urlopen(req, timeout=15, context=ctx) as r:
        return json.loads(r.read())

def oidc_authorize_url(cfg, redirect_uri, state):
    return (cfg["issuer"] + "/oidc/authorize?response_type=code"
            f"&client_id={urllib.parse.quote(cfg['client_id'])}"
            "&scope=openid%20profile"
            f"&redirect_uri={urllib.parse.quote(redirect_uri, safe='')}"
            f"&state={state}")

# ---------- user source labelling standard ----------
# Rasel 30 Dec 2026, all Kirra apps: every user row says where the
# account lives — "kirranas-sso" (KirraNAS SSO via the Gatekeeper:
# identity/password/role/ACL managed in KirraNAS, never editable
# here), "app-only" (this app's own login: editable here) or
# "host-pam" (host Linux/PAM account — this app has no PAM sign-in,
# so no such rows; label/filter kept identical across apps). Same
# username may appear once per source. The Gatekeeper identity
# header, when present, only records the SSO user for this list —
# it never grants access by itself (own-login gate unchanged).
USER_SOURCES = {
    "kirranas-sso": {"label": "KirraNAS SSO", "managed_by": "KirraNAS",
        "editable": False, "note": "Managed in KirraNAS — password, "
        "role and per-app access are changed in KirraNAS, not here."},
    "app-only": {"label": "App-only",
        "managed_by": "KirraBackup & Sync", "editable": True,
        "note": "KirraBackup & Sync-only login — password is managed here."},
    "host-pam": {"label": "Host-PAM", "managed_by": "Host (Linux/PAM)",
        "editable": False, "note": "Host Linux account — this app has "
        "no host-PAM sign-in, so no Host-PAM users appear here."}}


def _sourced(row, source):
    info = USER_SOURCES[source]
    return {**row, "source": source, "source_label": info["label"],
            "managed_by": info["managed_by"],
            "editable": info["editable"], "source_note": info["note"]}


def audit_log(action, detail=None):
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "action": action}
    if detail:
        entry.update(detail)
    audit = _settings().setdefault("audit", [])
    audit.append(entry)
    del audit[:-200]
    return entry


def record_sso_user(username, groups=None):
    key = (username or "").strip().casefold()
    if not key:
        return False
    gl = sorted({str(g) for g in (groups or [])})
    rec = {"username": username.strip(),
           "role": "admin" if {g.casefold() for g in gl} & {"admin", "admins"}
                   else "viewer",
           "groups": gl, "source": "kirranas-sso",
           "last_seen": time.strftime("%Y-%m-%d %H:%M")}
    old = (_settings().get("sso_users") or {}).get(key)
    if old == rec:
        return False
    _settings().setdefault("sso_users", {})[key] = rec
    return True


def public_users(source_filter=None):
    users = []
    rec = auth_record()
    if rec.get("username") and rec.get("password_hash"):
        users.append(_sourced({"username": rec["username"],
                               "role": "admin", "disabled": False},
                              "app-only"))
    for k, v in sorted((_settings().get("sso_users") or {}).items()):
        users.append(_sourced({"username": v.get("username", k),
                               "role": v.get("role", "viewer"),
                               "disabled": False,
                               "groups": v.get("groups", []),
                               "last_seen": v.get("last_seen", "")},
                              "kirranas-sso"))
    if source_filter in USER_SOURCES:
        users = [u for u in users if u["source"] == source_filter]
    return users


def user_source_counts():
    counts = {k: 0 for k in USER_SOURCES}
    for u in public_users():
        counts[u["source"]] += 1
    return counts


def users_payload(source_filter=None):
    return {"ok": True, "users": public_users(source_filter),
            "source_counts": user_source_counts(),
            "sources": {k: {"label": v["label"],
                            "managed_by": v["managed_by"],
                            "editable": v["editable"], "note": v["note"]}
                        for k, v in USER_SOURCES.items()}}


def user_action(data, session=None):
    """Users panel actions: app-only password editable here;
    SSO/Host-PAM never editable locally (denied + audited)."""
    act = (data.get("action") or "").strip()
    actor = (session or {}).get("username", "")
    if act == "list":
        return users_payload((data.get("source") or "").strip() or None)
    username = str(data.get("username") or "").strip()
    rec = auth_record()
    is_app_only = bool(rec.get("password_hash")) and \
        username.casefold() == str(rec.get("username", "")).casefold()
    sso_rec = (_settings().get("sso_users") or {}).get(username.casefold())
    if act == "change_password" and is_app_only:
        if not check_own_login(username, data.get("current_password") or ""):
            return {"ok": False, "error": "Current password is wrong."}
        pw = data.get("password") or ""
        if data.get("confirm") is not None and data.get("confirm") != pw:
            return {"ok": False, "error": "Passwords do not match — "
                    "type the same password twice."}
        health = password_health(pw, rec.get("username", ""))
        if health["blocked"]:
            return {"ok": False, "error": " ".join(health["reasons"]),
                    "password_health": health}
        _settings()["auth"] = {"username": rec["username"], **_hash_pw(pw)}
        audit_log("users.password_changed",
                  {"username": rec["username"], "source": "app-only",
                   "by": actor})
        save_config()
        warn = (" " + " ".join(health["warnings"])) if health["warnings"] else ""
        return {"ok": True, "message": f"App-only password changed.{warn}",
                **users_payload()}
    if act in ("change_password", "update", "delete", "reset_password"):
        if is_app_only:
            return {"ok": False, "error": "This app has one app-only "
                    "admin — change its password above; role/delete "
                    "do not apply."}
        src = "kirranas-sso" if sso_rec else "host-pam"
        audit_log("users.edit_denied_source",
                  {"username": username, "source": src,
                   "action_tried": act, "by": actor})
        save_config()
        return {"ok": False, "error": f"{username} is a "
                f"{USER_SOURCES[src]['label']} user — "
                f"{USER_SOURCES[src]['note']}"}
    return {"ok": False, "error": "Unknown user action."}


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
<form id=f><input name=username id=username placeholder="Username" autocomplete=username required>
<div class=pwrow><input name=password id=password type=password placeholder="New password (min 8, passphrase 14+ best)" autocomplete=new-password required>
<button type=button class=eye aria-label="Show or hide password" onclick="toggleEye('password',this)">👁</button></div>
<div class=pwmeter aria-live=polite><div class=pwbar><div id=pwfill></div></div>
<span id=pwlabel>Password strength: —</span></div>
<ul id=pwchecks class=pwchecks>
<li id=ck-len>At least 8 characters (14+ passphrase is best)</li>
<li id=ck-mix>Mix of letters, numbers and symbols</li>
<li id=ck-common>Not a common/weak password</li>
<li id=ck-user>Not the same as the username</li>
<li id=ck-match>Both password boxes match</li></ul>
<p id=pwwarn class=pwwarn role=alert></p>
<div class=pwrow><input name=confirm id=confirm type=password placeholder="Confirm new password" autocomplete=new-password required>
<button type=button class=eye aria-label="Show or hide confirm password" onclick="toggleEye('confirm',this)">👁</button></div>
<p class=muted style="font-size:12px">Essential Eight password tips: use a long
unique passphrase (14+ characters), never reuse or share it, store it in a
password manager, and turn on MFA / a passkey wherever the app offers it.
Strength is checked on this device only — your password is never sent
anywhere for checking, logged, or stored in plain text.</p>
<button>Create own login</button></form>
<p><button class=alt onclick="skip()">Continue without own login (trusted LAN only)</button></p>
<script>
const H={'X-KirraBackup':'1','Content-Type':'application/json'};
const COMMON=new Set(__COMMON__);
const $=id=>document.getElementById(id);
function toggleEye(id,btn){const i=$(id);const show=i.type==='password';
 i.type=show?'text':'password';btn.textContent=show?'🙈':'👁';
 btn.title=show?'Hide password':'Show password';}
function isCommon(pw){const low=pw.toLowerCase();if(COMMON.has(low))return true;
 const core=low.replace(/[0-9\\W_]+$/,'');return core.length>=4&&COMMON.has(core);}
function pwHealth(pw,user){user=(user||'').trim().toLowerCase();const low=pw.toLowerCase();
 const classes=[/[a-z]/,/[A-Z]/,/\\d/,/[^A-Za-z0-9]/].filter(r=>r.test(pw)).length;
 const common=isCommon(pw),eq=!!user&&low===user,
  contains=!!user&&user.length>=3&&low.includes(user),
  rep=/(.)\\1\\1/.test(pw),
  seq=['1234','2345','3456','4567','5678','6789','abcd','bcde','qwer','wert','asdf','zxcv'].some(s=>low.includes(s));
 let score=Math.min(pw.length,20)*2+classes*8+(pw.length>=14?10:0)+(pw.length>=20?6:0);
 if(common)score-=45;if(eq)score-=60;else if(contains)score-=15;
 if(rep)score-=8;if(seq)score-=8;if(classes<=1)score-=10;
 score=Math.max(0,Math.min(100,score));
 let label=score<35?'Weak':score<60?'Fair':score<82?'Strong':'Excellent';
 const reasons=[];
 if(pw.length<8)reasons.push('Too short — use at least 8 characters (14+ as a passphrase is much stronger).');
 if(common)reasons.push('This is a common/weak password attackers try first — choose something unique.');
 if(eq)reasons.push('Password must not be the same as the username.');
 if(reasons.length)label='Weak';
 const warnings=[];
 if(!reasons.length&&(label==='Weak'||label==='Fair'))warnings.push(label+' only — a longer passphrase (14+ characters) would be much stronger.');
 if(contains&&!eq)warnings.push('It contains the username — avoid that.');
 if(rep||seq)warnings.push('Avoid repeats and sequences like aaa, 1234 or qwerty.');
 return{score,label,blocked:!!reasons.length,reasons,warnings,classes,common,eq};}
function renderPw(){const pw=$('password').value,cf=$('confirm').value;
 const h=pwHealth(pw,$('username').value);
 const colours={Weak:'#e5484d',Fair:'#f5a524',Strong:'#46a758',Excellent:'#30a46c'};
 $('pwfill').style.width=(pw?Math.max(h.score,4):0)+'%';
 $('pwfill').style.background=colours[h.label];
 $('pwlabel').textContent='Password strength: '+(pw?h.label+' ('+pw.length+' characters)':'—');
 const mark=(id,ok)=>{$(id).textContent=(ok?'✓ ':'✗ ')+$(id).textContent.replace(/^[✓✗] /,'');
  $(id).style.color=ok?'#7ee2a8':'#ffb3b8';};
 mark('ck-len',pw.length>=8);mark('ck-mix',h.classes>=3);
 mark('ck-common',!!pw&&!h.common);mark('ck-user',!!pw&&!h.eq);
 mark('ck-match',!!pw&&pw===cf);
 $('pwwarn').textContent=pw?[...h.reasons,...h.warnings,
  ...(cf&&pw!==cf?['Passwords do not match — type the same password in both boxes.']:[])].join(' '):'';
 return h;}
['username','password','confirm'].forEach(id=>$(id).addEventListener('input',renderPw));
renderPw();
document.getElementById('f').onsubmit=async e=>{e.preventDefault();
 const h=renderPw();
 if(h.blocked){$('pwwarn').textContent=h.reasons.join(' ');$('password').focus();return;}
 if($('password').value!==$('confirm').value){
  $('pwwarn').textContent='Passwords do not match — type the same password in both boxes.';
  $('confirm').focus();return;}
 if((h.label==='Weak'||h.label==='Fair')&&!confirm('This password is only '+h.label+'. '+
  h.warnings.join(' ')+' Use it anyway?'))return;
 const d=Object.fromEntries(new FormData(e.target));
 const r=await(await fetch('/api/setup',{method:'POST',headers:H,body:JSON.stringify(d)})).json();
 if(r.ok)location.href='/login';
 else{$('pwwarn').textContent=r.error||'Setup failed';}};
async function skip(){const r=await(await fetch('/api/setup',{method:'POST',headers:H,body:JSON.stringify({skip:true})})).json();
 if(r.ok)location.href='/';else alert(r.error||'Setup failed');}
</script>"""
        # Same common-password list the server enforces, so the live
        # meter and the server block agree exactly.
        body = body.replace("__COMMON__",
                            json.dumps(sorted(_COMMON_PASSWORDS)))
    else:
        title = "KirraBackup &amp; Sync — sign in"
        _sso_btn = ('<p><a href="/oidc/login"><button type=button '
                    'style="width:92%;font-size:16px">Continue with '
                    'KirraNAS (SSO)</button></a></p>'
                    if oidc_cfg()["issuer"] else "")
        body = _sso_btn + """<p>Sign in with this app's own login, or go back to KirraNAS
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
.pwrow{{display:flex;align-items:center;gap:4px}}.pwrow input{{flex:1}}
button.eye{{background:#4b3685;padding:8px 10px;margin:4px 0}}
.pwmeter{{display:flex;align-items:center;gap:10px;margin:8px 4px}}
.pwbar{{flex:1;height:10px;background:#140a29;border:1px solid #4b3685;border-radius:6px;overflow:hidden}}
#pwfill{{height:100%;width:0;transition:width .2s}}
.pwchecks{{margin:4px;padding-left:18px;font-size:13px}}
.pwwarn{{color:#ffb3b8;min-height:1em;margin:6px 4px}}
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
                    "/api/setup", "/api/login", "/api/logout",
                    "/oidc/login", "/oidc/callback"):
            return True
        _sess = session_user(self.headers.get("Cookie", ""))
        if _sess and _sess.get("via") == "kirranas":
            return True  # SSO: straight in, no own setup/login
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

    def _record_sso_header(self):
        user = (self.headers.get("X-KirraNAS-User") or "").strip()
        if user:
            groups = [g for g in re.split(
                r"[,; ]+", self.headers.get("X-KirraNAS-Groups") or "")
                if g]
            with LOCK:
                if record_sso_user(user, groups) and not DEMO:
                    save_config()

    def _public_base(self):
        cfg = oidc_cfg()
        if cfg["redirect_uri"]:
            return cfg["redirect_uri"].rsplit("/oidc/callback", 1)[0]
        proto = self.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip()
        host = (self.headers.get("X-Forwarded-Host")
                or self.headers.get("Host", "localhost"))
        return f"{proto}://{host}"

    def _oidc_login(self):
        cfg = oidc_cfg()
        if not cfg["issuer"]:
            self._send(302, b"", extra_headers={"Location": "/login"})
            return True
        state = secrets.token_urlsafe(16)
        _OIDC_STATES[state] = time.time()
        redirect_uri = cfg["redirect_uri"] or self._public_base() + "/oidc/callback"
        self._send(302, b"", extra_headers={
            "Location": oidc_authorize_url(cfg, redirect_uri, state)})
        return True

    def _oidc_callback(self):
        cfg = oidc_cfg()
        qs = urllib.parse.parse_qs(urlparse(self.path).query)
        code = qs.get("code", [""])[0]
        state = qs.get("state", [""])[0]
        if (not cfg["issuer"] or not code
                or _OIDC_STATES.pop(state, None) is None):
            self._send(200, _auth_page("login"))
            return True
        redirect_uri = cfg["redirect_uri"] or self._public_base() + "/oidc/callback"
        try:
            info = oidc_exchange(cfg, code, redirect_uri)
        except Exception as e:
            print(f"KirraBackup OIDC exchange failed: "
                  f"{type(e).__name__}: {e}", flush=True)
            self._send(200, _auth_page("login"))
            return True
        user = (info.get("preferred_username") or info.get("sub")
                or "kirranas-user")
        groups = info.get("groups") or []
        with LOCK:
            if record_sso_user(user, groups) and not DEMO:
                save_config()
        tok = new_session(user)
        SESSIONS[tok]["via"] = "kirranas"
        SESSIONS[tok]["role"] = ("admin" if "admin" in
                                 [str(g).casefold() for g in groups]
                                 else "viewer")
        self._send(302, b"", extra_headers={
            "Location": "/",
            "Set-Cookie": f"kirrabackup_session={tok}; Path=/; "
                          "HttpOnly; SameSite=Lax; Max-Age=43200"})
        return True

    def _do_get_gate(self, path):
        # Handle wrapper GET routes; True if fully handled.
        self._record_sso_header()
        if path == "/oidc/login":
            return self._oidc_login()
        if path == "/oidc/callback":
            return self._oidc_callback()
        """Handle wrapper GET routes; True if fully handled."""
        self._record_sso_header()
        if path == "/api/users":
            if login_required(self.headers.get("Cookie", "")):
                self._send_json(401, {"ok": False,
                                      "error": "login required"})
                return True
            from urllib.parse import parse_qs
            src = (parse_qs(urlparse(self.path).query).get("source")
                   or [""])[0]
            self._send_json(200, users_payload(src or None))
            return True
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
        self._record_sso_header()
        if path not in ("/api/setup", "/api/login", "/api/logout",
                        "/api/users"):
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
                                     data.get("password", ""),
                                     data.get("confirm")))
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
        elif path == "/api/users":
            if login_required(self.headers.get("Cookie", "")):
                self._send_json(401, {"ok": False,
                                      "error": "login required"})
                return True
            sess = session_user(self.headers.get("Cookie", ""))
            with LOCK:
                r = user_action(data, sess)
            self._send_json(200 if r.get("ok") else 400, r)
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
