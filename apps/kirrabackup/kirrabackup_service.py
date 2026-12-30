# KirraBackup & Sync 0.3.8 — embedded in KirraNAS (30 Dec 2026).
# Founder, concept and project management: Rasel Mahmud.
# Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com
"""KirraBackup & Sync Windows service + local dashboard (sample, one app:
backup jobs + sync pairs + multiple KirraNAS servers with secret keys).

Runs with no VM/LXC/KirraNAS: a Windows service (or Scheduled Task)
runs the scheduler; the dashboard is served on 127.0.0.1:8766 only and
the tray/GUI just opens it. Standalone by default; KirraNAS agent mode
additionally sends a sample heartbeat to the KirraNAS portal.
"""
import argparse, hashlib, json, re, os, secrets, socket, string, subprocess, threading, time, urllib.error, urllib.parse, urllib.request, uuid, webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent))
from engine import (Store, VERSION, is_due, next_run, rclone_path, run_job,
    classify_destination, test_destination, validate_job, mark_external_drive,
    normalize_rclone_options, run_capture,
    sign_agent_request, protect_secret, unprotect_secret,
    new_agent_token, new_totp_secret, otpauth_uri, verify_totp)
from dashboard import HTML as _HTML
try:
    import agent_downloads as _agent_downloads
except Exception:
    _agent_downloads = None
try:
    from help_images import HELP_IMAGES
except Exception:
    HELP_IMAGES = {}
HTML = _HTML
for _k, _v in HELP_IMAGES.items():
    HTML = HTML.replace("__HELP_IMG_" + _k + "__", _v)

PORT = 8766
store = Store()
running = set()
service_mode = False

def job_state(jid):
    return store.state.setdefault("jobs", {}).setdefault(jid, {"status": "idle", "progress": 0})

EMBEDDED_SERVER_ID = "this-kirranas"

def embedded_nas():
    """This KirraNAS, when running embedded inside it (Rasel, 30 Dec
    2026): KirraNAS passes its name/address in the environment (the
    embedded app.py wrapper fills them from the host when unset), so
    the NAS auto-connects — no address or secret key to paste.
    Standalone (Windows PC) has neither variable and stays manual."""
    url = os.environ.get("KIRRABACKUP_EMBEDDED_NAS_URL", "").strip().rstrip("/")
    if not url and store.config.get("kirranas_embedded"):
        # Embedded wrapper marker: address from the OIDC issuer
        # KirraNAS provisioned, else this host's portal address.
        url = (os.environ.get("KIRRABACKUP_OIDC_ISSUER", "").strip().rstrip("/")
               or f"https://{socket.gethostname() or 'kirranas'}:8768")
    if not url:
        return None
    name = os.environ.get("KIRRABACKUP_EMBEDDED_NAS_NAME", "").strip()
    if not name:
        host = socket.gethostname() or ""
        # Docker container ids are not a NAS name.
        name = host if host and not re.fullmatch(r"[0-9a-f]{12}", host) else "KirraNAS"
    return {"name": name, "url": url}

def servers():
    cfg = store.config
    if not cfg.get("servers") and cfg.get("kirranas_url"):  # migrate legacy single
        cfg["servers"] = [{"id": uuid.uuid4().hex[:8], "name": "KirraNAS",
            "url": cfg["kirranas_url"], "token": cfg.get("kirranas_token", ""),
            "status": "disconnected"}]
        store.save_config()
    lst = cfg.setdefault("servers", [])
    nas = embedded_nas()
    if nas:
        # Auto-register this NAS first, connected, token-free (local
        # trust: same machine, Gatekeeper/SSO in front). Idempotent:
        # refresh name/address/status, never duplicate, keep manual
        # servers for other KirraNAS untouched.
        entry = next((s for s in lst if s.get("id") == EMBEDDED_SERVER_ID), None)
        want = {"id": EMBEDDED_SERVER_ID,
                "name": f"This KirraNAS ({nas['name']})",
                "url": nas["url"], "token": "", "embedded": True,
                "status": "connected"}
        if entry is None:
            want["last_seen"] = datetime.now().isoformat(timespec="seconds")
            lst.insert(0, want); store.save_config()
            store.log("This KirraNAS auto-connected",
                      "Embedded in KirraNAS — no secret key needed.")
        elif any(entry.get(k) != v for k, v in want.items()):
            entry.update(want); entry.pop("error", None)
            entry["last_seen"] = datetime.now().isoformat(timespec="seconds")
            store.save_config()
        if lst[0].get("id") != EMBEDDED_SERVER_ID:
            lst.remove(entry); lst.insert(0, entry); store.save_config()
        cfg["mode"] = "kirranas"
    return lst

def _nas_post(server, path, payload, timeout=5):
    """POST to a KirraNAS with its secret key, KirraWatch-agent style:
    X-KirraBackup-Token + Authorization: Bearer <secret>. Returns (ok, msg)."""
    body = json.dumps(payload).encode()
    secret = unprotect_secret(server.get("token", ""))
    if not store.config.get("agent_id"):
        store.config["agent_id"] = uuid.uuid4().hex; store.save_config()
    ts, nonce = str(int(time.time())), secrets.token_hex(16)
    sig = sign_agent_request(secret, body, store.config["agent_id"], ts, nonce)
    req = urllib.request.Request(server["url"].rstrip("/") + path, data=body,
        headers={"Content-Type": "application/json",
                 "X-KirraBackup-Token": secret,
                 "Authorization": "Bearer " + secret,
                 "X-Kirra-Agent-Id": store.config["agent_id"],
                 "X-Kirra-Device": str(store.config.get("device_name", "")),
                 "X-Kirra-Timestamp": ts, "X-Kirra-Nonce": nonce,
                 "X-Kirra-Signature": sig})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return (200 <= r.status < 300), f"KirraNAS answered HTTP {r.status}."
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, "KirraNAS reachable but secret key rejected — check the key in KirraNAS portal."
        if e.code == 404:
            return True, "KirraNAS reachable (portal answered; heartbeat endpoint not in this KirraNAS build yet)."
        return False, f"KirraNAS answered HTTP {e.code}."
    except Exception as e:
        return False, f"Cannot reach KirraNAS at {server.get('url','')}: {e}"

def test_server(server):
    if server.get("embedded") or server.get("id") == EMBEDDED_SERVER_ID:
        return True, ("🟢 This KirraNAS is auto-connected — KirraBackup "
                      "runs inside it, so no secret key is needed.")
    if not server.get("url"): return False, "Enter the KirraNAS address first."
    if not unprotect_secret(server.get("token","")): return False, "Paste the secret key from KirraNAS portal (Settings → Security → Agent keys) first."
    return _nas_post(server, "/api/agent/backup-heartbeat",
        {"app": "kirrabackup", "version": VERSION, "test": True,
         "device": store.config.get("device_name")})

def heartbeat():
    for srv in servers():
        if srv.get("embedded"):  # local: nothing to report over HTTP
            srv["status"] = "connected"
            srv["last_seen"] = datetime.now().isoformat(timespec="seconds")
            continue
        if srv.get("status") != "connected": continue
        ok, msg = _nas_post(srv, "/api/agent/backup-heartbeat",
            {"app": "kirrabackup", "version": VERSION,
             "device": store.config.get("device_name"),
             "jobs": store.state.get("jobs", {})})
        if ok:
            srv["last_seen"] = datetime.now().isoformat(timespec="seconds"); srv.pop("error", None)
        else:  # never block a backup on reporting
            srv["error"] = msg
            store.log(f"KirraNAS report failed: {srv.get('name','')}", msg, "warning")
    store.save_config()

def _fmt_bytes(n):
    n = float(n or 0)
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB": return f"{n:.1f} {unit}" if unit != "bytes" else f"{int(n)} bytes"
        n /= 1024

def _result_summary(job, dry, result):
    eng = result.get("engine", "")
    if eng == "builtin":
        return (f"{'Dry-run OK — nothing copied. Would copy' if dry else 'OK — copied'} "
                f"{result.get('files_copied',0)} file(s) ({_fmt_bytes(result.get('bytes',0))}), "
                f"skipped {result.get('files_skipped',0)} unchanged, "
                f"{'would delete' if dry else 'deleted'} {result.get('deleted',0)} extra at destination.")
    if eng == "rclone":
        return ("Dry-run OK — rclone checked the plan, nothing copied. See shell log below."
                if dry else "OK — rclone finished. See shell log below for transferred files.")
    if result.get("dry_run"):
        return f"Dry-run OK — {eng} plan checked, nothing copied."
    return f"OK — {eng or 'backup'} finished. See shell log below."

def _shell_name(job):
    eng = job.get("engine", "")
    if eng == "duplicati": return "Duplicati shell"
    if eng == "urbackup": return "UrBackup shell"
    if eng in ("rclone_versioned", "rclone_sync") or job.get("use_rclone") == "always": return "rclone shell"
    if job.get("use_rclone") == "never": return "Kirra shell"
    return "rclone shell" if rclone_path() else "Kirra shell"

def _console(st, line):
    if not line: return
    st.setdefault("console", []).append(
        {"time": datetime.now().strftime("%H:%M:%S"), "line": str(line)[:500]})
    st["console"] = st["console"][-300:]

def start_execute(job, dry=False):
    """Claim + initialise synchronously so Run now confirms instantly,
    even if the job finishes (or fails) in under a second."""
    jid = job["id"]; st = job_state(jid)
    if jid in running:
        return False, f"“{job.get('name','job')}” is already running — watch the shell window at the bottom."
    err = validate_job(job)
    if err:
        st.update(status="error", progress=0, current="Blocked before starting",
                  result=err, finished_at=datetime.now().isoformat(timespec="seconds"))
        st["console"] = []
        _console(st, "🔴 Blocked before starting: " + err)
        store.save_state()
        store.log(f"Backup blocked: {job.get('name','job')}", err, "error")
        return False, err
    running.add(jid)
    now = datetime.now()
    st.update(status="dry-run" if dry else "running", progress=0,
              current="Starting…", result="Running… watch the shell window at the bottom.",
              started_at=now.isoformat(timespec="seconds"), finished_at=None,
              duration_sec=None, dry_run=bool(dry), shell=_shell_name(job),
              run_id=uuid.uuid4().hex[:8], console=[])
    _console(st, f"{'Dry-run' if dry else 'Run'} started: {job.get('name','job')}")
    _console(st, f"{job.get('source','')} -> {job.get('destination','')} "
                 f"({job.get('mode','incremental')}, {st['shell']})")
    store.save_state()
    store.log(f"{'Dry-run' if dry else 'Backup'} started: {job.get('name','job')}",
              f"{job.get('source','')} -> {job.get('destination','')} · {st['shell']}")
    threading.Thread(target=_execute_claimed, args=(job, dry), daemon=True).start()
    return True, (f"🟢 {'Dry-run' if dry else 'Run'} started: {job.get('name','job')} — "
                  "progress + shell log are in the window at the bottom.")

def _execute_claimed(job, dry=False):
    jid = job["id"]; st = job_state(jid)
    started = time.time(); last_save = [0.0]
    def progress(pct, msg="", detail=""):
        st.update(progress=max(0, min(100, int(pct))), current=msg or st.get("current", ""))
        _console(st, detail)
        now = time.time()
        if now - last_save[0] >= 0.5:  # in-memory state is live; throttle disk writes
            last_save[0] = now; store.save_state()
    try:
        result = run_job(store, job, dry, progress)
        summary = _result_summary(job, dry, result)
        st.update(status="idle", progress=100, current="Done ✔",
                  last_run=datetime.now().isoformat(timespec="seconds"),
                  finished_at=datetime.now().isoformat(timespec="seconds"),
                  duration_sec=round(time.time() - started, 1), result=summary)
        _console(st, "✅ " + summary)
        nxt = next_run(job); st["next_run"] = nxt.isoformat(timespec="seconds") if nxt else None
        store.log(f"{'Dry-run' if dry else 'Backup'} finished: {job['name']}", summary)
    except Exception as e:
        st.update(status="error", current="Failed — see shell log",
                  finished_at=datetime.now().isoformat(timespec="seconds"),
                  duration_sec=round(time.time() - started, 1), result=str(e))
        _console(st, "🔴 Failed: " + str(e))
        store.log(f"Backup needs attention: {job['name']}", str(e), "error")
    finally:
        running.discard(jid); store.save_state(); heartbeat()

def execute(job, dry=False):
    """Blocking form for --once / scheduler compatibility."""
    ok, msg = start_execute(job, dry)
    if not ok: return False
    while job["id"] in running: time.sleep(0.2)
    return True

def scheduler():
    while True:
        for job in list(store.config.get("jobs", [])) + list(store.config.get("sync_pairs", [])):
            st = job_state(job["id"])
            if job["id"] not in running and is_due(job, st):
                start_execute(job)
        time.sleep(20)

def _rclone_remotes():
    exe=rclone_path()
    if not exe: return []
    try:
        out=run_capture([exe,"listremotes"],timeout=10)
        return [x.rstrip(":") for x in out.stdout.splitlines() if x.strip()]
    except Exception: return []

# --- rclone remotes: type-specific connection details, test, share list ---
REMOTE_TYPES = {
 "smb":    [("host","Server IP/host",1),("user","Username",0),("pass","Password",0),("domain","Domain (optional)",0)],
 "sftp":   [("host","Server IP/host",1),("port","Port (22)",0),("user","Username",1),("pass","Password",0),("key_file","Key file path (optional)",0)],
 "webdav": [("url","URL https://…",1),("user","Username",0),("pass","Password",0),("vendor","Vendor (other/nextcloud/owncloud)",0)],
 "s3":     [("provider","Provider (AWS/Minio/…)",0),("access_key_id","Access key ID",1),("secret_access_key","Secret access key",1),("region","Region",0),("endpoint","Endpoint (optional)",0)],
 "b2":     [("account","Account ID / key ID",1),("key","Application key",1)],
 "drive":  [("client_id","Client ID (optional)",0),("client_secret","Client secret (optional)",0)],
 "onedrive":[("client_id","Client ID (optional)",0),("client_secret","Client secret (optional)",0)],
 "dropbox":[("client_id","Client ID (optional)",0),("client_secret","Client secret (optional)",0)],
 "box":    [("client_id","Client ID (optional)",0),("client_secret","Client secret (optional)",0)],
 "pcloud": [("client_id","Client ID (optional)",0),("client_secret","Client secret (optional)",0)],
}
OAUTH_TYPES = {"drive","onedrive","dropbox","box","pcloud"}
OBSCURE_KEYS = {"pass","secret_access_key","key","client_secret"}

def _remote_pairs(typ, details):
    """Whitelisted type-specific fields -> rclone config key=value pairs.
    Returns (pairs, error). Secrets are obscured by caller, never logged."""
    spec = REMOTE_TYPES.get(typ)
    if spec is None: return None, f"Unknown remote type {typ}."
    details = details or {}; pairs = []
    for key, label, required in spec:
        val = str(details.get(key, "") or "").strip()
        if required and not val:
            return None, f"{typ.upper()} needs: {label}. Fill the connection details for the selected type, then Test connection."
        if val: pairs.append((key, val))
    if typ == "webdav" and not any(k == "vendor" for k, _ in pairs):
        pairs.append(("vendor", "other"))
    if typ == "s3" and not any(k == "provider" for k, _ in pairs):
        pairs.append(("provider", "AWS"))
    return pairs, ""

def _remote_types():
    exe = rclone_path()
    if not exe: return {}
    try:
        out = run_capture([exe, "config", "dump"], timeout=15)
        dump = json.loads(out.stdout or "{}")
        return {k: (v or {}).get("type", "") for k, v in dump.items()}  # type only, secrets never leave rclone config
    except Exception:
        return {r: "" for r in _rclone_remotes()}

def _obscure(exe, val):
    out = run_capture([exe, "obscure", val], timeout=10)
    return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else val

def _config_create(exe, name, typ, pairs, update=False):
    args = []
    for k, v in pairs:
        args += [k, _obscure(exe, v) if k in OBSCURE_KEYS else v]
    cmd = [exe, "config", "update" if update else "create", name] + ([] if update else [typ]) + args + ["--non-interactive"]
    return run_capture(cmd, timeout=30)

def _list_remote(name):
    """Test a configured remote and list its top-level shares/folders.
    For SMB the top level IS the share list (e.g. backup, media)."""
    exe = rclone_path()
    if not exe: return False, "rclone not found on this PC.", []
    try:
        out = run_capture([exe, "lsjson", name + ":", "--dirs-only", "--max-depth", "1"], timeout=25)
    except Exception as e:
        return False, f"Remote {name}: did not answer — {e}", []
    if out.returncode != 0:
        err = (out.stderr or out.stdout or "").strip().splitlines()
        return False, f"🔴 Connection failed for {name}: — check host/username/password. " + (err[-1][:200] if err else ""), []
    try: items = json.loads(out.stdout or "[]")
    except Exception: items = []
    shares = [{"name": i["Name"], "path": f"{name}:{i['Name']}"} for i in items if i.get("IsDir")][:200]
    what = "share(s)" if _remote_types().get(name) == "smb" else "folder(s)"
    return True, f"🟢 Connected to {name}: — {len(shares)} {what} visible. Pick one with 📁 Browse to select a folder.", shares

def _test_remote_details(name, typ, details):
    """Test BEFORE saving: create a throwaway temp remote with the entered
    details, list shares/folders, delete it. Real name is untouched."""
    exe = rclone_path()
    if not exe: return False, "rclone not found on this PC — install rclone first.", []
    if typ in OAUTH_TYPES:
        return False, f"{typ} signs in in the browser (OAuth) — press ＋ Add remote, finish sign-in in the Shell window, then ↻ Refresh + Test to list folders.", []
    pairs, err = _remote_pairs(typ, details)
    if err: return False, err, []
    if not pairs:
        if name and name in _rclone_remotes(): return _list_remote(name)
        return False, "Enter the connection details for the selected type first, then Test connection.", []
    tmp = "kirra-test-" + uuid.uuid4().hex[:8]
    try:
        out = _config_create(exe, tmp, typ, pairs)
        if out.returncode != 0:
            return False, "rclone rejected the details: " + (out.stderr or "").strip()[:200], []
        ok, msg, shares = _list_remote(tmp)
        shares = [{"name": sh["name"], "path": f"{name or tmp}:{sh['name']}"} for sh in shares]
        msg = msg.replace(tmp + ":", (name or "remote") + ":")
        if ok: msg += " Test only — press ＋ Add remote to save it."
        return ok, msg, shares
    finally:
        run_capture([exe, "config", "delete", tmp], timeout=15)


def _saved_remotes(configured, types, remote_shares):
    """Saved remotes list: rclone-config remotes + remembered-share remotes
    (ip3/ip4) so Edit/Delete always show, even if service can't see config."""
    remotes = [{"name": n, "type": types.get(n, ""), "source": "rclone"} for n in configured]
    seen = {r["name"] for r in remotes}
    for sh in remote_shares or []:
        n = sh.get("remote")
        if n and n not in seen:
            seen.add(n)
            remotes.append({"name": n, "type": sh.get("type", ""), "source": "remembered",
                            "shares": sum(1 for x in remote_shares if x.get("remote") == n)})
    return remotes

def _remember_remote_shares(name, typ, shares, ok=True):
    """Persist connected remote shares so the left panel + Overview show
    them after Add remote and across restarts. No secrets stored."""
    if not name: return
    items = [{"remote": name, "type": typ or "", "name": sh.get("name") or name,
              "path": sh.get("path") or f"{name}:",
              "status": "connected" if ok else "failed",
              "last_seen": datetime.now().isoformat(timespec="seconds")}
             for sh in (shares or [])]
    if not items:
        items = [{"remote": name, "type": typ or "", "name": name, "path": name + ":",
                  "status": "connected" if ok else "failed",
                  "last_seen": datetime.now().isoformat(timespec="seconds")}]
    kept = [x for x in store.config.get("remote_shares", []) if x.get("remote") != name]
    store.config["remote_shares"] = kept + items
    store.save_config()

def _norm_server_url(url, default_port):
    url=(url or "").strip().rstrip("/")
    if not url: return ""
    if not re.match(r"^https?://",url): url="http://"+url
    rest=url.split("://",1)[1]
    if ":" not in rest.split("/")[0]: url=url.rstrip("/")  # keep path-less
    host=rest.split("/")[0]
    if ":" not in host:
        url=url.replace(host,f"{host}:{default_port}",1)
    return url.rstrip("/")

def _http_json(url, data=None, headers=None, timeout=10):
    body=None; hd={"User-Agent":"KirraBackup/"+VERSION}
    if data is not None:
        body=json.dumps(data).encode(); hd["Content-Type"]="application/json"
    hd.update(headers or {})
    req=urllib.request.Request(url,data=body,headers=hd)
    try:
        with urllib.request.urlopen(req,timeout=timeout) as r:
            raw=r.read().decode(errors="replace")
            try: return r.status,json.loads(raw or "{}")
            except Exception: return r.status,{"raw":raw[:500]}
    except urllib.error.HTTPError as e:
        raw=e.read().decode(errors="replace") if e.fp else ""
        try: return e.code,json.loads(raw or "{}")
        except Exception: return e.code,{"raw":raw[:500]}

def test_backup_server(typ,url,username,password):
    """Real connect mechanism: Duplicati REST API login + backups list;
    UrBackup web API salt/login + status. Returns (ok,msg,detail)."""
    password=unprotect_secret(password or "")
    try:
        if typ=="duplicati":
            base=_norm_server_url(url,8200)
            if not base: return False,"Enter the Duplicati server address first (e.g. http://192.168.11.5:8200).",""
            if password:
                code,resp=_http_json(base+"/api/v1/auth/login",{"Password":password,"RememberMe":False})
                token=(resp or {}).get("AccessToken") or (resp or {}).get("accessToken") or ""
                if code in (401,403) or not token:
                    return False,f"Duplicati answered at {base} but the interface password was rejected — check Settings → interface password in Duplicati.",""
                code2,backups=_http_json(base+"/api/v1/backups",headers={"Authorization":"Bearer "+token})
                n=len(backups) if isinstance(backups,list) else len((backups or {}).get("backups",[])) if isinstance(backups,dict) else 0
                return True,f"🟢 Connected to Duplicati at {base} — login OK, {n} backup job(s) visible.",f"{n} backup job(s)"
            code,resp=_http_json(base+"/api/v1/serverstate")
            if code==200: return True,f"🟢 Connected to Duplicati at {base} — server state answered (no password set).",""
            if code in (401,403): return False,f"Duplicati answered at {base} but needs its interface password — enter it, then Test again.",""
            return False,f"Duplicati at {base} answered HTTP {code} — check address/port (default 8200) and that the web service allows this host.",""
        if typ=="urbackup":
            base=_norm_server_url(url,55414)
            if not base: return False,"Enter the UrBackup server address first (e.g. http://192.168.11.5:55414).",""
            x=base if base.endswith("/x") else base+"/x"
            ses=""
            if username:
                code,salt=_http_json(x+"?a=salt&username="+urllib.parse.quote(username))
                if not isinstance(salt,dict) or "salt" not in salt:
                    return False,f"UrBackup answered at {base} but login salt was not returned — check username and that this is the UrBackup web interface (port 55414).",""
                ses=str(salt.get("ses",""))
                pw=hashlib.md5((str(salt["salt"])+hashlib.md5(password.encode()).hexdigest()).encode()).hexdigest()
                q=urllib.parse.urlencode({"a":"login","username":username,"password":pw,"ses":ses})
                code,resp=_http_json(x+"?"+q)
                if not (isinstance(resp,dict) and resp.get("success")):
                    return False,f"UrBackup answered at {base} but username/password was rejected — check the UrBackup web login.",""
            code,st=_http_json(x+"?a=status"+(("&ses="+urllib.parse.quote(ses)) if ses else ""))
            clients=(st or {}).get("status",[]) if isinstance(st,dict) else []
            if code!=200 or not isinstance(st,dict) or "status" not in st:
                return False,f"UrBackup at {base} answered HTTP {code} but status was not returned — login may be required (enter username/password).",""
            online=sum(1 for c in clients if isinstance(c,dict) and c.get("online"))
            return True,f"🟢 Connected to UrBackup at {base} — {len(clients)} client(s), {online} online.",f"{len(clients)} client(s), {online} online"
        return False,"Pick Duplicati or UrBackup first.",""
    except Exception as e:
        label="Duplicati" if typ=="duplicati" else "UrBackup"
        return False,f"Cannot reach {label} at {url} — check the server is on, address/port and firewall. ({e})",""

def _mapped_shares():
    """Connected network shares: mapped drives (net use) + configured KirraNAS hosts + shares already used in jobs."""
    shares=[]
    if os.name=="nt":
        try:
            out=run_capture(["net","use"],timeout=10).stdout
            for line in out.splitlines():
                m=re.search(r"([A-Z]:)\s+(\\\\\S+)",line)
                if m: shares.append({"name":f"{m.group(1)} → {m.group(2)}","path":m.group(2),"dir":True,"kind":"share"})
        except Exception: pass
    seen={x["path"].lower() for x in shares}
    for srv in store.config.get("servers",[]):
        host=re.sub(r"^https?://","",srv.get("url","")).split(":")[0].split("/")[0]
        if host:
            p="\\\\"+host
            if p.lower() not in seen:
                shares.append({"name":f"🌐 {srv.get('name','KirraNAS')} ({p}) — pick a share","path":p,"dir":True,"kind":"share"});seen.add(p.lower())
    for sh in store.config.get("shares",[]):
        v=str(sh.get("path",""))
        if v and v.lower() not in seen:
            shares.append({"name":f"🌐 {sh.get('type','share').upper()} {v}","path":v,"dir":True,"kind":"share"});seen.add(v.lower())
    for j in store.config.get("jobs",[])+store.config.get("sync_pairs",[]):
        for key in ("source","destination"):
            v=str(j.get(key,""))
            if v.startswith("\\\\") and v.lower() not in seen:
                shares.append({"name":f"🌐 {v}","path":v,"dir":True,"kind":"share"});seen.add(v.lower())
    return shares

def _browse_rclone(path):
    exe=rclone_path()
    if not exe: return {"error":"rclone not found on this PC — install rclone to browse cloud remotes."}
    try:
        out=run_capture([exe,"lsjson",path,"--max-depth","1"],timeout=25)
        if out.returncode!=0: return {"error":"rclone could not list "+path+": "+(out.stderr.strip()[:200] or "check the remote sign-in")}
        items=json.loads(out.stdout or "[]")
    except Exception as e: return {"error":f"rclone browse failed: {e}"}
    base=path if path.endswith(":") or path.endswith("/") else path+"/"
    entries=[{"name":i["Name"],"path":base+i["Name"],"dir":bool(i.get("IsDir")),"kind":"remote"} for i in items[:500]]
    parent=path.rsplit("/",1)[0] if "/" in path.split(":",1)[1] else ""
    return {"path":path,"parent":parent,"entries":entries,"remote":True}

def browse(path):
    """Folder/file picker: this PC + connected network shares + rclone remotes (127.0.0.1-only)."""
    path=(path or "").strip()
    if re.match(r"^[A-Za-z][A-Za-z0-9_-]*:",path) and not re.match(r"^[A-Za-z]:[\\/]",path):
        return _browse_rclone(path)
    if not path:
        entries=[{"name":"🏠 "+str(Path.home()),"path":str(Path.home()),"dir":True,"kind":"pc"}]
        for d in string.ascii_uppercase:
            root=f"{d}:\\"
            if os.path.exists(root): entries.append({"name":"💽 "+root,"path":root,"dir":True,"kind":"pc"})
        entries+=_mapped_shares()
        entries+=[{"name":f"☁ {r}: (rclone remote)","path":r+":","dir":True,"kind":"remote"} for r in _rclone_remotes()]
        return {"path":"","parent":None,"entries":entries,
                "hint":"This PC, connected network shares and rclone remotes are all listed — click to browse. You can also type \\\\server\\share above and press Go."}
    p=Path(path)
    if p.is_file(): p=p.parent
    if not p.is_dir(): return {"error":f"Not found or no access: {path} — check the share is connected / other computer is on."}
    entries=[]
    try:
        for child in sorted(p.iterdir(),key=lambda x:(not x.is_dir(),x.name.lower())):
            try: entries.append({"name":child.name,"path":str(child),"dir":child.is_dir()})
            except OSError: pass
    except OSError as e: return {"error":str(e)}
    parent=str(p.parent) if str(p.parent)!=str(p) else ""
    return {"path":str(p),"parent":parent,"entries":entries[:500]}


JOB_FIELDS = ("name","source","destination","dest_kind","mode","schedule","time",
    "interval_minutes","weekday","days","cron","engine","encryption",
    "retention_days","server_id","confirm_mirror","use_rclone","enabled",
    "transfers","bwlimit","checksum","exclude","rclone_options")
def _clean_job(data, base=None):
    """Whitelisted job fields + validated/normalised rclone_options.
    Returns (job, error). base=existing job for in-place edit (id and
    history/state are preserved by caller)."""
    job = dict(base or {})
    for k in JOB_FIELDS:
        if k in data: job[k] = data[k]
    job.setdefault("enabled", True); job.setdefault("use_rclone", "auto")
    job["name"] = str(job.get("name") or "Backup job").strip()[:120]
    job["source"] = str(job.get("source") or "").strip()
    job["destination"] = str(job.get("destination") or "").strip()
    job["dest_kind"] = classify_destination(job["destination"], job.get("dest_kind",""))
    opts, err = normalize_rclone_options(job)
    if err: return None, err
    opts.pop("_custom_tokens", None)
    job["rclone_options"] = opts
    # keep legacy mirrors in sync for older readers
    job["transfers"] = opts["transfers"]; job["bwlimit"] = opts["bwlimit"]
    job["checksum"] = opts["checksum"]; job["exclude"] = opts["exclude"]
    err = validate_job(job)
    if err: return None, err
    return job, ""

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path == "/api/agent-downloads":
            if _agent_downloads is None:
                body = json.dumps({"error": "agent_downloads module missing"}).encode()
                self.send_response(503)
            else:
                body = json.dumps(_agent_downloads.manifest()).encode()
                self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body); return
        if self.path.startswith("/api/agent-downloads/"):
            name = self.path.rsplit("/", 1)[-1].split("?")[0]
            path = _agent_downloads.resolve(name) if _agent_downloads else None
            if path is None:
                body = json.dumps({"error": "Setup EXE and MSI only. That file is "
                    "not hosted on this server yet (or its bytes do not match the "
                    "published SHA-256). Place the exact verified file in the "
                    "agent-downloads folder, or take the same Setup EXE/MSI from "
                    "the GitHub release; no placeholder binary is served."}).encode()
                self.send_response(404); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body); return
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("X-Checksum-Sha256", hashlib.sha256(data).hexdigest())
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data))); self.end_headers()
            self.wfile.write(data); return
        if self.path == "/api/state":
            servers()  # auto-register This KirraNAS before copying
            cfg = json.loads(json.dumps(store.config))
            cfg["embedded_nas"] = embedded_nas()
            cfg["kirranas_token"] = "***" if cfg.get("kirranas_token") else ""
            for sh in cfg.get("shares", []): sh["password"] = "***" if sh.get("password") else ""
            for bs in cfg.get("backup_servers", []): bs["password"] = "***" if bs.get("password") else ""
            for s in cfg.get("servers", []):
                s["token"] = "***" if s.get("token") else ""  # secret never shown back
            cfg["agent_token"] = "***" if cfg.get("agent_token") else ""
            # (servers() already ran above; embedded entry has no token)
            sec = cfg.get("security") or {}
            cfg["security"] = {"totp_enabled": bool(sec.get("totp_enabled")),
                               "require_totp_privileged": bool(sec.get("require_totp_privileged"))}
            self.send_json({"config": cfg, "state": store.state,
                            "rclone": rclone_path(), "service": service_mode,
                            "version": VERSION})
        else:
            body = HTML.encode()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body)
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/api/jobs":
            job, err = _clean_job(data)
            if err: return self.send_json({"error": err, "message": err})
            job["id"] = uuid.uuid4().hex[:8]
            store.config.setdefault("jobs", []).append(job); store.save_config()
            nxt = next_run(job); job_state(job["id"])["next_run"] = \
                nxt.isoformat(timespec="seconds") if nxt else None
            store.log(f"Job added: {job.get('name','job')}",
                      f"{job.get('source')} -> {job.get('destination')}")
            return self.send_json({"ok": True, "id": job["id"], "message": "🟢 Job added."})
        elif self.path == "/api/run":
            pool = store.config.get("sync_pairs", []) if data.get("kind") == "pair" else store.config.get("jobs", [])
            job = next((j for j in pool if j["id"] == data.get("id")), None)
            if not job:
                return self.send_json({"ok": False, "message": "Job not found — refresh the dashboard and try again."})
            ok, msg = start_execute(job, bool(data.get("dry")))
            return self.send_json({"ok": ok, "started": ok, "id": job["id"],
                                   "dry": bool(data.get("dry")), "message": msg})
        elif self.path == "/api/toggle":
            for j in store.config.get("jobs", []) + store.config.get("sync_pairs", []):
                if j["id"] == data.get("id"): j["enabled"] = not j.get("enabled", True)
            store.save_config()
        elif self.path == "/api/test-destination":
            # UNC / external drives can hang: run with a timeout, plain result.
            box = {}
            t = threading.Thread(target=lambda: box.update(
                test_destination(data.get("path",""), data.get("kind",""), data.get("label",""))), daemon=True)
            t.start(); t.join(12)
            return self.send_json(box or {"ok": False, "message": "Destination did not answer in 12 seconds — check the drive is plugged in / other computer is on and sharing."})
        elif self.path == "/api/mark-drive":
            return self.send_json(mark_external_drive(data.get("path",""), data.get("label","")))
        elif self.path == "/api/browse":
            box={}
            t=threading.Thread(target=lambda: box.update(browse(data.get("path",""))),daemon=True)
            t.start(); t.join(30)
            return self.send_json(box or {"error":"That share/remote did not answer in 30 seconds — check it is connected, then try again."})
        elif self.path == "/api/mkdir":
            if re.match(r"^[A-Za-z][A-Za-z0-9_-]*:",data.get("parent","")) and not re.match(r"^[A-Za-z]:[\\/]",data.get("parent","")):
                exe=rclone_path(); name=(data.get("name") or "").strip()
                if not exe or not name: return self.send_json({"error":"Invalid remote folder."})
                target=data["parent"].rstrip("/")+"/"+name
                out=run_capture([exe,"mkdir",target],timeout=25)
                return self.send_json({"ok":True,"path":target} if out.returncode==0 else {"error":out.stderr.strip()[:200]})
            parent=Path(data.get("parent","")); name=(data.get("name") or "").strip()
            if not parent.is_dir() or not name or any(c in name for c in '/\\:*?"<>|'):
                return self.send_json({"error":"Invalid folder name or parent."})
            target=parent/name
            try: target.mkdir(exist_ok=False)
            except OSError as e: return self.send_json({"error":str(e)})
            return self.send_json({"ok":True,"path":str(target)})
        elif self.path in ("/api/sync-pairs",):
            job, err = _clean_job(data)
            if err: return self.send_json({"error": err, "message": err})
            job["id"] = uuid.uuid4().hex[:8]
            store.config.setdefault("sync_pairs", []).append(job); store.save_config()
            nxt = next_run(job); job_state(job["id"])["next_run"] = \
                nxt.isoformat(timespec="seconds") if nxt else None
            store.log(f"Sync pair added: {job.get('name','pair')}",
                      f"{job.get('source')} -> {job.get('destination')}")
            return self.send_json({"ok": True, "id": job["id"], "message": "🟢 Sync pair added."})
        elif self.path == "/api/delete-job":
            key = "sync_pairs" if data.get("kind") == "pair" else "jobs"
            store.config[key] = [j for j in store.config.get(key, []) if j["id"] != data.get("id")]
            store.save_config(); store.log("Removed " + ("sync pair" if key == "sync_pairs" else "backup job"))
        elif self.path in ("/api/jobs/edit", "/api/sync-pairs/edit", "/api/edit-job"):
            key = "sync_pairs" if (data.get("kind") == "pair" or "sync-pairs" in self.path) else "jobs"
            pool = store.config.setdefault(key, [])
            idx = next((i for i, j in enumerate(pool) if j["id"] == data.get("id")), None)
            if idx is None:
                return self.send_json({"ok": False, "error": "Job not found — refresh and try again.",
                                       "message": "Job not found — refresh and try again."})
            if data.get("id") in running:
                msg = "That job is running now — wait for it to finish (or watch the shell), then Edit."
                return self.send_json({"ok": False, "error": msg, "message": msg})
            old = pool[idx]
            job, err = _clean_job(data, base=old)  # in place: same id, no duplicate
            if err: return self.send_json({"ok": False, "error": err, "message": err})
            job["id"] = old["id"]
            pool[idx] = job; store.save_config()
            nxt = next_run(job)
            st = job_state(job["id"])  # history/console/last_run preserved
            st["next_run"] = nxt.isoformat(timespec="seconds") if nxt else None
            store.save_state()
            label = "Sync pair" if key == "sync_pairs" else "Backup job"
            store.log(f"{label} edited: {job.get('name','job')}",
                      f"{job.get('source')} -> {job.get('destination')} · "
                      f"{job.get('mode')} · {job.get('schedule')} {job.get('time','')}")
            return self.send_json({"ok": True, "id": job["id"],
                "message": f"🟢 {label} updated in place — same job, history kept, no duplicate."})
        elif self.path == "/api/remotes":
            exe = rclone_path()
            types = _remote_types() if exe else {}
            remotes = _saved_remotes(_rclone_remotes() if exe else [], types,
                                     store.config.get("remote_shares", []))
            if not exe and not remotes:
                return self.send_json({"remotes": [], "message": "rclone not found on this PC."})
            return self.send_json({"remotes": remotes,
                "remote_shares": store.config.get("remote_shares", []),
                "message": "" if remotes else "No cloud remotes yet — pick a type below, enter its connection details, Test, then Add remote."})
        elif self.path == "/api/remotes/test":
            name = re.sub(r"[^A-Za-z0-9_-]", "", data.get("name", ""))
            typ = data.get("type", ""); details = data.get("details") or {}
            box = {}
            def _t():
                if any(str(v).strip() for v in details.values()):
                    ok, msg, shares = _test_remote_details(name, typ, details)
                elif name in _rclone_remotes():
                    ok, msg, shares = _list_remote(name)
                else:
                    ok, msg, shares = _test_remote_details(name, typ, details)
                box.update(ok=ok, message=msg, shares=shares)
            t = threading.Thread(target=_t, daemon=True); t.start(); t.join(35)
            if box.get("ok") and name in _rclone_remotes():
                _remember_remote_shares(name, _remote_types().get(name, typ), box.get("shares"))
            return self.send_json(box or {"ok": False, "shares": [], "message": "Test did not answer in 35 seconds — check the server is on and reachable."})
        elif self.path == "/api/servers/test":
            ok, msg = test_server({"url": data.get("url", ""), "token": data.get("token", "")})
            return self.send_json({"ok": ok, "message": msg})
        elif self.path == "/api/servers":
            srv = {"id": uuid.uuid4().hex[:8], "name": data.get("name") or "KirraNAS",
                   "url": data.get("url", ""), "token": protect_secret(data.get("token", "")),
                   "status": "testing"}
            ok, msg = test_server(srv)
            srv["status"] = "connected" if ok else "failed"
            if ok: srv["last_seen"] = datetime.now().isoformat(timespec="seconds")
            else: srv["error"] = msg
            servers().append(srv); store.config["mode"] = "kirranas"; store.save_config()
            store.log(f"KirraNAS added: {srv['name']}", msg, "done" if ok else "warning")
            return self.send_json({"ok": ok, "message": msg, "id": srv["id"]})
        elif self.path in ("/api/servers/connect", "/api/servers/test-one", "/api/servers/disconnect", "/api/servers/remove"):
            srv = next((s for s in servers() if s["id"] == data.get("id")), None)
            if srv and srv.get("embedded") and not self.path.endswith(("/test-one", "/connect")):
                return self.send_json({"ok": False, "message":
                    "This KirraNAS is auto-connected because KirraBackup "
                    "runs inside it — it cannot be disconnected or removed. "
                    "Add other KirraNAS servers below if you have more."})
            if self.path.endswith("/remove"):
                store.config["servers"] = [s for s in servers() if s["id"] != data.get("id")]
                store.save_config(); store.log("KirraNAS removed (no NAS files deleted)")
            elif srv and self.path.endswith("/disconnect"):
                srv["status"] = "disconnected"; store.save_config()
                store.log(f"KirraNAS disconnected: {srv['name']}")
            elif srv:
                ok, msg = test_server(srv)
                srv["status"] = "connected" if ok else "failed"
                if ok: srv["last_seen"] = datetime.now().isoformat(timespec="seconds"); srv.pop("error", None)
                else: srv["error"] = msg
                store.save_config()
                store.log(f"KirraNAS {'connected' if ok else 'connection failed'}: {srv['name']}", msg,
                          "done" if ok else "warning")
                return self.send_json({"ok": ok, "message": msg})
        elif self.path in ("/api/integrations/agent-token", "/api/integrations/agent-token/generate",
                           "/api/security/totp/setup", "/api/security/totp/enable",
                           "/api/security/totp/disable", "/api/security/require-totp"):
            sec = store.config.setdefault("security", {})
            consumed = set(sec.get("totp_consumed") or [])
            def totp_ok():
                if not sec.get("totp_enabled"): return True
                ok, step = verify_totp(unprotect_secret(sec.get("totp_secret","")), data.get("code",""), consumed=consumed)
                if ok:
                    consumed.add(step); sec["totp_consumed"] = sorted(consumed)[-20:]; store.save_config()
                return ok
            if self.path == "/api/security/totp/setup":
                secret = new_totp_secret()
                sec["totp_pending"] = protect_secret(secret); store.save_config()
                return self.send_json({"ok": True, "secret": secret,
                    "otpauth": otpauth_uri(secret, store.config.get("device_name","this-pc")),
                    "message": "Scan/type into your authenticator app, then enter the 6-digit code to enable."})
            if self.path == "/api/security/totp/enable":
                pending = unprotect_secret(sec.get("totp_pending",""))
                ok, step = verify_totp(pending, data.get("code",""))
                if not ok: return self.send_json({"ok": False, "message": "Code did not match — check authenticator time and try again."})
                sec.update({"totp_enabled": True, "totp_secret": sec.pop("totp_pending",""),
                            "totp_consumed": [step]}); store.save_config()
                store.log("TOTP 2FA enabled (Settings → Security)")
                return self.send_json({"ok": True, "message": "🟢 TOTP 2FA enabled."})
            if self.path == "/api/security/totp/disable":
                if sec.get("totp_enabled") and not totp_ok():
                    return self.send_json({"ok": False, "message": "Enter a valid TOTP code to disable 2FA."})
                sec.update({"totp_enabled": False, "totp_secret": "", "totp_pending": ""})
                store.save_config(); store.log("TOTP 2FA disabled (Settings → Security)", status="warning")
                return self.send_json({"ok": True, "message": "TOTP 2FA disabled."})
            if self.path == "/api/security/require-totp":
                if sec.get("totp_enabled") and not totp_ok():
                    return self.send_json({"ok": False, "message": "Enter a valid TOTP code (Confirm it's you)."})
                sec["require_totp_privileged"] = bool(data.get("enabled")); store.save_config()
                return self.send_json({"ok": True, "message": "Saved."})
            # Integrations: this-PC agent token (KirraWatch main-settings style)
            if sec.get("totp_enabled") and sec.get("require_totp_privileged") and not totp_ok():
                return self.send_json({"ok": False, "message": "Confirm it's you: enter your TOTP code to view/generate the agent token."})
            if self.path.endswith("/generate") or not store.config.get("agent_token"):
                store.config["agent_token"] = protect_secret(new_agent_token()); store.save_config()
                store.log("Agent token generated (Integrations → ⭐ Main settings)", status="warning")
            return self.send_json({"ok": True, "agent_id": store.config.get("agent_id",""),
                "agent_token": unprotect_secret(store.config.get("agent_token","")),
                "message": "Shown once here — copy it into KirraNAS/KirraWatch integration. Generate NEW to revoke the old token."})
        elif self.path == "/api/remotes/add":
            name=re.sub(r"[^A-Za-z0-9_-]","",data.get("name","")); typ=data.get("type","drive")
            details=data.get("details") or {}
            exe=rclone_path()
            if not name: return self.send_json({"ok":False,"shares":[],"message":"Enter a remote name e.g. ip3 or gdrive."})
            if typ not in REMOTE_TYPES: return self.send_json({"ok":False,"shares":[],"message":f"Unknown remote type {typ}."})
            if not exe: return self.send_json({"ok":False,"shares":[],"message":"rclone not found on this PC — install rclone first, then add the remote."})
            existing=_remote_types()
            has_details=any(str(v).strip() for v in details.values())
            if name in existing and not has_details:
                ok,msg,shares=_list_remote(name)
                _remember_remote_shares(name, existing.get(name) or typ, shares, ok)
                return self.send_json({"ok":ok,"shares":shares,
                    "message":f"Remote {name}: ({existing.get(name) or typ}) already configured — visible in Browse… " + msg})
            if typ in OAUTH_TYPES and not has_details:
                if os.name=="nt":
                    subprocess.Popen(["cmd","/c","start","rclone config",exe,"config","create",name,typ],
                                     creationflags=getattr(subprocess,"CREATE_NEW_CONSOLE",0))
                    store.log(f"Cloud remote setup started: {name} ({typ})","rclone config opened for sign-in")
                    return self.send_json({"ok":False,"shares":[],"message":f"rclone config opened in the Shell for {name} ({typ}) browser sign-in. Finish sign-in, then press ↻ Refresh remotes and 🔌 Test — its folders will list here with 📁 Browse."})
                return self.send_json({"ok":False,"shares":[],"message":f"Run: rclone config create {name} {typ} — then Refresh remotes and Test."})
            pairs,err=_remote_pairs(typ,details)
            if err: return self.send_json({"ok":False,"shares":[],"message":err})
            if name in existing and existing.get(name) and existing[name]!=typ:
                run_capture([exe,"config","delete",name],timeout=15)
                existing.pop(name,None)
            out=_config_create(exe,name,typ,pairs,update=name in existing)
            if out.returncode!=0:
                return self.send_json({"ok":False,"shares":[],"message":"rclone could not save the remote: "+(out.stderr or "").strip()[:200]})
            ok,msg,shares=_list_remote(name)
            _remember_remote_shares(name, typ, shares, ok)
            store.log(f"Cloud remote {'updated' if name in existing else 'added'}: {name} ({typ})",
                      msg,"done" if ok else "warning")  # details/secrets never logged
            return self.send_json({"ok":ok,"shares":shares,
                "message":(f"🟢 Remote {name}: saved. " if ok else f"Remote {name}: saved but test failed. ")+msg})
        elif self.path in ("/api/share/test","/api/share/connect","/api/share/remove"):
            if self.path.endswith("/remove"):
                store.config["shares"]=[s for s in store.config.get("shares",[]) if s["id"]!=data.get("id")]
                store.save_config(); store.log("Network share removed (no files deleted)")
                return self.send_json({"ok":True,"message":"Share removed."})
            typ=data.get("type","smb"); host=(data.get("host") or "").strip()
            if not host: return self.send_json({"ok":False,"message":"Enter the server IP/host first."})
            if typ=="smb": path="\\\\"+host.lstrip("\\/")
            elif typ=="nfs": path=f"{host}:{(data.get('export') or '').strip()}"
            elif typ=="sftp": path=f"sftp:{host}"
            else: path=host
            # reachability: SMB 445 / NFS 2049 / SFTP 22 / WebDAV 443-80, plain result, status light in UI
            port={"smb":445,"nfs":2049,"sftp":22}.get(typ,443 if host.startswith("https") else 80)
            hname=re.sub(r"^https?://","",host).split("/")[0].split(":")[0]
            ok=False; msg=""
            try:
                with socket.create_connection((hname,port),timeout=6): ok=True
                msg=f"{typ.upper()} server {hname}:{port} answered."
            except Exception as e: msg=f"Cannot reach {typ.upper()} server {hname}:{port} — check IP, share service and firewall. ({e})"
            if typ=="smb" and ok:
                b=browse(path)
                if b.get("error"): ok=False; msg="SMB server answered but shares could not be listed — check username/password and share permissions."
                else: msg=f"SMB connected — {len(b.get('entries',[]))} share(s) visible at {path}. Pick one in Browse…"
            if self.path.endswith("/connect"):
                if not ok: return self.send_json({"ok":False,"message":msg})
                sh={"id":uuid.uuid4().hex[:8],"type":typ,"host":host,"path":path,
                    "username":data.get("username",""),"password":protect_secret(data.get("password","")),
                    "export":data.get("export",""),"status":"connected",
                    "last_seen":datetime.now().isoformat(timespec="seconds")}
                store.config.setdefault("shares",[]).append(sh); store.save_config()
                store.log(f"Network share connected: {typ.upper()} {path}",msg)
                return self.send_json({"ok":True,"message":"🟢 "+msg+" Saved — visible in configured shares and Browse… for every job.","share":sh["id"]})
            return self.send_json({"ok":ok,"message":msg,"path":path})
        elif self.path in ("/api/backup-servers/test","/api/backup-servers",
                           "/api/backup-servers/connect","/api/backup-servers/disconnect",
                           "/api/backup-servers/remove","/api/backup-servers/edit"):
            pool=store.config.setdefault("backup_servers",[])
            if self.path.endswith("/test"):
                ok,msg,detail=test_backup_server(data.get("type",""),data.get("url",""),
                    data.get("username",""),data.get("password",""))
                return self.send_json({"ok":ok,"message":msg,"detail":detail})
            if self.path=="/api/backup-servers":
                typ=data.get("type","")
                if typ not in ("duplicati","urbackup"):
                    return self.send_json({"ok":False,"message":"Pick Duplicati or UrBackup first."})
                srv={"id":uuid.uuid4().hex[:8],"type":typ,
                     "name":data.get("name") or ("Duplicati" if typ=="duplicati" else "UrBackup"),
                     "url":_norm_server_url(data.get("url",""),8200 if typ=="duplicati" else 55414),
                     "username":data.get("username",""),
                     "password":protect_secret(data.get("password","")),"status":"testing"}
                ok,msg,detail=test_backup_server(typ,srv["url"],srv["username"],srv["password"])
                srv["status"]="connected" if ok else "failed"; srv["detail"]=detail
                if ok: srv["last_seen"]=datetime.now().isoformat(timespec="seconds")
                else: srv["error"]=msg
                pool.append(srv); store.save_config()
                store.log(f"Backup server added: {srv['name']} ({typ})",msg,"done" if ok else "warning")
                return self.send_json({"ok":ok,"message":msg,"id":srv["id"]})
            srv=next((x for x in pool if x["id"]==data.get("id")),None)
            if self.path.endswith("/remove"):
                store.config["backup_servers"]=[x for x in pool if x["id"]!=data.get("id")]
                store.save_config(); store.log("Backup server connection removed (no backups deleted)")
                return self.send_json({"ok":True,"message":"Connection removed. No backups were deleted."})
            if not srv: return self.send_json({"ok":False,"message":"Connection not found — refresh."})
            if self.path.endswith("/disconnect"):
                srv["status"]="disconnected"; store.save_config()
                store.log(f"Backup server disconnected: {srv['name']}")
                return self.send_json({"ok":True,"message":"Disconnected."})
            if self.path.endswith("/edit"):
                if data.get("name"): srv["name"]=data["name"]
                if data.get("type") in ("duplicati","urbackup"): srv["type"]=data["type"]
                if data.get("url"): srv["url"]=_norm_server_url(data["url"],8200 if srv["type"]=="duplicati" else 55414)
                if "username" in data: srv["username"]=data.get("username","")
                if data.get("password"): srv["password"]=protect_secret(data["password"])
            ok,msg,detail=test_backup_server(srv["type"],srv["url"],srv.get("username",""),srv.get("password",""))
            srv["status"]="connected" if ok else "failed"; srv["detail"]=detail
            if ok: srv["last_seen"]=datetime.now().isoformat(timespec="seconds"); srv.pop("error",None)
            else: srv["error"]=msg
            store.save_config()
            store.log(f"Backup server {'connected' if ok else 'connection failed'}: {srv['name']}",msg,"done" if ok else "warning")
            return self.send_json({"ok":ok,"message":msg})
        elif self.path == "/api/remotes/delete":
            name=re.sub(r"[^A-Za-z0-9_-]","",data.get("name",""))
            exe=rclone_path()
            if not name: return self.send_json({"ok":False,"message":"Which remote? Refresh and try again."})
            if exe and name in _rclone_remotes():
                out=run_capture([exe,"config","delete",name],timeout=20)
                if out.returncode!=0:
                    return self.send_json({"ok":False,"message":"rclone could not delete "+name+": "+(out.stderr or "").strip()[:200]})
            store.config["remote_shares"]=[x for x in store.config.get("remote_shares",[]) if x.get("remote")!=name]
            store.save_config(); store.log(f"Cloud remote deleted: {name}:","Connection removed, no files deleted")
            return self.send_json({"ok":True,"message":f"🟢 Remote {name}: deleted. No files were deleted."})
        elif self.path == "/api/servers/edit":
            srv=next((x for x in servers() if x["id"]==data.get("id")),None)
            if not srv: return self.send_json({"ok":False,"message":"Server not found — refresh."})
            if srv.get("embedded"):
                return self.send_json({"ok":False,"message":"This KirraNAS is auto-connected (no secret key) — nothing to edit. Add another KirraNAS for a second NAS."})
            if data.get("name"): srv["name"]=data["name"]
            if data.get("url"): srv["url"]=data["url"]
            if data.get("token"): srv["token"]=protect_secret(data["token"])
            ok,msg=test_server(srv)
            srv["status"]="connected" if ok else "failed"
            if ok: srv["last_seen"]=datetime.now().isoformat(timespec="seconds"); srv.pop("error",None)
            else: srv["error"]=msg
            store.save_config(); store.log(f"KirraNAS edited: {srv['name']}",msg,"done" if ok else "warning")
            return self.send_json({"ok":ok,"message":msg})
        elif self.path == "/api/share/edit":
            sh=next((x for x in store.config.get("shares",[]) if x["id"]==data.get("id")),None)
            if not sh: return self.send_json({"ok":False,"message":"Share not found — refresh."})
            typ=data.get("type") or sh.get("type","smb"); host=(data.get("host") or sh.get("host","")).strip()
            if not host: return self.send_json({"ok":False,"message":"Enter the server IP/host first."})
            sh["type"]=typ; sh["host"]=host
            sh["path"]=("\\\\"+host.lstrip("\\/")) if typ=="smb" else (f"{host}:{(data.get('export') or sh.get('export','')).strip()}" if typ=="nfs" else (f"sftp:{host}" if typ=="sftp" else host))
            if "username" in data: sh["username"]=data.get("username","")
            if data.get("password"): sh["password"]=protect_secret(data["password"])
            if "export" in data: sh["export"]=data.get("export","")
            sh["status"]="connected"; sh["last_seen"]=datetime.now().isoformat(timespec="seconds")
            store.save_config(); store.log(f"Network share edited: {typ.upper()} {sh['path']}")
            return self.send_json({"ok":True,"message":"🟢 Share updated: "+sh["path"]})
        elif self.path == "/api/install-bundle":
            name=data.get("name","")
            pkgs={"duplicati":"Duplicati.Duplicati","urbackup":"UrBackup.UrBackupClient"}
            if name not in pkgs: return self.send_json({"ok":False,"message":"Unknown bundle."})
            if os.name!="nt": return self.send_json({"ok":False,"message":f"Install {name} bundle from its official installer on Windows, then run the job again."})
            try:
                out=run_capture(["winget","install","--id",pkgs[name],"-e","--accept-source-agreements","--accept-package-agreements"],timeout=900)
                ok=out.returncode==0
                store.log(f"{name} bundle install {'done' if ok else 'needs attention'}",(out.stdout or out.stderr)[-300:],"done" if ok else "warning")
                return self.send_json({"ok":ok,"message":(f"🟢 {name} installed. Open via Installed Apps gate after install." if ok else f"winget could not install {name} (exit {out.returncode}). Install it manually, then run the job again.")})
            except Exception as e: return self.send_json({"ok":False,"message":str(e)})
        elif self.path == "/api/mode":
            store.config["mode"] = data.get("mode", "standalone")
            if data.get("kirranas_url"): store.config["kirranas_url"] = data["kirranas_url"]
            if data.get("kirranas_token"): store.config["kirranas_token"] = data["kirranas_token"]
            store.save_config(); heartbeat()
            store.log(f"Mode set: {store.config['mode']}")
        self.send_json({"ok": True})

def main():
    global service_mode
    ap = argparse.ArgumentParser(description="KirraBackup Windows (sample)")
    ap.add_argument("--service", action="store_true", help="run scheduler+dashboard (Windows service / Scheduled Task)")
    ap.add_argument("--open", action="store_true", help="open dashboard in browser")
    ap.add_argument("--once", action="store_true", help="run due jobs once and exit")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args()
    service_mode = args.service
    if args.once:
        for job in store.config.get("jobs", []) + store.config.get("sync_pairs", []):
            if is_due(job, job_state(job["id"])) or args.dry_run: execute(job, args.dry_run)
        return
    if args.open:
        # Dashboard shortcut only: the background service serves the page.
        # Never leave a console/server copy running from a shortcut click.
        url = f"http://127.0.0.1:{args.port}/"
        try:
            with socket.create_connection(("127.0.0.1", args.port), timeout=1): pass
        except OSError:
            # Service not up (e.g. portable run): start it detached, hidden.
            kw = {}
            if os.name == "nt":
                kw["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
            subprocess.Popen([sys.executable, "--service", "--port", str(args.port)]
                             if getattr(sys, "frozen", False) else
                             [sys.executable, os.path.abspath(__file__), "--service", "--port", str(args.port)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True, **kw)
            for _ in range(30):
                try:
                    with socket.create_connection(("127.0.0.1", args.port), timeout=1): break
                except OSError: time.sleep(0.5)
        webbrowser.open(url); return
    threading.Thread(target=scheduler, daemon=True).start()
    # No print(): the exe is built windowed (--noconsole); logs go to Agent Actions.
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()

if __name__ == "__main__":
    main()
