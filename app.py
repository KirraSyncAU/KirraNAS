#!/usr/bin/env python3
"""KirraNAS v4 — NAS dashboard + app store on Debian. Python stdlib only.

Overview/storage/shares/users management (config-recorded, snippets for admin
to apply) and a Docker Compose app store. We do not recreate Immich,
Jellyfin, Nextcloud or OnlyOffice — KirraNAS installs and manages them.
"""
import argparse, collections, ctypes, grp, hashlib, hmac, html, json, os, platform, pwd, re, secrets, shlex, shutil, socket, stat, struct, subprocess, sys, tarfile, tempfile, threading, time, zipfile
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
STATE_PATH = ROOT / "state.json"
EMBEDDED_APPS_DIR = ROOT / "apps"  # shipped Kirra app code (read-only source)
def _apps_dir():
    """Installed app folders live under /srv/kirra-apps (Rasel 27 Dec):
    visible in File Manager/Nextcloud, on pool storage, backed up with
    /srv — not hidden in /opt. Falls back to ROOT/apps where /srv is
    unavailable (demo/dev). KIRRANAS_APPS_DIR overrides."""
    env = os.environ.get("KIRRANAS_APPS_DIR")
    if env:
        return Path(env)
    if Path("/srv").is_dir() and os.access("/srv", os.W_OK):
        return Path("/srv/kirra-apps")
    return ROOT / "apps"
APPS_DIR = _apps_dir()
DEMO = False
# 32-bit machines (i386 etc.) cannot run Docker, so KirraNAS runs in
# NAS-only mode there: users, disks/pools, shares, File Manager, network,
# services, scheduler, logs, Web Shell, backup and Directory & Domain
# (Samba AD DC — native packages, no Docker needed) stay; Docker, the App
# Store, bundles and alternative panels are hidden and refused server-side.
MACHINE = platform.machine().lower()
NAS_ONLY = (os.environ.get("KIRRANAS_NAS_ONLY") == "1"
            or MACHINE in ("i386", "i486", "i586", "i686", "armv6l", "armv7l")
            or struct.calcsize("P") * 8 == 32)
NAS_ONLY_MSG = ("32-bit NAS-only mode: Docker and Docker bundles are unavailable "
                "on this architecture; native-OS apps (e.g. KirraNVR) can still install. "
                "Users, disks, pools, shares, File Manager, network, "
                "services, scheduler, logs, shell, backup and Directory & Domain "
                "(Active Directory) remain available.")
def nas_only_error():
    return {"ok": False, "error": NAS_ONLY_MSG, "nas_only": True, "arch": MACHINE}
HISTORY = collections.deque(maxlen=180)  # ~15 min at 5s samples
_LAST_NET = {}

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
    env_items = list(app.get("environment", [])) + list(app.get("env", []))
    if env_items:
        lines.append("    environment:")
        lines += [f'      - "{x}"' for x in env_items]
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

_JSON_LOCK = threading.RLock()

def save_json(path, data):
    """Atomic JSON write (tmp + os.replace).

    The portal is threaded and config.json holds OIDC clients/secrets:
    a plain write_text() truncates first, so a concurrent reader could
    see partial JSON, fall back to defaults, and save those defaults
    back — wiping registered SSO clients (KirraNVR invalid_client,
    Rasel 25 Dec 2026). Atomic replace means readers only ever see the
    old or the new file, never a half-written one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _JSON_LOCK:
        tmp = path.with_name(f"{path.name}.tmp{os.getpid()}.{threading.get_ident()}")
        tmp.write_text(json.dumps(data, indent=2))
        try:
            tmp.chmod(0o600)  # config/state can hold secrets
        except Exception:
            pass
        os.replace(tmp, path)

def config():
    if DEMO:
        return {"volumes": [{"name": "System", "path": "/"}, {"name": "Data (demo)", "path": "/tmp"}],
                "shares": [{"name": "Photos", "path": "/srv/photos", "protocol": "smb", "readonly": False,
                            "guest": False, "permissions": {"users": {"rasel": "rw"}, "groups": {"family": "ro"}},
                            "nfs_clients": []},
                           {"name": "Media", "path": "/srv/media", "protocol": "nfs", "readonly": True,
                            "guest": False, "permissions": {"users": {}, "groups": {}},
                            "nfs_clients": [{"client": "192.168.0.0/16", "mode": "ro"}]}],
                "users": [{"name": "admin", "role": "admin"}, {"name": "family", "role": "user"}],
                "backup_jobs": [{"name":"Family photos","source":"/srv/photos","dest":"gdrive:Backups","engine":"rclone-versioned","schedule":"0 2 * * *","retention_days":90,"encryption":True,"runs":28,"successes":27,"failures":1,"last_run_ok":True,"last_verify_ok":True},
                                {"name":"Documents","source":"/home","dest":"/mnt/backup/docs","engine":"duplicati","schedule":"0 3 * * *","retention_days":30,"runs":12,"successes":12,"failures":0,"last_run_ok":True}]}
    return load_json(CONFIG_PATH, {"volumes": [{"name": "System", "path": "/"}], "shares": [], "users": []})

# --- canonical identity (Rasel, 28 Dec 2026) ---
# Usernames are case-insensitive at login: "Rasel", "rasel" and "RASEL"
# are the same account everywhere (portal, Gatekeeper/SSO, API). Passwords
# stay strictly case-sensitive and are never folded. Every identity-keyed
# store (PAM account, session, SSO sub/preferred_username, lockout bucket,
# audit detail, TOTP/passkey records, share ACLs, home folder) uses the
# one canonical username returned here, so mixed-case input can never
# create duplicate accounts, split lockout counters or split audit trails.
def _username_key(name):
    return (name or "").strip().casefold()

def canonical_username(name, cfg=None):
    """The one system key for a typed username.

    An existing account keeps its stored form (host PAM pw_name first,
    then portal admin/users, then TOTP/passkey records) so home folders,
    shares and app data never move. A new/unknown name canonicalises to
    its casefolded form. Display names may keep chosen casing separately.
    """
    raw = (name or "").strip()
    if not raw:
        return ""
    key = raw.casefold()
    try:
        return pwd.getpwnam(raw).pw_name
    except Exception:
        pass
    try:
        for pw in pwd.getpwall():
            if pw.pw_name.casefold() == key:
                return pw.pw_name
    except Exception:
        pass
    if cfg is None:
        try:
            cfg = config()
        except Exception:
            cfg = {}
    admin = (cfg or {}).get("admin") or {}
    if admin.get("username") and admin["username"].casefold() == key:
        return admin["username"]
    for u in (cfg or {}).get("users", []):
        if u.get("name") and u["name"].casefold() == key:
            return u["name"]
    for store in ("totp", "passkeys"):
        for existing in ((cfg or {}).get(store) or {}):
            if existing.casefold() == key:
                return existing
    return key

def _casefold_lookup(mapping, name):
    """(stored_key, value) for a username-keyed dict, any typed case."""
    key = _username_key(name)
    for existing, value in (mapping or {}).items():
        if existing.casefold() == key:
            return existing, value
    return None, None

def _username_taken(name, cfg=None):
    """Canonical name of an existing account differing at most by case,
    or None. Prevents two accounts that differ only by case."""
    key = _username_key(name)
    if not key:
        return None
    try:
        for pw in pwd.getpwall():
            if pw.pw_name.casefold() == key:
                return pw.pw_name
    except Exception:
        pass
    if cfg is None:
        try:
            cfg = config()
        except Exception:
            cfg = {}
    admin = (cfg or {}).get("admin") or {}
    if admin.get("username") and admin["username"].casefold() == key:
        return admin["username"]
    for u in (cfg or {}).get("users", []):
        if u.get("name") and u["name"].casefold() == key:
            return u["name"]
    if DEMO:
        for u in list_users():
            if u["name"].casefold() == key:
                return u["name"]
    return None

def state():
    if DEMO:
        # Demo Installed Apps shows the Kirra apps (Rasel, 28 Dec 2026)
        # installed + running, sample data only.
        kirra = ("kirrawatch", "kirrabackup", "kirraencode",
                 "kirraphotos-app", "kirraplaysuite", "kirranvr",
                 "nextcloud-onlyoffice", "kirrateam-vault")
        return {"apps": {k: {"installed": True, "running": True}
                         for k in kirra}}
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
    net_rx = net_tx = None
    try:
        rx = tx = 0
        for line in Path("/proc/net/dev").read_text().splitlines()[2:]:
            iface, rest = line.split(":", 1); f = rest.split()
            if iface.strip() != "lo": rx += int(f[0]); tx += int(f[8])
        net_rx, net_tx = rx, tx
    except Exception:
        pass
    now = time.time(); rx_rate = tx_rate = None
    if net_rx is not None and _LAST_NET.get("t"):
        dt = max(now - _LAST_NET["t"], 0.1)
        rx_rate = max(net_rx - _LAST_NET["rx"], 0) / dt
        tx_rate = max(net_tx - _LAST_NET["tx"], 0) / dt
    if net_rx is not None:
        _LAST_NET.update(t=now, rx=net_rx, tx=net_tx)
    mem_pct = round((mem_total - mem_avail) / mem_total * 100, 1) if mem_total and mem_avail else None
    if DEMO and len(HISTORY) < 40:
        import math
        for i in range(60):
            HISTORY.append({"t": int(now) - (60 - i) * 15, "cpu": round(22 + 14 * math.sin(i / 6) + (i % 5), 1),
                            "mem": round(34 + 6 * math.sin(i / 11), 1),
                            "rx": 900000 + 700000 * abs(math.sin(i / 5)), "tx": 300000 + 250000 * abs(math.cos(i / 7))})
    sample = {"t": int(now), "cpu": cpu, "mem": mem_pct, "rx": rx_rate, "tx": tx_rate}
    if not HISTORY or now - HISTORY[-1]["t"] >= 4:
        HISTORY.append(sample)
    return {"hostname": socket.gethostname(), "cpu_pct": cpu, "cores": os.cpu_count(),
            "net_rx": net_rx, "net_tx": net_tx, "net_rx_rate": rx_rate, "net_tx_rate": tx_rate,
            "mem_pct": mem_pct, "history": list(HISTORY),
            "mem_total": mem_total, "mem_used": (mem_total - mem_avail) if mem_total and mem_avail else None,
            "uptime_s": uptime, "volumes": vols,
            "docker": bool(shutil.which("docker")) and not NAS_ONLY, "demo": DEMO,
            "arch": MACHINE, "nas_only": NAS_ONLY,
            "privilege": privilege_status()}

def fmt_bytes(n):
    if n is None: return "—"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024: return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"

def _share_perms(share):
    perms = share.get("permissions") or {}
    # Canonical usernames (Rasel 28 Dec): "Rasel" and "rasel" are one
    # ACL entry. Conflicting case variants keep the most restrictive
    # mode (deny > ro > rw) so a duplicate can never widen access.
    users = {}
    rank = {"deny": 0, "ro": 1, "rw": 2}
    for name, mode in (perms.get("users") or {}).items():
        canon = canonical_username(name)
        if canon not in users or rank.get(mode, 3) < rank.get(users[canon], 3):
            users[canon] = mode
    return {"users": users,
            "groups": dict(perms.get("groups") or {})}

def _perm_names(share, mode):
    perms = _share_perms(share)
    return ([n for n, m in perms["users"].items() if m == mode] +
            ["@" + n for n, m in perms["groups"].items() if m == mode])

def smb_snippet(share):
    lines = [f"[{share['name']}]", f"   path = {share['path']}",
             "   browseable = yes",
             f"   read only = {'yes' if share.get('readonly') else 'no'}",
             f"   guest ok = {'yes' if share.get('guest') else 'no'}"]
    valid = _perm_names(share, "rw") + _perm_names(share, "ro")
    if valid and not share.get("guest"):
        lines.append("   valid users = " + " ".join(valid))
    for label, mode in (("write list", "rw"), ("read list", "ro"),
                        ("invalid users", "deny")):
        names = _perm_names(share, mode)
        if names:
            lines.append(f"   {label} = " + " ".join(names))
    lines += ["   create mask = 0660", "   directory mask = 2770",
              "   server signing = mandatory", "   smb encrypt = desired"]
    return "\n".join(lines) + "\n"

def nfs_snippet(share):
    clients = share.get("nfs_clients") or [{"client": "192.168.0.0/16",
                                            "mode": "ro" if share.get("readonly") else "rw"}]
    out = []
    for c in clients:
        mode = "ro" if share.get("readonly") else c.get("mode", "rw")
        out.append(f"{share['path']} {c['client']}({mode},sync,no_subtree_check,root_squash)")
    return "\n".join(out) + "\n"

def list_groups():
    if DEMO:
        return [{"name": "sudo", "gid": 27}, {"name": "users", "gid": 100},
                {"name": "family", "gid": 1001}]
    groups = []
    try:
        for g in grp.getgrall():
            if g.gr_gid == 0 or 100 <= g.gr_gid < 60000:
                groups.append({"name": g.gr_name, "gid": g.gr_gid})
    except Exception:
        pass
    return sorted(groups, key=lambda x: x["name"])

def _share_acl_text(path):
    if DEMO:
        return "# demo ACL\nuser::rwx\ngroup::r-x\nother::---"
    if not shutil.which("getfacl") or not Path(path).exists():
        return ""
    try:
        r = subprocess.run(["getfacl", "-p", path], capture_output=True,
                           text=True, timeout=20)
        return (r.stdout or "")[:3000]
    except Exception:
        return ""

def shares_data():
    shares = []
    for sh in config().get("shares", []):
        item = dict(sh)
        item["permissions"] = _share_perms(sh)
        item.setdefault("guest", False)
        item.setdefault("nfs_clients", [])
        item["acl"] = _share_acl_text(sh.get("path", ""))
        shares.append(item)
    return {"shares": shares,
            "users": [{"name": u["name"], "role": u.get("role", "user"),
                       "groups": u.get("groups", [])} for u in list_users()],
            "groups": list_groups()}

def install_app(app_id, apps_dir=None):
    if NAS_ONLY: return nas_only_error()
    if app_id in PANEL_SERVICES:
        return {"ok": False, "error": f"{PANEL_SERVICES[app_id]['name']} is a systemd service, not a Docker app — use Start/Stop on the Desktop."}
    app = next((a for a in all_apps()+BUNDLES if a["id"] == app_id), None)
    if not app:
        return {"ok": False, "error": "unknown app"}
    base = Path(apps_dir) if apps_dir else APPS_DIR
    folder = base / app_id
    folder.mkdir(parents=True, exist_ok=True)
    compose = folder / "docker-compose.yml"
    sso_note=""
    if app.get("sso"):
        client=oidc_client_for(app_id)
        host=lan_ip()
        issuer=f"https://{host}:8768"
        tmpl=SSO_ENV_TEMPLATES.get(app_id,{})
        env=[f"{k}={v.format(issuer=issuer,client_id=client['client_id'],client_secret=client['client_secret'])}"
             for k,v in tmpl.items()]
        if env:
            app=dict(app); app["environment"]=list(app.get("environment",[]))+env+[
                "SSL_CERT_FILE=/kirranas-ca.pem",
                "REQUESTS_CA_BUNDLE=/kirranas-ca.pem",
                "NODE_EXTRA_CA_CERTS=/kirranas-ca.pem"]
            app["volumes"]=list(app.get("volumes",[]))+["/opt/kirranas/ca.pem:/kirranas-ca.pem:ro"]
        sso_note=(f" KirraNAS SSO client created ({client['client_id']}); "
                  f"issuer {issuer}. " + ("OIDC settings injected at install."
                  if env else "Finish OIDC in the app's Settings > Authentication "
                  "with the client ID/secret in KirraNAS config."))
    # Pre-create relative volume folders so Docker does not create them
    # root-owned; MeTube runs as PUID 1000 and its /add fetch crashed
    # (HTTP 500, hub12 27 Dec 2026) when downloads/state were unwritable.
    for _v in app.get("volumes", []):
        _host = str(_v).split(":")[0]
        if _host.startswith("./"):
            _d = folder / _host[2:]
            try:
                _d.mkdir(parents=True, exist_ok=True)
                if app_id == "metube" and os.geteuid() == 0:
                    for _p in (_d, _d / ".metube"):
                        _p.mkdir(parents=True, exist_ok=True)
                        os.chown(_p, 1000, 1000)
            except Exception:
                pass
    compose.write_text(f"# {app['name']} — installed by KirraNAS\n" + compose_for(app))
    s = state(); s.setdefault("apps", {})[app_id] = {"installed": True, "running": False, "compose": str(compose)}
    save_state(s)
    if shutil.which("docker") and not DEMO:
        # Pull first: reinstall must actually refresh the image (yt-dlp
        # fetch fixes land upstream in :latest), not reuse a stale one.
        subprocess.run(["docker", "compose", "-f", str(compose), "pull"],
                       capture_output=True, text=True, timeout=600)
        r = subprocess.run(["docker", "compose", "-f", str(compose), "up", "-d", "--force-recreate"],
                           capture_output=True, text=True, timeout=300)
        if r.returncode == 0:
            s["apps"][app_id]["running"] = True; save_state(s)
            extra = configure_gitea() if app_id == "gitea" else ""
            return {"ok": True, "message": f"{app['name']} installed and started — open via Installed Apps (HTTPS gate; HTTP port {app['port']} is LAN fallback)." + sso_note + extra}
        return {"ok": True, "message": f"Compose written to {compose}; docker compose failed: {r.stderr.strip()[:200]}"}
    return {"ok": True, "message": f"Compose written to {compose}. Docker not available here — run: docker compose -f {compose} up -d"}

def _app_containers(app_id, compose):
    """Live container states for an app compose project."""
    out=[]
    if not shutil.which("docker") or DEMO or not compose.exists(): return out
    try:
        r=subprocess.run(["docker","compose","-f",str(compose),"ps","-a","--format","{{.Name}}|{{.State}}|{{.Status}}"],
                         capture_output=True,text=True,timeout=30)
        for line in r.stdout.splitlines():
            parts=line.split("|",2)
            if len(parts)==3: out.append({"name":parts[0],"state":parts[1],"status":parts[2]})
    except Exception as ex:
        out.append({"name":"docker","state":"error","status":str(ex)})
    return out


# --- Alternative panels are systemd services, NOT Docker apps ---
PANEL_SERVICES = {
    "webmin": {"name": "Webmin", "port": 10000, "units": ["webmin"]},
    "casaos": {"name": "CasaOS", "port": 3868,
               "units": ["casaos-message-bus", "casaos-user-service",
                         "casaos-local-storage", "casaos-app-management",
                         "casaos", "casaos-gateway"]},
}

def _port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except Exception:
        return False

def _unit_state(unit):
    """systemd unit state dict; load='not-found' when unit does not exist."""
    out = {"name": unit, "state": "unknown", "status": "unknown",
           "load": "not-found", "enabled": "unknown"}
    if DEMO:
        return {"name": unit, "state": "running", "status": "active (running), enabled at boot",
                "load": "loaded", "enabled": "enabled"}
    try:
        r = subprocess.run(["systemctl", "show", unit, "-p", "LoadState",
                            "-p", "ActiveState", "-p", "SubState",
                            "-p", "UnitFileState"],
                           capture_output=True, text=True, timeout=15)
        kv = dict(x.split("=", 1) for x in r.stdout.splitlines() if "=" in x)
        out["load"] = kv.get("LoadState", "not-found")
        active, sub = kv.get("ActiveState", "unknown"), kv.get("SubState", "")
        out["enabled"] = kv.get("UnitFileState", "unknown")
        out["state"] = "running" if active == "active" else active
        out["status"] = f"{active} ({sub}), {out['enabled']} at boot" if sub else active
    except Exception as ex:
        out["status"] = str(ex)
    return out


CASAOS_GATEWAY_INI = "/etc/casaos/gateway.ini"

def casaos_gateway_port(text=None, path=None):
    """Port CasaOS gateway is configured for: `port=` under [gateway] in
    /etc/casaos/gateway.ini (default 80). NOT HttpPort — an earlier
    KirraNAS installer wrote HttpPort=3868, which CasaOS ignores, so the
    gateway stayed on port 80 while the portal waited on 3868 (Rasel's
    Mint VM, 25 Dec 2026: services active, 3868 silent)."""
    if text is None:
        try: text = pathlib.Path(path or CASAOS_GATEWAY_INI).read_text()
        except Exception: return None
    section = ""
    for line in text.splitlines():
        t = line.strip()
        if t.startswith("[") and t.endswith("]"):
            section = t[1:-1].strip().lower(); continue
        if section == "gateway" and "=" in t:
            k, v = t.split("=", 1)
            if k.strip().lower() == "port":
                try: return int(v.strip())
                except ValueError: return None
    return None

def fix_casaos_gateway_ini(text, port=3868):
    """Return gateway.ini text with [gateway] port=<port>, stray HttpPort
    lines removed (wrong key CasaOS ignores), other settings kept."""
    out, section, done = [], "", False
    for line in text.splitlines():
        t = line.strip()
        if t.startswith("[") and t.endswith("]"):
            if section == "gateway" and not done:
                out.append(f"port={port}"); done = True
            section = t[1:-1].strip().lower(); out.append(line); continue
        if "=" in t and t.split("=", 1)[0].strip().lower() == "httpport":
            continue  # wrong key from old installer — CasaOS ignores it
        if section == "gateway" and "=" in t and t.split("=", 1)[0].strip().lower() == "port":
            if not done: out.append(f"port={port}"); done = True
            continue
        out.append(line)
    if section == "gateway" and not done:
        out.append(f"port={port}"); done = True
    if not done:
        out += ["", "[gateway]", f"port={port}"]
    return "\n".join(out) + "\n"

def repair_casaos_gateway(log):
    """Self-heal before start/restart: correct gateway port + PIDFile
    legacy-path warning. Returns True if anything changed (restart needed)."""
    changed = False
    ini = pathlib.Path(CASAOS_GATEWAY_INI)
    if ini.exists():
        try:
            old = ini.read_text(); new = fix_casaos_gateway_ini(old)
            if new != old:
                ini.write_text(new); changed = True
                log.append(f"Repaired {CASAOS_GATEWAY_INI}: set [gateway] port=3868 "
                           f"(was {casaos_gateway_port(old) or 'unset/default 80'}; "
                           "removed ignored HttpPort line if present).")
        except Exception as ex:
            log.append(f"Could not repair {CASAOS_GATEWAY_INI}: {ex}")
    # PIDFile=/var/run/... legacy warning in journal: harmless (systemd
    # rewrites to /run/...), but silence it with a drop-in.
    try:
        r = subprocess.run(["systemctl", "show", "casaos-gateway", "-p", "PIDFile"],
                           capture_output=True, text=True, timeout=15)
        if "/var/run/" in r.stdout:
            drop = pathlib.Path("/etc/systemd/system/casaos-gateway.service.d")
            drop.mkdir(parents=True, exist_ok=True)
            conf = drop / "kirranas-pidfile.conf"
            want = "[Service]\nPIDFile=\nPIDFile=/run/casaos/gateway.pid\n"
            if not conf.exists() or conf.read_text() != want:
                conf.write_text(want); changed = True
                subprocess.run(["systemctl", "daemon-reload"], timeout=30)
                log.append("Fixed casaos-gateway PIDFile legacy /var/run path "
                           "(warning was harmless; drop-in now uses /run).")
    except Exception:
        pass
    return changed

def panel_status(app_id):
    """Installed/running for systemd panels: unit exists + port answering.
    (Docker container names must never decide panel status.)"""
    panel = PANEL_SERVICES[app_id]
    services = [_unit_state(u) for u in panel["units"]]
    installed = DEMO or _port_open(panel["port"]) or any(
        x["load"] not in ("not-found", "error") for x in services)
    main = services[-1] if app_id == "casaos" else services[0]
    running = DEMO or (_port_open(panel["port"]) and main["state"] == "running")
    out = {"installed": installed, "running": running, "services": services,
           "port": panel["port"], "name": panel["name"]}
    if app_id == "casaos" and not DEMO:
        actual = casaos_gateway_port()
        out["actual_port"] = actual
        out["needs_repair"] = bool(installed and actual != panel["port"])
        if out["needs_repair"]:
            out["repair_hint"] = (f"CasaOS gateway is configured for port "
                f"{actual or '80 (default)'} in /etc/casaos/gateway.ini, not "
                f"{panel['port']} — press Start/Restart and KirraNAS repairs "
                "it automatically (sets [gateway] port=3868, restarts "
                "gateway last).")
    return out

def _panel_action(app_id, action):
    """Start/stop/restart a systemd panel as a progress job for the popup."""
    panel = PANEL_SERVICES[app_id]
    verb = {"start": "Starting", "stop": "Stopping", "restart": "Restarting"}[action]
    job_id = secrets.token_hex(6)
    JOBS[job_id] = {"id": job_id, "kind": "panel." + action, "name": panel["name"],
                    "app_id": app_id, "action": action, "pct": 5,
                    "stage": f"{verb} {panel['name']} (systemd service, not Docker)…",
                    "done": False, "ok": None, "message": "", "started": time.time(),
                    "label": f"{verb} {panel['name']}",
                    "log": [f"{panel['name']} is a systemd service on port {panel['port']} — no Docker involved."],
                    "containers": []}
    def fail(msg, log=None):
        _job_update(job_id, pct=100, stage="Failed", done=True, ok=False, message=msg,
                    log=(log or [])[-40:], containers=panel_status(app_id)["services"])
    def run():
        audit("panel." + action, app_id)
        log = list(JOBS[job_id]["log"])
        st = panel_status(app_id)
        _job_update(job_id, pct=20, stage="Checking systemd service…",
                    containers=st["services"],
                    log=log + [f"{x['name']}: {x['status']}" for x in st["services"]])
        if DEMO:
            for pct, stage in [(55, f"{verb} service (demo)…"), (85, "Checking port…")]:
                _job_update(job_id, pct=pct, stage=stage); time.sleep(0.4)
            _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                        containers=panel_status(app_id)["services"],
                        message=f"✅ {panel['name']} {action}ed (demo mode). Real command: systemctl {action} {' '.join(panel['units'])}")
            return
        if not st["installed"]:
            fail(f"{panel['name']} is not installed on this machine (no systemd unit found). "
                 f"Re-run the KirraNAS installer without --no-panels, then try again.", log)
            return
        units = [x["name"] for x in st["services"] if x["load"] not in ("not-found", "error")]
        if app_id == "casaos" and action != "stop":
            _job_update(job_id, pct=35, stage="Checking CasaOS gateway port…", log=list(log))
            if repair_casaos_gateway(log):
                _job_update(job_id, log=list(log))
            actual = casaos_gateway_port()
            log.append(f"CasaOS gateway configured port: {actual} "
                       f"(portal expects {panel['port']}; HTTPS proxy 8447 fronts it).")
        if action == "stop":
            cmd = ["systemctl", "stop"] + list(reversed(units))
        elif action == "restart":
            cmd = ["systemctl", "enable"] + units  # boot-enable, then restart below
        else:
            cmd = ["systemctl", "enable", "--now"] + units  # start now + at every boot
        log.append("$ " + " ".join(cmd))
        _job_update(job_id, pct=45, stage=f"{verb} systemd service…", log=list(log))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            log += [x for x in (r.stdout + r.stderr).splitlines() if x.strip()]
            if action == "restart" and r.returncode == 0:
                # Dependency order, gateway LAST (it reads gateway.ini and
                # routes to the others): restart one by one for CasaOS.
                seq = units if app_id == "casaos" else [None]
                for i, unit in enumerate(seq):
                    cmd2 = ["systemctl", "restart"] + ([unit] if unit else units)
                    log.append("$ " + " ".join(cmd2))
                    _job_update(job_id, pct=55 + int(20 * (i + 1) / len(seq)),
                                stage=f"Restarting {unit or panel['name']}…", log=list(log))
                    r = subprocess.run(cmd2, capture_output=True, text=True, timeout=180)
                    log += [x for x in (r.stdout + r.stderr).splitlines() if x.strip()]
                    if r.returncode != 0: break
        except Exception as ex:
            fail(f"Could not run systemctl: {ex}", log); return
        if r.returncode != 0:
            tail = []
            try:
                jr = subprocess.run(["journalctl", "-u", units[-1], "-n", "30", "--no-pager"],
                                    capture_output=True, text=True, timeout=30)
                tail = jr.stdout.splitlines()[-30:]
            except Exception:
                pass
            fail(f"{panel['name']} did not {action}. systemctl exited {r.returncode}. "
                 f"Service log below shows why.", log + ["— journal —"] + tail)
            return
        _job_update(job_id, pct=80, stage=f"Waiting for port {panel['port']}…", log=list(log))
        deadline = time.time() + 120
        while time.time() < deadline:
            now = panel_status(app_id)
            _job_update(job_id, containers=now["services"])
            if action == "stop" and not _port_open(panel["port"]):
                break
            if action != "stop" and now["running"]:
                break
            time.sleep(2)
        now = panel_status(app_id)
        if action != "stop" and not now["running"]:
            tail = []
            try:
                jr = subprocess.run(["journalctl", "-u", units[-1], "-n", "30", "--no-pager"],
                                    capture_output=True, text=True, timeout=30)
                tail = jr.stdout.splitlines()[-30:]
            except Exception:
                pass
            hint = ""
            if app_id == "casaos":
                actual = casaos_gateway_port()
                listening = ""
                try:
                    ss = subprocess.run(["ss", "-tlnp"], capture_output=True, text=True, timeout=15)
                    listening = "\n".join(x for x in ss.stdout.splitlines()
                                          if "casaos" in x) or "(no casaos listener found)"
                except Exception:
                    listening = "(ss unavailable)"
                hint = (f" Gateway configured port in /etc/casaos/gateway.ini: "
                        f"{actual}. Listening: {listening}. The PIDFile "
                        "/var/run warning is harmless. If the configured port "
                        "is not 3868, re-run the KirraNAS curl installer "
                        "(repairs it), then Restart CasaOS here.")
            fail(f"{panel['name']} service started but port {panel['port']} is not answering "
                 f"after 120s.{hint} Journal below.", log + ["— journal —"] + tail)
            return
        _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                    containers=now["services"], log=list(log),
                    message=(f"✅ {panel['name']} is running on port {panel['port']} and enabled at boot. "
                             f"Click its green-dot button to open." if action != "stop"
                             else f"⏹ {panel['name']} stopped. It stays enabled and will start again at boot."))
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "job": job_id, "message": f"{verb} {panel['name']}…"}

def app_action(app_id, action):
    """Start/stop/restart as background job with live progress (modal polls /api/jobs)."""
    if app_id=="pikistudio":
        job_id=secrets.token_hex(6)
        JOBS[job_id]={"id":job_id,"kind":"app."+action,"name":"PikiStudio",
            "app_id":app_id,"action":action,"pct":100,"stage":"Done","done":True,
            "ok":True,"started":time.time(),"finished":time.time(),
            "label":"PikiStudio (built-in)",
            "message":"PikiStudio is built into KirraNAS and always running with the portal — there is no separate service to start or stop. Open it from Installed Apps.",
            "log":[]}
        return {"ok":True,"job":job_id,"message":JOBS[job_id]["message"]}
    if action not in ("start","stop","restart"):
        return {"ok": False, "error": "unknown action"}
    if app_id in PANEL_SERVICES:
        return _panel_action(app_id, action)
    app = next((a for a in all_apps()+BUNDLES if a["id"] == app_id), None)
    if not app:
        return {"ok": False, "error": "unknown app"}
    s = state(); rec = s.setdefault("apps", {}).setdefault(app_id, {})
    if rec.get("mode")=="native" or (APPS_DIR/app_id/"native"/"installed.json").exists():
        # Native systemd app (bundle or catalog): start/stop the unit.
        job_id=secrets.token_hex(6); verb={"start":"Starting","stop":"Stopping","restart":"Restarting"}[action]
        JOBS[job_id]={"id":job_id,"kind":"app."+action,"name":app["name"],"app_id":app_id,
                      "action":action,"pct":10,"stage":f"{verb} {app['name']} (native)…",
                      "done":False,"ok":None,"message":"","log":[],"containers":[],
                      "started":time.time(),"label":f"{verb} {app['name']} (native)"}
        def _run_native():
            audit("app."+action,app_id+" (native)")
            if DEMO:
                rec["running"]=(action!="stop"); rec["installed"]=True; save_state(state())
                _job_update(job_id,pct=100,done=True,ok=True,stage="Done",
                            message=f"{app['name']} native service {action}ed (demo).")
                return
            r=subprocess.run(["systemctl",action,app_id],capture_output=True,text=True,timeout=120)
            ok=r.returncode==0
            if ok:
                rec["running"]=(action!="stop"); rec["installed"]=True; rec["mode"]="native"; save_state(state())
            _job_update(job_id,pct=100,done=True,ok=ok,stage="Done" if ok else "Failed",
                        message=(f"{app['name']} native service {action}ed." if ok
                                 else f"systemctl {action} {app_id} failed: {(r.stderr or r.stdout).strip()[:300]}"),
                        log=[(r.stdout+r.stderr).strip()[-500:]] if (r.stdout or r.stderr) else [])
        threading.Thread(target=_run_native,daemon=True).start()
        return {"ok":True,"job":job_id,"message":f"{verb} {app['name']} (native)…"}
    compose = Path(rec.get("compose") or (APPS_DIR / app_id / "docker-compose.yml"))
    verb={"start":"Starting","stop":"Stopping","restart":"Restarting"}[action]
    job_id = secrets.token_hex(6)
    JOBS[job_id] = {"id": job_id, "kind": "app."+action, "name": app["name"],
                    "app_id": app_id, "action": action, "pct": 5,
                    "stage": f"{verb} {app['name']}…", "done": False,
                    "ok": None, "message": "", "log": [], "containers": [],
                    "started": time.time(), "label": f"{verb} {app['name']}"}
    def fail(msg, log=None):
        _job_update(job_id, pct=100, stage="Failed", done=True, ok=False,
                    message=msg, log=(log or [])[-40:],
                    containers=_app_containers(app_id, compose))
    def run():
        audit("app."+action, app_id)
        if DEMO or not shutil.which("docker"):
            for pct,stage in [(30,"Checking compose file…"),(65,f"{verb} containers (demo)…"),(90,"Checking status…")]:
                _job_update(job_id, pct=pct, stage=stage); time.sleep(0.5)
            rec["running"] = (action != "stop"); save_state(state())
            _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                        message=f"{app['name']} marked {action}ed (demo/no-docker mode). Command: docker compose -f {compose} {'up -d' if action!='stop' else 'stop'}")
            return
        if not compose.exists():
            fail(f"Compose file not found: {compose}. The app may not be fully installed — reinstall it from the App Store, then try again.")
            return
        _job_update(job_id, pct=15, stage="Checking Docker and compose file…",
                    containers=_app_containers(app_id, compose))
        cmd = ["docker","compose","-f",str(compose)] + (
            ["up","-d"] if action=="start" else ["stop"] if action=="stop" else ["restart"])
        _job_update(job_id, pct=35, stage=("Pulling images / starting containers… (first start can take minutes)"
                                           if action=="start" else f"{verb} containers…"))
        log=[]
        try:
            proc=subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            deadline=time.time()+1800
            for line in proc.stdout:
                line=line.rstrip()
                if line:
                    log.append(line[-300:]); log=log[-40:]
                    _job_update(job_id, log=list(log),
                                pct=min(85, 35+len(log)//2))
                if time.time()>deadline:
                    proc.kill(); fail(f"{verb} timed out after 30 minutes. Last output below — check internet/DNS and disk space, then Retry.", log); return
            rc=proc.wait()
        except Exception as ex:
            fail(f"Could not run Docker: {ex}. Check Docker service in Services, then Retry.", log); return
        if rc!=0:
            tail=[]
            try:
                r=subprocess.run(["docker","compose","-f",str(compose),"logs","--tail","30"],
                                 capture_output=True,text=True,timeout=60)
                tail=(r.stdout+r.stderr).splitlines()[-30:]
            except Exception: pass
            reason=next((x for x in reversed(log) if any(k in x.lower() for k in
                         ("error","failed","denied","no such","port is already","bind","pull access","manifest"))),
                        log[-1] if log else f"docker compose exited {rc}")
            rec["running"]=False; st=state(); st.setdefault("apps",{})[app_id]=rec; save_state(st)
            fail(f"{app['name']} did not {action}. Reason: {reason}\n\nCommon causes: port already used by another app, image pull failed (internet/DNS), missing volume folder, or app config error. Full output + container logs below.", log+["— container logs —"]+tail)
            return
        _job_update(job_id, pct=90, stage="Checking container status…")
        containers=_app_containers(app_id, compose)
        running=[c for c in containers if c["state"].lower()=="running"]
        if action!="stop" and containers and not running:
            tail=[]
            try:
                r=subprocess.run(["docker","compose","-f",str(compose),"logs","--tail","30"],
                                 capture_output=True,text=True,timeout=60)
                tail=(r.stdout+r.stderr).splitlines()[-30:]
            except Exception: pass
            rec["running"]=False; st=state(); st.setdefault("apps",{})[app_id]=rec; save_state(st)
            fail(f"{app['name']} containers exited immediately ({'; '.join(c['name']+': '+c['status'] for c in containers)}). Container logs below show why.", log+["— container logs —"]+tail)
            return
        rec["running"]=(action!="stop"); st=state(); st.setdefault("apps",{})[app_id]=rec; save_state(st)
        _job_update(job_id, pct=100, stage="Done", done=True, ok=True, containers=containers,
                    message=(f"✅ {app['name']} is running. Click its green-dot button to open." if action!="stop"
                             else f"⏹ {app['name']} stopped."))
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "job": job_id, "message": f"{verb} {app['name']}…"}

def uninstall_app(app_id, remove_data=False, confirm="", role="user"):
    """Uninstall an app (Rasel 27 Dec 2026): App Store cards get an
    Uninstall option with two choices — keep data (default: containers/
    service removed, app folder + config kept, reinstall picks it up)
    or completely remove data (app folder deleted, Docker named
    volumes removed, SSO client + custom-app definition forgotten).
    Admin only. Complete removal needs typed confirmation
    "REMOVE <app-id>" checked server-side. Only the app's own folder
    under APPS_DIR is ever deleted — pools, shares, home folders and
    media the app merely mounted are never touched. Docker images and
    OS packages are kept (they can be shared by other apps)."""
    if not DEMO and role != "admin":
        return {"ok": False, "error": "admin only — ask a KirraNAS admin to uninstall apps"}
    if not re.match(r"^[a-z0-9][a-z0-9-]*$", app_id or ""):
        return {"ok": False, "error": "unknown app"}
    if app_id == "pikistudio":
        return {"ok": False, "error": "PikiStudio is built into KirraNAS (concept and creation: Arib Mahmud) — there is no separate install to uninstall. It uses no Docker and no background service."}
    if app_id in PANEL_SERVICES:
        return {"ok": False, "error": f"{PANEL_SERVICES[app_id]['name']} is an OS service, not a KirraNAS app install — stop/disable it in Services. KirraNAS does not uninstall OS packages."}
    meta = next((a for a in all_apps() + BUNDLES if a["id"] == app_id), None)
    st = state(); rec = (st.get("apps") or {}).get(app_id) or {}
    folder = APPS_DIR / app_id
    compose = Path(rec.get("compose") or (folder / "docker-compose.yml"))
    native_marker = folder / "native" / "installed.json"
    installed = bool(rec.get("installed") or compose.exists()
                     or native_marker.exists())
    if app_id == "kirraoffice" and not installed and _bundle_present("nextcloud-onlyoffice"):
        return {"ok": False, "error": "KirraOffice here is provided by KirraCloud (one shared document server) — uninstall KirraCloud to remove it, or install the standalone KirraOffice first."}
    if not meta and not installed:
        return {"ok": False, "error": "unknown app"}
    if not installed:
        return {"ok": False, "error": f"{(meta or {}).get('name', app_id)} is not installed — nothing to uninstall."}
    name = (meta or {}).get("name") or rec.get("name") or app_id
    if remove_data and confirm != f"REMOVE {app_id}":
        return {"ok": False, "error": f"Complete data removal needs typed confirmation: REMOVE {app_id}"}
    if any(j.get("app_id") == app_id and not j.get("done") for j in JOBS.values()):
        return {"ok": False, "error": f"Another job for {name} is still running — wait for it to finish, then uninstall."}
    job_id = secrets.token_hex(6)
    JOBS[job_id] = {"id": job_id, "kind": "app.uninstall", "name": name,
                    "app_id": app_id, "action": "uninstall", "pct": 5,
                    "stage": f"Uninstalling {name}…", "done": False,
                    "ok": None, "message": "", "log": [], "containers": [],
                    "started": time.time(),
                    "label": f"Uninstall {name}" + (" + remove data" if remove_data else " (keep data)")}
    def run():
        log = []
        def upd(pct, stage, line=None):
            if line: log.append(str(line)[-300:])
            _job_update(job_id, pct=pct, stage=stage, log=list(log[-40:]))
        def fail(msg):
            _job_update(job_id, pct=100, stage="Failed", done=True, ok=False,
                        message=msg, log=list(log[-40:]))
        try:
            audit("app.uninstall", app_id + (" (complete data removal)" if remove_data else " (keep data)"))
            # Native systemd service (bundle or catalog native install).
            unit = Path(f"/etc/systemd/system/{app_id}.service")
            if native_marker.exists() or rec.get("mode") == "native" or unit.exists():
                upd(20, f"Stopping {name} native service…")
                if not DEMO and shutil.which("systemctl"):
                    r = subprocess.run(["systemctl", "disable", "--now", app_id],
                                       capture_output=True, text=True, timeout=120)
                    log += (r.stdout + r.stderr).splitlines()[-5:]
                    if unit.exists():
                        unit.unlink()
                        subprocess.run(["systemctl", "daemon-reload"],
                                       capture_output=True, text=True, timeout=60)
                    log.append(f"Native service {app_id}.service stopped, disabled and removed.")
            # Docker containers (+ named volumes on complete removal).
            if compose.exists():
                upd(45, f"Removing {name} containers" + (" and Docker volumes…" if remove_data else "…"))
                if not DEMO and shutil.which("docker"):
                    cmd = ["docker", "compose", "-f", str(compose), "down"]
                    if remove_data: cmd.append("-v")
                    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
                    log += (r.stdout + r.stderr).splitlines()[-15:]
                    if r.returncode != 0:
                        fail(f"Docker could not remove {name} containers — nothing was deleted. "
                             f"Reason: {(r.stderr or r.stdout).strip()[-300:]} Check Docker in Services, then Retry.")
                        return
                if not remove_data:
                    # Keep data, but the app must read as uninstalled:
                    # compose/marker presence is what cards check.
                    try:
                        compose.replace(compose.with_name("docker-compose.yml.uninstalled"))
                    except Exception:
                        pass
            if not remove_data and native_marker.exists():
                native_marker.unlink()
            if remove_data:
                upd(70, f"Deleting {name} app folder and data…")
                if folder.is_symlink():
                    folder.unlink()  # never follow a symlink to delete its target
                elif folder.exists():
                    if os.path.ismount(folder):
                        fail(f"{folder} is a mount point — refusing to delete it. Unmount it in Storage first; nothing was deleted.")
                        return
                    shutil.rmtree(folder)
                # Legacy pre-/srv copy (migration backup), only when it is
                # an installed app folder — never shipped embedded code.
                legacy = EMBEDDED_APPS_DIR / app_id
                if (legacy != folder and legacy.exists() and not legacy.is_symlink()
                        and app_id not in EMBEDDED_CODE_BUNDLES
                        and ((legacy / "docker-compose.yml").exists()
                             or (legacy / "native" / "installed.json").exists())):
                    shutil.rmtree(legacy)
                    log.append(f"Legacy app folder {legacy} removed.")
                # Forget SSO client + custom-app definition.
                cfg = config(); changed = False
                clients = cfg.get("oidc_clients") or {}
                for key in {app_id, OIDC_CLIENT_ALIASES.get(app_id, "")}:
                    if key and key in clients:
                        del clients[key]; changed = True
                if changed: cfg["oidc_clients"] = clients
                if any(a.get("id") == app_id for a in cfg.get("custom_apps", [])):
                    cfg["custom_apps"] = [a for a in cfg["custom_apps"] if a.get("id") != app_id]
                    changed = True
                    log.append("Custom app definition removed.")
                if changed and not DEMO:
                    save_json(CONFIG_PATH, cfg)
            # State record + default-app resurrection guard.
            st2 = state(); (st2.setdefault("apps", {})).pop(app_id, None)
            save_state(st2)
            if app_id in DEFAULT_INSTALLED_BUNDLES and not DEMO:
                cfg = config()
                if not cfg.get("default_apps_attempted_v2"):
                    cfg["default_apps_attempted_v2"] = True
                    save_json(CONFIG_PATH, cfg)
            if remove_data:
                msg = (f"🗑️ {name} completely removed — containers/service, app folder "
                       f"({folder}), Docker volumes and SSO client deleted. Pools, shares, "
                       f"home folders and media it only mounted were NOT touched. "
                       f"Docker images/OS packages are kept (shared with other apps).")
            else:
                msg = (f"✅ {name} uninstalled — containers/service removed, data and config "
                       f"kept in {folder}. Reinstall from the App Store any time and it "
                       f"picks up where it left off.")
            upd(100, "Done", msg)
            _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                        message=msg, log=list(log[-40:]))
        except Exception as ex:
            fail(f"Uninstall of {name} failed: {ex}")
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "job": job_id, "message": f"Uninstalling {name}…"}


def _validate_share(share, cfg, original=None):
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}$", share["name"]):
        return "share name: letters, numbers, spaces, _ . - (max 64)"
    if not share["path"].startswith("/") or ".." in share["path"].split("/") or \
            any(c in share["path"] for c in "\n\r"):
        return "path must be an absolute folder path"
    if share["protocol"] not in ("smb", "nfs"):
        return "protocol must be SMB or NFS"
    for other in cfg.get("shares", []):
        if other is not original and other.get("name") == share["name"] and \
                other.get("protocol") == share["protocol"]:
            return f"a {share['protocol'].upper()} share named {share['name']} already exists"
    # Store canonical usernames only; typed case never splits an ACL.
    share["permissions"]["users"] = _share_perms(share)["users"]
    known_users = {u["name"].casefold() for u in list_users()}
    known_groups = {g["name"] for g in list_groups()}
    for kind, known in (("users", known_users), ("groups", known_groups)):
        for name, mode in share["permissions"][kind].items():
            if mode not in ("rw", "ro", "deny"):
                return f"invalid permission for {name}"
            probe = name.casefold() if kind == "users" else name
            if known and probe not in known:
                return f"{kind[:-1]} '{name}' does not exist"
    for c in share["nfs_clients"]:
        client = c.get("client", "")
        if c.get("mode") not in ("rw", "ro"):
            return "NFS client mode must be rw or ro"
        if not re.match(r"^(\*|\*\.[A-Za-z0-9.-]+|[A-Za-z0-9][A-Za-z0-9.-]*"
                        r"(/(\d|[12]\d|3[0-2]))?)$", client):
            return f"invalid NFS client '{client}' (use IP, CIDR, hostname or *)"
    return ""

def _share_from_form(form):
    try:
        perms = json.loads(form.get("permissions", ["{}"])[0] or "{}")
        clients = json.loads(form.get("nfs_clients", ["[]"])[0] or "[]")
    except Exception:
        return None, "invalid permissions data"
    if not isinstance(perms, dict) or not isinstance(clients, list):
        return None, "invalid permissions data"
    share = {"name": form.get("name", [""])[0].strip(),
             "path": form.get("path", [""])[0].strip(),
             "protocol": form.get("protocol", ["smb"])[0],
             "readonly": form.get("readonly", [""])[0] in ("on", "1", "true"),
             "guest": form.get("guest", [""])[0] in ("on", "1", "true"),
             "permissions": {"users": dict(perms.get("users") or {}),
                             "groups": dict(perms.get("groups") or {})},
             "nfs_clients": [{"client": str(c.get("client", "")).strip(),
                              "mode": c.get("mode", "rw")} for c in clients
                             if isinstance(c, dict) and str(c.get("client", "")).strip()]}
    # Drop inherit/empty entries; only explicit rw/ro/deny are stored.
    for kind in ("users", "groups"):
        share["permissions"][kind] = {k: v for k, v in share["permissions"][kind].items()
                                      if v in ("rw", "ro", "deny")}
    return share, ""

def _apply_share_acl(share, previous=None, recursive=False):
    """Mirror share permissions into POSIX ACLs (incl. default ACLs)."""
    if DEMO:
        return "ACLs simulated in demo mode."
    path = share["path"]
    if not Path(path).exists():
        return f"⚠️ ACL not applied: {path} does not exist yet."
    if not shutil.which("setfacl"):
        return "⚠️ ACL not applied: setfacl missing (install the acl package)."
    mode_perms = {"rw": "rwx", "ro": "r-x", "deny": "---"}
    specs, removals = [], []
    old = _share_perms(previous or {})
    new = _share_perms(share)
    for kind, prefix in (("users", "u"), ("groups", "g")):
        for name, mode in new[kind].items():
            specs += [f"{prefix}:{name}:{mode_perms[mode]}",
                      f"d:{prefix}:{name}:{mode_perms[mode]}"]
        for name in old[kind]:
            if name not in new[kind]:
                removals += [f"{prefix}:{name}", f"d:{prefix}:{name}"]
    if share.get("guest"):
        other = "r-x" if share.get("readonly") else "rwx"
        specs += [f"o::{other}", f"d:o::{other}"]
    cmds = []
    if removals:
        cmds.append(["setfacl"] + (["-R"] if recursive else []) +
                    ["-x", ",".join(removals), path])
    if specs:
        cmds.append(["setfacl"] + (["-R"] if recursive else []) +
                    ["-m", ",".join(specs), path])
    if not cmds:
        return "No per-user/group ACL entries to apply."
    result = _run_steps(cmds, "share.acl", f"{share['name']} {path}")
    if result.get("ok"):
        return "Folder ACLs applied" + (" recursively." if recursive else ".")
    return "⚠️ " + (result.get("error") or "ACL apply failed")

def share_action(form, role="user"):
    if not DEMO and role != "admin":
        return {"ok": False, "error": "admin only"}
    action = form.get("action", ["add"])[0]
    cfg = config()
    shares = cfg.setdefault("shares", [])
    if action == "delete":
        name = form.get("original_name", [""])[0]
        proto = form.get("original_protocol", [""])[0]
        idx = next((i for i, x in enumerate(shares)
                    if x.get("name") == name and x.get("protocol") == proto), None)
        if idx is None:
            return {"ok": False, "error": "share not found"}
        removed = shares.pop(idx)
        if not DEMO:
            save_json(CONFIG_PATH, cfg)
        audit("share.delete", f"{name} ({proto})")
        return {"ok": True,
                "message": f"Share {name} deleted (folder kept).\n" + apply_all_shares()}
    share, err = _share_from_form(form)
    if err:
        return {"ok": False, "error": err}
    original = None
    if action == "edit":
        name = form.get("original_name", [""])[0]
        proto = form.get("original_protocol", [""])[0]
        original = next((x for x in shares if x.get("name") == name
                         and x.get("protocol") == proto), None)
        if original is None:
            return {"ok": False, "error": "share not found — refresh and try again"}
    elif action != "add":
        return {"ok": False, "error": "unknown share action"}
    err = _validate_share(share, cfg, original)
    if err:
        return {"ok": False, "error": err}
    previous = dict(original) if original else None
    if original is not None:
        shares[shares.index(original)] = share
    else:
        shares.append(share)
    if not DEMO:
        save_json(CONFIG_PATH, cfg)
    audit("share." + action, f"{share['name']} ({share['protocol']}) {share['path']}")
    notes = [apply_all_shares()]
    if form.get("apply_acl", ["1"])[0] == "1":
        notes.append(_apply_share_acl(
            share, previous, form.get("acl_recursive", ["0"])[0] == "1"))
    verb = "updated" if action == "edit" else "added"
    return {"ok": True, "share": share,
            "message": f"✅ Share {share['name']} {verb}.\n" + "\n".join(notes)}

def add_share(form):
    return share_action(form, role="admin")


# --- single sign-on: KirraNAS as OIDC provider for Nextcloud/Immich ---
OIDC_CODES = {}
OIDC_TOKENS = {}

def _config_file_readable():
    """False only when config.json exists but cannot be parsed — in that
    case callers must not save defaults over it (that would wipe OIDC
    clients and every other setting)."""
    if not CONFIG_PATH.exists():
        return True
    try:
        return isinstance(json.loads(CONFIG_PATH.read_text()), dict)
    except Exception:
        return False

def oidc_clients():
    """All registered KirraNAS SSO clients. Seeds nextcloud/immich when
    absent but NEVER drops other clients (kirranvr, photoprism, …):
    the old version replaced the whole map whenever it looked empty,
    so one partial config read permanently unregistered KirraNVR and
    its login failed with invalid_client."""
    cfg = config()
    clients = cfg.get("oidc_clients")
    if not isinstance(clients, dict):
        clients = {}
    changed = False
    for name in ("nextcloud", "immich"):
        if not isinstance(clients.get(name), dict) or not clients[name].get("client_secret"):
            clients[name] = {"client_id": f"kirranas-{name}",
                             "client_secret": secrets.token_hex(24)}
            changed = True
    if changed and not DEMO and _config_file_readable():
        cfg["oidc_clients"] = clients
        save_json(CONFIG_PATH, cfg)
    return clients


def lan_ip():
    """Primary LAN IP (not 127.0.1.1 from /etc/hosts)."""
    try:
        sk=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        sk.connect(("8.8.8.8",80)); ip=sk.getsockname()[0]; sk.close()
        return ip
    except Exception:
        return socket.gethostbyname(socket.gethostname())



def _tls_pair_ok():
    """True only if cert+key exist, match, and cert is not expired."""
    cert, key = ROOT/"cert.pem", ROOT/"key.pem"
    if not (cert.exists() and key.exists()):
        return False
    try:
        r=subprocess.run(["openssl","x509","-in",str(cert),"-noout","-checkend","0"],
                         capture_output=True,timeout=30)
        if r.returncode!=0: return False
        c=subprocess.run(["openssl","x509","-in",str(cert),"-noout","-pubkey"],
                         capture_output=True,text=True,timeout=30).stdout
        k=subprocess.run(["openssl","pkey","-in",str(key),"-pubout"],
                         capture_output=True,text=True,timeout=30).stdout
        return bool(c) and c==k
    except Exception:
        return False


def _cert_covers_current_ip():
    """True if cert SAN includes current LAN IP, or cert is a real
    (non-KirraNAS-CA) certificate we must never overwrite. After an IP
    change the old leaf SAN lacks the new address, so browsers/OIDC
    clients reject it for the new IP even though the pair is valid."""
    cert=ROOT/"cert.pem"
    if not cert.exists():
        return False
    try:
        out=subprocess.run(["openssl","x509","-in",str(cert),"-noout",
                            "-issuer","-subject","-ext","subjectAltName"],
                           capture_output=True,text=True,timeout=30).stdout
    except Exception:
        return True  # cannot inspect: do not churn certificates
    if "KirraNAS CA" not in out and "CN = kirranas" not in out \
            and "CN=kirranas" not in out:
        return True  # real certificate installed by the user
    try: ip=lan_ip()
    except Exception: return True
    return (f"IP Address:{ip}" in out or f"IP:{ip}" in out
            or ip in ("127.0.0.1",""))

def ensure_tls(force=False):
    """KirraNAS CA + leaf certificate (CA-as-leaf breaks strict OIDC clients).

    Runs on every start until a valid cert+key pair exists, so an ISO
    install (certs stripped by the installer) comes up on HTTPS on first
    boot, and a partial/failed generation (e.g. ca.pem only) self-heals
    instead of leaving the portal on HTTP forever. Also re-issues the
    leaf (same CA) when the NAS IP changed and the SAN no longer
    covers it. Failures are logged to stderr (journal), never silent,
    and never crash the portal.
    """
    if DEMO or (not force and _tls_pair_ok() and _cert_covers_current_ip()):
        return
    try:
        ip=lan_ip()
    except Exception:
        ip="127.0.0.1"
    name=socket.gethostname() or "kirranas"
    # SAN entries must be plain DNS names; drop anything openssl rejects.
    _dom=""
    try: _dom=(config().get("remote_access",{}) or {}).get("domain","") or ""
    except Exception: pass
    dns=[d for d in ("kirranas",name,name+".local","localhost",_dom)
         if d and all(ch.isalnum() or ch in "-." for ch in d)]
    sans=",".join([f"DNS:{d}" for d in dict.fromkeys(dns)]
                  +["IP:127.0.0.1"]+([f"IP:{ip}"] if ip!="127.0.0.1" else []))
    ext=ROOT/"leaf.ext"
    try:
        ext.write_text(f"subjectAltName={sans}\n"
                       "basicConstraints=critical,CA:FALSE\n"
                       "keyUsage=digitalSignature,keyEncipherment\n"
                       "extendedKeyUsage=serverAuth\n")
        cmds=[]
        if not ((ROOT/"ca.pem").exists() and (ROOT/"ca-key.pem").exists()):
            cmds.append(["openssl","req","-x509","-newkey","rsa:2048",
                "-keyout",str(ROOT/"ca-key.pem"),"-out",str(ROOT/"ca.pem"),
                "-days","3650","-nodes","-subj","/CN=KirraNAS CA",
                "-addext","basicConstraints=critical,CA:TRUE",
                "-addext","keyUsage=critical,keyCertSign,cRLSign"])
        cmds += [["openssl","req","-newkey","rsa:2048","-keyout",str(ROOT/"key.pem"),
                  "-out",str(ROOT/"leaf.csr"),"-nodes","-subj","/CN=kirranas"],
                 ["openssl","x509","-req","-in",str(ROOT/"leaf.csr"),
                  "-CA",str(ROOT/"ca.pem"),"-CAkey",str(ROOT/"ca-key.pem"),
                  "-CAcreateserial","-out",str(ROOT/"cert.pem"),
                  "-days","825","-extfile",str(ext)]]
        for cmd in cmds:
            r=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
            if r.returncode!=0:
                print(f"KirraNAS TLS: {' '.join(cmd[:2])} failed: "
                      f"{(r.stderr or r.stdout).strip()[:300]}",file=sys.stderr)
        if not _tls_pair_ok():
            # Last resort: plain self-signed leaf so portal is still HTTPS.
            r=subprocess.run(["openssl","req","-x509","-newkey","rsa:2048",
                "-keyout",str(ROOT/"key.pem"),"-out",str(ROOT/"cert.pem"),
                "-days","825","-nodes","-subj","/CN=kirranas",
                "-addext",f"subjectAltName={sans}"],
                capture_output=True,text=True,timeout=120)
            if r.returncode!=0:
                print("KirraNAS TLS: self-signed fallback failed: "
                      f"{(r.stderr or r.stdout).strip()[:300]}",file=sys.stderr)
            elif not (ROOT/"ca.pem").exists():
                # Bundles mount ca.pem as trust anchor; leaf is its own CA here.
                (ROOT/"ca.pem").write_bytes((ROOT/"cert.pem").read_bytes())
        for f in ("ca-key.pem","key.pem"):
            try: (ROOT/f).chmod(0o600)
            except Exception: pass
        if _tls_pair_ok():
            print("KirraNAS TLS: certificate ready (HTTPS portal)",file=sys.stderr)
        else:
            print("KirraNAS TLS: WARNING no valid certificate — portal will "
                  "start on HTTP. Check openssl is installed and "
                  f"{ROOT} is writable, then restart kirranas.",file=sys.stderr)
    except Exception as e:
        print(f"KirraNAS TLS: generation error: {e}",file=sys.stderr)

def update_hosts():
    """Keep /etc/hosts hostname entry pointing at the current LAN IP,
    so SSO authorities never resolve to 127.0.1.1 after IP changes."""
    if DEMO:
        return
    try:
        ip=lan_ip(); name=socket.gethostname()
        hosts=Path("/etc/hosts"); lines=hosts.read_text().splitlines()
        out=[]; done=False
        for line in lines:
            parts=line.split()
            if len(parts)>=2 and name in parts[1:] and not line.strip().startswith("#"):
                if not done:
                    out.append(f"{ip} {name} kirranas"); done=True
                continue
            out.append(line)
        if not done:
            out.append(f"{ip} {name} kirranas")
        new_text="\n".join(out)+"\n"
        if new_text!=hosts.read_text():
            hosts.write_text(new_text)
    except Exception:
        pass


# ---------- Remote Access wizard ----------
def _which(name): return shutil.which(name)
def _svc_active(name):
    try: return subprocess.run(["systemctl","is-active",name],capture_output=True,text=True,timeout=10).stdout.strip()=="active"
    except Exception: return False

def tailscale_status():
    out={"installed":bool(_which("tailscale")),"connected":False,"ip":"","magicdns":"","hostname":socket.gethostname(),"auth_url":""}
    if not out["installed"]: return out
    try:
        r=subprocess.run(["tailscale","status","--json"],capture_output=True,text=True,timeout=15)
        d=json.loads(r.stdout or "{}"); me=d.get("Self") or {}
        out["connected"]=d.get("BackendState")=="Running" and bool(me.get("Online",True))
        ips=me.get("TailscaleIPs") or []; out["ip"]=ips[0] if ips else ""
        out["magicdns"]=(me.get("DNSName") or "").rstrip(".")
        out["auth_url"]=d.get("AuthURL") or ""
    except Exception as e: out["error"]=str(e)[:200]
    return out

def cloudflare_status():
    cfg=config().get("remote_access",{})
    return {"installed":bool(_which("cloudflared")),"service_active":_svc_active("cloudflared"),
            "token_saved":(ROOT/".cloudflare-tunnel-token").exists(),
            "hostname":cfg.get("cloudflare_hostname","")}

def cert_status():
    cert=ROOT/"cert.pem"; out={"present":cert.exists(),"self_signed":True,"subject":"","issuer":"","expires":"","sans":[],"days_left":None,"covers_ip":_cert_covers_current_ip() if cert.exists() else False}
    if not cert.exists(): return out
    try:
        r=subprocess.run(["openssl","x509","-in",str(cert),"-noout","-subject","-issuer","-enddate","-ext","subjectAltName"],
                         capture_output=True,text=True,timeout=15)
        for line in r.stdout.splitlines():
            if line.startswith("subject="): out["subject"]=line[8:]
            elif line.startswith("issuer="): out["issuer"]=line[7:]
            elif line.startswith("notAfter="): out["expires"]=line[9:]
            elif "DNS:" in line or "IP Address:" in line: out["sans"]=[x.strip() for x in line.split(",")]
        out["self_signed"]="KirraNAS CA" in out["issuer"] or out["subject"]==out["issuer"]
        try:
            import datetime as _dt
            _exp=_dt.datetime.strptime(out["expires"].replace(" GMT",""),"%b %d %H:%M:%S %Y")
            out["days_left"]=(_exp-_dt.datetime.utcnow()).days
        except Exception: pass
    except Exception: pass
    return out

def remote_access_status(role="admin"):
    cfg=config(); ra=cfg.get("remote_access",{})
    port=cfg.get("portal_port",8768); ip=lan_ip(); host=socket.gethostname()
    return {"ok":True,"can_manage":role=="admin","docs_url":"https://github.com/KirraSyncAU/KirraNAS/blob/main/docs/REMOTE-ACCESS.md","lan_ip":ip,"hostname":host,"portal_port":port,
      "portal_url":f"https://{ip}:{port}/","domain":ra.get("domain",""),
      "sso_issuer":f"https://{ra.get('domain') or ip}:{port}",
      "tailscale":tailscale_status(),"cloudflare":cloudflare_status(),"cert":cert_status(),
      "guidance":[
        "Recommended: Tailscale — private, no open ports, works anywhere.",
        "Cloudflare Tunnel: public hostname without port forwarding; put Cloudflare Access in front.",
        "DDNS + port forwarding exposes the portal to the internet — last resort; keep 2FA/passkeys on, strong passwords, updates on.",
        "After changing IP, KirraNAS automatically rewrites apps' SSO issuer/redirect URLs to the new address on startup and app open — no reinstall. After changing domain/port, open each app once from Installed Apps so it re-registers."]}

def _install_pkg_hint(tool):
    return {"ok":False,"error":f"{tool} is not installed yet. Use the Install button (needs internet), then continue the wizard."}

def _generate_csr(domain):
    """CSR + private key for an optional FreeSSL/real certificate.
    Key stays on the NAS (0600, never returned); only the CSR is shown."""
    domain=(domain or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}",domain):
        return {"ok":False,"error":"Enter your domain first (like nas.example.com) — the certificate is issued for that name."}
    key=ROOT/".freessl-key.pem"; csr=ROOT/".freessl.csr"
    r=subprocess.run(["openssl","req","-new","-newkey","rsa:2048","-nodes",
        "-keyout",str(key),"-out",str(csr),"-subj",f"/CN={domain}",
        "-addext",f"subjectAltName=DNS:{domain}"],
        capture_output=True,text=True,timeout=60)
    if r.returncode or not csr.exists():
        return {"ok":False,"error":"CSR generation failed: "+(r.stderr or "")[-300:]}
    key.chmod(0o600)
    return {"ok":True,"csr":csr.read_text(),"domain":domain,
            "message":"CSR ready for "+domain+". Paste it into FreeSSL (optional — e.g. your Spaceship FreeSSL or another free provider), complete their domain check, then paste the issued certificate below. Your private key never leaves this NAS."}

def remote_access_action(form, role="admin"):
    action=form.get("action",[""])[0]
    if DEMO: return {"ok":True,"message":"Demo mode: no changes made.","status":remote_access_status()}
    if action=="status": return remote_access_status(role)
    if role!="admin":
        return {"ok":False,"error":"Remote Access changes are admin only. You can view status and the guide; ask a KirraNAS admin to make changes.","status":remote_access_status(role)}
    if action=="tailscale-install":
        if _which("tailscale"): return {"ok":True,"message":"Tailscale already installed.","status":remote_access_status()}
        r=subprocess.run("curl -fsSL https://tailscale.com/install.sh | sh",shell=True,capture_output=True,text=True,timeout=600)
        audit("remote.tailscale_install","ok" if r.returncode==0 else "failed")
        return {"ok":r.returncode==0,"message":"Tailscale installed. Next: Connect.","error":(r.stderr or "")[-300:] if r.returncode else "",
                "status":remote_access_status()}
    if action=="tailscale-up":
        if not _which("tailscale"): return _install_pkg_hint("Tailscale")
        # Start login without blocking; auth URL surfaces via status.
        subprocess.Popen(["tailscale","up"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        time.sleep(3); st=tailscale_status(); audit("remote.tailscale_up","started")
        msg=("Already connected: "+(st["magicdns"] or st["ip"])) if st["connected"] else \
            ("Open the sign-in link, approve this NAS, then Refresh status." if st["auth_url"] else
             "Sign-in started — Refresh status in a few seconds for the link.")
        return {"ok":True,"message":msg,"auth_url":st["auth_url"],"status":remote_access_status()}
    if action=="cloudflare-token":
        token=form.get("token",[""])[0].strip(); hostname=form.get("hostname",[""])[0].strip()
        if len(token)<40: return {"ok":False,"error":"That does not look like a Cloudflare Tunnel token (too short). Copy it from Zero Trust → Networks → Tunnels → your tunnel → Install connector."}
        f=ROOT/".cloudflare-tunnel-token"; f.write_text(token); f.chmod(0o600)
        cfg=config(); ra=cfg.setdefault("remote_access",{}); ra["cloudflare_hostname"]=hostname
        if hostname: ra["domain"]=hostname
        save_json(CONFIG_PATH,cfg); audit("remote.cloudflare_token_saved",hostname)
        return {"ok":True,"message":"Token saved securely (never shown again). Next: Install connector. In Cloudflare, map your hostname to https://localhost:"+str(cfg.get("portal_port",8768))+" with No-TLS-Verify on (self-signed) or use a real certificate.",
                "status":remote_access_status()}
    if action=="cloudflare-install":
        f=ROOT/".cloudflare-tunnel-token"
        if not f.exists(): return {"ok":False,"error":"Save the tunnel token first (step 1)."}
        if not _which("cloudflared"):
            arch={"x86_64":"amd64","aarch64":"arm64","armv7l":"arm"}.get(MACHINE,"amd64")
            url=f"https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-{arch}.deb"
            r=subprocess.run(f"curl -fsSL -o /tmp/cloudflared.deb {url} && apt-get install -y /tmp/cloudflared.deb",
                             shell=True,capture_output=True,text=True,timeout=600)
            if r.returncode: audit("remote.cloudflared_install","failed")
            if r.returncode: return {"ok":False,"error":"cloudflared install failed: "+(r.stderr or "")[-300:]}
        token=f.read_text().strip()
        r=subprocess.run(["cloudflared","service","install",token],capture_output=True,text=True,timeout=120)
        subprocess.run(["systemctl","enable","--now","cloudflared"],capture_output=True,timeout=60)
        audit("remote.cloudflared_service","ok" if _svc_active("cloudflared") else "check")
        return {"ok":_svc_active("cloudflared"),"message":"Cloudflare Tunnel connector running. Map hostname in Cloudflare dashboard, then open it from your phone (Wi-Fi off) to test.",
                "error":"" if _svc_active("cloudflared") else (r.stderr or r.stdout or "")[-300:],
                "status":remote_access_status()}
    if action=="renew-selfsigned":
        # One-click issue/renew of the self-signed (KirraNAS CA) cert.
        # Same CA is kept, so devices that trusted it stay trusted; the
        # leaf is re-issued covering current IP/hostname/domain.
        st=cert_status()
        if st["present"] and not st["self_signed"]:
            return {"ok":False,"error":"A real (non-self-signed) certificate is installed — one-click renew will not overwrite it. Renew it with your provider and paste it below, or remove it first.","status":remote_access_status()}
        for name in ("cert.pem","key.pem"):
            src=ROOT/name
            if src.exists(): shutil.copy2(src,ROOT/(name+".prev.bak"))
        ensure_tls(force=True)
        if not _tls_pair_ok():
            for name in ("cert.pem","key.pem"):
                bak=ROOT/(name+".prev.bak")
                if bak.exists(): shutil.copy2(bak,ROOT/name)
            audit("remote.selfsigned_renew","failed-restored")
            return {"ok":False,"error":"Certificate renewal failed — previous certificate restored, nothing changed. Check openssl is installed, then try again.","status":remote_access_status()}
        audit("remote.selfsigned_renew","ok")
        cfg=config()
        threading.Timer(2,lambda: subprocess.run(["systemctl","restart","kirranas"],timeout=60)).start()
        return {"ok":True,"message":"Self-signed certificate issued/renewed (same KirraNAS CA, covers "+lan_ip()+" and this hostname). Portal restarting — reconnect in a few seconds; accept the browser warning once if shown. Apps pick up the new certificate when reopened/restarted.","status":remote_access_status()}
    if action=="csr-generate":
        r=_generate_csr(form.get("domain",[""])[0])
        if r.get("ok"): audit("remote.csr_generated",r["domain"])
        r["status"]=remote_access_status(); return r
    if action=="freessl-install":
        cert=form.get("cert",[""])[0].strip()
        domain=form.get("domain",[""])[0].strip().lower()
        key=ROOT/".freessl-key.pem"
        if "BEGIN CERTIFICATE" not in cert:
            return {"ok":False,"error":"Paste the full issued certificate (BEGIN CERTIFICATE … END CERTIFICATE)."}
        if not key.exists():
            return {"ok":False,"error":"No CSR key on this NAS yet — generate the CSR first (same domain), then install the certificate issued for it."}
        tc=ROOT/".freessl-cert.pem"; tc.write_text(cert+"\n")
        def _pub(args):
            r=subprocess.run(args,capture_output=True,text=True,timeout=30); return r.stdout.strip()
        cp=_pub(["openssl","x509","-pubkey","-noout","-in",str(tc)])
        kp=_pub(["openssl","pkey","-pubout","-in",str(key)])
        if not cp or cp!=kp:
            tc.unlink(missing_ok=True)
            return {"ok":False,"error":"That certificate does not match the CSR key on this NAS — nothing installed. Use the certificate issued for the CSR generated here."}
        for name in ("cert.pem","key.pem"):
            src=ROOT/name
            if src.exists(): shutil.copy2(src,ROOT/(name+".selfsigned.bak"))
        shutil.copy2(tc,ROOT/"cert.pem"); shutil.copy2(key,ROOT/"key.pem")
        (ROOT/"key.pem").chmod(0o600); tc.unlink(missing_ok=True)
        cfg=config(); ra=cfg.setdefault("remote_access",{})
        if domain: ra["domain"]=domain
        save_json(CONFIG_PATH,cfg); audit("remote.freessl_installed",domain)
        threading.Timer(2,lambda: subprocess.run(["systemctl","restart","kirranas"],timeout=60)).start()
        return {"ok":True,"message":"FreeSSL certificate installed. Portal restarting — reconnect at https://"+(domain or lan_ip())+":"+str(cfg.get("portal_port",8768))+"/ — no browser warning for that name. Renew before it expires (free certs are usually 90 days): generate a fresh CSR here and repeat.","status":remote_access_status()}
    if action=="byo-cert":
        cert=form.get("cert",[""])[0].strip(); key=form.get("key",[""])[0].strip(); domain=form.get("domain",[""])[0].strip()
        if "BEGIN CERTIFICATE" not in cert or "PRIVATE KEY" not in key:
            return {"ok":False,"error":"Paste the full certificate (BEGIN CERTIFICATE) and private key (BEGIN ... PRIVATE KEY)."}
        tc=ROOT/".byo-cert.pem"; tk=ROOT/".byo-key.pem"
        tc.write_text(cert+"\n"); tk.write_text(key+"\n"); tk.chmod(0o600)
        def mod(args):
            r=subprocess.run(args,capture_output=True,text=True,timeout=30); return r.stdout.strip()
        cm=mod(["openssl","x509","-noout","-modulus","-in",str(tc)])
        km=mod(["openssl","rsa","-noout","-modulus","-in",str(tk)]) or mod(["openssl","pkey","-noout","-in",str(tk)])
        # EC keys have no modulus: compare public keys instead.
        if not cm or not km or cm!=km:
            cp=mod(["openssl","x509","-pubkey","-noout","-in",str(tc)])
            kp=mod(["openssl","pkey","-pubout","-in",str(tk)])
            if not cp or cp!=kp:
                tc.unlink(missing_ok=True); tk.unlink(missing_ok=True)
                return {"ok":False,"error":"Certificate and key do not match — nothing installed."}
        # Back up self-signed, install BYO, restart portal.
        for name in ("cert.pem","key.pem"):
            src=ROOT/name
            if src.exists(): shutil.copy2(src,ROOT/(name+".selfsigned.bak"))
        shutil.copy2(tc,ROOT/"cert.pem"); shutil.copy2(tk,ROOT/"key.pem"); (ROOT/"key.pem").chmod(0o600)
        tc.unlink(missing_ok=True); tk.unlink(missing_ok=True)
        cfg=config(); ra=cfg.setdefault("remote_access",{})
        if domain: ra["domain"]=domain
        save_json(CONFIG_PATH,cfg); audit("remote.byo_cert_installed",domain)
        threading.Timer(2,lambda: subprocess.run(["systemctl","restart","kirranas"],timeout=60)).start()
        return {"ok":True,"message":"Real certificate installed. Portal restarting — reconnect at https://"+(domain or lan_ip())+":"+str(cfg.get("portal_port",8768))+"/ — apps' SSO issuer updates automatically on next open.",
                "status":remote_access_status()}
    if action=="domain":
        domain=form.get("domain",[""])[0].strip().lower()
        if domain and not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}",domain):
            return {"ok":False,"error":"Enter a domain like nas.example.com (no https://, no port)."}
        cfg=config(); cfg.setdefault("remote_access",{})["domain"]=domain; save_json(CONFIG_PATH,cfg)
        update_hosts(); audit("remote.domain",domain)
        return {"ok":True,"message":"Domain saved. /etc/hosts refreshed. SSO issuer is now "+remote_access_status()["sso_issuer"]+" — open each app once from Installed Apps to re-register it, and make sure the certificate covers "+(domain or "this address")+".",
                "status":remote_access_status()}
    if action=="refresh-hosts":
        update_hosts(); audit("remote.refresh_hosts","")
        return {"ok":True,"message":"Hosts file refreshed to "+lan_ip()+".","status":remote_access_status()}
    return {"ok":False,"error":"unknown remote-access action"}

# Bundle id -> OIDC client key (bundles register under the upstream app
# name, e.g. KirraPhotos bundle = photoprism client).
OIDC_CLIENT_ALIASES={"kirraphotos":"photoprism","kirrateam-vault":"vaultwarden",
                     "nextcloud-onlyoffice":"nextcloud"}
# Known OIDC callback paths per client key, used to register/update the
# redirect URI for the host the user actually reached the NAS on.
OIDC_CALLBACK_PATHS={"kirranvr":"/oidc/callback","kirraplaysuite":"/auth/oidc/callback","kirraplay":"/auth/oidc/callback","kirramedia":"/auth/oidc/callback","kirracast":"/auth/oidc/callback","kirraphotos-app":"/oidc/callback"}
# KirraPlay family (Rasel 26 Dec 2026): three separate apps + Suite as
# the fourth. Same shipped engine (apps/kirraplaysuite, v0.6.0), each
# with its own mode, port, HTTPS proxy, OIDC client and data folder.
KIRRAPLAY_APPS={"kirraplay":("play",8773,8484),"kirramedia":("media",8774,8485),
                "kirracast":("cast",8775,8486),"kirraplaysuite":("suite",8772,8482)}

def _known_sso_app_ids():
    ids=set(SSO_OPEN_PATHS)|{"nextcloud","immich","photoprism","vaultwarden"}
    try: ids|={b["id"] for b in BUNDLES}
    except Exception: pass
    try: ids|={a["id"] for a in CATALOG if a.get("sso")}
    except Exception: pass
    return ids

def _compose_oidc_secret(app_id):
    """Client secret already baked into an installed app's compose file.

    Self-heal source: if the portal config lost a client registration
    (fresh config, clobbered write, restored backup) the running app
    still presents the secret from its compose env, so re-registering
    must adopt that secret — a fresh random one would just move the
    failure to the token exchange. Never logged."""
    for key in (app_id, OIDC_CLIENT_ALIASES.get(app_id,"")):
        if not key: continue
        # compose folder is named by bundle/catalog id, which may be the
        # alias target or a bundle id mapping to this client key
        folders=[key]+[b for b,k in OIDC_CLIENT_ALIASES.items() if k==key]
        for folder in folders:
            texts=[]
            try: texts.append((APPS_DIR/folder/"docker-compose.yml").read_text())
            except Exception: pass
            # Native installs bake the secret into the systemd unit, not
            # compose (KirraPhotos hub5 SSO failure): heal from there too.
            for pat in (APPS_DIR/folder/"native", Path("/etc/systemd/system")):
                try:
                    for unit in pat.glob("*.service"): texts.append(unit.read_text())
                except Exception: pass
            for text in texts:
                for line in text.splitlines():
                    m=re.search(r"([A-Z0-9_]*(?:CLIENT_SECRET|OIDC_SECRET|SSO_SECRET)[A-Z0-9_]*)"
                                r"\s*[=:]\s*\"?([^\"\s]+)\"?", line)
                    if m and "${" not in m.group(2):
                        return m.group(2).strip("'\"")
    return ""

def ensure_oidc_client(app_id, redirect_uri=""):
    """Idempotently register (or heal) the KirraNAS SSO client for an app.

    - Missing client: created, adopting the secret from the app's
      existing compose file when there is one (see _compose_oidc_secret).
    - redirect_uri: recorded; a URI with the same scheme/port/path but a
      different host replaces the old one, so an IP/hostname change
      updates the registration instead of breaking login.
    Returns the client entry. Safe to call on every bundle install and
    every gate open."""
    key=OIDC_CLIENT_ALIASES.get(app_id,app_id)
    with _JSON_LOCK:
        cfg=config(); clients=cfg.get("oidc_clients")
        if not isinstance(clients,dict): clients={}
        entry=clients.get(key)
        changed=False; created=False
        if not isinstance(entry,dict) or not entry.get("client_secret"):
            entry={"client_id":f"kirranas-{key}",
                   "client_secret":_compose_oidc_secret(key) or secrets.token_hex(24)}
            clients[key]=entry; changed=True; created=True
        if entry.get("client_id")!=f"kirranas-{key}":
            entry["client_id"]=f"kirranas-{key}"; changed=True
        if redirect_uri:
            uris=[u for u in entry.get("redirect_uris",[]) if isinstance(u,str)]
            new=urlparse(redirect_uri)
            kept=[]
            for u in uris:
                old=urlparse(u)
                # same callback on a new host = host change: drop stale
                if (old.scheme,old.port,old.path)==(new.scheme,new.port,new.path) \
                        and old.hostname!=new.hostname:
                    continue
                # HTTPS upgrade (Rasel 25 Dec 2026: everything HTTPS,
                # especially Kirra apps): an http callback for the same
                # path is superseded by the https proxy callback.
                if new.scheme=="https" and old.scheme=="http" \
                        and old.path==new.path:
                    continue
                kept.append(u)
            if redirect_uri not in kept: kept.append(redirect_uri)
            if kept!=uris:
                entry["redirect_uris"]=kept; changed=True
        if changed and not DEMO and _config_file_readable():
            cfg["oidc_clients"]=clients
            save_json(CONFIG_PATH,cfg)
    if created:
        audit("oidc.client.create",key)
    return entry

def oidc_client_for(app_id, redirect_uri=""):
    """Create/return a KirraNAS SSO client for any installed app."""
    return ensure_oidc_client(app_id, redirect_uri=redirect_uri)

def _nas_hostnames(portal_host=""):
    hosts={"localhost","127.0.0.1",socket.gethostname().lower()}
    if portal_host: hosts.add(portal_host.lower())
    try: hosts.add(lan_ip().lower())
    except Exception: pass
    try:
        domain=(config().get("remote_access") or {}).get("domain","")
        if domain: hosts.add(domain.lower())
    except Exception: pass
    return hosts

def oidc_authorize_client(client_id, redirect, portal_host=""):
    """Validate an /oidc/authorize request. Returns (entry, error).

    Self-heal: a known KirraNAS app client (kirranas-<app>) that is
    missing from config is re-registered on the spot — adopting the
    secret from its compose file — when the redirect points back at
    this NAS. A redirect to this NAS on a new host updates the
    registered redirect URI. Unknown clients and redirects to foreign
    hosts that do not match the registration stay invalid_client."""
    if not client_id or not redirect:
        return None,"invalid_client"
    r=urlparse(redirect)
    if r.scheme not in ("http","https") or not r.hostname:
        return None,"invalid_client"
    same_nas=r.hostname.lower() in _nas_hostnames(portal_host)
    clients=oidc_clients()
    key=next((k for k,c in clients.items()
              if isinstance(c,dict) and c.get("client_id")==client_id),None)
    if key is None:
        app_id=client_id[len("kirranas-"):] if client_id.startswith("kirranas-") else ""
        if app_id in _known_sso_app_ids() and same_nas:
            entry=ensure_oidc_client(app_id,redirect_uri=redirect)
            audit("oidc.client.heal",app_id)
            return entry,None
        return None,"invalid_client"
    entry=clients[key]
    registered=[u for u in entry.get("redirect_uris",[]) if isinstance(u,str)]
    if redirect in registered:
        return entry,None
    if same_nas:
        # First record, or NAS address changed: update registration.
        return ensure_oidc_client(key,redirect_uri=redirect),None
    if not registered:
        # Legacy client with no recorded redirect (e.g. app reached via
        # a domain): accept as before, but do not record a foreign
        # redirect from an unauthenticated request.
        return entry,None
    return None,"invalid_client"

def gate_oidc_heal(app, host):
    """Gate self-heal: before sending the user to an SSO app, make sure
    its KirraNAS client is registered (adopting the compose secret if
    config lost it) and its redirect URI matches the host in use."""
    if not app.get("sso_path"):
        return None
    key=OIDC_CLIENT_ALIASES.get(app["id"],app["id"])
    cb=OIDC_CALLBACK_PATHS.get(key)
    redirect=f"{app['scheme']}://{host}:{app['port']}{cb}" if cb else ""
    try:
        return ensure_oidc_client(app["id"],redirect_uri=redirect)
    except Exception:
        return None

# --- NAS address (IP/host) change repair ---
# Rasel 25 Dec 2026: changing the Mint VM IP broke KirraNVR and the
# gate/landing flow — the gate used the new IP, but the app container
# still had KIRRANVR_OIDC_ISSUER=https://<old-ip>:8768 baked into its
# compose env, so login bounced to the old address. Audit (same day,
# all apps): the stale host can live in EVERY bundle/catalog compose
# (SSO issuer, SITE_URL, DOMAIN, root_url…), .env files, custom-app
# env in config, EVERY native systemd unit (apps/<id>/native/*.service
# + /etc/systemd/system/<id>.service — KirraPhotos/KirraTeam Vault
# native units carry OIDC_URI/DOMAIN), Jellyfin SSO-Auth.xml,
# Nextcloud config.php trusted_domains, Cosmos config, OIDC
# redirect_uris, saved system links, /etc/hosts and the TLS cert SAN.
# PikiStudio needs none: built-in, relative /apps/pikistudio/ URLs
# behind the portal session, no stored host. Immich keeps its OAuth
# issuer in its own database (no file to rewrite) — repair notes it.
# Repair runs on portal startup (background, full), on every gate
# open (clicked app only) and after Network IP change: stored old
# hosts are rewritten to the current address and affected
# containers/native services recreated/restarted so the new env
# actually takes effect. No reinstall needed. Tailscale addresses
# (100.64.0.0/10, *.ts.net) and the configured remote-access domain
# are never rewritten to the LAN IP.
_HOST_REPAIR_LOCK=threading.RLock()
# Ports whose URLs in compose/native files point back at this NAS.
# Static floor; _nas_url_ports() adds every bundle/catalog/gate/
# native/panel port so a catalog-only app (Paperless 8000, Grafana
# 3004, WordPress 8086…) is detected too, not just the SSO bundles.
_NAS_URL_PORTS={8768,8443,8444,8445,8446,8447,8770,10000,3868,8080,
                8082,8096,8222,2342,3000,2283,8083,8200,55414}

def _nas_url_ports(cfg=None):
    ports=set(_NAS_URL_PORTS)
    try: ports|={int(a["port"]) for a in CATALOG if a.get("port")}
    except Exception: pass
    for name in ("BUNDLES","GATE_PANELS"):
        try: ports|={int(a["port"]) for a in globals().get(name,[]) if a.get("port")}
        except Exception: pass
    try: ports|={int(v[0]) for v in globals().get("GATE_PORTS",{}).values()}
    except Exception: pass
    try: ports|={int(v[0]) for v in globals().get("HTTPS_PROXY_PORTS",{}).values()}
    except Exception: pass
    try: ports|=set(range(8448,8600))  # https proxy + custom-app range
    except Exception: pass
    try: ports|={int(v["port"]) for v in globals().get("NATIVE_SPECS",{}).values()}
    except Exception: pass
    try:
        ports|={int(a["port"]) for a in (cfg or {}).get("custom_apps",[])
                if isinstance(a,dict) and a.get("port")}
    except Exception: pass
    return ports

# Gate id -> on-disk app folder names (bundle vs catalog twin).
_HOST_REPAIR_ALIASES={"kirraphotos":{"kirraphotos","photoprism"},
    "photoprism":{"kirraphotos","photoprism"},
    "kirrateam-vault":{"kirrateam-vault","vaultwarden"},
    "vaultwarden":{"kirrateam-vault","vaultwarden"},
    "nextcloud":{"nextcloud","nextcloud-onlyoffice"},
    "nextcloud-onlyoffice":{"nextcloud","nextcloud-onlyoffice"}}

def _is_ip(host):
    try:
        import ipaddress; ipaddress.ip_address(str(host)); return True
    except Exception:
        return False

def _is_tailscale_host(host):
    h=str(host).lower()
    if h.endswith(".ts.net"): return True
    try:
        import ipaddress
        return ipaddress.ip_address(h) in ipaddress.ip_network("100.64.0.0/10")
    except Exception:
        return False

def _replace_stored_host(text, old, new):
    """Rewrite the exact old NAS host old->new wherever it is stored
    as an address: URL position (://old), host:port, or a bare value
    (trusted_domains entry, DOMAIN=old, 'old' in config.php). Only
    the exact previous NAS address is touched, so camera/other IPs
    sharing the file are never rewritten."""
    return re.sub(r"(?<![A-Za-z0-9._-])"+re.escape(old)+
                  r"(?=(?::\d+)?(?:[/\"'\s,;\])}>]|$))", new, text)

def _repair_target_files(base, unit_paths=None):
    """Every file that can hold a baked-in NAS address. Shipped
    static app files (PikiStudio) are deliberately not targets."""
    targets=[]
    for pattern in ("*/docker-compose.yml","*/docker-compose.yaml",
                    "*/native/*.service","*/.env","*/*.env",
                    "*/config.php","*/*/config.php",
                    # Persisted app config (KirraNVR data/config.json
                    # holds its OIDC issuer): Rasel 25 Dec 2026 the
                    # compose env was repaired + container recreated,
                    # but config.json still said the old IP and won.
                    "*/data/config.json"):
        try: targets+=sorted(base.glob(pattern))
        except Exception: pass
    targets+=[base/"jellyfin"/"config"/"plugins"/"configurations"/"SSO-Auth.xml"]
    try:
        for f in sorted((base/"cosmos"/"config").rglob("*")):
            if f.is_file() and f.suffix.lower() in (".json",".yml",".yaml",".toml",".conf") \
                    and f.stat().st_size<1048576:
                targets.append(f)
    except Exception: pass
    if unit_paths is None:
        ids={"kirranvr"}|set(globals().get("NATIVE_SPECS",{}))
        unit_paths=[Path(f"/etc/systemd/system/{i}.service") for i in sorted(ids)]
    targets+=[Path(p) for p in unit_paths]
    seen=set(); out=[]
    for t in targets:
        if str(t) not in seen:
            seen.add(str(t)); out.append(t)
    return out

def _stored_nas_hosts(cfg, apps_dir, unit_paths=None):
    hosts=set()
    last=str(cfg.get("last_known_host") or "").strip()
    if last: hosts.add(last)
    for entry in (cfg.get("oidc_clients") or {}).values():
        if isinstance(entry,dict):
            for uri in entry.get("redirect_uris",[]) or []:
                h=urlparse(str(uri)).hostname
                if h: hosts.add(h)
    for link in (cfg.get("system_links") or {}).values():
        h=urlparse(str(link).replace("{host}","placeholder")).hostname
        if h and h!="placeholder": hosts.add(h)
    ports=_nas_url_ports(cfg)
    def scan(text):
        for h,port in re.findall(r"://([A-Za-z0-9._-]+):(\d+)", text):
            if int(port) in ports: hosts.add(h)
    for app in cfg.get("custom_apps",[]) or []:
        if isinstance(app,dict):
            for v in list(app.get("env",[]) or [])+list(app.get("environment",[]) or []):
                scan(str(v))
    for path in _repair_target_files(Path(apps_dir), unit_paths):
        try: scan(path.read_text())
        except Exception: continue
    return hosts

def repair_host_change(request_host="", app_id=None, restart=True,
                       apps_dir=None, unit_paths=None):
    """Rewrite stored NAS address old->current everywhere it was baked
    in at install time, then recreate affected apps. Returns a report
    dict; safe/idempotent when nothing changed. request_host is the
    Host the user reached the portal on (authoritative when it is an
    IP); otherwise the current LAN IP is used, because bridge
    containers cannot resolve the NAS hostname."""
    report={"ok":True,"new_host":"","old_hosts":[],"changed_files":[],
            "restarted":[],"notes":[]}
    if DEMO:
        return report
    req=str(request_host or "").split(":")[0].strip().strip("[]")
    try: current=lan_ip()
    except Exception: current=""
    new=req if _is_ip(req) else current
    if not new or new in ("127.0.0.1","localhost"):
        report["notes"].append("no current LAN address detected")
        return report
    report["new_host"]=new
    base=Path(apps_dir) if apps_dir else APPS_DIR
    with _HOST_REPAIR_LOCK:
        cfg=config()
        keep={"localhost","127.0.0.1",new.lower(),
              socket.gethostname().lower(),"kirranas"}
        try:
            domain=str((cfg.get("remote_access") or {}).get("domain") or "")
            if domain: keep.add(domain.lower())
        except Exception: pass
        old_hosts=sorted(h for h in _stored_nas_hosts(cfg,base,unit_paths)
                         if h.lower() not in keep
                         and not _is_tailscale_host(h))
        report["old_hosts"]=old_hosts
        changed_compose=[]; changed_units=[]; cfg_changed=False
        jellyfin_xml_changed=False
        if old_hosts:
            targets=_repair_target_files(base, unit_paths)
            for path in targets:
                try: text=path.read_text()
                except Exception: continue
                fixed=text
                for old in old_hosts:
                    fixed=_replace_stored_host(fixed,old,new)
                if fixed!=text:
                    try:
                        path.write_text(fixed)
                        report["changed_files"].append(str(path))
                        if path.name in ("docker-compose.yml","docker-compose.yaml"):
                            changed_compose.append(path)
                        elif path.name=="config.json" and path.parent.name=="data":
                            # Persisted app config changed: the running
                            # app must restart to pick it up.
                            app_dir=path.parent.parent
                            for cn in ("docker-compose.yml","docker-compose.yaml"):
                                if (app_dir/cn).exists():
                                    changed_compose.append(app_dir/cn); break
                            for unit in sorted((app_dir/"native").glob("*.service")) \
                                    if (app_dir/"native").exists() else []:
                                changed_units.append(unit)
                        elif path.suffix==".service":
                            changed_units.append(path)
                        elif path.name=="SSO-Auth.xml":
                            jellyfin_xml_changed=True
                    except Exception as ex:
                        report["notes"].append(f"{path}: {ex}")
            # config: redirect URIs + saved links + remembered address
            for entry in (cfg.get("oidc_clients") or {}).values():
                if isinstance(entry,dict) and entry.get("redirect_uris"):
                    uris=[]
                    for uri in entry["redirect_uris"]:
                        fixed=str(uri)
                        for old in old_hosts:
                            fixed=_replace_stored_host(fixed,old,new)
                        uris.append(fixed)
                    if uris!=entry["redirect_uris"]:
                        entry["redirect_uris"]=uris; cfg_changed=True
            links=cfg.get("system_links")
            if isinstance(links,dict):
                for k,v in list(links.items()):
                    fixed=str(v)
                    for old in old_hosts:
                        fixed=_replace_stored_host(fixed,old,new)
                    if fixed!=v: links[k]=fixed; cfg_changed=True
            for app in cfg.get("custom_apps",[]) or []:
                if not isinstance(app,dict): continue
                for key in ("env","environment"):
                    vals=app.get(key)
                    if not isinstance(vals,list): continue
                    fixed_vals=[]
                    for v in vals:
                        fixed=str(v)
                        for old in old_hosts:
                            fixed=_replace_stored_host(fixed,old,new)
                        fixed_vals.append(fixed)
                    if fixed_vals!=vals:
                        app[key]=fixed_vals; cfg_changed=True
            if (base/"immich"/"docker-compose.yml").exists():
                report["notes"].append(
                    "Immich keeps its OAuth issuer in its own database: "
                    "if KirraNAS sign-in fails there, update it in "
                    f"Immich Administration > Settings > OAuth to https://{new}:8768")
        if cfg.get("last_known_host")!=new:
            cfg["last_known_host"]=new; cfg_changed=True
        if cfg_changed and _config_file_readable():
            save_json(CONFIG_PATH,cfg)
        if old_hosts or cfg_changed:
            try: update_hosts()
            except Exception: pass
            # Re-issue the TLS leaf for the new address (same CA, real
            # user certs untouched). The running portal serves the new
            # leaf after its next restart; apps mounting ca.pem keep
            # trusting it either way.
            try:
                if (ROOT/"cert.pem").exists(): ensure_tls()
            except Exception: pass
            audit("host.repair",f"{','.join(old_hosts)} -> {new}; "
                  f"files={len(report['changed_files'])}")
    if restart and old_hosts and shutil.which("docker"):
        for compose in list(dict.fromkeys(changed_compose)):
            if app_id and compose.parent.name not in \
                    _HOST_REPAIR_ALIASES.get(app_id,{app_id}):
                continue  # gate click: only the clicked app waits
            try:
                with _app_recreate_lock(compose):
                    r=subprocess.run(["docker","compose","-f",str(compose),
                                      "up","-d","--force-recreate"],
                                     capture_output=True,text=True,timeout=300)
                if r.returncode==0:
                    report["restarted"].append(compose.parent.name)
                else:
                    report["notes"].append(
                        f"{compose.parent.name} recreate failed: "
                        f"{(r.stderr or r.stdout).strip()[:200]}")
            except Exception as ex:
                report["notes"].append(f"{compose.parent.name}: {ex}")
        if jellyfin_xml_changed and not any(
                c.parent.name=="jellyfin" for c in changed_compose):
            jf=base/"jellyfin"/"docker-compose.yml"
            if jf.exists() and (app_id is None or app_id=="jellyfin"):
                try:
                    with _app_recreate_lock(jf):
                        r=subprocess.run(["docker","compose","-f",str(jf),
                                          "up","-d","--force-recreate"],
                                         capture_output=True,text=True,
                                         timeout=300)
                    if r.returncode==0:
                        report["restarted"].append("jellyfin")
                except Exception as ex:
                    report["notes"].append(f"jellyfin recreate: {ex}")
        if app_id is None:
            # DB-held OIDC settings (not in compose): re-run the
            # idempotent configurators so they pick up the new host.
            for folder,fn in (("nextcloud-onlyoffice",lambda: configure_kirracloud()),
                              ("dockhand",lambda: configure_dockhand()),
                              ("gitea",lambda: configure_gitea())):
                if (base/folder/"docker-compose.yml").exists():
                    try:
                        fn(); report["restarted"].append(folder+"-config")
                    except Exception as ex:
                        report["notes"].append(f"{folder} config: {ex}")
    if restart and old_hosts and changed_units:
        try:
            subprocess.run(["systemctl","daemon-reload"],
                           capture_output=True,timeout=30)
        except Exception: pass
        for unit in sorted({u.stem for u in changed_units}):
            if app_id and unit not in _HOST_REPAIR_ALIASES.get(app_id,{app_id}):
                continue  # gate click: only the clicked app waits
            try:
                if _svc_active(unit):
                    with _app_recreate_lock(f"native:{unit}"):
                        subprocess.run(["systemctl","restart",unit],
                                       capture_output=True,timeout=60)
                    report["restarted"].append(unit+"-native")
            except Exception as ex:
                report["notes"].append(f"{unit} native restart: {ex}")
    return report

def repair_host_change_async():
    """Startup repair in the background: portal must come up first,
    containers recreate behind it."""
    def run():
        try:
            rep=repair_host_change()
            if rep["old_hosts"]:
                print(f"KirraNAS host repair: {rep['old_hosts']} -> "
                      f"{rep['new_host']}, changed "
                      f"{len(rep['changed_files'])} file(s), restarted "
                      f"{rep['restarted']}",file=sys.stderr)
        except Exception as ex:
            print(f"KirraNAS host repair failed: {ex}",file=sys.stderr)
    threading.Thread(target=run,daemon=True,name="host-repair").start()

# Recreates of the same app are serialised (startup repair vs a gate
# click must not run docker compose up on one app concurrently), while
# different apps never block each other.
_APP_RECREATE_LOCKS={}
_APP_RECREATE_LOCKS_GUARD=threading.Lock()

def _app_recreate_lock(key):
    with _APP_RECREATE_LOCKS_GUARD:
        return _APP_RECREATE_LOCKS.setdefault(str(key),threading.Lock())

def _stale_nas_hosts(text,new):
    """NAS addresses in text that are not the current one (URL host on
    a NAS port; camera/Tailscale/localhost addresses never count)."""
    ports=_nas_url_ports()
    return sorted({h for h,port in
                   re.findall(r"://([A-Za-z0-9._-]+):(\d+)",text or "")
                   if int(port) in ports and h.lower()!=str(new).lower()
                   and h.lower() not in ("localhost","127.0.0.1")
                   and not _is_tailscale_host(h)})

def ensure_app_host_current(app_id,host,apps_dir=None):
    """Clear stale state repair alone cannot see: the compose/unit
    file already holds the new address (so no old host is detected)
    but the RUNNING container/service still carries the old-IP OIDC
    issuer from before the change — e.g. its recreate was skipped,
    failed, or was still in flight when the user clicked. Inspect
    the live env; force-recreate/restart only when it is stale.
    Called synchronously from the gate before redirecting."""
    report={"ok":True,"stale_hosts":[],"recreated":[],"notes":[]}
    new=str(host or "").split(":")[0].strip().strip("[]")
    if DEMO or not _is_ip(new):
        return report
    base=Path(apps_dir) if apps_dir else APPS_DIR
    folders=sorted(_HOST_REPAIR_ALIASES.get(app_id,{app_id}))
    for folder in folders:
        compose=None
        for name in ("docker-compose.yml","docker-compose.yaml"):
            if (base/folder/name).exists():
                compose=base/folder/name; break
        if compose and shutil.which("docker"):
            with _app_recreate_lock(compose):
                try:
                    ids=subprocess.run(
                        ["docker","compose","-f",str(compose),"ps","-aq"],
                        capture_output=True,text=True,timeout=20
                        ).stdout.split()
                    stale=set()
                    for cid in ids:
                        env=subprocess.run(
                            ["docker","inspect","-f",
                             "{{json .Config.Env}}",cid],
                            capture_output=True,text=True,timeout=20).stdout
                        stale|=set(_stale_nas_hosts(env,new))
                    # Persisted app config can hold the stale issuer
                    # even when container env is current (KirraNVR
                    # data/config.json, Rasel 25 Dec 2026 .174->.12).
                    data_cfg=base/folder/"data"/"config.json"
                    try:
                        stale|=set(_stale_nas_hosts(data_cfg.read_text(),new))
                    except Exception: pass
                    if stale:
                        report["stale_hosts"]=sorted(
                            set(report["stale_hosts"])|stale)
                        # Compose should already be repaired; rewrite
                        # defensively so the recreate cannot re-bake
                        # the old address.
                        for target in (compose, base/folder/"data"/"config.json"):
                            try:
                                text=target.read_text(); fixed=text
                                for old in stale:
                                    fixed=_replace_stored_host(fixed,old,new)
                                if fixed!=text: target.write_text(fixed)
                            except Exception: pass
                        r=subprocess.run(
                            ["docker","compose","-f",str(compose),
                             "up","-d","--force-recreate"],
                            capture_output=True,text=True,timeout=300)
                        if r.returncode==0:
                            report["recreated"].append(folder)
                            audit("host.ensure",
                                  f"{folder}: stale {','.join(sorted(stale))}"
                                  f" -> {new}, container recreated")
                        else:
                            report["ok"]=False
                            report["notes"].append(
                                f"{folder} recreate failed: "
                                f"{(r.stderr or r.stdout).strip()[:200]}")
                except Exception as ex:
                    report["notes"].append(f"{folder}: {ex}")
        # Native install: running service may still hold old issuer
        # env even though its unit file was rewritten.
        units=[]
        try: units+=sorted((base/folder/"native").glob("*.service"))
        except Exception: pass
        sys_unit=Path(f"/etc/systemd/system/{folder}.service")
        if sys_unit.exists(): units.append(sys_unit)
        for unit_file in units:
            unit=unit_file.stem
            with _app_recreate_lock(f"native:{unit}"):
                try:
                    if not _svc_active(unit): continue
                    env=subprocess.run(
                        ["systemctl","show",unit,"-p","Environment",
                         "--value"],capture_output=True,text=True,
                        timeout=20).stdout
                    stale=set(_stale_nas_hosts(env,new))
                    data_cfg=base/folder/"data"/"config.json"
                    try:
                        stale|=set(_stale_nas_hosts(data_cfg.read_text(),new))
                    except Exception: pass
                    stale=sorted(stale)
                    if not stale: continue
                    try:
                        text=data_cfg.read_text(); fixed=text
                        for old in stale:
                            fixed=_replace_stored_host(fixed,old,new)
                        if fixed!=text: data_cfg.write_text(fixed)
                    except Exception: pass
                    report["stale_hosts"]=sorted(
                        set(report["stale_hosts"])|set(stale))
                    subprocess.run(["systemctl","daemon-reload"],
                                   capture_output=True,timeout=30)
                    r=subprocess.run(["systemctl","restart",unit],
                                     capture_output=True,text=True,
                                     timeout=120)
                    if r.returncode==0:
                        report["recreated"].append(unit+"-native")
                        audit("host.ensure",
                              f"{unit}: stale {','.join(stale)} -> {new},"
                              " service restarted")
                    else:
                        report["ok"]=False
                        report["notes"].append(
                            f"{unit} restart failed: "
                            f"{(r.stderr or r.stdout).strip()[:200]}")
                except Exception as ex:
                    report["notes"].append(f"{unit}: {ex}")
    return report

# Apps that accept OIDC via environment at install time.
SSO_ENV_TEMPLATES={
 "photoprism":{"PHOTOPRISM_OIDC_URI":"{issuer}","PHOTOPRISM_OIDC_CLIENT":"{client_id}",
               "PHOTOPRISM_OIDC_SECRET":"{client_secret}","PHOTOPRISM_OIDC_SCOPES":"openid profile email",
               "PHOTOPRISM_OIDC_REDIRECT":"true","PHOTOPRISM_SITE_URL":"https://{host}:8446/","PHOTOPRISM_OIDC_REGISTER":"true",
               "PHOTOPRISM_OIDC_PROVIDER":"KirraNAS","PHOTOPRISM_OIDC_USERNAME":"preferred_username",
               "PHOTOPRISM_INDEX_SCHEDULE":"@every 3h"},
 "vaultwarden":{"SSO_ENABLED":"true","SSO_ONLY":"false","SSO_AUTHORITY":"{issuer}",
                "SSO_CLIENT_ID":"{client_id}","SSO_CLIENT_SECRET":"{client_secret}"},
 "gitea":{"GITEA__oauth2_client__ENABLE_AUTO_REGISTRATION":"true",
          "GITEA__oauth2_client__UPDATE_AVATAR":"true"},
 "grafana":{"GF_AUTH_GENERIC_OAUTH_ENABLED":"true",
            "GF_AUTH_GENERIC_OAUTH_NAME":"KirraNAS",
            "GF_AUTH_GENERIC_OAUTH_ALLOW_SIGN_UP":"true",
            "GF_AUTH_GENERIC_OAUTH_AUTO_LOGIN":"true",
            "GF_AUTH_GENERIC_OAUTH_CLIENT_ID":"{client_id}",
            "GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET":"{client_secret}",
            "GF_AUTH_GENERIC_OAUTH_SCOPES":"openid profile email",
            "GF_AUTH_GENERIC_OAUTH_AUTH_URL":"{issuer}/oidc/authorize",
            "GF_AUTH_GENERIC_OAUTH_TOKEN_URL":"{issuer}/oidc/token",
            "GF_AUTH_GENERIC_OAUTH_API_URL":"{issuer}/oidc/userinfo",
            "GF_AUTH_GENERIC_OAUTH_TLS_SKIP_VERIFY_INSECURE":"true",
            "GF_AUTH_GENERIC_OAUTH_ROLE_ATTRIBUTE_PATH":"contains(groups[*], 'admin') && 'Admin' || 'Editor'"},
 "paperless":{"PAPERLESS_APPS":"allauth.socialaccount.providers.openid_connect",
              "PAPERLESS_SOCIALACCOUNT_PROVIDERS":'{{"openid_connect":{{"APPS":[{{"provider_id":"kirranas","name":"KirraNAS","client_id":"{client_id}","secret":"{client_secret}","settings":{{"server_url":"{issuer}" }}}}]}}}}'},
 "openwebui":{"ENABLE_OAUTH_SIGNUP":"true","OAUTH_PROVIDER_NAME":"KirraNAS",
              "OPENID_PROVIDER_URL":"{issuer}/.well-known/openid-configuration",
              "OAUTH_CLIENT_ID":"{client_id}","OAUTH_CLIENT_SECRET":"{client_secret}",
              "OAUTH_SCOPES":"openid profile email"},
 "dockhand":{"OIDC_AUTOLOGIN":"true"},
 "jellyfin":{},
 "nextcloud":{},
}

def oidc_discovery(base):
    return {"issuer": base,
            "authorization_endpoint": base + "/oidc/authorize",
            "token_endpoint": base + "/oidc/token",
            "userinfo_endpoint": base + "/oidc/userinfo",
            "jwks_uri": base + "/oidc/jwks",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "scopes_supported": ["openid", "profile", "email"]}

def _b64url(data):
    import base64
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

def _oidc_key():
    """RSA key for RS256 ID tokens (Nextcloud requires RS256 + JWKS)."""
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives import serialization
    key_path = ROOT / "oidc-key.pem"
    if key_path.exists():
        return serialization.load_pem_private_key(key_path.read_bytes(), None)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key_path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()))
    try: key_path.chmod(0o600)
    except Exception: pass
    return key

def oidc_jwks():
    try:
        nums = _oidc_key().public_key().public_numbers()
        return {"keys": [{"kty": "RSA", "use": "sig", "alg": "RS256",
                          "kid": "kirranas-1",
                          "n": _b64url(nums.n.to_bytes((nums.n.bit_length()+7)//8, "big")),
                          "e": _b64url(nums.e.to_bytes((nums.e.bit_length()+7)//8, "big"))}]}
    except Exception:
        return {"keys": []}

def oidc_id_token(client_id, username, base, nonce="", role="user"):
    # Canonical identity in every claim (Rasel 28 Dec): apps provision
    # one account per person however the username was typed at login.
    username = canonical_username(username)
    now = int(time.time())
    payload = _b64url(json.dumps({
        "iss": base, "sub": username, "aud": client_id,
        "iat": now, "exp": now + 3600,
        "preferred_username": username, "name": username,
        "email": username + "@kirranas.local", "email_verified": True, "nonce": nonce,
        "groups": ["admin"] if role == "admin" else ["users"]}).encode())
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        header = _b64url(json.dumps(
            {"alg": "RS256", "typ": "JWT", "kid": "kirranas-1"}).encode())
        signing = f"{header}.{payload}".encode()
        sig = _b64url(_oidc_key().sign(signing, padding.PKCS1v15(), hashes.SHA256()))
        return f"{header}.{payload}.{sig}"
    except Exception:
        header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
        secret = next((c["client_secret"] for c in oidc_clients().values()
                       if c["client_id"] == client_id), "")
        sig = _b64url(hmac.new(secret.encode(), f"{header}.{payload}".encode(),
                               hashlib.sha256).digest())
        return f"{header}.{payload}.{sig}"
def _bundle_present(bundle_id, apps=None):
    """Installed already? State record, compose file or native marker."""
    if apps is None:
        st = state()
        apps = (st.get("apps") or {}) if isinstance(st, dict) else {}
    rec = apps.get(bundle_id) or {}
    folder = APPS_DIR / bundle_id
    return bool(rec.get("installed")
                or (folder / "docker-compose.yml").exists()
                or (folder / "native" / "installed.json").exists())

def _default_install_plan(apps=None):
    """Bundles to actually install for the default set (Rasel,
    26 Dec 2026): KirraCloud + KirraOffice + KirraPhotos are
    installed by default. KirraCloud already includes the
    KirraOffice document server on port 8082, so the standalone
    KirraOffice bundle is never installed beside it — one shared
    document server, no port fight. The standalone card stays for
    office-only installs. Everything else (KirraPlay Suite,
    KirraNVR, PikiStudio, KirraEncode, KirraBackup, KirraWatch and
    all other apps) stays in the App Store Default section,
    installed only if chosen."""
    plan = []
    if not _bundle_present("nextcloud-onlyoffice", apps):
        plan.append("nextcloud-onlyoffice")  # KirraCloud + KirraOffice
    if not _bundle_present("kirraphotos-app", apps):
        plan.append("kirraphotos-app")       # KirraPhotos
    return plan

def install_default_apps():
    """Manual 'Install default apps': KirraCloud, KirraOffice
    (inside KirraCloud) and KirraPhotos."""
    if NAS_ONLY: return nas_only_error()
    plan = _default_install_plan()
    cfg = config(); cfg["default_apps_installed"] = True
    cfg["default_apps_attempted_v2"] = True
    if not DEMO:
        save_json(CONFIG_PATH, cfg)
    if not plan:
        return {"ok": True, "jobs": [],
                "message": "KirraCloud, KirraOffice and KirraPhotos are already installed."}
    jobs, errors = [], []
    for bid in plan:
        r = start_bundle_install(bid, mode="docker")
        if r.get("ok"):
            jobs.append(r.get("job"))
        else:
            errors.append(r.get("error") or bid)
    audit("apps.default.install",
          "KirraCloud + KirraOffice + KirraPhotos (default): " + ", ".join(plan))
    if errors and not jobs:
        return {"ok": False, "error": "; ".join(errors)}
    return {"ok": True, "job": jobs[0] if jobs else None, "jobs": jobs,
            "message": "Installing KirraCloud, KirraOffice and KirraPhotos (default) — progress in the task bar."}

def migrate_app_folders_to_srv():
    """Copy existing installed app folders from /opt/kirranas/apps to
    /srv/kirra-apps once (background; legacy kept as backup, state
    compose paths updated). Embedded shipped code stays in place."""
    try:
        if DEMO or APPS_DIR == EMBEDDED_APPS_DIR:
            return []
        APPS_DIR.mkdir(parents=True, exist_ok=True)
        moved = []
        for legacy in sorted(EMBEDDED_APPS_DIR.iterdir()):
            if not legacy.is_dir():
                continue
            if not ((legacy / "docker-compose.yml").exists()
                    or (legacy / "native" / "installed.json").exists()):
                continue  # shipped code only, not an installed app
            dest = APPS_DIR / legacy.name
            if dest.exists():
                continue
            shutil.copytree(legacy, dest, symlinks=True)
            moved.append(legacy.name)
        if moved:
            st = state()
            for rec in (st.get("apps") or {}).values():
                c = str(rec.get("compose") or "")
                if c.startswith(str(EMBEDDED_APPS_DIR) + "/"):
                    rec["compose"] = str(APPS_DIR) + c[len(str(EMBEDDED_APPS_DIR)):]
            save_json(STATE_PATH, st)
            audit("apps.folders.migrate_srv", ", ".join(moved))
        return moved
    except Exception:
        return []

def ensure_default_apps():
    """Default-installed KirraCloud + KirraOffice + KirraPhotos
    (Rasel, 26 Dec 2026): on an installed (not live/demo/32-bit
    NAS-only) system, install the missing default bundles once in
    the background with visible progress, unless already attempted
    or the admin opted out (config default_apps_install = false).
    A new attempted flag (v2) means existing systems that only got
    standalone KirraOffice still receive KirraCloud + KirraPhotos
    once after updating."""
    try:
        if DEMO or NAS_ONLY or is_live_mode():
            return False
        cfg = config()
        if cfg.get("default_apps_install") is False:
            return False
        if cfg.get("default_apps_attempted_v2"):
            return False
        plan = _default_install_plan()
        cfg["default_apps_attempted_v2"] = True
        save_json(CONFIG_PATH, cfg)
        if not plan:
            return False
        if not shutil.which("docker"):
            return False
        started = []
        for bid in plan:
            r = start_bundle_install(bid, mode="docker")
            if r.get("ok"):
                started.append(bid)
        audit("apps.default.auto_install",
              "KirraCloud + KirraOffice + KirraPhotos (default installed): "
              + (", ".join(started) or "none started"))
        return bool(started)
    except Exception:
        return False

# Backwards-compatible name (older callers/tests).
ensure_default_kirraoffice = ensure_default_apps

def _embedded_bundle_fingerprint(bundle_id):
    """Hash of everything that decides what an installed embedded
    bundle actually runs: shipped code (app.py + static/) AND the
    generated compose template / native spec that bootstraps its
    dependencies (yt-dlp/deno/ffmpeg for KirraPlay). Hashing shipped
    code alone missed template-only updates (Rasel hub12 26 Dec:
    curl updated the UI on disk, the old backend kept answering
    YouTube fetch with 404 "Not found", and no refresh fired because
    the fingerprint still matched). Template source is hashed, never
    the generated compose, so host IP / OIDC secret never enter it."""
    folder = EMBEDDED_APPS_DIR / ("kirraplaysuite" if bundle_id in
                         ("kirraplay", "kirramedia", "kirracast") else bundle_id)
    h = hashlib.sha256()
    found = False
    for p in sorted(folder.rglob("*")):
        if not p.is_file() or "data" in p.relative_to(folder).parts \
                or p.name in ("docker-compose.yml",) \
                or "__pycache__" in p.parts:
            continue
        h.update(str(p.relative_to(folder)).encode())
        h.update(p.read_bytes())
        found = True
    if not found:
        return ""
    try:
        import inspect
        h.update(inspect.getsource(bundle_compose).encode())
        h.update(inspect.getsource(_bundle_up_cmd).encode())
    except Exception:
        pass
    try:
        spec = (globals().get("NATIVE_SPECS") or {}).get(bundle_id)
        if spec:
            h.update(json.dumps(spec, sort_keys=True, default=str).encode())
    except Exception:
        pass
    return h.hexdigest()

def _shipped_kirraplay_version():
    try:
        return (EMBEDDED_APPS_DIR / "kirraplaysuite" / "VERSION").read_text().strip()
    except Exception:
        return ""

def _kirraplay_backend_status(bundle_id, timeout=2):
    """Running KirraPlay backend /api/status (unauthenticated), or {}
    if nothing answers. Lets update verification tell the real new
    backend from an old process still holding the port."""
    port = (KIRRAPLAY_APPS.get(bundle_id) or (None, None, None))[1]
    if not port:
        return {}
    try:
        import urllib.request
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/status",
                timeout=timeout) as r:
            data = json.loads(r.read().decode() or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def _kirraplay_backend_current(status):
    """True only when the answering backend is the shipped engine:
    same version AND it reports yt-dlp state (old backends have no
    yt_dlp field — that absence is how hub12 skew is detected)."""
    shipped = _shipped_kirraplay_version()
    return bool(status) and "yt_dlp" in status and \
        (not shipped or str(status.get("version") or "") == shipped)

def _verify_kirraplay_backend(bundle_id, upd=None, wait=300, poll=3):
    """After a bundle (re)install, wait until the shipped backend —
    not an old process — answers, and report yt-dlp/JS-runtime
    state plainly. Returns (ok, message). ok=False means the update
    is NOT marked current, so startup auto-refresh retries instead
    of leaving a stale backend behind a new UI. yt-dlp missing
    (offline bootstrap) is a warning, not a failure: local media
    still works and the in-app downloader install remains."""
    shipped = _shipped_kirraplay_version()
    deadline = time.time() + max(0, wait)
    status = {}
    while True:
        status = _kirraplay_backend_status(bundle_id)
        if _kirraplay_backend_current(status):
            break
        if time.time() >= deadline:
            seen = (f"version {status.get('version')}"
                    if status.get("version") else "nothing answering")
            return False, (f"backend verification failed: expected "
                           f"KirraPlay {shipped or '(shipped)'} on port "
                           f"{KIRRAPLAY_APPS[bundle_id][1]}, saw {seen}. "
                           "The old backend may still hold the port — "
                           "reinstall the app in App Store (data and "
                           "login preserved), then check again.")
        if upd:
            upd(97, "Verifying updated backend + yt-dlp… "
                    "(first start installs ffmpeg/yt-dlp/deno)")
        time.sleep(min(poll, max(0.05, deadline - time.time())))
    msg = f"Backend verified: KirraPlay {status.get('version')} answering."
    if status.get("yt_dlp"):
        msg += " yt-dlp installed"
        msg += (f" with {status.get('js_runtime')} JavaScript runtime."
                if status.get("js_runtime") else
                " — no deno/node JavaScript runtime found, YouTube "
                "fetch may fail until one is installed.")
    else:
        msg += (" ⚠️ yt-dlp is not installed yet (offline bootstrap?) — "
                "YouTube fetch/download will not work until it is; "
                "reinstall when online or use the in-app downloader "
                "install. Local media is unaffected.")
    return True, msg

def ensure_embedded_bundles_current():
    """Curl/App Store update refresh (Rasel hub12, 26 Dec): a KirraNAS
    update overlays new embedded bundle code (KirraPlay/KirraPhotos)
    on disk, but the installed bundle keeps running the old code —
    Docker single-file bind mount / native copy in /opt — until a
    manual App Store reinstall. Normal users should never need that:
    on portal startup, any installed embedded bundle whose shipped
    code changed since the last refresh is reinstalled once in the
    background with task-bar progress. Reinstall preserves the data
    folder and adopts the existing OIDC client secret (see
    install_bundle), so library/config/SSO survive. A bundle with no
    recorded fingerprint (installed before this check existed) is
    refreshed once. Never in demo/live mode."""
    refreshed = []
    try:
        if DEMO or is_live_mode():
            return refreshed
        cfg = config()
        marks = cfg.get("embedded_bundle_code_hash_v3")
        if not isinstance(marks, dict):
            marks = {}
        st = state()
        apps = (st.get("apps") or {}) if isinstance(st, dict) else {}
        for bundle_id in sorted(EMBEDDED_CODE_BUNDLES):
            rec = apps.get(bundle_id) or {}
            folder = APPS_DIR / bundle_id
            installed = bool(rec.get("installed")) or \
                (folder / "docker-compose.yml").exists() or \
                (folder / "native" / "installed.json").exists()
            if not installed:
                continue
            fp = _embedded_bundle_fingerprint(bundle_id)
            if not fp:
                continue
            if marks.get(bundle_id) == fp:
                # Fingerprint matches but a stale backend may still
                # hold the port (hub12: new UI, old backend, YouTube
                # 404). Only a running-but-not-current KirraPlay
                # backend forces a refresh; stopped apps are left.
                if bundle_id not in KIRRAPLAY_APPS:
                    continue
                status = _kirraplay_backend_status(bundle_id)
                if not status or _kirraplay_backend_current(status):
                    continue
            mode = rec.get("mode") if rec.get("mode") in ("docker", "native") \
                else ("native" if (folder / "native" / "installed.json").exists()
                      and not (folder / "docker-compose.yml").exists()
                      else "docker")
            if NAS_ONLY and mode != "native":
                continue
            r = start_bundle_install(bundle_id, mode=mode)
            if r.get("ok"):
                # Do NOT record the fingerprint here: the job has only
                # started. _mark_embedded_bundle_current records it on
                # success, so a failed refresh retries next startup
                # (hub12 stayed on shell v2 because the old code marked
                # it current at job start).
                refreshed.append(bundle_id)
            audit("apps.embedded.auto_refresh",
                  f"{bundle_id} ({mode}): " +
                  str(r.get("message") or r.get("error")))
    except Exception:
        pass
    return refreshed

def _mark_embedded_bundle_current(bundle_id):
    """Record shipped-code fingerprint after a successful manual
    App Store install/reinstall, so startup auto-refresh does not
    redo work the user just did."""
    try:
        if bundle_id not in EMBEDDED_CODE_BUNDLES or DEMO:
            return
        fp = _embedded_bundle_fingerprint(bundle_id)
        if not fp:
            return
        cfg = config()
        marks = cfg.get("embedded_bundle_code_hash_v3")
        if not isinstance(marks, dict):
            marks = {}
        marks[bundle_id] = fp
        cfg["embedded_bundle_code_hash_v3"] = marks
        save_json(CONFIG_PATH, cfg)
    except Exception:
        pass


# --- web shell (admin only, PTY with polling) ---
SHELL_SESSIONS = {}

def shell_start(username):
    username = canonical_username(username)
    import pty as _pty
    sid = secrets.token_hex(8)
    if DEMO:
        SHELL_SESSIONS[sid] = {"demo": True, "buf": "KirraNAS demo shell — commands are simulated.\n$ "}
        return {"ok": True, "session": sid}
    master, slave = _pty.openpty()
    proc = subprocess.Popen(["/bin/bash", "-l"], stdin=slave, stdout=slave,
                            stderr=slave, close_fds=True,
                            env={**os.environ, "TERM": "xterm-256color",
                                 "PS1": r"\u@\h:\w\$ "})
    os.close(slave)
    os.set_blocking(master, False)
    SHELL_SESSIONS[sid] = {"master": master, "proc": proc, "buf": "", "user": username}
    audit("shell.start", username)
    return {"ok": True, "session": sid}

def shell_io(sid, data=""):
    sess = SHELL_SESSIONS.get(sid)
    if not sess:
        return {"ok": False, "error": "shell session expired — reopen Shell"}
    if sess.get("demo"):
        out = sess["buf"]; sess["buf"] = ""
        if data:
            out += data + f"(demo) {data.strip()}: simulated\n$ "
        return {"ok": True, "output": out, "alive": True}
    if data:
        try:
            os.write(sess["master"], data.encode())
        except OSError:
            return {"ok": False, "error": "shell closed"}
    out = b""
    try:
        while True:
            chunk = os.read(sess["master"], 65536)
            if not chunk:
                break
            out += chunk
    except (BlockingIOError, OSError):
        pass
    return {"ok": True, "output": out.decode(errors="replace"),
            "alive": sess["proc"].poll() is None}

def shell_close(sid):
    sess = SHELL_SESSIONS.pop(sid, None)
    if sess and not sess.get("demo"):
        try:
            sess["proc"].terminate()
            os.close(sess["master"])
        except Exception:
            pass
    return {"ok": True}


# --- user management: host users, edit, ACLs ---
RESERVED_USERS={"root","daemon","bin","sys","sync","games","man","lp","mail","news","uucp","proxy","www-data","backup","list","irc","gnats","nobody","systemd-network","systemd-resolve","messagebus","sshd","kirranas"}
def _password_error(pw, required=False):
    if not pw:
        return "password required" if required else None
    if len(pw)<8: return "password must be at least 8 characters"
    if any(c in pw for c in "\n\r\0"):
        return "password must not contain line breaks"
    return None
def _account_locked(name, shell=""):
    if shell.endswith(("nologin","false")): return True
    try:
        r=subprocess.run(["passwd","-S",name],capture_output=True,text=True,timeout=10)
        parts=r.stdout.split()
        return len(parts)>1 and parts[1] in ("L","LK")
    except Exception:
        return False
def _set_host_password(name,password):
    """Set PAM + SMB passwords, checking every step (never silent)."""
    if DEMO: return {"ok":True}
    r=subprocess.run(["chpasswd"],input=f"{name}:{password}\n",capture_output=True,text=True,timeout=30)
    if r.returncode: return {"ok":False,"error":"password set failed: "+(r.stderr or r.stdout).strip()[:300]}
    if shutil.which("smbpasswd"):
        r=subprocess.run(["smbpasswd","-a","-s",name],input=f"{password}\n{password}\n",capture_output=True,text=True,timeout=30)
        if r.returncode: return {"ok":False,"error":"host password set, but SMB password failed: "+(r.stderr or r.stdout).strip()[:300]}
    return {"ok":True}
def list_users():
    users=[]
    if DEMO:
        return [{"name":"admin","uid":0,"shell":"/bin/bash","home":"/root","groups":["sudo"],"role":"admin","source":"host","locked":False},
                {"name":"rasel","uid":1000,"shell":"/bin/bash","home":"/home/rasel","groups":["sudo","users"],"role":"admin","source":"host","locked":False}]
    try:
        for pw in pwd.getpwall():
            if (pw.pw_uid!=0 and pw.pw_uid<1000) or pw.pw_uid>=60000: continue
            users.append({"name":pw.pw_name,"uid":pw.pw_uid,"shell":pw.pw_shell,"home":pw.pw_dir,
                          "groups":sorted(user_groups(pw.pw_name)),"role":host_user_role(pw.pw_name),
                          "source":"host","locked":_account_locked(pw.pw_name,pw.pw_shell)})
    except Exception: pass
    for u in config().get("users",[]):
        if u.get("name") and not any(x["name"].casefold()==u["name"].casefold() for x in users):
            users.append({"name":u["name"],"uid":"","shell":"","home":"","groups":[],
                          "role":u.get("role","user"),"source":"portal","locked":False})
    return users
def _admin_count(exclude=None):
    ex=_username_key(exclude) if exclude else None
    return sum(1 for u in list_users() if u.get("role")=="admin"
               and u["name"].casefold()!=ex and not u.get("locked"))
def user_action(form, actor=""):
    action=form.get("action",[""])[0]; typed=form.get("name",[""])[0].strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_-]{0,31}$",typed or ""):
        return {"ok":False,"error":"invalid username (letters, digits, _ or -, max 32)"}
    # Canonical identity (Rasel 28 Dec): typed case never creates or
    # edits a second account — "Rasel" resolves to the existing "rasel",
    # and a brand-new name is created in its canonical (lowercase) form.
    name=canonical_username(typed)
    password=form.get("password",[""])[0]
    if action=="create":
        role=form.get("role",["user"])[0]
        if role not in ("user","admin"): return {"ok":False,"error":"role must be user or admin"}
        if name.casefold() in RESERVED_USERS: return {"ok":False,"error":f"'{name}' is a reserved system account"}
        err=_password_error(password,required=True)
        if err: return {"ok":False,"error":err}
        taken=_username_taken(typed)
        if taken:
            return {"ok":False,"error":f"user '{taken}' already exists "
                    "(usernames are case-insensitive — "
                    f"'{typed}' is the same account)"}
        steps=[["useradd","-m","-s","/bin/bash",name]]
        if role=="admin": steps.append(["usermod","-aG","sudo",name])
        result=_run_steps(steps,"user.create",name)
        if not result.get("ok"): return result
        pr=_set_host_password(name,password)
        if not pr.get("ok"): return pr
        mirror_panel_login(name,password)
        return {"ok":True,"message":f"User {name} created on host with sudo + SMB password set." if role=="admin" else f"User {name} created on host with SMB password set."}
    if action=="edit":
        if name=="root": return {"ok":False,"error":"root is managed from the console, not the portal"}
        if not DEMO:
            try:
                if pwd.getpwnam(name).pw_uid<1000: return {"ok":False,"error":"system accounts cannot be edited in the portal"}
            except KeyError: return {"ok":False,"error":f"user '{name}' not found on host"}
        steps=[]; shell=form.get("shell",[""])[0].strip()
        if shell:
            if shell not in ("/bin/bash","/bin/sh","/usr/sbin/nologin","/bin/false"):
                return {"ok":False,"error":"shell not allowed"}
            steps.append(["usermod","-s",shell,name])
        if "groups" in form:
            groups=[g.strip() for g in form.get("groups",[""])[0].split(",") if g.strip()]
            if any(not re.match(r"^[a-z_][a-z0-9_-]*$",g) for g in groups):
                return {"ok":False,"error":"groups: comma-separated group names"}
            if not DEMO:
                missing=[g for g in groups if g not in {x.gr_name for x in grp.getgrall()}]
                if missing: return {"ok":False,"error":"group does not exist: "+", ".join(missing)}
            # Never silently strip the last admin / your own admin rights.
            if "sudo" not in groups and host_user_role(name)=="admin" and _admin_count(exclude=name)==0:
                return {"ok":False,"error":"cannot remove sudo from the last admin account"}
            if not DEMO:
                try: groups=[g for g in groups if g!=grp.getgrgid(pwd.getpwnam(name).pw_gid).gr_name]
                except Exception: pass
            steps.append(["usermod","-G",",".join(groups),name])
        lock=form.get("lock",[""])[0]
        if lock=="1":
            if name.casefold()==_username_key(actor): return {"ok":False,"error":"you cannot lock your own account"}
            if host_user_role(name)=="admin" and _admin_count(exclude=name)==0:
                return {"ok":False,"error":"cannot lock the last admin account"}
            steps.append(["usermod","-L",name])
        elif lock=="0":
            steps.append(["usermod","-U",name])
        err=_password_error(password)
        if err: return {"ok":False,"error":err}
        result=_run_steps(steps,"user.edit",name) if steps else {"ok":True,"message":""}
        if not result.get("ok"): return result
        if password:
            pr=_set_host_password(name,password)
            if not pr.get("ok"): return pr
            mirror_panel_login(name,password)
            return {"ok":True,"message":f"User {name} updated; password + SMB password set."}
        return {"ok":True,"message":f"User {name} updated."}
    if action=="delete":
        if name.casefold() in RESERVED_USERS: return {"ok":False,"error":f"cannot delete system account '{name}'"}
        if not DEMO:
            try:
                if pwd.getpwnam(name).pw_uid<1000: return {"ok":False,"error":"system accounts cannot be deleted in the portal"}
            except KeyError: pass
        if name.casefold()==_username_key(actor): return {"ok":False,"error":"you cannot delete your own account"}
        if form.get("confirm",[""])[0].strip().casefold()!=name.casefold():
            return {"ok":False,"error":f"Type {name} to confirm deletion"}
        if host_user_role(name)=="admin" and _admin_count(exclude=name)==0:
            return {"ok":False,"error":"cannot delete the last admin account"}
        # Portal-only record: remove from config too (was left behind before).
        cfg=config(); before=len(cfg.get("users",[]))
        cfg["users"]=[u for u in cfg.get("users",[])
                      if (u.get("name") or "").casefold()!=name.casefold()]
        host_exists=True
        if not DEMO:
            try: pwd.getpwnam(name)
            except KeyError: host_exists=False
        if not host_exists:
            if len(cfg["users"])==before: return {"ok":False,"error":f"user '{name}' not found"}
            if not DEMO: save_json(CONFIG_PATH,cfg)
            audit("user.delete",name+" (portal)")
            return {"ok":True,"message":f"Portal user {name} deleted."}
        keep=form.get("keep_home",["1"])[0]=="1"
        result=_run_steps([["userdel"]+([] if keep else ["-r"])+[name]],"user.delete",name)
        if result.get("ok") and not DEMO:
            for tok in [t for t,v in list(SESSIONS.items())
                        if (v.get("username") or "").casefold()==name.casefold()]:
                SESSIONS.pop(tok,None)
            for store in ("totp","passkeys"):
                for k in [k for k in cfg.get(store,{})
                          if k.casefold()==name.casefold()]:
                    cfg[store].pop(k,None)
            if shutil.which("smbpasswd"):
                subprocess.run(["smbpasswd","-x",name],capture_output=True,text=True,timeout=30)
            save_json(CONFIG_PATH,cfg)
        return result
    return {"ok":False,"error":"unknown user action"}


# --- Directory & Domain: Samba AD DC (Active Directory) ---
# Samba AD DC is the only open-source AD that Windows can domain-join with
# Kerberos/LDAP/DNS/GPO/RSAT. FreeIPA/389DS/OpenLDAP are not AD replacements.
# KirraNAS manages it from the web portal via samba-tool (clean-room UI,
# Zentyal-style product shape; upstream Samba credited, never forked).
_AD_NAME_RE=re.compile(r"^[A-Za-z][A-Za-z0-9._-]{0,63}$")
def _ad_domain_error(domain):
    d=(domain or "").strip().lower().rstrip(".")
    if not re.match(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$",d):
        return "domain must look like ad.example.com (a subdomain you control)"
    if d.endswith(".local"): return "avoid .local — it collides with mDNS/Avahi; use e.g. ad.example.com"
    if len(d)>253: return "domain too long"
    return None
def _smb_conf_value(key):
    try:
        for line in Path("/etc/samba/smb.conf").read_text(errors="replace").splitlines():
            line=line.strip()
            if line.lower().startswith(key.lower()) and "=" in line:
                return line.split("=",1)[1].strip()
    except Exception: pass
    return ""
def _port_listening(port):
    try:
        with socket.create_connection(("127.0.0.1",port),timeout=0.4): return True
    except Exception: return False
def directory_status():
    if DEMO:
        return {"ok":True,"demo":True,"provisioned":True,"samba_tool":True,
                "realm":"AD.KIRRA.LAN","domain":"KIRRA","hostname":"kirranas.ad.kirra.lan",
                "ip":"192.168.1.50","service":"active",
                "ports":{str(p):True for p in (53,88,389,445,636,3268)},
                "users":["Administrator","rasel","family"],"groups":["Domain Admins","Domain Users","Family"],
                "ous":["OU=Family","OU=Computers"],"computers":["DESKTOP-01"],
                "password_policy":"Minimum password length: 8\nPassword complexity: on",
                "dns":["@ NS kirranas.ad.kirra.lan","kirranas A 192.168.1.50","_ldap._tcp SRV kirranas 389"],
                "warnings":[]}
    sam=Path("/var/lib/samba/private/sam.ldb")
    provisioned=sam.exists()
    realm=_smb_conf_value("realm"); workgroup=_smb_conf_value("workgroup")
    role=_smb_conf_value("server role")
    svc=""
    try:
        svc=subprocess.run(["systemctl","is-active","samba-ad-dc"],capture_output=True,text=True,timeout=10).stdout.strip()
    except Exception: pass
    st={"ok":True,"provisioned":provisioned,"samba_tool":bool(shutil.which("samba-tool")),
        "realm":realm,"domain":workgroup,"server_role":role,
        "hostname":socket.getfqdn(),"ip":lan_ip(),"service":svc or "inactive",
        "ports":{str(p):_port_listening(p) for p in (53,88,389,445,636,3268)},
        "users":[],"groups":[],"ous":[],"computers":[],"password_policy":"","dns":[],"warnings":[]}
    if not st["samba_tool"]:
        st["warnings"].append("samba-tool not installed — provisioning installs the samba-ad-dc package.")
    if "." not in st["hostname"]:
        st["warnings"].append("Hostname is not an FQDN — set e.g. kirranas.ad.example.com before provisioning (hard to change later).")
    if provisioned and svc!="active":
        st["warnings"].append("Domain provisioned but samba-ad-dc service is not active.")
    if provisioned and st["samba_tool"]:
        for key,cmd in (("users",["samba-tool","user","list"]),
                        ("groups",["samba-tool","group","list"]),
                        ("ous",["samba-tool","ou","list"]),
                        ("computers",["samba-tool","computer","list"])):
            try:
                r=subprocess.run(cmd,capture_output=True,text=True,timeout=30)
                if r.returncode==0:
                    st[key]=[x.strip() for x in r.stdout.splitlines() if x.strip()][:500]
            except Exception: pass
        try:
            r=subprocess.run(["samba-tool","domain","passwordsettings","show"],capture_output=True,text=True,timeout=30)
            if r.returncode==0: st["password_policy"]=r.stdout.strip()[:2000]
        except Exception: pass
        if realm:
            try:
                r=subprocess.run(["samba-tool","dns","query","127.0.0.1",realm.lower(),"@","ALL"],
                                 capture_output=True,text=True,timeout=30)
                if r.returncode==0:
                    st["dns"]=[x.strip() for x in r.stdout.splitlines() if x.strip()][:200]
            except Exception: pass
    return st
def _ad_run(cmd,audit_action,detail,stdin=None):
    if DEMO: return {"ok":True,"message":"DEMO simulated: "+" ".join(shlex.quote(c) for c in cmd)}
    if os.geteuid()!=0: return {"ok":False,"error":"KirraNAS service is not running as root."}
    if not shutil.which(cmd[0]): return {"ok":False,"error":f"'{cmd[0]}' is not installed. Provision the domain first (installs samba-ad-dc)."}
    audit(audit_action,detail)
    try:
        r=subprocess.run(cmd,input=stdin,capture_output=True,text=True,timeout=300)
    except Exception as e:
        return {"ok":False,"error":str(e)}
    out=(r.stdout+r.stderr).strip()
    # Never echo a password back if a tool printed one.
    return {"ok":r.returncode==0,"message":out[:3000] or ("Done" if r.returncode==0 else "failed"),
            **({} if r.returncode==0 else {"error":out[:1000] or "command failed"})}
def directory_action(form, role="user"):
    if role!="admin": return {"ok":False,"error":"admin only"}
    action=form.get("action",[""])[0]
    name=form.get("name",[""])[0].strip()
    password=form.get("password",[""])[0]
    if action=="provision":
        domain=form.get("domain",[""])[0].strip().lower().rstrip(".")
        netbios=form.get("netbios",[""])[0].strip().upper()
        forwarder=form.get("forwarder",["1.1.1.1"])[0].strip() or "1.1.1.1"
        err=_ad_domain_error(domain)
        if err: return {"ok":False,"error":err}
        if not re.match(r"^[A-Z0-9][A-Z0-9-]{0,14}$",netbios):
            return {"ok":False,"error":"NetBIOS domain: 1-15 letters/digits/hyphen, e.g. KIRRA"}
        if not re.match(r"^\d{1,3}(\.\d{1,3}){3}$",forwarder):
            return {"ok":False,"error":"DNS forwarder must be an IP address"}
        err=_password_error(password,required=True)
        if err: return {"ok":False,"error":"Administrator "+err}
        if len(password)<12 or not any(c.isdigit() for c in password) or not any(not c.isalnum() for c in password):
            return {"ok":False,"error":"Administrator password: 12+ chars with a digit and a symbol (AD complexity)"}
        if form.get("confirm",[""])[0].strip()!=domain:
            return {"ok":False,"error":f"Type the domain ({domain}) to confirm — realm/hostname cannot be renamed later"}
        st=directory_status()
        if st.get("provisioned") and not DEMO:
            return {"ok":False,"error":"A domain is already provisioned on this host. Provisioning again would destroy it."}
        if DEMO:
            return {"ok":True,"message":f"DEMO simulated: provision {domain.upper()} ({netbios}) with Samba internal DNS, forwarder {forwarder}."}
        return _directory_provision_job(domain,netbios,forwarder,password)
    # Everything below needs a provisioned domain (demo simulates).
    if action in ("user-create","user-delete","user-enable","user-disable","user-password",
                  "group-create","group-delete","group-add","group-remove",
                  "ou-create","ou-delete","computer-delete","policy-set","dns-add","dns-delete"):
        if not DEMO and not Path("/var/lib/samba/private/sam.ldb").exists():
            return {"ok":False,"error":"No Active Directory domain provisioned yet — use the setup wizard above."}
    if action=="user-create":
        if not _AD_NAME_RE.match(name): return {"ok":False,"error":"invalid AD username"}
        err=_password_error(password,required=True)
        if err: return {"ok":False,"error":err}
        cmd=["samba-tool","user","create",name]
        for field,flag in (("given","--given-name="),("surname","--surname="),("mail","--mail-address="),("ou","--userou=")):
            v=form.get(field,[""])[0].strip()
            if v:
                if any(c in v for c in "\n\r"): return {"ok":False,"error":"invalid field"}
                cmd.append(flag+v)
        # Password via stdin prompt, never argv (visible in ps).
        return _ad_run(cmd,"directory.user.create",name,stdin=password+"\n"+password+"\n")
    if action in ("user-delete","user-enable","user-disable","computer-delete","group-delete","ou-delete"):
        if not name or any(c in name for c in "\n\r"): return {"ok":False,"error":"name required"}
        if action.endswith("delete") and form.get("confirm",[""])[0].strip()!=name:
            return {"ok":False,"error":f"Type {name} to confirm deletion"}
        cmd={"user-delete":["samba-tool","user","delete",name],
             "user-enable":["samba-tool","user","enable",name],
             "user-disable":["samba-tool","user","disable",name],
             "computer-delete":["samba-tool","computer","delete",name],
             "group-delete":["samba-tool","group","delete",name],
             "ou-delete":["samba-tool","ou","delete",name]}[action]
        return _ad_run(cmd,"directory."+action,name)
    if action=="user-password":
        if not _AD_NAME_RE.match(name): return {"ok":False,"error":"invalid AD username"}
        err=_password_error(password,required=True)
        if err: return {"ok":False,"error":err}
        return _ad_run(["samba-tool","user","setpassword",name],"directory.user.password",name,
                       stdin=password+"\n"+password+"\n")
    if action=="group-create":
        if not name or any(c in name for c in "\n\r"): return {"ok":False,"error":"group name required"}
        return _ad_run(["samba-tool","group","add",name],"directory.group.create",name)
    if action in ("group-add","group-remove"):
        member=form.get("member",[""])[0].strip()
        if not name or not _AD_NAME_RE.match(member):
            return {"ok":False,"error":"group and member username required"}
        verb="addmembers" if action=="group-add" else "removemembers"
        return _ad_run(["samba-tool","group",verb,name,member],"directory."+action,f"{member} -> {name}")
    if action=="ou-create":
        if not name or any(c in name for c in "\n\r"): return {"ok":False,"error":"OU name required (e.g. OU=Family)"}
        dn=name if name.upper().startswith("OU=") else "OU="+name
        return _ad_run(["samba-tool","ou","create",dn],"directory.ou.create",dn)
    if action=="policy-set":
        cmd=["samba-tool","domain","passwordsettings","set"]
        for field,flag,lo,hi in (("min_length","--min-pwd-length=",4,64),
                                 ("history","--history-length=",0,24),
                                 ("max_age","--max-pwd-age=",0,3650),
                                 ("lockout_threshold","--account-lockout-threshold=",0,100),
                                 ("lockout_duration","--account-lockout-duration=",0,10080)):
            v=form.get(field,[""])[0].strip()
            if v:
                if not v.isdigit() or not lo<=int(v)<=hi:
                    return {"ok":False,"error":f"{field} must be {lo}-{hi}"}
                cmd.append(flag+v)
        cx=form.get("complexity",[""])[0]
        if cx in ("on","off"): cmd.append("--complexity="+cx)
        if len(cmd)==4: return {"ok":False,"error":"nothing to change"}
        return _ad_run(cmd,"directory.policy","passwordsettings")
    if action in ("dns-add","dns-delete"):
        realm=(_smb_conf_value("realm") or form.get("zone",[""])[0]).strip().lower()
        rname=form.get("record",[""])[0].strip(); rtype=form.get("type",["A"])[0].strip().upper()
        data=form.get("data",[""])[0].strip()
        if not realm or not rname or rtype not in ("A","AAAA","CNAME","PTR","MX","TXT","SRV") or not data:
            return {"ok":False,"error":"record name, type and data required"}
        if any(c in (rname+data) for c in "\n\r "): return {"ok":False,"error":"invalid DNS record"}
        verb="add" if action=="dns-add" else "delete"
        return _ad_run(["samba-tool","dns",verb,"127.0.0.1",realm,rname,rtype,data],
                       "directory.dns."+verb,f"{rname} {rtype} {data}")
    return {"ok":False,"error":"unknown directory action"}
def _directory_provision_job(domain,netbios,forwarder,password):
    """Provision Samba AD DC as a background job with progress.

    Backs up existing smb.conf first. WARNING (shown in UI): this replaces
    the standalone file-server role on this host; existing local SMB users
    and shares do not become AD objects automatically.
    """
    job_id=secrets.token_hex(6)
    JOBS[job_id]={"id":job_id,"kind":"directory.provision","name":domain,"label":"Provision AD "+domain,
                  "pct":5,"stage":"Preparing","started":time.time(),"done":False,"ok":None,"log":[]}
    def run():
        log=JOBS[job_id]["log"]
        def step(pct,stage,cmd,stdin=None,timeout=1800):
            _job_update(job_id,pct=pct,stage=stage)
            log.append("$ "+" ".join(shlex.quote(c) for c in cmd))
            r=subprocess.run(cmd,input=stdin,capture_output=True,text=True,timeout=timeout)
            out=(r.stdout+r.stderr).strip()
            if out: log.extend(out.splitlines()[-40:])
            if r.returncode: raise RuntimeError(out[-800:] or cmd[0]+" failed")
        try:
            audit("directory.provision",domain)
            if not shutil.which("samba-tool"):
                step(15,"Installing samba-ad-dc",["apt-get","update","-qq"])
                step(30,"Installing samba-ad-dc",["apt-get","install","-y","-qq","samba-ad-dc","krb5-user","winbind","ldb-tools"],
                     )
            conf=Path("/etc/samba/smb.conf")
            if conf.exists():
                backup=f"/etc/samba/smb.conf.pre-ad-{time.strftime('%Y%m%d%H%M%S')}"
                conf.rename(backup); log.append("Existing smb.conf backed up to "+backup)
            for svc in ("smbd","nmbd","winbind"):
                subprocess.run(["systemctl","disable","--now",svc],capture_output=True,timeout=60)
            step(55,"Provisioning domain (DNS + Kerberos + LDAP)",
                 ["samba-tool","domain","provision","--server-role=dc","--use-rfc2307",
                  "--dns-backend=SAMBA_INTERNAL","--realm="+domain.upper(),
                  "--domain="+netbios,"--option=dns forwarder = "+forwarder],
                 stdin=password+"\n"+password+"\n")
            krb=Path("/var/lib/samba/private/krb5.conf")
            if krb.exists():
                shutil.copy(krb,"/etc/krb5.conf"); log.append("Kerberos config installed to /etc/krb5.conf")
            step(85,"Starting samba-ad-dc",["systemctl","enable","--now","samba-ad-dc"])
            _job_update(job_id,pct=100,stage="Done",done=True,ok=True,
                        message=f"✅ Active Directory {domain} provisioned. Point client DNS to this NAS ({lan_ip()}), then join Windows/Linux — see join instructions.")
        except Exception as e:
            _job_update(job_id,pct=100,stage="Failed",done=True,ok=False,
                        message="❌ Provisioning failed: "+str(e)[:800]+" — check the log; smb.conf backup is in /etc/samba/.")
    threading.Thread(target=run,daemon=True).start()
    return {"ok":True,"job":job_id,"message":f"Provisioning {domain}… watch progress."}

def acl_action(form):
    """POSIX ACLs via setfacl/getfacl on a path."""
    action = form.get("action", [""])[0]
    path = form.get("path", [""])[0].strip()
    if not _MOUNT_RE.match(path) or ".." in path.split("/"):
        return {"ok": False, "error": "path must be absolute"}
    if action == "get":
        if DEMO:
            return {"ok": True, "message": f"# file: {path}\nuser::rwx\ngroup::r-x\nother::---"}
        r = subprocess.run(["getfacl", "-p", path], capture_output=True, text=True, timeout=30)
        return {"ok": r.returncode == 0, "message": (r.stdout + r.stderr)[:3000]}
    if action == "set":
        who = form.get("who", [""])[0].strip()          # u:name or g:group
        perms = form.get("perms", [""])[0].strip()      # rwx / r-x / ---
        recursive = form.get("recursive", [""])[0] == "1"
        default = form.get("default", [""])[0] == "1"
        if not re.match(r"^[ug]:[a-z_][a-z0-9_-]*$", who):
            return {"ok": False, "error": "who must be u:username or g:group"}
        if not re.match(r"^[r-][w-][x-]$", perms):
            return {"ok": False, "error": "perms must look like rwx, r-x or ---"}
        spec = ("d:" if default else "") + who + ":" + perms
        cmd = ["setfacl"] + (["-R"] if recursive else []) + ["-m", spec, path]
        result = _run_steps([cmd], "acl.set", f"{path} {spec}")
        if result.get("ok"):
            result["message"] = f"ACL set: {spec} on {path}" + (" (recursive)" if recursive else "")
        return result
    if action == "remove":
        who = form.get("who", [""])[0].strip()
        if not re.match(r"^[ug]:[a-z_][a-z0-9_-]*$", who):
            return {"ok": False, "error": "who must be u:username or g:group"}
        return _run_steps([["setfacl", "-x", who, path]], "acl.remove", f"{path} {who}")
    return {"ok": False, "error": "unknown ACL action"}


# --- full parity: network, services, tasks, logs, docker, system ---
def network_info():
    if DEMO:
        return {"hostname": "kirranas", "interfaces": [
            {"name": "eth0", "state": "UP", "ipv4": "192.168.1.50/24", "mac": "aa:bb:cc:dd:ee:ff"}],
            "dns": ["1.1.1.1"], "gateway": "192.168.1.1"}
    ifaces = []
    r = subprocess.run(["ip", "-j", "addr"], capture_output=True, text=True, timeout=20)
    try:
        for i in json.loads(r.stdout):
            if i.get("ifname") == "lo":
                continue
            ipv4 = next((a["local"] + "/" + str(a["prefixlen"]) for a in i.get("addr_info", [])
                         if a.get("family") == "inet"), "")
            ifaces.append({"name": i.get("ifname"), "state": i.get("operstate"),
                           "ipv4": ipv4, "mac": i.get("address", "")})
    except Exception:
        pass
    dns = []
    try:
        for line in Path("/etc/resolv.conf").read_text().splitlines():
            if line.startswith("nameserver"):
                dns.append(line.split()[1])
    except Exception:
        pass
    gw = ""
    r = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True, timeout=20)
    m = re.search(r"default via (\S+)", r.stdout)
    if m:
        gw = m.group(1)
    return {"hostname": socket.gethostname(), "interfaces": ifaces, "dns": dns, "gateway": gw}

def _networkd_apply(iface, addr=None, gw="", dns=""):
    """Static/DHCP via systemd-networkd for ISO installs, which have
    no NetworkManager/nmcli (Rasel 27 Dec 2026: installed system had
    no DHCP at all). Per-interface file 10-... wins over the
    installer's generic 20-kirranas-dhcp.network."""
    if addr:
        body = (f"[Match]\nName={iface}\n\n[Network]\nAddress={addr}\n"
                + (f"Gateway={gw}\n" if gw else "")
                + "".join(f"DNS={d}\n" for d in dns.split() if d))
        detail = f"{iface} {addr}"
    else:
        body = f"[Match]\nName={iface}\n\n[Network]\nDHCP=yes\nIPv6AcceptRA=yes\n"
        detail = iface
    if DEMO:
        return {"ok": True, "message": "DEMO simulated: write "
                f"/etc/systemd/network/10-kirranas-{iface}.network:\n{body}"}
    if os.geteuid() != 0:
        return {"ok": False, "error": "KirraNAS service is not running as root."}
    try:
        d = Path("/etc/systemd/network")
        d.mkdir(parents=True, exist_ok=True)
        (d / f"10-kirranas-{iface}.network").write_text(body)
    except OSError as e:
        return {"ok": False, "error": f"could not write network config: {e}"}
    subprocess.run(["systemctl", "enable", "systemd-resolved"],
                   capture_output=True, timeout=30)  # best effort
    return _run_steps(
        [["systemctl", "enable", "systemd-networkd"],
         ["systemctl", "restart", "systemd-networkd"]],
        "network.static" if addr else "network.dhcp", detail)

def _nmcli_connection(iface):
    """Connection name for iface IF NetworkManager is actually running
    and managing it. nmcli binary alone proves nothing: ISO/LXC installs
    may carry the binary with NM stopped or no connection profile, and
    `nmcli con mod <iface>` then fails (Rasel 27 Dec 2026 static IP).
    Returns None -> caller uses systemd-networkd instead."""
    if DEMO or not shutil.which("nmcli"):
        return None
    try:
        r = subprocess.run(["nmcli", "-t", "-f", "RUNNING", "general", "status"],
                           capture_output=True, text=True, timeout=10)
        if r.stdout.strip() != "running":
            return None
        r = subprocess.run(["nmcli", "-t", "-f", "NAME,DEVICE", "con", "show", "--active"],
                           capture_output=True, text=True, timeout=10)
        for line in r.stdout.splitlines():
            name, _, dev = line.rpartition(":")
            if dev == iface and name:
                return name
    except Exception:
        return None
    return None

def network_action(form):
    action = form.get("action", [""])[0]
    if action == "hostname":
        name = form.get("hostname", [""])[0].strip()
        if not re.match(r"^[a-zA-Z0-9][a-zA-Z0-9-]*$", name):
            return {"ok": False, "error": "invalid hostname"}
        return _run_steps([["hostnamectl", "set-hostname", name]], "network.hostname", name)
    if action == "static":
        iface = form.get("interface", [""])[0].strip()
        addr = form.get("address", [""])[0].strip()   # 192.168.1.50/24
        gw = form.get("gateway", [""])[0].strip()
        dns = form.get("dns", [""])[0].strip()
        if not re.match(r"^[a-z0-9]+$", iface):
            return {"ok": False, "error": "invalid interface"}
        if not re.match(r"^\d+\.\d+\.\d+\.\d+/\d+$", addr):
            return {"ok": False, "error": "address must be like 192.168.1.50/24"}
        if gw and not re.match(r"^\d+\.\d+\.\d+\.\d+$", gw):
            return {"ok": False, "error": "gateway must be an IP address"}
        if dns and not re.match(r"^[\d. ]+$", dns):
            return {"ok": False, "error": "DNS must be IP addresses separated by spaces"}
        conn = _nmcli_connection(iface)
        if not conn:
            result = _networkd_apply(iface, addr, gw, dns)
        else:
            steps = [["nmcli", "con", "mod", conn, "ipv4.method", "manual",
                      "ipv4.addresses", addr]]
            if gw:
                steps[0] += ["ipv4.gateway", gw]
            if dns:
                steps[0] += ["ipv4.dns", dns]
            steps.append(["nmcli", "con", "up", conn])
            result = _run_steps(steps, "network.static", f"{iface} {addr}")
            if not result.get("ok"):
                # NM present but refused: networkd still gets the job done.
                fb = _networkd_apply(iface, addr, gw, dns)
                if fb.get("ok"):
                    fb["message"] = (fb.get("message", "") +
                        " (NetworkManager could not apply it, so systemd-networkd was used.)").strip()
                    result = fb
        if result.get("ok") and not DEMO:
            # Address just changed: rewrite stored app URLs to it.
            threading.Timer(3, repair_host_change_async).start()
            result["message"] = (result.get("message","") +
                " KirraNAS is updating app sign-in URLs to the new "
                "address — reopen the portal at the new IP.").strip()
        return result
    if action == "dhcp":
        iface = form.get("interface", [""])[0].strip()
        if not re.match(r"^[a-z0-9]+$", iface):
            return {"ok": False, "error": "invalid interface"}
        conn = _nmcli_connection(iface)
        if not conn:
            result = _networkd_apply(iface)
        else:
            result = _run_steps(
                [["nmcli", "con", "mod", conn, "ipv4.method", "auto"],
                 ["nmcli", "con", "up", conn]], "network.dhcp", iface)
            if not result.get("ok"):
                fb = _networkd_apply(iface)
                if fb.get("ok"):
                    result = fb
        if result.get("ok") and not DEMO:
            threading.Timer(3, repair_host_change_async).start()
        return result
    return {"ok": False, "error": "unknown network action"}

def service_health(state, sub=""):
    """green=running, amber=starting/degraded, red=stopped/failed."""
    if state == "active" and sub in ("running", "exited", ""):
        return "green"
    if state in ("activating", "reloading", "deactivating") or sub in (
            "start", "start-pre", "start-post", "auto-restart", "stop", "stop-sigterm"):
        return "amber"
    if state == "active":  # active but unusual sub-state = degraded
        return "amber"
    return "red"

def _service_info(name):
    """Process/status info for one systemd unit."""
    info = _unit_state(name)
    info.update({"pid": 0, "since": "", "memory": ""})
    if DEMO:
        info.update({"pid": 1234, "since": "demo", "memory": "12 MB",
                     "health": "green"})
        return info
    try:
        r = subprocess.run(["systemctl", "show", name, "-p", "MainPID",
                            "-p", "ExecMainStartTimestamp", "-p", "MemoryCurrent",
                            "-p", "Description", "-p", "SubState"],
                           capture_output=True, text=True, timeout=15)
        kv = dict(x.split("=", 1) for x in r.stdout.splitlines() if "=" in x)
        info["pid"] = int(kv.get("MainPID") or 0)
        info["since"] = kv.get("ExecMainStartTimestamp", "")
        mem = kv.get("MemoryCurrent", "")
        info["memory"] = (f"{int(mem)/1048576:.1f} MB"
                          if mem.isdigit() and int(mem) > 0 else "")
        info["desc"] = kv.get("Description", "")
        info["health"] = service_health(
            "active" if info["state"] == "running" else info["state"],
            kv.get("SubState", ""))
    except Exception:
        info["health"] = "red"
    return info


# --- SSH toggle + hardening (Settings, admin only) ---
SSH_DROPIN = Path("/etc/ssh/sshd_config.d/60-kirranas.conf")

def _ssh_unit():
    for name in ("ssh", "sshd"):
        try:
            r = subprocess.run(["systemctl", "cat", name], capture_output=True, text=True, timeout=10)
            if r.returncode == 0:
                return name
        except Exception:
            pass
    return None

def _sshd_effective():
    """Effective sshd settings via sshd -T (authoritative), config parse fallback."""
    out = {}
    try:
        r = subprocess.run(["/usr/sbin/sshd", "-T"], capture_output=True, text=True, timeout=10)
        for line in r.stdout.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2:
                out.setdefault(parts[0].lower(), parts[1].strip())
    except Exception:
        pass
    return out

def ssh_status():
    if DEMO:
        return {"installed": True, "unit": "ssh", "active": True, "enabled": True,
                "port": 22, "permit_root_login": "prohibit-password",
                "password_authentication": "yes", "demo": True}
    unit = _ssh_unit()
    eff = _sshd_effective()
    active = enabled = False
    if unit:
        active = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True, timeout=10).stdout.strip() == "active"
        enabled = subprocess.run(["systemctl", "is-enabled", unit], capture_output=True, text=True, timeout=10).stdout.strip() in ("enabled", "static")
    return {"installed": bool(unit), "unit": unit or "ssh", "active": active,
            "enabled": enabled, "port": int(eff.get("port", "22") or 22),
            "permit_root_login": eff.get("permitrootlogin", "unknown"),
            "password_authentication": eff.get("passwordauthentication", "unknown"),
            "kirranas_dropin": SSH_DROPIN.exists()}

def _ssh_write_hardening(root_login, password_auth):
    """Write KirraNAS sshd drop-in, validate with sshd -t, roll back on failure."""
    SSH_DROPIN.parent.mkdir(parents=True, exist_ok=True)
    old = SSH_DROPIN.read_text() if SSH_DROPIN.exists() else None
    SSH_DROPIN.write_text(
        "# Managed by KirraNAS Settings — SSH hardening. Edit via portal.\n"
        f"PermitRootLogin {root_login}\n"
        f"PasswordAuthentication {password_auth}\n"
        "MaxAuthTries 3\nLoginGraceTime 30\n")
    r = subprocess.run(["/usr/sbin/sshd", "-t"], capture_output=True, text=True, timeout=15)
    if r.returncode != 0:
        if old is None:
            SSH_DROPIN.unlink(missing_ok=True)
        else:
            SSH_DROPIN.write_text(old)
        return False, (r.stderr or "sshd config invalid").strip()[-300:]
    return True, ""

def ssh_action(form, role="user"):
    if not DEMO and role != "admin":
        return {"ok": False, "error": "SSH settings are admin only"}
    action = form.get("action", [""])[0]
    if action not in ("enable", "disable", "harden"):
        return {"ok": False, "error": "unknown SSH action"}
    if DEMO:
        return {"ok": True, "message": f"SSH {action} (demo — nothing changed)", "status": ssh_status()}
    unit = _ssh_unit()
    if action == "enable" and not unit:
        r = subprocess.run(["apt-get", "install", "-y", "openssh-server"],
                           capture_output=True, text=True, timeout=300,
                           env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"})
        unit = _ssh_unit()
        if not unit:
            return {"ok": False, "error": "Could not install openssh-server: " + (r.stderr or r.stdout)[-300:]}
    if not unit:
        return {"ok": False, "error": "OpenSSH server is not installed"}
    if action == "harden":
        root_login = form.get("permit_root_login", ["prohibit-password"])[0]
        password_auth = form.get("password_authentication", ["yes"])[0]
        if root_login not in ("no", "prohibit-password", "yes"):
            return {"ok": False, "error": "invalid PermitRootLogin"}
        if password_auth not in ("yes", "no"):
            return {"ok": False, "error": "invalid PasswordAuthentication"}
        ok, err = _ssh_write_hardening(root_login, password_auth)
        if not ok:
            return {"ok": False, "error": "Hardening rejected, old config kept: " + err}
        subprocess.run(["systemctl", "restart", unit], capture_output=True, text=True, timeout=60)
        audit("ssh.harden", f"root={root_login} password={password_auth}")
        warn = " Key-only login is ON — make sure your SSH key works before closing this session." if password_auth == "no" else ""
        return {"ok": True, "message": "SSH hardening applied and sshd restarted." + warn, "status": ssh_status()}
    verb = ["enable", "--now"] if action == "enable" else ["disable", "--now"]
    r = subprocess.run(["systemctl"] + verb + [unit], capture_output=True, text=True, timeout=60)
    audit("ssh." + action, unit)
    if r.returncode != 0:
        return {"ok": False, "error": (r.stderr or "systemctl failed").strip()[-300:], "status": ssh_status()}
    msg = ("SSH is ON — connect with: ssh <user>@<this-nas> (LAN/Tailscale only; never port-forward SSH)."
           if action == "enable" else
           "SSH is OFF and will stay off at boot. Portal, shares and apps are unaffected.")
    return {"ok": True, "message": msg, "status": ssh_status()}

# ---- network printers (CUPS + driverless IPP) ----
# Rasel 26 Dec 2026: "NAS print can we discover and add network
# printers, so user can print document from file browser and
# nextcloud?" Printer *management* (fleet/network) stays for the
# future network project; the NAS side is: discover LAN printers
# (mDNS _ipp/_ipps + manual address), add them driverless
# (IPP Everywhere, no vendor driver), print from File Browser
# (⋯ / selection bar), and a KirraPrint drop folder that appears
# in KirraCloud/Nextcloud — copy a file into it and it prints to
# the default printer, then moves to Printed/ (or Failed/).
PRINT_EXTS = {"pdf", "txt", "md", "log", "jpg", "jpeg", "png", "gif",
              "bmp", "tif", "tiff", "webp", "ps", "eps"}
PRINT_OFFICE_EXTS = {"doc", "docx", "odt", "rtf", "xls", "xlsx", "ods",
                     "csv", "ppt", "pptx", "odp"}

def print_queue_dir():
    """Drop folder shared with Nextcloud (under /srv so the existing
    KirraCloud /mnt/srv mount sees it; falls back to portal dir)."""
    base = Path("/srv/KirraPrint")
    try:
        if not DEMO:
            base.mkdir(parents=True, exist_ok=True)
            (base / "Printed").mkdir(exist_ok=True)
            (base / "Failed").mkdir(exist_ok=True)
        return base
    except Exception:
        base = ROOT / "KirraPrint"
        try:
            base.mkdir(parents=True, exist_ok=True)
            (base / "Printed").mkdir(exist_ok=True)
            (base / "Failed").mkdir(exist_ok=True)
        except Exception:
            pass
        return base

def _cups(*args, timeout=30):
    return subprocess.run(list(args), capture_output=True, text=True,
                          timeout=timeout)

def printers_status():
    if DEMO:
        return {"installed": True, "running": True, "demo": True,
                "default": "Office-Printer",
                "printers": [{"name": "Office-Printer", "state": "idle",
                              "uri": "ipp://192.168.11.50/ipp/print",
                              "default": True, "accepting": True}],
                "queue_dir": "/srv/KirraPrint"}
    installed = bool(shutil.which("lpstat") and shutil.which("lpadmin"))
    printers, default = [], ""
    if installed:
        r = _cups("lpstat", "-d")
        m = re.search(r":\s*(\S+)", r.stdout or "")
        if m and "no system default" not in (r.stdout or ""):
            default = m.group(1)
        r = _cups("lpstat", "-p")
        states = {}
        for line in (r.stdout or "").splitlines():
            m = re.match(r"printer\s+(\S+)\s+(.*)", line)
            if m:
                states[m.group(1)] = m.group(2).strip()
        r = _cups("lpstat", "-v")
        for line in (r.stdout or "").splitlines():
            m = re.match(r"device for\s+(\S+):\s*(\S+)", line)
            if m:
                printers.append({"name": m.group(1), "uri": m.group(2),
                                 "state": states.get(m.group(1), ""),
                                 "default": m.group(1) == default,
                                 "accepting": "disabled" not in
                                 states.get(m.group(1), "")})
    running = False
    if installed:
        running = subprocess.run(["systemctl", "is-active", "cups"],
                                 capture_output=True, text=True,
                                 timeout=10).stdout.strip() == "active"
    return {"installed": installed, "running": running,
            "default": default, "printers": printers,
            "queue_dir": str(print_queue_dir())}

def _parse_avahi_printers(text):
    """Parse `avahi-browse -rtp _ipp._tcp` (+ _ipps) resolved lines:
    =;iface;proto;name;type;domain;host;address;port;txt"""
    found = {}
    for line in (text or "").splitlines():
        parts = line.split(";")
        if len(parts) < 9 or parts[0] != "=":
            continue
        name = parts[3].replace("\\032", " ").strip()
        host, addr, port = parts[6], parts[7], parts[8]
        txt = parts[9] if len(parts) > 9 else ""
        rp = re.search(r'"rp=([^"]*)"', txt)
        path = (rp.group(1) if rp else "ipp/print").strip("/")
        scheme = "ipps" if "_ipps" in parts[4] else "ipp"
        target = addr or host
        if not target:
            continue
        uri = f"{scheme}://{target}:{port}/{path}"
        found[uri] = {"name": name or target, "host": target,
                      "port": int(port) if port.isdigit() else 631,
                      "uri": uri}
    return sorted(found.values(), key=lambda x: x["name"].lower())

def discover_printers():
    """mDNS discovery (AirPrint/IPP printers announce _ipp._tcp).
    Honest empty result + manual-address path when nothing answers
    (different subnet/VLAN blocks mDNS — add by IP instead)."""
    if DEMO:
        return {"ok": True, "found": [
            {"name": "Office Printer", "host": "192.168.11.50",
             "port": 631, "uri": "ipp://192.168.11.50:631/ipp/print"}]}
    if not shutil.which("avahi-browse"):
        return {"ok": False, "found": [],
                "error": "Discovery needs avahi-utils (install printing "
                         "support first) — or add the printer by its "
                         "IP address below."}
    found = {}
    for svc in ("_ipp._tcp", "_ipps._tcp", "_printer._tcp"):
        try:
            r = subprocess.run(["avahi-browse", "-rtp", svc],
                               capture_output=True, text=True, timeout=20)
            for p in _parse_avahi_printers(r.stdout):
                if svc == "_printer._tcp":
                    p = {**p, "uri": f"ipp://{p['host']}:631/ipp/print"}
                found[p["uri"]] = p
        except Exception:
            pass
    return {"ok": True, "found": sorted(found.values(),
                                        key=lambda x: x["name"].lower())}

def _printer_name(raw, fallback="Printer"):
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", (raw or "").strip()).strip("-")
    return (name or fallback)[:64]

def _ensure_cups():
    if shutil.which("lpadmin") and shutil.which("lp"):
        subprocess.run(["systemctl", "enable", "--now", "cups"],
                       capture_output=True, text=True, timeout=60)
        return True, ""
    r = subprocess.run(["apt-get", "update", "-qq"],
                       capture_output=True, text=True, timeout=600)
    r = subprocess.run(["apt-get", "install", "-y", "-qq", "cups",
                        "cups-client", "avahi-utils"],
                       capture_output=True, text=True, timeout=900,
                       env={**os.environ,
                            "DEBIAN_FRONTEND": "noninteractive"})
    if not (shutil.which("lpadmin") and shutil.which("lp")):
        return False, ("Could not install CUPS printing support: "
                       + (r.stderr or r.stdout or "")[-300:])
    subprocess.run(["systemctl", "enable", "--now", "cups"],
                   capture_output=True, text=True, timeout=60)
    return True, ""

def print_file(path, printer="", copies=1, user=""):
    """Print one NAS file via CUPS. PDF/image/text go direct; office
    documents convert to PDF with LibreOffice when present, else a
    plain error (open in KirraOffice and print from there / export
    PDF first). Original file is never modified."""
    target = _safe_path(str(path))
    if target is None or not target.is_file():
        return {"ok": False, "error": "file not found"}
    ext = target.suffix.lower().lstrip(".")
    if ext not in PRINT_EXTS and ext not in PRINT_OFFICE_EXTS:
        return {"ok": False,
                "error": f".{ext or '?'} files cannot be printed — "
                         "PDF, images, text and office documents can."}
    if DEMO:
        return {"ok": True, "message": f"DEMO: {target.name} sent to "
                                       f"{printer or 'default printer'}"}
    ok, err = _ensure_cups()
    if not ok:
        return {"ok": False, "error": err}
    st = printers_status()
    if not st["printers"]:
        return {"ok": False, "error": "No printer added yet — Settings "
                                      "→ 🖨️ Printers: Discover, then Add."}
    if printer and printer not in [p["name"] for p in st["printers"]]:
        return {"ok": False, "error": f"printer {printer} not found"}
    copies = max(1, min(99, int(copies or 1)))
    send, tmpdir = target, None
    if ext in PRINT_OFFICE_EXTS:
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if not soffice:
            return {"ok": False,
                    "error": "Office documents need LibreOffice on the "
                             "NAS to convert for printing (not installed). "
                             "Open it in KirraOffice and print/export PDF "
                             "from there, then print the PDF."}
        import tempfile
        tmpdir = tempfile.mkdtemp(prefix="kirraprint-")
        r = subprocess.run([soffice, "--headless", "--convert-to", "pdf",
                            "--outdir", tmpdir, str(target)],
                           capture_output=True, text=True, timeout=300)
        pdf = Path(tmpdir) / (target.stem + ".pdf")
        if r.returncode != 0 or not pdf.exists():
            shutil.rmtree(tmpdir, ignore_errors=True)
            return {"ok": False, "error": "Could not convert document "
                                          "to PDF for printing: "
                                          + (r.stderr or "")[-200:]}
        send = pdf
    args = ["lp", "-n", str(copies), "-t", target.name]
    if printer:
        args += ["-d", printer]
    if user:
        args += ["-U", user]
    args.append(str(send))
    r = _cups(*args, timeout=120)
    if tmpdir:
        shutil.rmtree(tmpdir, ignore_errors=True)
    if r.returncode != 0:
        return {"ok": False, "error": "Print failed: "
                                      + (r.stderr or r.stdout or "")[-300:]}
    audit("print.file", f"{target} -> {printer or 'default'} x{copies}")
    return {"ok": True, "message": f"🖨️ {target.name} sent to "
                                   f"{printer or st['default'] or 'printer'}"
                                   f" ({copies} cop{'y' if copies == 1 else 'ies'})"}

def printer_action(form, role="user", user=""):
    action = form.get("action", [""])[0]
    if action == "discover":
        return discover_printers()
    if action == "print":
        return print_file(form.get("path", [""])[0],
                          form.get("printer", [""])[0].strip(),
                          form.get("copies", ["1"])[0] or 1, user=user)
    if not DEMO and role != "admin":
        return {"ok": False,
                "error": "Adding/removing printers is admin only"}
    if DEMO:
        return {"ok": True, "message": f"Printer {action} (demo — "
                                       "nothing changed)",
                "status": printers_status()}
    if action == "install":
        ok, err = _ensure_cups()
        return {"ok": ok, "error": err,
                "message": "Printing support installed (CUPS)." if ok else "",
                "status": printers_status()}
    if action == "add":
        uri = form.get("uri", [""])[0].strip()
        host = form.get("host", [""])[0].strip()
        if not uri and host:
            if not re.match(r"^[A-Za-z0-9._-]+$", host):
                return {"ok": False, "error": "invalid printer address"}
            uri = f"ipp://{host}:631/ipp/print"
        if not re.match(r"^ipps?://[A-Za-z0-9._-]+(:\d+)?/[\w./-]*$", uri):
            return {"ok": False, "error": "invalid printer URI — use "
                                          "Discover, or enter the "
                                          "printer IP/hostname"}
        ok, err = _ensure_cups()
        if not ok:
            return {"ok": False, "error": err}
        name = _printer_name(form.get("name", [""])[0],
                             _printer_name(host or "Printer"))
        # Driverless IPP Everywhere first; raw queue fallback for
        # older printers that do not speak IPP Everywhere.
        r = _cups("lpadmin", "-p", name, "-E", "-v", uri, "-m", "everywhere",
                  timeout=120)
        if r.returncode != 0:
            r = _cups("lpadmin", "-p", name, "-E", "-v", uri, timeout=120)
        if r.returncode != 0:
            return {"ok": False, "error": "Could not add printer: "
                                          + (r.stderr or r.stdout or "")[-300:]}
        _cups("cupsenable", name); _cups("cupsaccept", name)
        if not printers_status()["default"]:
            _cups("lpadmin", "-d", name)
        audit("printer.add", f"{name} {uri}")
        return {"ok": True, "message": f"🖨️ Printer {name} added.",
                "status": printers_status()}
    name = _printer_name(form.get("name", [""])[0], "")
    if not name:
        return {"ok": False, "error": "printer name required"}
    if action == "remove":
        r = _cups("lpadmin", "-x", name)
        audit("printer.remove", name)
        return {"ok": r.returncode == 0,
                "message": f"Printer {name} removed." if r.returncode == 0 else "",
                "error": (r.stderr or "")[-200:] if r.returncode else "",
                "status": printers_status()}
    if action == "default":
        r = _cups("lpadmin", "-d", name)
        audit("printer.default", name)
        return {"ok": r.returncode == 0,
                "message": f"{name} is now the default printer."
                           if r.returncode == 0 else "",
                "error": (r.stderr or "")[-200:] if r.returncode else "",
                "status": printers_status()}
    if action == "test":
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".txt",
                                         delete=False) as fh:
            fh.write("KirraNAS test page\n"
                     "===================\n"
                     f"Printer: {name}\n"
                     "If you can read this, printing from KirraNAS "
                     "(File Browser + Nextcloud KirraPrint folder) "
                     "works.\n")
            tmp = fh.name
        r = _cups("lp", "-d", name, "-t", "KirraNAS test page", tmp,
                  timeout=60)
        Path(tmp).unlink(missing_ok=True)
        audit("printer.test", name)
        return {"ok": r.returncode == 0,
                "message": f"Test page sent to {name}."
                           if r.returncode == 0 else "",
                "error": (r.stderr or r.stdout or "")[-200:]
                         if r.returncode else "",
                "status": printers_status()}
    return {"ok": False, "error": "unknown printer action"}

def print_queue_scan_once():
    """Nextcloud path: files copied into the KirraPrint folder print
    to the default printer, then move to Printed/ (Failed/ on error,
    with a .error.txt note). Returns count handled."""
    if DEMO:
        return 0
    qdir = print_queue_dir()
    handled = 0
    try:
        entries = [p for p in qdir.iterdir()
                   if p.is_file() and not p.name.startswith(".")]
    except Exception:
        return 0
    for p in sorted(entries):
        try:
            if time.time() - p.stat().st_mtime < 5:
                continue  # still uploading/copying
        except Exception:
            continue
        # _safe_path only allows FILE_ROOTS; queue may be under ROOT.
        res = print_file(str(p)) if str(p).startswith("/srv/") else \
            _print_queue_file(p)
        dest_dir = qdir / ("Printed" if res.get("ok") else "Failed")
        dest = dest_dir / p.name
        if dest.exists():
            dest = dest_dir / (p.stem + "-" +
                               time.strftime("%H%M%S") + p.suffix)
        try:
            shutil.move(str(p), str(dest))
            if not res.get("ok"):
                (dest_dir / (dest.name + ".error.txt")).write_text(
                    res.get("error", "print failed") + "\n")
        except Exception:
            pass
        handled += 1
    return handled

def _print_queue_file(p):
    """print_file for a queue file outside FILE_ROOTS (portal dir)."""
    ext = p.suffix.lower().lstrip(".")
    if ext not in PRINT_EXTS and ext not in PRINT_OFFICE_EXTS:
        return {"ok": False, "error": f".{ext} cannot be printed"}
    ok, err = _ensure_cups()
    if not ok:
        return {"ok": False, "error": err}
    if not printers_status()["printers"]:
        return {"ok": False, "error": "no printer added yet"}
    r = _cups("lp", "-t", p.name, str(p), timeout=120)
    return {"ok": r.returncode == 0,
            "error": (r.stderr or r.stdout or "")[-300:]
                     if r.returncode else ""}

def ensure_print_queue_watcher():
    if DEMO:
        return None
    def _run():
        while True:
            try:
                print_queue_scan_once()
            except Exception:
                pass
            time.sleep(15)
    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return t


def services_list():
    if DEMO:
        return [{"name": n, "state": "active", "sub": "running", "health": "green",
                 "enabled": "enabled", "pid": 1234, "desc": d}
                for n, d in [("smbd", "Samba SMB daemon"), ("docker", "Docker Engine"),
                             ("webmin", "Webmin server daemon"),
                             ("casaos-gateway", "CasaOS Gateway"),
                             ("kirranas", "KirraNAS dashboard")]]
    r = subprocess.run(["systemctl", "list-units", "--type=service", "--all",
                        "--no-pager", "--plain", "--no-legend"],
                       capture_output=True, text=True, timeout=30)
    out = []
    for line in r.stdout.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 4 and parts[0].endswith(".service"):
            out.append({"name": parts[0][:-8], "state": parts[2],
                        "sub": parts[3], "desc": parts[4] if len(parts) > 4 else "",
                        "pid": 0, "enabled": "",
                        "health": service_health(parts[2], parts[3])})
    try:
        names = [x["name"] for x in out]
        r = subprocess.run(["systemctl", "show"] + names +
                           ["-p", "Id", "-p", "MainPID", "-p", "UnitFileState"],
                           capture_output=True, text=True, timeout=60)
        by_name = {x["name"]: x for x in out}
        for block in r.stdout.split("\n\n"):
            kv = dict(x.split("=", 1) for x in block.splitlines() if "=" in x)
            unit = kv.get("Id", "")
            if unit.endswith(".service") and unit[:-8] in by_name:
                row = by_name[unit[:-8]]
                row["pid"] = int(kv.get("MainPID") or 0)
                row["enabled"] = kv.get("UnitFileState", "")
    except Exception:
        pass
    return sorted(out, key=lambda x: x["name"])

def service_action(form):
    """Start/stop/restart/enable/disable as a progress job (popup + task bar)."""
    name = form.get("name", [""])[0].strip()
    action = form.get("action", [""])[0]
    if not re.match(r"^[a-zA-Z0-9@._-]+$", name):
        return {"ok": False, "error": "invalid service name"}
    if action not in ("start", "stop", "restart", "enable", "disable"):
        return {"ok": False, "error": "unknown service action"}
    if name == "kirranas" and action in ("stop", "disable"):
        return {"ok": False, "error": "Refusing to stop/disable kirranas — "
                "that would lock you out of this portal. Use SSH/console if you really mean it."}
    verb = {"start": "Starting", "stop": "Stopping", "restart": "Restarting",
            "enable": "Enabling", "disable": "Disabling"}[action]
    job_id = secrets.token_hex(6)
    JOBS[job_id] = {"id": job_id, "kind": "service." + action, "name": name,
                    "action": action, "pct": 5, "stage": f"{verb} service {name}…",
                    "done": False, "ok": None, "message": "",
                    "log": [f"systemctl {action} {name}"],
                    "containers": [], "started": time.time(),
                    "label": f"{verb} service {name}"}
    def fail(msg, log=None):
        _job_update(job_id, pct=100, stage="Failed", done=True, ok=False,
                    message=msg, log=(log or [])[-40:],
                    containers=[_service_info(name)])
    def run():
        audit("service." + action, name)
        log = [f"systemctl {action} {name}"]
        before = _service_info(name)
        _job_update(job_id, pct=25, stage="Checking service…",
                    containers=[before],
                    log=log + [f"Before: {before['status']}, PID {before['pid'] or '—'}"])
        if DEMO:
            for pct, stage in [(60, f"{verb} service (demo)…"), (90, "Checking status…")]:
                _job_update(job_id, pct=pct, stage=stage); time.sleep(0.4)
            _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                        containers=[_service_info(name)],
                        message=f"✅ Service {name}: {action} done (demo mode).")
            return
        if before["load"] in ("not-found", "error"):
            fail(f"Service {name} not found on this machine.", log); return
        _job_update(job_id, pct=55, stage=f"{verb} service…")
        try:
            r = subprocess.run(["systemctl", action, name],
                               capture_output=True, text=True, timeout=300)
            log += [x for x in (r.stdout + r.stderr).splitlines() if x.strip()]
        except Exception as ex:
            fail(f"Could not run systemctl: {ex}", log); return
        _job_update(job_id, pct=85, stage="Checking process status…", log=list(log))
        after = _service_info(name)
        if r.returncode != 0:
            tail = []
            try:
                jr = subprocess.run(["journalctl", "-u", name, "-n", "30", "--no-pager"],
                                    capture_output=True, text=True, timeout=30)
                tail = jr.stdout.splitlines()[-30:]
            except Exception:
                pass
            fail(f"Service {name} did not {action} (systemctl exited {r.returncode}). "
                 f"Now: {after['status']}. Journal below shows why.",
                 log + ["— journal —"] + tail)
            return
        _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                    containers=[after], log=list(log),
                    message=f"✅ Service {name}: {action} done. Now {after['status']}"
                            + (f", PID {after['pid']}" if after["pid"] else "")
                            + (f", memory {after['memory']}" if after["memory"] else "") + ".")
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "job": job_id, "message": f"{verb} service {name}…"}

def cron_list():
    if DEMO:
        return [{"schedule": "0 3 * * *", "command": "/opt/kirranas/backup.sh"}]
    r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=20)
    jobs = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            parts = line.split(None, 5)
            if len(parts) == 6:
                jobs.append({"schedule": " ".join(parts[:5]), "command": parts[5]})
    return jobs

def cron_action(form):
    action = form.get("action", [""])[0]
    schedule = form.get("schedule", [""])[0].strip()
    command = form.get("command", [""])[0].strip()
    jobs = [] if DEMO else cron_list()
    if action == "add":
        if not re.match(r"^[\d\*/,-]+( [\d\*/,-]+){4}$", schedule) or not command:
            return {"ok": False, "error": "schedule like '0 3 * * *' and a command"}
        jobs.append({"schedule": schedule, "command": command})
    elif action == "delete":
        jobs = [j for j in jobs if not (j["schedule"] == schedule and j["command"] == command)]
    elif action == "run":
        if not command:
            return {"ok": False, "error": "no command"}
        audit("task.run", command)
        if DEMO:
            return {"ok": True, "message": f"DEMO simulated: {command}"}
        r = subprocess.run(["bash", "-lc", command], capture_output=True, text=True, timeout=600)
        return {"ok": r.returncode == 0,
                "message": ((r.stdout + r.stderr).strip() or f"exit {r.returncode}")[:3000]}
    else:
        return {"ok": False, "error": "unknown cron action"}
    if DEMO:
        return {"ok": True, "message": "DEMO simulated cron update"}
    text = "".join(f"{j['schedule']} {j['command']}\n" for j in jobs)
    r = subprocess.run(["crontab", "-"], input=text, capture_output=True, text=True, timeout=20)
    audit(f"cron.{action}", command)
    return {"ok": r.returncode == 0, "message": "Cron jobs updated." if r.returncode == 0 else r.stderr}

def logs_view(form):
    unit = form.get("unit", [""])[0].strip()
    search = form.get("search", [""])[0].strip()
    lines = form.get("lines", ["200"])[0].strip()
    if not lines.isdigit() or int(lines) > 2000:
        lines = "200"
    if DEMO:
        return {"ok": True, "message": "DEMO log lines…"}
    cmd = ["journalctl", "--no-pager", "-n", lines]
    if unit:
        if not re.match(r"^[a-zA-Z0-9@._-]+$", unit):
            return {"ok": False, "error": "invalid unit"}
        cmd += ["-u", unit]
    if search:
        cmd += ["-g", search]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return {"ok": True, "message": r.stdout[-12000:] or "(no log lines)"}

def docker_info():
    if NAS_ONLY:
        return {"available": False, "nas_only": True, "arch": MACHINE,
                "message": NAS_ONLY_MSG, "containers": [], "images": []}
    if DEMO or not shutil.which("docker"):
        return {"available": bool(shutil.which("docker")) and not DEMO,
                "containers": [], "images": []}
    def rows(args):
        r = subprocess.run(args, capture_output=True, text=True, timeout=60)
        return [json.loads(l) for l in r.stdout.splitlines() if l.strip().startswith("{")]
    containers = [{"name": c.get("Names"), "image": c.get("Image"),
                   "status": c.get("Status"), "ports": c.get("Ports")}
                  for c in rows(["docker", "ps", "-a", "--format", "{{json .}}"])]
    images = [{"repo": i.get("Repository"), "tag": i.get("Tag"), "size": i.get("Size")}
              for i in rows(["docker", "images", "--format", "{{json .}}"])]
    return {"available": True, "containers": containers, "images": images}

def docker_action(form):
    if NAS_ONLY: return nas_only_error()
    name = form.get("name", [""])[0].strip()
    action = form.get("action", [""])[0]
    if not re.match(r"^[a-zA-Z0-9_.-]+$", name):
        return {"ok": False, "error": "invalid container name"}
    if action == "logs":
        if DEMO:
            return {"ok": True, "message": "DEMO container logs…"}
        r = subprocess.run(["docker", "logs", "--tail", "200", name],
                           capture_output=True, text=True, timeout=60)
        return {"ok": True, "message": (r.stdout + r.stderr)[-8000:]}
    if action not in ("start", "stop", "restart", "rm"):
        return {"ok": False, "error": "unknown docker action"}
    result = _run_steps([["docker", action] + (["-f"] if action == "rm" else []) + [name]],
                        f"docker.{action}", name)
    if result.get("ok"):
        result["message"] = f"Container {name}: {action} done."
    return result

def system_action(form):
    action = form.get("action", [""])[0]
    if action == "updates-check":
        if DEMO:
            return {"ok": True, "message": "DEMO: 0 updates"}
        r = subprocess.run(["bash", "-lc",
                            "apt-get update -qq >/dev/null 2>&1; apt list --upgradable 2>/dev/null | tail -n +2 | head -50"],
                           capture_output=True, text=True, timeout=600)
        return {"ok": True, "message": r.stdout.strip() or "System is up to date."}
    if action == "updates-apply":
        return _run_steps([["bash", "-lc",
                            "DEBIAN_FRONTEND=noninteractive apt-get upgrade -y"]],
                          "system.upgrade", "")
    if action in ("reboot", "poweroff"):
        if form.get("confirm", [""])[0].strip() != action:
            return {"ok": False, "error": f"Type {action} to confirm"}
        return _run_steps([["systemctl", action]], f"system.{action}", "")
    if action == "auto-updates":
        if DEMO: return {"ok": True, "message": "DEMO: auto security updates on"}
        steps=[["apt-get","install","-y","unattended-upgrades"],
               ["bash","-lc","printf 'APT::Periodic::Update-Package-Lists \"1\";\nAPT::Periodic::Unattended-Upgrade \"1\";\n' > /etc/apt/apt.conf.d/20auto-upgrades"],
               ["systemctl","enable","--now","unattended-upgrades"]]
        return _run_steps(steps,"system.auto-updates","Automatic security updates enabled (Essential Eight patching).")
    if action == "audit-export":
        entries=config().get("audit",[])[-500:]
        lines=[f"{e.get('t')} {e.get('action')} {e.get('detail','')}" for e in entries]
        return {"ok": True, "message": "\n".join(lines) or "Audit log empty."}
    if action == "sessions":
        if DEMO:
            return {"ok": True, "message": "admin tty1"}
        r = subprocess.run(["who"], capture_output=True, text=True, timeout=20)
        r2 = subprocess.run(["last", "-n", "15"], capture_output=True, text=True, timeout=20)
        return {"ok": True, "message": "Logged in now:\n" + (r.stdout or "(none)") +
                "\nRecent logins:\n" + r2.stdout}
    if action == "firewall":
        if DEMO:
            return {"ok": True, "message": "DEMO firewall inactive"}
        r = subprocess.run(["ufw", "status", "verbose"], capture_output=True, text=True, timeout=30)
        return {"ok": True, "message": r.stdout or r.stderr or "ufw not installed"}
    return {"ok": False, "error": "unknown system action"}

# --- disk management (GParted-class + ZFS/btrfs/RAID) ---
_PART_RE = re.compile(r"^(?:sd[a-z]+\d+|hd[a-z]+\d+|vd[a-z]+\d+|xvd[a-z]+\d+|nvme\d+n\d+p\d+|mmcblk\d+p\d+)$")

def disk_detail(name):
    if DEMO:
        demo = next((d for d in detect_disks() if d["name"] == name), {})
        return {"name": name, "size": demo.get("size", "500G"), "size_bytes": demo.get("size_bytes", 500_000_000_000),
            "brand": demo.get("brand", ""), "model": demo.get("model", ""), "serial": demo.get("serial", ""),
            "firmware": demo.get("firmware", ""), "tran": demo.get("tran", ""), "rota": demo.get("rota"),
            "partitions": [
            {"name": name + "1", "size": "512M", "size_bytes": 536_870_912, "fstype": "vfat", "mountpoint": "/boot/efi", "label": "EFI", "used_bytes": 120_000_000, "free_bytes": 416_870_912},
            {"name": name + "2", "size": "120G", "size_bytes": 120_000_000_000, "fstype": "ext4", "mountpoint": "/", "label": "system", "used_bytes": 68_000_000_000, "free_bytes": 52_000_000_000},
            {"name": name + "3", "size": "200G", "size_bytes": 200_000_000_000, "fstype": "btrfs", "mountpoint": "/srv/tank", "label": "tank", "used_bytes": 45_000_000_000, "free_bytes": 155_000_000_000}],
            "smart": smart_detail(name)}
    if not _DISK_RE.match(name or ""):
        return {"ok": False, "error": "invalid disk name"}
    r = subprocess.run(["lsblk", "-J", "-b", "-o", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS,LABEL,UUID,RO,RM,TRAN",
                        "/dev/" + name], capture_output=True, text=True, timeout=20)
    try:
        dev = json.loads(r.stdout)["blockdevices"][0]
    except Exception:
        return {"ok": False, "error": f"disk /dev/{name} not found"}
    parts = []
    for child in dev.get("children") or []:
        mp = next((m for m in (child.get("mountpoints") or []) if m), "")
        used = free = None
        if mp:
            try:
                u = shutil.disk_usage(mp); used, free = u.used, u.free
            except Exception:
                pass
        parts.append({"name": child.get("name"), "size": fmt_bytes(child.get("size") or 0),
                      "size_bytes": child.get("size") or 0, "fstype": child.get("fstype") or "",
                      "label": child.get("label") or "", "uuid": child.get("uuid") or "", "mountpoint": mp,
                      "used_bytes": used, "free_bytes": free})
    sm = _smart_info(name)
    smart = smart_detail(name)
    return {"name": name, "size": fmt_bytes(dev.get("size") or 0), "size_bytes": dev.get("size") or 0,
            "brand": sm.get("brand", ""), "model": sm.get("model", ""), "serial": sm.get("serial", ""),
            "firmware": sm.get("firmware", ""), "fstype": dev.get("fstype") or "",
            "partitions": parts, "smart": smart}

def _system_disk(name):
    return any(d["name"] == name and "system disk" in (d.get("in_use") or "")
               for d in detect_disks())

def _run_steps(steps, audit_action, audit_detail):
    if DEMO:
        return {"ok": True, "message": "DEMO simulated: " + " && ".join(
            " ".join(shlex.quote(a) for a in s) for s in steps)}
    if os.geteuid() != 0:
        return {"ok": False, "error": "KirraNAS service is not running as root."}
    audit(audit_action, audit_detail)
    out = []
    for step in steps:
        try:
            r = subprocess.run(step, capture_output=True, text=True, timeout=1800)
        except FileNotFoundError:
            pkg = {"zpool": "zfsutils-linux", "zfs": "zfsutils-linux",
                   "mkfs.btrfs": "btrfs-progs", "btrfs": "btrfs-progs",
                   "sgdisk": "gdisk", "mkfs.exfat": "exfatprogs",
                   "exfatlabel": "exfatprogs", "fsck.exfat": "exfatprogs",
                   "mkfs.f2fs": "f2fs-tools", "fsck.f2fs": "f2fs-tools",
                   "fatlabel": "dosfstools", "fsck.fat": "dosfstools",
                   "mkfs.ntfs": "ntfs-3g", "ntfslabel": "ntfs-3g",
                   "ntfsfix": "ntfs-3g", "ntfsresize": "ntfs-3g",
                   "xfs_admin": "xfsprogs", "xfs_repair": "xfsprogs",
                   "xfs_growfs": "xfsprogs", "smartctl": "smartmontools",
                   "hdparm": "hdparm", "mdadm": "mdadm", "pvs": "lvm2",
                   "vgs": "lvm2", "lvs": "lvm2",
                   "cryptsetup": "cryptsetup-bin"}.get(step[0], step[0])
            return {"ok": False, "error": f"'{step[0]}' is not installed. Install '{pkg}' first."}
        out.append((r.stdout + r.stderr).strip())
        if r.returncode != 0:
            msg = ("\n".join(x for x in out if x) or
                   f"{step[0]} failed with exit code {r.returncode}")[:4000]
            return {"ok": False, "error": msg, "message": msg}
    subprocess.run(["partprobe"], capture_output=True, timeout=30)
    return {"ok": True, "message": ("\n".join(x for x in out if x) or "Done")[:2000]}

# --- storage parity: every filesystem / block layer, safe operations ---
# Capability map is the single source the UI and docs/STORAGE.md describe.
# "check" always means a read-only check; repair, shrink, secure-erase and
# other destructive/irreversible operations are deliberately not offered
# from the portal (see docs/STORAGE.md deferred list with reasons).
_FS_CAPS = {
    "zfs": ["pool", "datasets", "snapshots", "scrub", "compression", "quota", "encryption"],
    "btrfs": ["pool", "subvolumes", "snapshots", "scrub", "balance", "compression", "quota", "label", "check", "trim", "resize-grow", "defrag"],
    "ext2": ["label", "check", "resize-grow"], "ext3": ["label", "check", "resize-grow"],
    "ext4": ["label", "check", "trim", "resize-grow", "defrag", "quota"],
    "xfs": ["label", "check", "trim", "resize-grow", "defrag", "quota"],
    "ntfs": ["label", "check", "resize-grow"], "exfat": ["label", "check", "trim"],
    "vfat": ["label", "check", "trim"], "f2fs": ["label", "check", "trim"],
    "swap": ["label", "swap-on-off"], "crypto_LUKS": ["encryption", "discovery"],
    "LVM2_member": ["lvm", "discovery"], "linux_raid_member": ["raid", "discovery"],
    "zfs_member": ["pool-member"], "": ["format", "partition"],
}
_FS_TOOLS = {"zpool": "zfsutils-linux", "btrfs": "btrfs-progs",
             "mkfs.ext4": "e2fsprogs", "e2fsck": "e2fsprogs",
             "xfs_repair": "xfsprogs", "mkfs.ntfs": "ntfs-3g",
             "mkfs.exfat": "exfatprogs", "mkfs.vfat": "dosfstools",
             "mkfs.f2fs": "f2fs-tools", "smartctl": "smartmontools",
             "mdadm": "mdadm", "pvs": "lvm2", "cryptsetup": "cryptsetup-bin",
             "hdparm": "hdparm", "nvme": "nvme-cli", "sgdisk": "gdisk",
             "fstrim": "util-linux", "lsblk": "util-linux"}
_SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/usr", "/etc", "/var", "/proc",
                  "/sys", "/dev", "/run"}
_MEMBER_FSTYPES = {"btrfs", "zfs_member", "crypto_LUKS", "LVM2_member",
                   "linux_raid_member"}

def _parent_name(name):
    m = re.match(r"^(nvme\d+n\d+|mmcblk\d+)p\d+$", name or "")
    if m: return m.group(1)
    m = re.match(r"^((?:sd|hd|vd|xvd)[a-z]+)\d+$", name or "")
    return m.group(1) if m else (name or "")

def _flatten_block(devices, parent=""):
    out = []
    for d in devices or []:
        row = dict(d); row["parent"] = parent
        out.append(row)
        out += _flatten_block(d.get("children") or [], d.get("name") or parent)
    return out

def _block_rows():
    if DEMO:
        return [
            {"name": "sda", "type": "disk", "size": 500_000_000_000, "fstype": "", "label": "", "uuid": "", "mountpoints": [], "tran": "sata", "rm": False},
            {"name": "sda1", "parent": "sda", "type": "part", "size": 536_870_912, "fstype": "vfat", "label": "EFI", "uuid": "DEMO-EFI", "mountpoints": ["/boot/efi"]},
            {"name": "sda2", "parent": "sda", "type": "part", "size": 120_000_000_000, "fstype": "ext4", "label": "system", "uuid": "demo-root", "mountpoints": ["/"]},
            {"name": "sdb", "type": "disk", "size": 4_000_000_000_000, "fstype": "btrfs", "label": "tank", "uuid": "demo-tank", "mountpoints": ["/srv/tank"], "tran": "sata", "rm": False},
            {"name": "sdc", "type": "disk", "size": 4_000_000_000_000, "fstype": "btrfs", "label": "tank", "uuid": "demo-tank", "mountpoints": ["/srv/tank"], "tran": "sata", "rm": False},
            {"name": "sdd1", "parent": "sdd", "type": "part", "size": 2_000_000_000_000, "fstype": "exfat", "label": "BACKUP", "uuid": "DEMO-EXFAT", "mountpoints": []},
            {"name": "md0", "type": "raid1", "size": 1_000_000_000_000, "fstype": "xfs", "label": "archive", "uuid": "demo-xfs", "mountpoints": ["/srv/archive"]},
            {"name": "sde1", "parent": "sde", "type": "part", "size": 1_000_000_000_000, "fstype": "crypto_LUKS", "label": "", "uuid": "demo-luks", "mountpoints": []},
            {"name": "sdf1", "parent": "sdf", "type": "part", "size": 1_000_000_000_000, "fstype": "LVM2_member", "label": "", "uuid": "demo-lvm", "mountpoints": []}]
    try:
        r = subprocess.run(["lsblk", "-J", "-b", "-o",
                            "NAME,PKNAME,TYPE,SIZE,FSTYPE,LABEL,UUID,MOUNTPOINTS,RO,RM,TRAN,WWN"],
                           capture_output=True, text=True, timeout=20)
        return _flatten_block(json.loads(r.stdout).get("blockdevices") or [])
    except Exception:
        return []

def _block_info(target):
    return next((d for d in _block_rows() if d.get("name") == target), None)

def _mounts_of(info):
    return [m for m in ((info or {}).get("mountpoints") or []) if m]

def _target_problem(target, destructive=False):
    """Refusal reason for a disk/partition target, or '' when safe."""
    info = _block_info(target)
    if not DEMO and info is None:
        return f"/dev/{target} was not found — Refresh and check the disk name"
    mounts = _mounts_of(info)
    if set(mounts) & _SYSTEM_MOUNTS:
        return f"/dev/{target} holds the running system ({', '.join(mounts)}) — refusing"
    parent = _parent_name(target)
    if parent != target and _system_disk(parent) and destructive:
        return f"/dev/{target} is on the system disk /dev/{parent} — refusing"
    if destructive and mounts:
        return f"/dev/{target} is mounted at {', '.join(mounts)} — unmount it first"
    return ""

def _mountpoint_safe(mount):
    if not _MOUNT_RE.match(mount or "") or ".." in mount.split("/"):
        return False
    return mount not in _SYSTEM_MOUNTS and not mount.startswith(
        ("/proc/", "/sys/", "/dev/", "/run/", "/etc/", "/usr/"))

def _fstab_persist(uuid, mount, fstype, options):
    """Persist a KirraNAS mount in /etc/fstab by UUID (nofail, marked)."""
    if DEMO or not uuid:
        return
    try:
        path = Path("/etc/fstab")
        lines = path.read_text().splitlines() if path.exists() else []
        lines = [l for l in lines if not (l.rstrip().endswith("# kirranas-mount")
                                          and f" {mount} " in f" {l} ")]
        lines.append(f"UUID={uuid} {mount} {fstype} {options} 0 0 # kirranas-mount")
        path.write_text("\n".join(lines) + "\n")
    except Exception:
        pass

def _fstab_remove(mount):
    if DEMO:
        return
    try:
        path = Path("/etc/fstab")
        if path.exists():
            lines = [l for l in path.read_text().splitlines()
                     if not (l.rstrip().endswith("# kirranas-mount")
                             and f" {mount} " in f" {l} ")]
            path.write_text("\n".join(lines) + "\n")
    except Exception:
        pass

def _label_error(fs, label):
    limits = {"ext2": 16, "ext3": 16, "ext4": 16, "xfs": 12, "btrfs": 255,
              "ntfs": 32, "exfat": 15, "vfat": 11, "f2fs": 512, "swap": 16}
    if fs not in limits:
        return f"labelling is not supported for {fs or 'this filesystem'}"
    if not label or len(label) > limits[fs]:
        return f"label must be 1–{limits[fs]} characters for {fs}"
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _.-]*$", label):
        return "label: letters, numbers, space, - _ . only"
    return ""

def storage_overview():
    """Every filesystem/block layer KirraNAS can see, with capabilities,
    capacity/inode use, RAID/LVM/LUKS/swap discovery and warnings."""
    filesystems, warnings = [], []
    for d in _block_rows():
        if d.get("type") in ("loop", "ram", "rom"):
            continue
        fs = d.get("fstype") or ""
        mounts = _mounts_of(d)
        row = {"name": d.get("name"), "parent": d.get("parent") or _parent_name(d.get("name") or ""),
               "type": d.get("type") or "", "size_bytes": d.get("size") or 0,
               "size": fmt_bytes(d.get("size") or 0), "fstype": fs,
               "label": d.get("label") or "", "uuid": d.get("uuid") or "",
               "mountpoint": mounts[0] if mounts else "",
               "removable": bool(d.get("rm")), "readonly": bool(d.get("ro")),
               "capabilities": _FS_CAPS.get(fs, ["discovery"])}
        if mounts and not DEMO:
            try:
                u = shutil.disk_usage(mounts[0])
                row.update(used_bytes=u.used, free_bytes=u.free,
                           pct=round(u.used / u.total * 100, 1) if u.total else 0)
                st = os.statvfs(mounts[0])
                if st.f_files:
                    row["inode_pct"] = round((st.f_files - st.f_ffree) / st.f_files * 100, 1)
            except Exception:
                pass
        elif DEMO and mounts:
            row.update(used_bytes=int(row["size_bytes"] * 0.42),
                       free_bytes=int(row["size_bytes"] * 0.58), pct=42.0, inode_pct=7.0)
        if row.get("pct", 0) >= 90:
            warnings.append({"level": "critical", "text": f"{mounts[0]} is {row['pct']}% full — free space or expand the pool now"})
        elif row.get("pct", 0) >= 80:
            warnings.append({"level": "warning", "text": f"{mounts[0]} is {row['pct']}% full — plan more capacity"})
        if row.get("inode_pct", 0) >= 90:
            warnings.append({"level": "critical", "text": f"{mounts[0]} inodes are {row['inode_pct']}% used — many small files may fail to create"})
        filesystems.append(row)
    for disk in detect_disks():
        if disk.get("health") == "FAILED":
            warnings.append({"level": "critical",
                             "text": f"SMART FAILED on /dev/{disk['name']} ({disk.get('model','')}) — back up and replace this disk"})
        if (disk.get("temp_c") or 0) >= 55:
            warnings.append({"level": "warning",
                             "text": f"/dev/{disk['name']} is hot ({disk['temp_c']}°C) — check airflow"})
    raid = {"arrays": [], "mdstat": ""}
    lvm = {"pvs": [], "vgs": [], "lvs": []}
    if DEMO:
        raid = {"arrays": [{"name": "md0", "level": "raid1", "state": "clean"}], "mdstat": "md0 : active raid1 (demo)"}
        lvm = {"pvs": [{"pv_name": "/dev/sdf1", "vg_name": "vgdata"}],
               "vgs": [{"vg_name": "vgdata"}], "lvs": [{"lv_name": "media", "vg_name": "vgdata"}]}
    else:
        try:
            raid["mdstat"] = Path("/proc/mdstat").read_text()[:2000]
            raid["arrays"] = [{"name": m.group(1), "level": m.group(2)}
                              for m in re.finditer(r"^(md\d+)\s*:\s*active\s+(\w+)",
                                                   raid["mdstat"], re.M)]
        except Exception:
            pass
        for key, cmd in (("pvs", "pvs"), ("vgs", "vgs"), ("lvs", "lvs")):
            if shutil.which(cmd):
                try:
                    r = subprocess.run([cmd, "--reportformat", "json"],
                                       capture_output=True, text=True, timeout=15)
                    report = json.loads(r.stdout)["report"][0]
                    lvm[key] = report.get(key[:-1]) or report.get(key) or []
                except Exception:
                    pass
    swap = []
    if DEMO:
        swap = [{"name": "/dev/sda3", "size": "4G", "used": "0B"}]
    else:
        try:
            for line in Path("/proc/swaps").read_text().splitlines()[1:]:
                f = line.split()
                if len(f) >= 4:
                    swap.append({"name": f[0], "size": fmt_bytes(int(f[2]) * 1024),
                                 "used": fmt_bytes(int(f[3]) * 1024)})
        except Exception:
            pass
    return {"filesystems": filesystems, "warnings": warnings, "raid": raid,
            "lvm": lvm, "luks": [f for f in filesystems if f["fstype"] == "crypto_LUKS"],
            "swap": swap,
            "tools": {t: bool(DEMO or shutil.which(t)) for t in _FS_TOOLS},
            "tool_packages": _FS_TOOLS}

def smart_detail(name):
    """SMART attributes / NVMe wear / self-test state (best effort)."""
    if DEMO:
        return {"health": "PASSED", "temp_c": 34, "power_on_hours": 1234,
                "attributes": [{"name": "Reallocated_Sector_Ct", "value": 100, "raw": "0"},
                               {"name": "Current_Pending_Sector", "value": 100, "raw": "0"},
                               {"name": "UDMA_CRC_Error_Count", "value": 200, "raw": "0"}],
                "selftest": "Last short test: completed without error (demo)",
                "wear_pct": None, "media_errors": None}
    base = _smart_info(name)
    detail = {**base, "attributes": [], "selftest": "", "wear_pct": None,
              "media_errors": None}
    if not shutil.which("smartctl"):
        detail["selftest"] = "smartmontools is not installed"
        return detail
    try:
        r = subprocess.run(["smartctl", "-A", "-l", "selftest", "-j", "/dev/" + name],
                           capture_output=True, text=True, timeout=25)
        sj = json.loads(r.stdout)
        for a in (sj.get("ata_smart_attributes") or {}).get("table") or []:
            detail["attributes"].append(
                {"name": a.get("name", ""), "value": a.get("value"),
                 "raw": str((a.get("raw") or {}).get("string") or
                            (a.get("raw") or {}).get("value") or "")})
        nvme = sj.get("nvme_smart_health_information_log") or {}
        if nvme:
            detail["wear_pct"] = nvme.get("percentage_used")
            detail["media_errors"] = nvme.get("media_errors")
            detail["attributes"] += [
                {"name": "NVMe wear used", "value": nvme.get("percentage_used"), "raw": "%"},
                {"name": "NVMe media errors", "value": nvme.get("media_errors"), "raw": ""},
                {"name": "NVMe unsafe shutdowns", "value": nvme.get("unsafe_shutdowns"), "raw": ""}]
        log = sj.get("ata_smart_self_test_log") or {}
        entries = (log.get("standard") or {}).get("table") or []
        if entries:
            e = entries[0]
            detail["selftest"] = (f"Last test: {(e.get('type') or {}).get('string','')} — "
                                  f"{(e.get('status') or {}).get('string','')} "
                                  f"at {e.get('lifetime_hours','?')} power-on hours")
        status = sj.get("smart_status") or {}
        if status.get("passed") is False:
            detail["health"] = "FAILED"
    except Exception as ex:
        detail["selftest"] = f"SMART detail unavailable: {ex}"
    return detail

def disk_action(form):
    """Disk/partition/filesystem operations. Destructive actions need a
    typed confirmation and refuse system, mounted and pool-member targets.
    Check is read-only; resize is grow-only; repair/shrink/secure-erase
    are deliberately not portal operations (docs/STORAGE.md)."""
    action = form.get("action", [""])[0]
    disk = form.get("disk", [""])[0].strip().replace("/dev/", "")
    part = form.get("partition", [""])[0].strip().replace("/dev/", "")
    target = part or disk
    if disk and not _DISK_RE.match(disk):
        return {"ok": False, "error": "invalid disk name"}
    if part and not _PART_RE.match(part):
        return {"ok": False, "error": "invalid partition name"}
    if action == "rescan":
        if DEMO:
            return {"ok": True, "message": "DEMO simulated: rescan disks (partprobe + SCSI/NVMe rescan)"}
        if os.geteuid() != 0:
            return {"ok": False, "error": "KirraNAS service is not running as root."}
        audit("disk.rescan", "")
        for host in Path("/sys/class/scsi_host").glob("host*/scan"):
            try: host.write_text("- - -\n")
            except Exception: pass
        for ctl in Path("/sys/class/nvme").glob("nvme*/rescan_controller"):
            try: ctl.write_text("1\n")
            except Exception: pass
        subprocess.run(["partprobe"], capture_output=True, timeout=30)
        return {"ok": True, "message": "Disk rescan done — Refresh to see new disks/partitions."}
    if action in ("smart-test", "smart-schedule"):
        if not disk:
            return {"ok": False, "error": "choose a disk first"}
        if action == "smart-test":
            kind = form.get("kind", ["short"])[0]
            if kind not in ("short", "long", "abort"):
                return {"ok": False, "error": "SMART test must be short, long or abort"}
            flag = {"short": "-t short", "long": "-t long", "abort": "-X"}[kind].split()
            return _run_steps([["smartctl"] + flag + ["/dev/" + disk]],
                              "disk.smart.test", f"{disk} {kind}")
        when = form.get("schedule", [""])[0]
        cron = {"weekly": "0 4 * * 0", "monthly": "0 4 1 * *", "off": None}.get(when, "bad")
        if cron == "bad":
            return {"ok": False, "error": "schedule weekly/monthly/off"}
        if DEMO:
            return {"ok": True, "message": f"DEMO: SMART short test {disk} {when}"}
        kind = "short" if when == "weekly" else "long"
        r = _cron_set(f"# kirranas-smart-{disk}",
                      f"{cron} /usr/sbin/smartctl -t {kind} /dev/{disk} # kirranas-smart-{disk}" if cron else None)
        audit("disk.smart.schedule", f"{disk} {when}")
        return {"ok": r.returncode == 0,
                "message": f"SMART {kind} test schedule for /dev/{disk}: {when}" if r.returncode == 0 else r.stderr}
    if action == "standby":
        if not disk:
            return {"ok": False, "error": "choose a disk first"}
        problem = _target_problem(disk, destructive=True)
        if problem:
            return {"ok": False, "error": problem + " — spin-down is only for idle, unmounted disks"}
        return _run_steps([["hdparm", "-y", "/dev/" + disk]], "disk.standby", disk)
    if action == "partition-table":
        table = form.get("table", ["gpt"])[0].lower()
        if table not in ("gpt", "mbr"):
            return {"ok": False, "error": "partition table must be gpt or mbr"}
        if form.get("confirm", [""])[0].strip() != disk:
            return {"ok": False, "error": f"Type {disk} to confirm a new {table.upper()} partition table (erases all partitions)"}
        problem = _target_problem(disk, destructive=True)
        if problem:
            return {"ok": False, "error": problem}
        steps = [["wipefs", "-a", "/dev/" + disk]]
        steps.append(["sgdisk", "--clear", "/dev/" + disk] if table == "gpt"
                     else ["parted", "-s", "/dev/" + disk, "mklabel", "msdos"])
        return _run_steps(steps, "disk.partition-table", f"{disk} {table}")
    if action == "partition-create":
        problem = _target_problem(disk, destructive=True)
        if problem:
            return {"ok": False, "error": problem}
        try:
            size_gb = float(form.get("size_gb", ["0"])[0] or 0)
        except ValueError:
            return {"ok": False, "error": "size must be a number of GB"}
        if size_gb < 0:
            return {"ok": False, "error": "size cannot be negative"}
        end = f"+{size_gb}G" if size_gb > 0 else "0"
        label = form.get("label", [""])[0].strip()
        steps = [["sgdisk", "-n", f"0:0:{end}", "/dev/" + disk]]
        if label:
            if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,35}$", label):
                return {"ok": False, "error": "partition name: letters/numbers/space/-_. (max 36)"}
            steps = [["sgdisk", "-n", f"0:0:{end}", "-c", f"0:{label}", "/dev/" + disk]]
        return _run_steps(steps, "disk.partition.create", disk)
    if action == "partition-delete":
        if form.get("confirm", [""])[0].strip() != part:
            return {"ok": False, "error": f"Type {part} to confirm deleting this partition"}
        problem = _target_problem(part, destructive=True)
        if problem:
            return {"ok": False, "error": problem}
        num = re.search(r"(\d+)$", part)
        if not num or not disk:
            return {"ok": False, "error": "partition number/disk not found"}
        return _run_steps([["sgdisk", "-d", num.group(1), "/dev/" + disk]],
                          "disk.partition.delete", part)
    if action == "format":
        fs = form.get("fs", ["ext4"])[0].strip().lower()
        label = form.get("label", [""])[0].strip()
        if form.get("confirm", [""])[0].strip() != target:
            return {"ok": False, "error": f"Type {target} to confirm formatting (all data on it is lost)"}
        problem = _target_problem(target, destructive=True)
        if problem:
            return {"ok": False, "error": problem}
        info = _block_info(target) or {}
        if (info.get("fstype") or "") in _MEMBER_FSTYPES:
            return {"ok": False, "error": f"/dev/{target} is a {info['fstype']} member — remove it from its pool/array first, then format"}
        if label and _label_error(fs, label):
            return {"ok": False, "error": _label_error(fs, label)}
        cmds = {"ext4": ["mkfs.ext4", "-F"] + (["-L", label] if label else []),
                "ext3": ["mkfs.ext3", "-F"] + (["-L", label] if label else []),
                "ext2": ["mkfs.ext2", "-F"] + (["-L", label] if label else []),
                "btrfs": ["mkfs.btrfs", "-f"] + (["-L", label] if label else []),
                "xfs": ["mkfs.xfs", "-f"] + (["-L", label] if label else []),
                "ntfs": ["mkfs.ntfs", "-f"] + (["-L", label] if label else []),
                "exfat": ["mkfs.exfat"] + (["-L", label] if label else []),
                "vfat": ["mkfs.vfat"] + (["-n", label.upper()] if label else []),
                "f2fs": ["mkfs.f2fs", "-f"] + (["-l", label] if label else []),
                "swap": ["mkswap"] + (["-L", label] if label else [])}
        if fs not in cmds:
            return {"ok": False, "error": "filesystem must be ext4, ext3, ext2, btrfs, xfs, ntfs, exfat, vfat, f2fs or swap"}
        return _run_steps([cmds[fs] + ["/dev/" + target]], "disk.format", f"{target} {fs}")
    if action == "wipe":
        if form.get("confirm", [""])[0].strip() != disk:
            return {"ok": False, "error": f"Type {disk} to confirm wiping the whole disk"}
        problem = _target_problem(disk, destructive=True)
        if problem:
            return {"ok": False, "error": problem}
        return _run_steps([["wipefs", "-a", "/dev/" + disk],
                           ["sgdisk", "--zap-all", "/dev/" + disk]],
                          "disk.wipe", disk)
    if action in ("mount", "unmount"):
        info = _block_info(target) or {}
        fs = (info.get("fstype") or "").lower()
        mount = form.get("mountpoint", [""])[0].strip() or ("/mnt/" + target)
        if fs == "swap":
            steps = [["swapon", "/dev/" + target]] if action == "mount" else [["swapoff", "/dev/" + target]]
            result = _run_steps(steps, f"disk.swap.{action}", target)
            if result.get("ok") and action == "mount":
                _fstab_persist(info.get("uuid") or "", "none", "swap", "sw,nofail")
            return result
        if action == "mount":
            if not _mountpoint_safe(mount):
                return {"ok": False, "error": "mountpoint must be a safe absolute path like /mnt/backup or /srv/data"}
            if _mounts_of(info):
                return {"ok": False, "error": f"/dev/{target} is already mounted at {', '.join(_mounts_of(info))}"}
            if fs in ("zfs_member", "crypto_LUKS", "LVM2_member", "linux_raid_member"):
                return {"ok": False, "error": f"/dev/{target} is a {fs} member — use its pool/array manager, not a direct mount"}
            opts = []
            for opt in ("ro", "noexec", "nosuid", "nodev", "noatime"):
                if form.get(opt, [""])[0] == "1":
                    opts.append(opt)
            mount_opts = ",".join(opts + ["nofail"])
            steps = [["mkdir", "-p", mount],
                     ["mount"] + (["-o", ",".join(opts)] if opts else []) +
                     ["/dev/" + target, mount]]
            result = _run_steps(steps, "disk.mount", f"{target} {mount}")
            if result.get("ok"):
                _fstab_persist(info.get("uuid") or "", mount, fs or "auto", mount_opts)
                result["message"] = (result.get("message") or "") + \
                    f"\nMounted at {mount} and saved in /etc/fstab by UUID (returns after reboot, nofail)."
            return result
        mounts = _mounts_of(info)
        if set(mounts) & _SYSTEM_MOUNTS:
            return {"ok": False, "error": "that is a system mount — refusing to unmount"}
        result = _run_steps([["umount", "/dev/" + target]], "disk.unmount", target)
        if result.get("ok"):
            for m in mounts:
                _fstab_remove(m)
        return result
    if action == "label":
        info = _block_info(target) or {}
        fs = (info.get("fstype") or "").lower()
        label = form.get("label", [""])[0].strip()
        err = _label_error(fs, label)
        if err:
            return {"ok": False, "error": err}
        if fs in ("xfs", "ntfs", "exfat", "vfat", "swap") and _mounts_of(info):
            return {"ok": False, "error": f"unmount /dev/{target} before relabelling {fs}"}
        cmds = {"ext2": ["e2label", "/dev/" + target, label],
                "ext3": ["e2label", "/dev/" + target, label],
                "ext4": ["e2label", "/dev/" + target, label],
                "xfs": ["xfs_admin", "-L", label, "/dev/" + target],
                "btrfs": ["btrfs", "filesystem", "label", "/dev/" + target, label],
                "ntfs": ["ntfslabel", "/dev/" + target, label],
                "exfat": ["exfatlabel", "/dev/" + target, label],
                "vfat": ["fatlabel", "/dev/" + target, label.upper()],
                "f2fs": ["f2fslabel", "/dev/" + target, label],
                "swap": ["swaplabel", "-L", label, "/dev/" + target]}
        return _run_steps([cmds[fs]], "disk.label", f"{target} {label}")
    if action == "check":
        info = _block_info(target) or {}
        fs = (info.get("fstype") or form.get("fs", [""])[0]).lower()
        if _mounts_of(info):
            return {"ok": False, "error": f"unmount /dev/{target} first — filesystem checks must run offline (read-only check, no repair)"}
        cmds = {"ext2": ["e2fsck", "-n", "/dev/" + target],
                "ext3": ["e2fsck", "-n", "/dev/" + target],
                "ext4": ["e2fsck", "-n", "/dev/" + target],
                "xfs": ["xfs_repair", "-n", "/dev/" + target],
                "btrfs": ["btrfs", "check", "--readonly", "/dev/" + target],
                "ntfs": ["ntfsfix", "-n", "/dev/" + target],
                "exfat": ["fsck.exfat", "-n", "/dev/" + target],
                "vfat": ["fsck.fat", "-n", "/dev/" + target],
                "f2fs": ["fsck.f2fs", "-t", "/dev/" + target]}
        if fs == "zfs_member":
            return {"ok": False, "error": "ZFS member: use Storage → ZFS Manager → Scrub/Status for this pool"}
        if fs not in cmds:
            return {"ok": False, "error": f"read-only check is not available for {fs or 'an unformatted device'}"}
        return _run_steps([cmds[fs]], "disk.check", f"{target} {fs}")
    if action == "trim":
        info = _block_info(target) or {}
        mounts = _mounts_of(info)
        if not mounts:
            return {"ok": False, "error": "TRIM needs the filesystem mounted first"}
        return _run_steps([["fstrim", "-v", mounts[0]]], "disk.trim", target)
    if action == "defrag":
        info = _block_info(target) or {}
        fs = (info.get("fstype") or "").lower()
        mounts = _mounts_of(info)
        if not mounts:
            return {"ok": False, "error": "defrag needs the filesystem mounted first"}
        cmds = {"ext4": ["e4defrag", mounts[0]], "xfs": ["xfs_fsr", mounts[0]],
                "btrfs": ["btrfs", "filesystem", "defragment", "-r", "-czstd:3", mounts[0]]}
        if fs not in cmds:
            return {"ok": False, "error": f"defrag is not offered for {fs} (not needed or not safe online)"}
        return _run_steps([cmds[fs]], "disk.defrag", target)
    if action == "resize-grow":
        if form.get("confirm", [""])[0].strip() != target:
            return {"ok": False, "error": f"Type {target} to confirm growing the filesystem to fill its partition (grow-only, no shrink)"}
        info = _block_info(target) or {}
        fs = (info.get("fstype") or "").lower()
        mounts = _mounts_of(info)
        if fs == "btrfs" and mounts:
            cmd = ["btrfs", "filesystem", "resize", "max", mounts[0]]
        elif fs == "xfs" and mounts:
            cmd = ["xfs_growfs", mounts[0]]
        elif fs in ("ext2", "ext3", "ext4"):
            cmd = ["resize2fs", "/dev/" + target]
        elif fs == "ntfs" and not mounts:
            cmd = ["ntfsresize", "/dev/" + target]
        elif fs in ("btrfs", "xfs"):
            return {"ok": False, "error": f"mount the {fs} filesystem first, then grow it"}
        elif fs == "ntfs":
            return {"ok": False, "error": "unmount the NTFS volume first, then grow it"}
        else:
            return {"ok": False, "error": f"grow is not offered for {fs or 'this device'} from the portal"}
        return _run_steps([cmd], "disk.resize-grow", f"{target} {fs}")
    return {"ok": False, "error": "unknown disk action"}

def destroy_pool(form):
    name = form.get("pool", [""])[0].strip()
    if form.get("confirm", [""])[0].strip() != name:
        return {"ok": False, "error": f"Type pool name '{name}' to confirm destroying it"}
    pool = next((x for x in list_pools() if x.get("name") == name), None)
    if not pool:
        return {"ok": False, "error": f"unknown pool {name!r}"}
    steps = []
    if pool.get("mounted"):
        steps.append(["umount", pool["mountpoint"]])
    if pool.get("fs") == "zfs":
        steps.append(["zpool", "destroy", "-f", name])
    for d in pool.get("disks") or []:
        if _DISK_RE.match(d) or _PART_RE.match(d):
            if _target_problem(d, destructive=True) and pool.get("mounted"):
                pass  # unmount step above runs first
            steps.append(["wipefs", "-a", "/dev/" + d])
    result = _run_steps(steps, "pool.destroy", name)
    if result.get("ok") and not DEMO:
        cfg = config()
        cfg["pools"] = [x for x in cfg.get("pools", []) if x.get("name") != name]
        save_json(CONFIG_PATH, cfg)
        result["message"] = f"Pool {name} destroyed; disks wiped and free for reuse."
    return result


_ZFS_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*(/[A-Za-z0-9][A-Za-z0-9_.-]*)*$")
_ZFS_SNAP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*(/[A-Za-z0-9][A-Za-z0-9_.-]*)*@[A-Za-z0-9][A-Za-z0-9_.:-]*$")

def zfs_overview():
    """Pools health/errors + datasets/props + snapshots (clean-room, WebZFS-inspired)."""
    if DEMO:
        return {"pools":[{"name":"tank","health":"ONLINE","size":"20G","alloc":"2G","free":"18G","frag":"1%","cap":"10%","errors":"No known data errors","scan":"scrub repaired 0B"}],
                "datasets":[{"name":"tank","used":"2G","avail":"18G","refer":"100M","mountpoint":"/srv/tank","compression":"lz4","quota":"none","recordsize":"128K","atime":"off"}],
                "snapshots":[{"name":"tank@daily-2026-12-24","used":"10M","refer":"100M","creation":"2026-12-24"}]}
    pools,datasets,snapshots=[],[],[]
    try:
        r=subprocess.run(["zpool","list","-H","-o","name,health,size,alloc,free,frag,cap"],capture_output=True,text=True,timeout=15)
        for line in r.stdout.splitlines():
            f=line.split("\t")
            if len(f)>=7:
                st=subprocess.run(["zpool","status",f[0]],capture_output=True,text=True,timeout=15).stdout
                err=next((l.strip() for l in st.splitlines() if "errors:" in l),"")
                scan=next((l.strip() for l in st.splitlines() if "scan:" in l),"")
                pools.append({"name":f[0],"health":f[1],"size":f[2],"alloc":f[3],"free":f[4],"frag":f[5],"cap":f[6],"errors":err,"scan":scan})
    except Exception: pass
    try:
        r=subprocess.run(["zfs","list","-H","-o","name,used,avail,refer,mountpoint,compression,quota,recordsize,atime","-t","filesystem,volume"],capture_output=True,text=True,timeout=15)
        for line in r.stdout.splitlines():
            f=line.split("\t")
            if len(f)>=9: datasets.append(dict(zip(["name","used","avail","refer","mountpoint","compression","quota","recordsize","atime"],f)))
        r=subprocess.run(["zfs","list","-H","-t","snapshot","-o","name,used,refer,creation","-s","creation"],capture_output=True,text=True,timeout=15)
        for line in r.stdout.splitlines():
            f=line.split("\t")
            if len(f)>=4: snapshots.append(dict(zip(["name","used","refer","creation"],f)))
    except Exception: pass
    return {"pools":pools,"datasets":datasets,"snapshots":snapshots}

def zfs_action(form):
    action=form.get("action",[""])[0]; ds=form.get("dataset",[""])[0].strip(); snap=form.get("snapshot",[""])[0].strip()
    if action=="snapshot-create":
        label=form.get("label",[""])[0].strip() or time.strftime("manual-%Y%m%d-%H%M")
        if not _ZFS_NAME_RE.match(ds) or not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$",label): return {"ok":False,"error":"invalid dataset/snapshot name"}
        return _run_steps([["zfs","snapshot",f"{ds}@{label}"]],"zfs.snapshot.create",f"{ds}@{label}")
    if action in ("snapshot-destroy","snapshot-rollback","snapshot-clone"):
        if not _ZFS_SNAP_RE.match(snap): return {"ok":False,"error":"invalid snapshot name"}
        if action=="snapshot-destroy":
            if form.get("confirm",[""])[0].strip()!=snap: return {"ok":False,"error":f"Type {snap} to confirm destroying snapshot"}
            return _run_steps([["zfs","destroy",snap]],"zfs.snapshot.destroy",snap)
        if action=="snapshot-rollback":
            if form.get("confirm",[""])[0].strip()!=snap: return {"ok":False,"error":f"Type {snap} to confirm rollback (newer data/snapshots lost)"}
            return _run_steps([["zfs","rollback","-r",snap]],"zfs.snapshot.rollback",snap)
        target=form.get("target",[""])[0].strip()
        if not _ZFS_NAME_RE.match(target): return {"ok":False,"error":"invalid clone target dataset"}
        return _run_steps([["zfs","clone",snap,target]],"zfs.snapshot.clone",f"{snap} -> {target}")
    if action=="dataset-create":
        if not _ZFS_NAME_RE.match(ds) or "/" not in ds: return {"ok":False,"error":"dataset must be pool/name"}
        return _run_steps([["zfs","create",ds]],"zfs.dataset.create",ds)
    if action=="dataset-props":
        if not _ZFS_NAME_RE.match(ds): return {"ok":False,"error":"invalid dataset"}
        steps=[]
        for prop,allowed in (("compression",{"on","off","lz4","zstd","gzip","zle"}),("atime",{"on","off"}),("readonly",{"on","off"}),("sync",{"standard","always","disabled"}),("copies",{"1","2","3"}),("checksum",{"on","off","fletcher4","sha256","sha512","skein"}),("dedup",{"on","off","verify"}),("recordsize",{"4K","8K","16K","32K","64K","128K","256K","512K","1M"})):
            v=form.get(prop,[""])[0].strip().lower() if prop!="recordsize" else form.get(prop,[""])[0].strip().upper()
            if v:
                if v not in allowed: return {"ok":False,"error":f"invalid {prop}"}
                steps.append(["zfs","set",f"{prop}={v}",ds])
        for prop in ("quota","refquota","reservation","refreservation"):
            quota=form.get(prop,[""])[0].strip()
            if quota:
                if not re.match(r"^(none|[0-9]+[KMGT]?)$",quota): return {"ok":False,"error":f"{prop} like none, 500G, 2T"}
                steps.append(["zfs","set",f"{prop}={quota}",ds])
        return _run_steps(steps,"zfs.dataset.props",ds) if steps else {"ok":False,"error":"no properties given"}
    if action=="scrub-schedule":
        pool=form.get("pool",[""])[0].strip(); when=form.get("schedule",[""])[0]
        if not _POOL_NAME_RE.match(pool): return {"ok":False,"error":"invalid pool"}
        cron={"weekly":"0 3 * * 0","monthly":"0 3 1 * *","off":None}.get(when,"bad")
        if cron=="bad": return {"ok":False,"error":"schedule weekly/monthly/off"}
        if DEMO: return {"ok":True,"message":f"DEMO: scrub {pool} {when}"}
        try:
            cur=subprocess.run(["crontab","-l"],capture_output=True,text=True,timeout=10).stdout
        except Exception: cur=""
        lines=[l for l in cur.splitlines() if f"# kirranas-scrub-{pool}" not in l]
        if cron: lines.append(f"{cron} /usr/sbin/zpool scrub {pool} # kirranas-scrub-{pool}")
        r=subprocess.run(["crontab","-"],input="\n".join(lines)+"\n",capture_output=True,text=True,timeout=10)
        audit("zfs.scrub.schedule",f"{pool} {when}")
        return {"ok":r.returncode==0,"message":f"Scrub schedule for {pool}: {when}" if r.returncode==0 else r.stderr}
    if action=="snapshot-schedule":
        if not _ZFS_NAME_RE.match(ds): return {"ok":False,"error":"invalid dataset"}
        when=form.get("schedule",[""])[0]; keep=form.get("keep",[""])[0].strip()
        cron={"hourly":"0 * * * *","daily":"0 2 * * *","weekly":"0 2 * * 0","off":None}.get(when,"bad")
        if cron=="bad" or (keep and not keep.isdigit()): return {"ok":False,"error":"schedule hourly/daily/weekly/off, keep = number"}
        if DEMO: return {"ok":True,"message":f"DEMO: snapshots {ds} {when} keep {keep or 'all'}"}
        tag="# kirranas-snap-"+ds.replace("/","-")
        try: cur=subprocess.run(["crontab","-l"],capture_output=True,text=True,timeout=10).stdout
        except Exception: cur=""
        lines=[l for l in cur.splitlines() if tag not in l]
        if cron:
            cmd=f"/usr/sbin/zfs snapshot {ds}@auto-$(date +\%Y\%m\%d-\%H\%M)"
            if keep: cmd+=f"; /usr/sbin/zfs list -H -t snapshot -o name -s creation {ds} | grep '@auto-' | head -n -{keep} | xargs -r -n1 /usr/sbin/zfs destroy"
            lines.append(f"{cron} {cmd} {tag}")
        r=subprocess.run(["crontab","-"],input="\n".join(lines)+"\n",capture_output=True,text=True,timeout=10)
        audit("zfs.snapshot.schedule",f"{ds} {when} keep={keep}")
        return {"ok":r.returncode==0,"message":f"Snapshot schedule {ds}: {when}" + (f", keep {keep}" if keep else "") if r.returncode==0 else r.stderr}
    if action=="dataset-destroy":
        if not _ZFS_NAME_RE.match(ds) or "/" not in ds: return {"ok":False,"error":"dataset must be pool/name (pool itself uses Destroy pool)"}
        if form.get("confirm",[""])[0].strip()!=ds: return {"ok":False,"error":f"Type {ds} to confirm destroying this dataset and its snapshots"}
        return _run_steps([["zfs","destroy","-r",ds]],"zfs.dataset.destroy",ds)
    if action=="dataset-rename":
        target=form.get("target",[""])[0].strip()
        if not _ZFS_NAME_RE.match(ds) or not _ZFS_NAME_RE.match(target) or "/" not in target:
            return {"ok":False,"error":"rename needs dataset and new pool/name"}
        return _run_steps([["zfs","rename",ds,target]],"zfs.dataset.rename",f"{ds} -> {target}")
    if action=="zvol-create":
        size=form.get("size",[""])[0].strip()
        if not _ZFS_NAME_RE.match(ds) or "/" not in ds: return {"ok":False,"error":"zvol must be pool/name"}
        if not re.match(r"^[0-9]+[KMGT]$",size): return {"ok":False,"error":"zvol size like 100G or 2T"}
        return _run_steps([["zfs","create","-V",size,ds]],"zfs.zvol.create",f"{ds} {size}")
    if action in ("pool-props","clear-errors"):
        pool=form.get("pool",[""])[0].strip()
        if not _POOL_NAME_RE.match(pool): return {"ok":False,"error":"invalid pool"}
        if action=="clear-errors":
            if form.get("confirm",[""])[0].strip()!=pool: return {"ok":False,"error":f"Type {pool} to confirm clearing pool error counts"}
            return _run_steps([["zpool","clear",pool]],"zfs.pool.clear",pool)
        steps=[]
        for prop in ("autotrim","autoexpand"):
            v=form.get(prop,[""])[0].strip().lower()
            if v:
                if v not in ("on","off"): return {"ok":False,"error":f"{prop} must be on or off"}
                steps.append(["zpool","set",f"{prop}={v}",pool])
        return _run_steps(steps,"zfs.pool.props",pool) if steps else {"ok":False,"error":"no pool properties given"}
    return {"ok":False,"error":"unknown zfs action"}

# --- btrfs Manager: subvolumes/snapshots/props/quota/replication (parity with ZFS Manager) ---
_BTRFS_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

def _btrfs_pools():
    return [p for p in list_pools() if p.get("fs") == "btrfs" and p.get("mounted") and p.get("mountpoint")]

def _btrfs_path(path):
    """Validate path is inside a mounted btrfs pool; return (pool, rel, abspath) or None."""
    path = (path or "").strip().rstrip("/") or "/"
    if ".." in path.split("/") or not path.startswith("/"):
        return None
    for pool in _btrfs_pools():
        mp = pool["mountpoint"].rstrip("/")
        if path == mp or path.startswith(mp + "/"):
            rel = path[len(mp):].lstrip("/")
            if rel and not all(_BTRFS_NAME_RE.match(seg) or seg == ".kirra-snapshots" for seg in rel.split("/")):
                return None
            return pool, rel, mp + ("/" + rel if rel else "")
    return None

def _cmd(args, timeout=20):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except Exception as e:
        return str(e)

def btrfs_overview():
    if DEMO:
        return {"pools": [{"name": "tank", "mountpoint": "/srv/tank", "total_bytes": 20_000_000_000, "used_bytes": 2_000_000_000, "free_bytes": 18_000_000_000, "pct": 10.0, "scrub_state": "no errors found", "balance_state": "No balance running", "device_list": ["/dev/sdb", "/dev/sdc"], "usage": "Device size: 20.00GiB  Used: 2.00GiB", "scrub": "no stats available", "balance": "No balance found", "devices": "Total devices 2", "compression": "zstd:3 (mount option)", "quota": "enabled", "dedup": "compsize not installed"}],
                "subvolumes": [{"pool": "tank", "path": "/srv/tank/photos", "rel": "photos", "id": "256", "readonly": False},
                               {"pool": "tank", "path": "/srv/tank/.kirra-snapshots/photos-daily-2026-12-24", "rel": ".kirra-snapshots/photos-daily-2026-12-24", "id": "257", "readonly": True}]}
    pools, subvols = [], []
    for pool in _btrfs_pools():
        mp = pool["mountpoint"]
        opts = _cmd(["findmnt", "-no", "OPTIONS", mp])
        comp = next((o for o in opts.split(",") if o.startswith("compress")), "none set (default zstd:3 on KirraNAS pools)")
        total = used = free = None
        try:
            u = shutil.disk_usage(mp); total, used, free = u.total, u.used, u.free
        except Exception:
            pass
        scrub_txt = _cmd(["btrfs", "scrub", "status", mp])
        bal_txt = _cmd(["btrfs", "balance", "status", mp])
        dev_txt = _cmd(["btrfs", "device", "stats", mp])
        pools.append({"name": pool["name"], "mountpoint": mp,
                      "total_bytes": total, "used_bytes": used, "free_bytes": free,
                      "pct": round(used / total * 100, 1) if total and used is not None else None,
                      "scrub_state": ("errors found" if "error summary:" in scrub_txt.lower()
                                      and "no errors" not in scrub_txt.lower()
                                      else "no errors found" if "no errors" in scrub_txt.lower()
                                      else scrub_txt.splitlines()[0][:80] if scrub_txt else "not run"),
                      "balance_state": "running" if "is running" in bal_txt else "No balance running",
                      "device_list": sorted(set(re.findall(r"(/dev/[a-z0-9]+)\.", dev_txt))),
                      "usage": _cmd(["btrfs", "filesystem", "usage", "-T", mp])[:600],
                      "scrub": _cmd(["btrfs", "scrub", "status", mp])[:400],
                      "balance": _cmd(["btrfs", "balance", "status", mp])[:300],
                      "devices": _cmd(["btrfs", "device", "stats", mp])[:600],
                      "compression": comp,
                      "quota": _cmd(["btrfs", "qgroup", "show", mp])[:400] or "quota not enabled",
                      "dedup": _cmd(["compsize", mp])[:300] if shutil.which("compsize") else "install compsize for compression-ratio report; btrfs dedup is via reflink copies"})
        out = _cmd(["btrfs", "subvolume", "list", "-o", mp])
        for line in out.splitlines():
            m = re.match(r"ID (\d+) gen \d+ top level \d+ path (.+)$", line.strip())
            if m:
                rel = m.group(2)
                ro = "readonly" in _cmd(["btrfs", "property", "get", mp + "/" + rel, "ro"])
                subvols.append({"pool": pool["name"], "path": mp + "/" + rel, "rel": rel, "id": m.group(1), "readonly": ro})
    return {"pools": pools, "subvolumes": subvols}

def _cron_set(tag, line):
    try: cur = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10).stdout
    except Exception: cur = ""
    lines = [l for l in cur.splitlines() if tag not in l]
    if line: lines.append(line)
    return subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", capture_output=True, text=True, timeout=10)

def btrfs_action(form):
    action = form.get("action", [""])[0]
    target = _btrfs_path(form.get("path", [""])[0])
    # schedule actions handled below need pool/path too
    if action in ("subvolume-create",):
        if not target or not target[1] or target[1].startswith(".kirra-snapshots"):
            return {"ok": False, "error": "path must be a new subvolume inside a btrfs pool, e.g. /srv/tank/photos"}
        return _run_steps([["btrfs", "subvolume", "create", target[2]]], "btrfs.subvolume.create", target[2])
    if action in ("subvolume-delete", "snapshot-delete"):
        if not target or not target[1]:
            return {"ok": False, "error": "invalid subvolume path"}
        if form.get("confirm", [""])[0].strip() != target[2]:
            return {"ok": False, "error": f"Type {target[2]} to confirm deleting it"}
        return _run_steps([["btrfs", "subvolume", "delete", "--recursive", target[2]]], "btrfs.subvolume.delete", target[2])
    if action == "snapshot-create":
        if not target:
            return {"ok": False, "error": "path must be inside a btrfs pool"}
        label = form.get("label", [""])[0].strip() or time.strftime("manual-%Y%m%d-%H%M")
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$", label):
            return {"ok": False, "error": "invalid snapshot label"}
        base = (target[1].rsplit("/", 1)[-1] or target[0]["name"])
        dest = target[0]["mountpoint"].rstrip("/") + "/.kirra-snapshots/" + base + "-" + label
        if DEMO: return {"ok": True, "message": f"DEMO snapshot {target[2]} -> {dest}"}
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        return _run_steps([["btrfs", "subvolume", "snapshot", "-r", target[2], dest]], "btrfs.snapshot.create", dest)
    if action == "snapshot-rollback":
        snap = _btrfs_path(form.get("snapshot", [""])[0])
        if not snap or ".kirra-snapshots/" not in snap[2]:
            return {"ok": False, "error": "rollback needs a snapshot under .kirra-snapshots"}
        if form.get("confirm", [""])[0].strip() != snap[2]:
            return {"ok": False, "error": f"Type {snap[2]} to confirm rollback"}
        orig_name = snap[1].split("/")[-1].rsplit("-", 2)[0] if False else form.get("target", [""])[0].strip()
        dest = _btrfs_path(orig_name)
        if not dest or not dest[1] or dest[1].startswith(".kirra-snapshots"):
            return {"ok": False, "error": "target must be the subvolume path to restore, e.g. /srv/tank/photos"}
        if DEMO: return {"ok": True, "message": f"DEMO rollback {snap[2]} -> {dest[2]}"}
        backup = dest[2] + ".pre-rollback-" + time.strftime("%Y%m%d-%H%M")
        steps = []
        if os.path.exists(dest[2]):
            steps.append(["mv", dest[2], backup])
        steps.append(["btrfs", "subvolume", "snapshot", snap[2], dest[2]])
        r = _run_steps(steps, "btrfs.snapshot.rollback", f"{snap[2]} -> {dest[2]}")
        if r.get("ok"):
            r["message"] = f"Rolled back to {snap[2]}. Previous version kept at {backup} — delete it in Btrfs Manager when happy."
        return r
    if action == "props":
        if not target: return {"ok": False, "error": "invalid path"}
        comp = form.get("compression", [""])[0].strip().lower()
        if not re.match(r"^(zstd(:-?[0-9]|:[0-9]{1,2})?|lzo|zlib(:[0-9])?|none)$", comp):
            return {"ok": False, "error": "compression like zstd:3, zstd:15, lzo, zlib:6, none"}
        return _run_steps([["btrfs", "property", "set", target[2], "compression", comp]], "btrfs.props", f"{target[2]} {comp}")
    if action == "defrag":
        if not target: return {"ok": False, "error": "invalid path"}
        level = form.get("level", ["3"])[0].strip()
        if not re.match(r"^-?[0-9]{1,2}$", level): return {"ok": False, "error": "zstd level -15..15"}
        return _run_steps([["btrfs", "filesystem", "defragment", "-r", "-czstd:" + level, target[2]]], "btrfs.defrag", target[2])
    if action == "quota":
        if not target: return {"ok": False, "error": "invalid path"}
        limit = form.get("limit", [""])[0].strip()
        if limit == "enable":
            return _run_steps([["btrfs", "quota", "enable", target[0]["mountpoint"]]], "btrfs.quota.enable", target[0]["name"])
        if not re.match(r"^(none|[0-9]+[KMGT]?)$", limit): return {"ok": False, "error": "limit like none, 500G, 2T, or enable"}
        return _run_steps([["btrfs", "quota", "enable", target[0]["mountpoint"]],
                           ["btrfs", "qgroup", "limit", limit, target[2]]], "btrfs.quota.limit", f"{target[2]} {limit}")
    if action in ("scrub-schedule", "balance-schedule"):
        pool = next((p for p in _btrfs_pools() if p["name"] == form.get("pool", [""])[0].strip()), None)
        if not pool and not DEMO: return {"ok": False, "error": "unknown btrfs pool"}
        when = form.get("schedule", [""])[0]
        cron = {"weekly": "0 3 * * 0", "monthly": "0 3 1 * *", "off": None}.get(when, "bad")
        if cron == "bad": return {"ok": False, "error": "schedule weekly/monthly/off"}
        kind = action.split("-")[0]
        if DEMO: return {"ok": True, "message": f"DEMO: btrfs {kind} {when}"}
        mp = pool["mountpoint"]
        cmd = f"/usr/bin/btrfs scrub start {mp}" if kind == "scrub" else f"/usr/bin/btrfs balance start -dusage=50 {mp}"
        r = _cron_set(f"# kirranas-btrfs-{kind}-{pool['name']}", f"{cron} {cmd} # kirranas-btrfs-{kind}-{pool['name']}" if cron else None)
        audit(f"btrfs.{kind}.schedule", f"{pool['name']} {when}")
        return {"ok": r.returncode == 0, "message": f"Btrfs {kind} schedule {pool['name']}: {when}" if r.returncode == 0 else r.stderr}
    if action == "snapshot-schedule":
        if not target: return {"ok": False, "error": "invalid path"}
        when = form.get("schedule", [""])[0]; keep = form.get("keep", [""])[0].strip()
        cron = {"hourly": "0 * * * *", "daily": "0 2 * * *", "weekly": "0 2 * * 0", "off": None}.get(when, "bad")
        if cron == "bad" or (keep and not keep.isdigit()): return {"ok": False, "error": "schedule hourly/daily/weekly/off, keep = number"}
        if DEMO: return {"ok": True, "message": f"DEMO: btrfs snapshots {target[2]} {when}"}
        mp = target[0]["mountpoint"].rstrip("/"); base = target[1].rsplit("/", 1)[-1] or target[0]["name"]
        tag = "# kirranas-btrfs-snap-" + re.sub(r"[^A-Za-z0-9]+", "-", target[2])
        line = None
        if cron:
            cmd = (f"mkdir -p {mp}/.kirra-snapshots && /usr/bin/btrfs subvolume snapshot -r {target[2]} "
                   f"{mp}/.kirra-snapshots/{base}-auto-$(date +\\%Y\\%m\\%d-\\%H\\%M)")
            if keep:
                cmd += f"; ls -d {mp}/.kirra-snapshots/{base}-auto-* 2>/dev/null | head -n -{keep} | xargs -r -n1 /usr/bin/btrfs subvolume delete --recursive"
            line = f"{cron} {cmd} {tag}"
        r = _cron_set(tag, line)
        audit("btrfs.snapshot.schedule", f"{target[2]} {when} keep={keep}")
        return {"ok": r.returncode == 0, "message": f"Snapshot schedule {target[2]}: {when}" + (f", keep {keep}" if keep else "") if r.returncode == 0 else r.stderr}
    if action in ("device-add", "device-remove", "device-replace"):
        pool = next((p for p in _btrfs_pools() if p["name"] == form.get("pool", [""])[0].strip()), None)
        disk = form.get("disk", [""])[0].strip().replace("/dev/", "")
        if not _DISK_RE.match(disk): return {"ok": False, "error": "disk like sdd or nvme1n1"}
        if form.get("confirm", [""])[0].strip() != disk:
            return {"ok": False, "error": f"Type {disk} to confirm {action} (add formats the disk into the pool; then run Balance)"}
        if not pool and not DEMO: return {"ok": False, "error": "unknown btrfs pool"}
        mp = pool["mountpoint"] if pool else "/srv/demo"
        if action == "device-add":
            if not DEMO and _system_disk(disk): return {"ok": False, "error": "that is the system disk"}
            return _run_steps([["btrfs", "device", "add", "-f", "/dev/" + disk, mp]], "btrfs.device.add", f"{disk} -> {mp}")
        if action == "device-remove":
            return _run_steps([["btrfs", "device", "remove", "/dev/" + disk, mp]], "btrfs.device.remove", f"{disk} from {mp}")
        old = form.get("old", [""])[0].strip().replace("/dev/", "")
        if not _DISK_RE.match(old): return {"ok": False, "error": "old disk like sdc"}
        return _run_steps([["btrfs", "replace", "start", "-f", "/dev/" + old, "/dev/" + disk, mp]], "btrfs.device.replace", f"{old} -> {disk} {mp}")
    if action == "send-receive":
        snap = _btrfs_path(form.get("snapshot", [""])[0])
        dest = form.get("dest", [""])[0].strip().rstrip("/")
        if not snap or ".kirra-snapshots/" not in snap[2]:
            return {"ok": False, "error": "send needs a readonly snapshot under .kirra-snapshots"}
        if not re.match(r"^/(srv|mnt)/[A-Za-z0-9_./-]+$", dest) or ".." in dest.split("/"):
            return {"ok": False, "error": "destination must be a folder under /srv or /mnt (another pool/NAS mount)"}
        if DEMO: return {"ok": True, "message": f"DEMO send {snap[2]} -> {dest}"}
        if os.geteuid() != 0: return {"ok": False, "error": "KirraNAS service is not running as root."}
        os.makedirs(dest, exist_ok=True)
        audit("btrfs.send-receive", f"{snap[2]} -> {dest}")
        send = subprocess.Popen(["btrfs", "send", snap[2]], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        recv = subprocess.run(["btrfs", "receive", dest], stdin=send.stdout, capture_output=True, text=True, timeout=3600)
        send.wait(timeout=60)
        ok = recv.returncode == 0 and send.returncode == 0
        return {"ok": ok, "message": f"Replicated {snap[2]} -> {dest}" if ok else (recv.stderr or "send/receive failed")[:2000]}
    if action in ("balance-convert", "resize-max", "scrub-cancel", "scrub-resume",
                  "device-stats-reset"):
        pool = next((p for p in _btrfs_pools() if p["name"] == form.get("pool", [""])[0].strip()), None)
        if not pool and not DEMO:
            return {"ok": False, "error": "unknown btrfs pool"}
        mp = pool["mountpoint"] if pool else "/srv/demo"
        if action == "balance-convert":
            profile = form.get("profile", [""])[0].strip().lower()
            if profile not in ("single", "raid1", "raid10", "raid5", "raid6"):
                return {"ok": False, "error": "profile must be single, raid1, raid10, raid5 or raid6"}
            if form.get("confirm", [""])[0].strip() != form.get("pool", [""])[0].strip():
                return {"ok": False, "error": "type the pool name to confirm converting its RAID profile (balance rewrites data)"}
            return _run_steps([["btrfs", "balance", "start",
                                f"-dconvert={profile}", f"-mconvert={profile}", mp]],
                              "btrfs.balance.convert", f"{mp} {profile}")
        cmds = {"resize-max": ["btrfs", "filesystem", "resize", "max", mp],
                "scrub-cancel": ["btrfs", "scrub", "cancel", mp],
                "scrub-resume": ["btrfs", "scrub", "resume", mp],
                "device-stats-reset": ["btrfs", "device", "stats", "--reset", mp]}
        return _run_steps([cmds[action]], f"btrfs.{action}", mp)
    if action == "readonly":
        if not target or not target[1]:
            return {"ok": False, "error": "invalid subvolume path"}
        value = form.get("value", [""])[0].strip().lower()
        if value not in ("true", "false"):
            return {"ok": False, "error": "readonly value must be true or false"}
        return _run_steps([["btrfs", "property", "set", target[2], "ro", value]],
                          "btrfs.readonly", f"{target[2]} {value}")
    return {"ok": False, "error": "unknown btrfs action"}


def pool_maintenance(form):
    """Pool maintenance per filesystem: scrub/balance/status/trim."""
    name = form.get("pool", [""])[0].strip()
    action = form.get("action", [""])[0]
    pool = next((x for x in list_pools() if x.get("name") == name), None)
    if not pool:
        return {"ok": False, "error": f"unknown pool {name!r}"}
    if pool.get("fs") != "zfs" and not pool.get("mounted"):
        return {"ok": False, "error": f"Pool {name} is not mounted — mount it first, then run {action}."}
    if pool.get("fs") == "btrfs":
        cmds = {"scrub": ["btrfs", "scrub", "start", pool["mountpoint"]],
                "balance": ["btrfs", "balance", "start", pool["mountpoint"]],
                "status": ["btrfs", "filesystem", "show", pool["mountpoint"]]}
    elif pool.get("fs") == "zfs":
        cmds = {"scrub": ["zpool", "scrub", name],
                "status": ["zpool", "status", name]}
    elif pool.get("fs") in ("ext4", "ext3", "ext2", "xfs", "ntfs", "exfat", "vfat", "f2fs"):
        cmds = {"status": ["df", "-h", pool["mountpoint"]],
                "trim": ["fstrim", "-v", pool["mountpoint"]],
                "scrub": ["df", "-h", pool["mountpoint"]]}
        if action == "scrub":
            return {"ok": True, "message": f"{pool['fs']} has no online scrub — unmount and use Disk Manager → Check (read-only) for an offline check."}
    else:
        return {"ok": False, "error": "maintenance applies to btrfs/ZFS/ext4/xfs/ntfs/exfat pools"}
    if action not in cmds:
        return {"ok": False, "error": f"{action} not available for {pool.get('fs')}"}
    return _run_steps([cmds[action]], f"pool.{action}", name)

# --- background jobs with progress (pool creation, installs) ---
JOBS = {}

def _job_update(job_id, **kw):
    if job_id in JOBS:
        JOBS[job_id].update(kw)
        if kw.get("done"):
            JOBS[job_id]["finished"] = time.time()

def jobs_list(limit=30):
    """All background jobs for the bottom task/status bar, newest first."""
    out = []
    for j in sorted(JOBS.values(), key=lambda x: x.get("started", 0), reverse=True)[:limit]:
        out.append({"id": j.get("id"), "kind": j.get("kind", ""),
                    "label": j.get("label") or j.get("name") or j.get("kind", "Task"),
                    "started": j.get("started"), "finished": j.get("finished"),
                    "pct": j.get("pct", 0), "stage": j.get("stage", ""),
                    "done": bool(j.get("done")), "ok": j.get("ok"),
                    "status": ("running" if not j.get("done")
                               else "done" if j.get("ok") else "error")})
    return out

def start_pool_job(form):
    """Validate synchronously, then format in a thread reporting progress."""
    steps, cmd, err = pool_plan(form)
    if err:
        return {"ok": False, "error": err}
    name = form.get("pool", [""])[0].strip()
    if form.get("confirm", [""])[0].strip() != name:
        return {"ok": False, "error": f"Type pool name '{name}' to confirm destructive format"}
    if not DEMO:
        by_name = {d["name"]: d for d in detect_disks()}
        chosen = [d.strip() for d in form.get("disks", [""])[0].split(",") if d.strip()]
        busy = [f"/dev/{d} — {by_name[d]['in_use']}" for d in chosen
                if d in by_name and by_name[d].get("in_use")]
        if busy:
            return {"ok": False, "error": "These disks are already in use and cannot be "
                    "formatted into a new pool:\n" + "\n".join(busy) +
                    "\nUnmount the pool / choose free disks, or wipe the disk first "
                    "if you really want to reuse it."}
        if os.geteuid() != 0:
            return {"ok": False, "error": "KirraNAS service is not running as root, so it cannot create filesystems. Reinstall/update with install.sh."}
    job_id = secrets.token_hex(6)
    labels = {"mkfs.btrfs": "Formatting disks (btrfs)", "mkfs.ext4": "Formatting disk (ext4)", "mkfs.xfs": "Formatting disk (xfs)", "mkfs.ntfs": "Formatting disk (ntfs)", "mkfs.exfat": "Formatting disk (exfat)",
              "zpool": "Creating ZFS pool", "zfs": "Setting ZFS mountpoint",
              "mkdir": "Creating mount point", "mount": "Mounting pool"}
    JOBS[job_id] = {"id": job_id, "kind": "pool.create", "name": name, "pct": 0,
                    "stage": "Starting…", "done": False, "ok": None, "message": "", "log": [],
                    "started": time.time(), "label": f"Create pool {name}"}
    def run():
        audit("pool.create", cmd)
        if DEMO:
            for i, step in enumerate(steps):
                _job_update(job_id, pct=int((i + 1) / len(steps) * 100),
                            stage=labels.get(step[0], step[0]) + " (demo)")
                time.sleep(0.7)
            _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                        message="DEMO simulated, nothing formatted. Command would be:\n" + cmd)
            return
        out = []
        for i, step in enumerate(steps):
            _job_update(job_id, pct=int(i / len(steps) * 100),
                        stage=labels.get(step[0], step[0]) + "…")
            try:
                r = subprocess.run(step, capture_output=True, text=True, timeout=1800)
            except FileNotFoundError:
                pkg = _FS_TOOLS.get(step[0], step[0])
                _job_update(job_id, done=True, ok=False, stage="Failed",
                            message=f"'{step[0]}' is not installed on this system. "
                                    f"Install the '{pkg}' package (KirraNAS installer "
                                    f"includes it on fresh installs), then try again.")
                return
            out.append((r.stdout + r.stderr).strip())
            JOBS[job_id]["log"] = [x for x in out if x]
            if r.returncode != 0:
                _job_update(job_id, done=True, ok=False, stage="Failed",
                            message=("\n".join(x for x in out if x) or cmd)[:2000])
                return
        _job_update(job_id, pct=95, stage="Recording pool…")
        fs = form.get("fs", ["btrfs"])[0].strip().lower()
        raid = form.get("raid", ["single"])[0].strip().lower()
        disks = [d.strip() for d in form.get("disks", [""])[0].split(",") if d.strip()]
        mount = form.get("mountpoint", [""])[0].strip() or ("/srv/" + name)
        cfg = config(); pools = [x for x in cfg.get("pools", []) if x.get("name") != name]
        pools.append({"name": name, "fs": fs, "raid": raid, "disks": disks, "mountpoint": mount})
        cfg["pools"] = pools; save_json(CONFIG_PATH, cfg)
        if fs in ("btrfs", "ext4", "xfs", "ntfs", "exfat"):
            try:
                fstab = Path("/etc/fstab"); text = fstab.read_text() if fstab.exists() else ""
                if mount not in text:
                    with fstab.open("a") as fh:
                        fh.write(f"LABEL={name[:12] if fs=='xfs' else name[:15] if fs=='exfat' else name} {mount} {fs} " + ("compress=zstd:3,noatime,nofail" if fs=="btrfs" else "defaults,nofail") + " 0 0\n")
            except Exception:
                pass
        _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                    message=f"Pool {name} created and mounted at {mount}.")
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "job": job_id, "message": f"Creating pool {name}…"}

# --- graphical live installer (install KirraNAS from the live portal) ---
# Rasel 25 Dec: step-by-step wizard in the portal — visual disk/partition
# layout, guided whole-disk or manual sizes, summary, progress bar.
# Safety mirrors the console installer: live mode only, admin only, the
# live-medium disk is never selectable, typed ERASE <disk> required, and
# kirranas-install.sh re-checks everything before touching a disk.
_LIVE_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_LIVE_USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,31}$")
_LIVE_ESP_BYTES = 512 * 1024 * 1024
# BIOS boot (ef02) is created second, right after the ESP, and is
# mandatory -- Rasel's legacy install 26 Dec 2026 failed at 85% because
# it was created last, root MiB round-up ate its space, and the failure
# was swallowed, so GRUB had no BIOS Boot Partition to embed into.
_LIVE_BIOS_BYTES = 4 * 1024 * 1024
# GPT/alignment reserve (start alignment + backup GPT + per-partition
# alignment) kept out of the root/data sizes so the plan always fits.
_LIVE_GPT_OVERHEAD_BYTES = 8 * 1024 * 1024
_LIVE_MIN_DISK = 16 * 1000**3
_LIVE_MIN_ROOT_GB = 12

def is_live_mode():
    """True when running from the live ISO (nothing installed yet)."""
    override = os.environ.get("KIRRANAS_LIVE", "")
    if override in ("1", "0"):
        return override == "1"
    if Path("/run/live/medium").exists():
        return True
    try:
        return "boot=live" in Path("/proc/cmdline").read_text()
    except Exception:
        return False

def _parent_disk_name(dev):
    """Parent disk for a partition device name, or '' for loop/dm/ram.
    sda1->sda, nvme0n1p2->nvme0n1, mmcblk0p1->mmcblk0, sda->sda."""
    name = (dev or "").strip().split("[")[0].replace("/dev/", "")
    if not name or name.startswith(("loop", "ram", "dm-", "sr")):
        return ""
    if re.match(r"^(nvme\d+n\d+|mmcblk\d+)p\d+$", name):
        return re.sub(r"p\d+$", "", name)
    if re.match(r"^(sd|vd|xvd|hd)[a-z]+\d+$", name):
        return re.sub(r"\d+$", "", name)
    return name if _DISK_RE.match(name) else ""

def _resolve_source_disk(src, _seen=None):
    """Disk backing a mount source, following loop devices to their
    backing file. Ventoy boots the ISO as a file on a USB partition via
    a loop device, so /run/live/medium's source is /dev/loopN with no
    PKNAME — Rasel's real 32-bit NAS (25 Dec 2026) showed the Ventoy
    USB (/dev/sdf, label 'Ventoy') selectable in the wizard. Following
    the loop backing file back to its partition fixes that."""
    src = (src or "").strip().split("[")[0]
    if not src.startswith("/dev/"):
        return ""
    _seen = _seen or set()
    if src in _seen:
        return ""
    _seen.add(src)
    name = src.replace("/dev/", "")
    if name.startswith("loop"):
        backing = ""
        try:
            backing = Path(f"/sys/block/{name}/loop/backing_file").read_text().strip()
        except Exception:
            pass
        if not backing:
            try:
                r = subprocess.run(["losetup", "-n", "-O", "BACK-FILE", src],
                                   capture_output=True, text=True, timeout=10)
                backing = (r.stdout or "").strip().splitlines()[0].strip() if r.stdout.strip() else ""
            except Exception:
                backing = ""
        backing = backing.replace(" (deleted)", "")
        if backing.startswith("/"):
            try:
                r = subprocess.run(["findmnt", "-no", "SOURCE", "-T", backing],
                                   capture_output=True, text=True, timeout=10)
                return _resolve_source_disk((r.stdout or "").strip(), _seen)
            except Exception:
                return ""
        return ""
    try:
        r = subprocess.run(["lsblk", "-no", "PKNAME", src],
                           capture_output=True, text=True, timeout=10)
        pk = (r.stdout or "").strip().splitlines()[0].strip() if r.stdout.strip() else ""
        if pk:
            return pk
    except Exception:
        pass
    return _parent_disk_name(src)

def _live_medium_disks():
    """All disk names backing the live medium (usually one)."""
    disks = set()
    sources = []
    for target in ("/run/live/medium", "/lib/live/mount/medium",
                   "/run/live/rootfs", "/lib/live/mount/rootfs"):
        try:
            r = subprocess.run(["findmnt", "-no", "SOURCE", target],
                               capture_output=True, text=True, timeout=10)
            if (r.stdout or "").strip():
                sources.append(r.stdout.strip())
        except Exception:
            pass
    try:
        for line in Path("/proc/mounts").read_text().splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[1].startswith(("/run/live", "/lib/live")):
                sources.append(fields[0])
    except Exception:
        pass
    for src in sources:
        disk = _resolve_source_disk(src)
        if disk:
            disks.add(disk)
    return disks

def _live_medium_disk():
    """Disk name (e.g. sdc) backing the live medium, or '' if unknown."""
    disks = _live_medium_disks()
    return sorted(disks)[0] if disks else ""

def _live_disk_block(disk, partitions, live_disks):
    """(live_medium, selectable, reason) for one wizard disk card.
    A disk is never selectable when it backs the live medium, carries a
    Ventoy/live partition, or is a USB disk while running live (the
    install media is USB; an internal disk is the install target)."""
    name = disk.get("name") or ""
    labels = {(p.get("label") or "").strip().lower() for p in partitions or []}
    mounts = [(p.get("mountpoint") or "") for p in partitions or []]
    live_medium = (name in live_disks or bool(labels & {"ventoy", "vtoyefi"})
                   or any(m.startswith(("/run/live", "/lib/live")) for m in mounts))
    if live_medium:
        return True, False, "live install media — cannot erase"
    if (disk.get("tran") or "").strip().lower() == "usb" and (is_live_mode() or DEMO):
        return False, False, "USB disk — not selectable in the live installer"
    return False, bool(_DISK_RE.match(name)), ""

def live_install_disks():
    """Disks for the wizard: model/serial/size/transport + current partitions
    (for the visual layout), live-medium disk marked and not selectable."""
    live_disks = set(_live_medium_disks())
    _one = _live_medium_disk()
    if _one:
        live_disks.add(_one)
    if DEMO:
        out = []
        for d in detect_disks():
            det = disk_detail(d["name"])
            parts = det.get("partitions", [])
            live_medium, selectable, reason = _live_disk_block(d, parts, live_disks)
            out.append({**d, "partitions": parts,
                        "live_medium": live_medium,
                        "selectable": selectable,
                        "block_reason": reason})
        return out
    try:
        r = subprocess.run(["lsblk", "-J", "-b", "-o",
                            "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS,LABEL,MODEL,SERIAL,TRAN,ROTA,VENDOR"],
                           capture_output=True, text=True, timeout=20)
        out = []
        for d in json.loads(r.stdout).get("blockdevices", []):
            if d.get("type") != "disk":
                continue
            name = d.get("name") or ""
            parts = []
            for c in d.get("children") or []:
                parts.append({"name": c.get("name"), "size_bytes": c.get("size") or 0,
                              "size": fmt_bytes(c.get("size") or 0),
                              "fstype": c.get("fstype") or "",
                              "label": c.get("label") or "",
                              "mountpoint": next((m for m in (c.get("mountpoints") or []) if m), "")})
            entry = {"name": name, "size_bytes": d.get("size") or 0,
                     "size": fmt_bytes(d.get("size") or 0),
                     "model": (d.get("model") or "").strip(),
                     "brand": (d.get("vendor") or "").strip(),
                     "serial": d.get("serial") or "",
                     "tran": (d.get("tran") or "").strip(),
                     "rota": bool(d.get("rota")),
                     "fstype": d.get("fstype") or "", "in_use": _disk_in_use(d),
                     "partitions": parts}
            live_medium, selectable, reason = _live_disk_block(entry, parts, live_disks)
            entry.update({"live_medium": live_medium, "selectable": selectable,
                          "block_reason": reason})
            out.append(entry)
        return out
    except Exception as ex:
        return [{"name": "error", "model": str(ex), "size_bytes": 0, "partitions": [],
                 "live_medium": False, "selectable": False}]

def _live_num(form, key, default=0.0):
    try:
        return float(form.get(key, [str(default)])[0] or default)
    except (TypeError, ValueError):
        return -1.0

def live_partition_plan(disk_bytes, mode="whole", root_gb=0, data_mode="none",
                        data_gb=0, swap_gb=0):
    """Guided partition layout. Returns (segments, error). Segments carry
    size_bytes/fs/mount for the visual bar and the installer script.
    Modes: whole = ESP + root fills disk (+ optional swap at end);
    manual = ESP + root GB + optional data (rest or GB) + optional swap,
    leftover shown as unallocated."""
    if disk_bytes < _LIVE_MIN_DISK:
        return None, (f"Disk is {fmt_bytes(disk_bytes)} — KirraNAS needs at least "
                      f"{fmt_bytes(_LIVE_MIN_DISK)} for the system.")
    if mode not in ("whole", "manual"):
        return None, "Choose a partitioning option: whole disk or manual sizes."
    if swap_gb < 0 or swap_gb > 64:
        return None, "Swap size must be between 0 and 64 GB."
    swap = int(swap_gb * 1000**3)
    fixed = (_LIVE_ESP_BYTES + _LIVE_BIOS_BYTES
             + _LIVE_GPT_OVERHEAD_BYTES + swap)
    segs = [{"key": "esp", "label": "EFI System", "size_bytes": _LIVE_ESP_BYTES,
             "fs": "vfat", "mount": "/boot/efi", "color": "#4cc9f0"},
            {"key": "bios", "label": "BIOS boot", "size_bytes": _LIVE_BIOS_BYTES,
             "fs": "", "mount": "", "color": "#90be6d"}]
    if mode == "whole":
        root = disk_bytes - fixed
        if root < _LIVE_MIN_ROOT_GB * 1000**3:
            return None, "Not enough room for the KirraNAS system partition."
        segs.append({"key": "root", "label": "KirraNAS system", "size_bytes": root,
                     "fs": "ext4", "mount": "/", "color": "#7c5cff"})
    else:
        if root_gb < _LIVE_MIN_ROOT_GB:
            return None, (f"System partition must be at least {_LIVE_MIN_ROOT_GB} GB "
                          "(portal, apps and Docker images live there).")
        if data_mode not in ("none", "rest", "size"):
            return None, "Data partition: choose none, rest of disk, or a size."
        root = int(root_gb * 1000**3)
        used = fixed + root
        if used > disk_bytes:
            return None, (f"Sizes add up to more than the disk ({fmt_bytes(disk_bytes)}). "
                          "Reduce the system/swap sizes.")
        segs.append({"key": "root", "label": "KirraNAS system", "size_bytes": root,
                     "fs": "ext4", "mount": "/", "color": "#7c5cff"})
        if data_mode == "rest":
            data = disk_bytes - used
            if data < 1000**3:
                return None, "Less than 1 GB left for a data partition — reduce other sizes."
            segs.append({"key": "data", "label": "Data (pool-ready)", "size_bytes": data,
                         "fs": "ext4", "mount": "/srv/data", "color": "#2ec4b6"})
            used = disk_bytes
        elif data_mode == "size":
            if data_gb < 1:
                return None, "Data partition must be at least 1 GB."
            data = int(data_gb * 1000**3)
            if used + data > disk_bytes:
                return None, (f"Sizes add up to more than the disk ({fmt_bytes(disk_bytes)}). "
                              "Reduce the system/data/swap sizes.")
            segs.append({"key": "data", "label": "Data (pool-ready)", "size_bytes": data,
                         "fs": "ext4", "mount": "/srv/data", "color": "#2ec4b6"})
            used += data
        if used < disk_bytes:
            segs.append({"key": "free", "label": "Unallocated", "size_bytes": disk_bytes - used,
                         "fs": "", "mount": "", "color": ""})
    if swap:
        segs.append({"key": "swap", "label": "Swap", "size_bytes": swap,
                     "fs": "swap", "mount": "", "color": "#f9844a"})
    for s in segs:
        s["size"] = fmt_bytes(s["size_bytes"])
        s["pct"] = round(s["size_bytes"] / disk_bytes * 100, 2) if disk_bytes else 0
    return segs, ""

def live_install_plan(form, require_password=False):
    """Validate wizard input server-side. Returns (plan, error)."""
    name = form.get("disk", [""])[0].strip().replace("/dev/", "")
    if not _DISK_RE.match(name or ""):
        return None, "Choose a disk to install KirraNAS on."
    disk = next((d for d in live_install_disks() if d.get("name") == name), None)
    if not disk:
        return None, f"Disk /dev/{name} not found — refresh the disk list."
    if disk.get("live_medium"):
        return None, f"/dev/{name} holds the live install media and cannot be erased."
    if not disk.get("selectable", True):
        return None, (f"/dev/{name} cannot be chosen: "
                      f"{disk.get('block_reason') or 'not selectable'}. "
                      "Choose an internal disk.")
    mode = form.get("mode", ["whole"])[0].strip() or "whole"
    root_gb = _live_num(form, "root_gb", 0)
    data_gb = _live_num(form, "data_gb", 0)
    swap_gb = _live_num(form, "swap_gb", 0)
    if min(root_gb, data_gb, swap_gb) < 0:
        return None, "Partition sizes must be numbers (GB)."
    segs, err = live_partition_plan(disk.get("size_bytes") or 0, mode, root_gb,
                                    form.get("data_mode", ["none"])[0].strip() or "none",
                                    data_gb, swap_gb)
    if err:
        return None, err
    bootloader = form.get("bootloader", ["both"])[0].strip().lower() or "both"
    if bootloader not in ("both", "bios", "uefi"):
        return None, "Bootloader: choose both, bios (legacy only) or uefi."
    hostname = (form.get("hostname", ["kirranas"])[0].strip().lower() or "kirranas")
    if not _LIVE_HOST_RE.match(hostname):
        return None, "Hostname: lowercase letters, numbers and hyphens only."
    # Canonical admin (Rasel 28 Dec): typed case is accepted, the host
    # account is created lowercase; login then works in any case.
    admin = (form.get("admin_user", ["admin"])[0].strip() or "admin").casefold()
    if not _LIVE_USER_RE.match(admin) or admin in ("root", "user", "live"):
        return None, "Admin username: letters/numbers/underscore, not root/user/live."
    plan = {"disk": name, "device": "/dev/" + name, "model": disk.get("model", ""),
            "serial": disk.get("serial", ""), "size_bytes": disk.get("size_bytes") or 0,
            "size": disk.get("size", ""), "tran": disk.get("tran", ""),
            "mode": mode, "segments": segs, "hostname": hostname, "admin_user": admin,
            "root_gb": root_gb, "data_mode": form.get("data_mode", ["none"])[0].strip() or "none",
            "data_gb": data_gb, "swap_gb": swap_gb, "bootloader": bootloader,
            "confirm_text": f"ERASE /dev/{name}"}
    if require_password:
        pw = form.get("password", [""])[0]
        if len(pw) < 8:
            return None, "Admin password must be at least 8 characters."
        if pw != form.get("password2", [""])[0]:
            return None, "Admin passwords do not match."
        if form.get("confirm", [""])[0].strip() != plan["confirm_text"]:
            return None, f"Type exactly: {plan['confirm_text']}  to confirm erasing this disk."
        plan["_password"] = pw
    return plan, ""

def _live_install_running():
    return next((j for j in JOBS.values()
                 if j.get("kind") == "live.install" and not j.get("done")), None)

def live_install_status(role="user"):
    job = _live_install_running() or next(
        (j for j in sorted(JOBS.values(), key=lambda x: x.get("started", 0), reverse=True)
         if j.get("kind") == "live.install"), None)
    return {"ok": True, "live": is_live_mode(), "demo": DEMO,
            "can_install": bool(is_live_mode() and (DEMO or role == "admin")),
            "disks": live_install_disks() if is_live_mode() or DEMO else [],
            "job": job}

def start_live_install(form, role="user"):
    if not DEMO and role != "admin":
        return {"ok": False, "error": "admin only"}
    if not is_live_mode() and not DEMO:
        return {"ok": False, "error": "This KirraNAS is already installed — "
                "the installer only runs from the live ISO."}
    if _live_install_running():
        return {"ok": False, "error": "An install is already running — watch its progress window."}
    plan, err = live_install_plan(form, require_password=True)
    if err:
        return {"ok": False, "error": err}
    if not DEMO and os.geteuid() != 0:
        return {"ok": False, "error": "KirraNAS service is not running as root, so it cannot install to disk."}
    password = plan.pop("_password")
    job_id = secrets.token_hex(6)
    JOBS[job_id] = {"id": job_id, "kind": "live.install", "name": plan["device"],
                    "label": f"Install KirraNAS to {plan['device']}", "pct": 0,
                    "stage": "Starting installer…", "done": False, "ok": None,
                    "message": "", "log": [], "started": time.time(), "plan": plan}
    audit("live.install.start", f"{plan['device']} mode={plan['mode']} host={plan['hostname']}")
    def run():
        if DEMO:
            for pct, stage in ((10, "Partitioning disk (demo)"), (35, "Formatting (demo)"),
                               (60, "Copying KirraNAS system (demo)"),
                               (85, "Installing bootloader (demo)"), (100, "Done")):
                _job_update(job_id, pct=pct, stage=stage)
                JOBS[job_id]["log"].append(f"{stage} — simulated, nothing erased.")
                time.sleep(0.6)
            _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                        message="DEMO simulated install — nothing was erased. "
                                "On the live ISO this installs KirraNAS to "
                                f"{plan['device']}; then remove the install media and reboot.")
            return
        script = os.environ.get("KIRRANAS_INSTALL_SCRIPT") or "/usr/local/sbin/kirranas-install"
        if not Path(script).exists():
            script = str(ROOT / "scripts" / "kirranas-install.sh")
        seg = {s["key"]: s["size_bytes"] for s in plan["segments"]}
        env = {**os.environ, "KIRRANAS_INSTALL_NONINTERACTIVE": "1",
               "KIRRANAS_DISK": plan["device"], "KIRRANAS_HOSTNAME": plan["hostname"],
               "KIRRANAS_ADMIN_USER": plan["admin_user"],
               "KIRRANAS_CONFIRM": plan["confirm_text"],
               "KIRRANAS_ROOT_BYTES": str(seg.get("root", 0)),
               "KIRRANAS_DATA_BYTES": str(seg.get("data", 0)),
               "KIRRANAS_SWAP_BYTES": str(seg.get("swap", 0)),
               "KIRRANAS_BOOTLOADER": plan.get("bootloader", "both")}
        try:
            proc = subprocess.Popen(["bash", script], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, env=env)
            proc.stdin.write(password + "\n"); proc.stdin.close()
            for line in proc.stdout:
                line = line.rstrip("\n")
                if line.startswith("PROGRESS "):
                    bits = line.split(" ", 2)
                    try:
                        _job_update(job_id, pct=max(0, min(100, int(bits[1]))),
                                    stage=bits[2] if len(bits) > 2 else "Installing…")
                    except ValueError:
                        pass
                elif line.strip():
                    JOBS[job_id]["log"].append(line)
                    JOBS[job_id]["log"] = JOBS[job_id]["log"][-200:]
            rc = proc.wait()
        except Exception as ex:
            _job_update(job_id, done=True, ok=False, stage="Failed",
                        message=f"Installer could not start: {ex}")
            return
        if rc == 0:
            audit("live.install.done", plan["device"])
            _job_update(job_id, pct=100, stage="Done", done=True, ok=True,
                        message=f"KirraNAS installed to {plan['device']} "
                                f"({plan['model']} {plan['size']}). Remove the install "
                                "media, then reboot. After reboot the portal is at "
                                "https://<this-machine-ip>:8768 — sign in with the "
                                f"admin account '{plan['admin_user']}' you just created.")
        else:
            audit("live.install.failed", f"{plan['device']} rc={rc}")
            _job_update(job_id, done=True, ok=False, stage="Failed",
                        message="Installer failed — see the log above. Nothing was "
                                "changed beyond the steps shown; fix the cause and retry, "
                                "or use the console installer: sudo kirranas-install")
    threading.Thread(target=run, daemon=True).start()
    return {"ok": True, "job": job_id,
            "message": f"Installing KirraNAS to {plan['device']} — progress in the window and task bar."}

def live_install_action(form, role="user"):
    action = form.get("action", [""])[0].strip()
    if action == "plan":
        if not DEMO and role != "admin":
            return {"ok": False, "error": "admin only"}
        plan, err = live_install_plan(form)
        return {"ok": False, "error": err} if err else {"ok": True, "plan": plan}
    if action == "start":
        return start_live_install(form, role)
    if action == "reboot":
        if not DEMO and role != "admin":
            return {"ok": False, "error": "admin only"}
        if not is_live_mode() and not DEMO:
            return {"ok": False, "error": "Reboot from the installer only works in live mode."}
        if form.get("confirm", [""])[0].strip() != "reboot":
            return {"ok": False, "error": "Type reboot to confirm"}
        if DEMO:
            return {"ok": True, "message": "DEMO: would reboot now (remove install media first)."}
        audit("live.install.reboot", "")
        return _run_steps([["systemctl", "reboot"]], "live.install.reboot", "")
    return {"ok": False, "error": "unknown live-install action"}

# --- file manager ---
FILE_ROOTS = ["/srv", "/mnt", "/home"]

def _safe_path(raw):
    path = Path(raw or "/srv").resolve()
    if DEMO:
        return path
    if not any(str(path) == root or str(path).startswith(root + "/") for root in FILE_ROOTS):
        return None
    return path

def safe_relpath(raw):
    """Relative upload path (folder structure) — reject traversal/absolute."""
    raw = (raw or "").replace("\\", "/").strip()
    if not raw or "\x00" in raw or raw.startswith("/"):
        return None
    parts = [x for x in raw.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts) or len(parts) > 32:
        return None
    return Path(*parts)

THUMB_IMAGE_EXTS = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "avif",
                    "heic", "heif", "tif", "tiff"}
THUMB_VIDEO_EXTS = {"mp4", "webm", "mov", "mkv", "avi", "m4v"}

def file_thumbnail(raw):
    """Small cached JPEG thumbnail for a File Manager photo/video card
    (Rasel 26 Dec: thumbnail on file browser is missing — cards showed
    only an emoji icon). ffmpeg (installed by install.sh) scales photos
    and grabs a ~1s poster frame for videos; cache keyed by
    path+mtime+size so changed files re-thumb. Without ffmpeg a
    browser-viewable photo falls back to the original (still a
    thumbnail on the card); originals are never modified.
    Returns (bytes, content_type) or None."""
    target = _safe_path(raw)
    if target is None or not target.is_file():
        return None
    ext = target.suffix.lower().lstrip(".")
    if ext not in THUMB_IMAGE_EXTS | THUMB_VIDEO_EXTS:
        return None
    try:
        st = target.stat()
    except OSError:
        return None
    key = hashlib.sha256(
        f"{target}|{st.st_mtime_ns}|{st.st_size}|320".encode()).hexdigest()
    cache = ROOT / "thumbs" / f"{key}.jpg"
    try:
        if cache.is_file() and cache.stat().st_size:
            return cache.read_bytes(), "image/jpeg"
    except OSError:
        pass
    body = None
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        seeks = ["1", "0"] if ext in THUMB_VIDEO_EXTS else [None]
        for seek in seeks:
            cmd = [ffmpeg, "-hide_banner", "-loglevel", "error"]
            if seek is not None:
                cmd += ["-ss", seek]
            cmd += ["-i", str(target), "-frames:v", "1",
                    "-vf", "scale='min(320,iw)':-2",
                    "-f", "image2pipe", "-vcodec", "mjpeg", "-"]
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=25)
            except (OSError, subprocess.TimeoutExpired):
                break
            if r.returncode == 0 and r.stdout[:2] == b"\xff\xd8":
                body = r.stdout
                break
    if body is None:
        # No ffmpeg / undecodable: browser-viewable photos still show
        if ext in ("jpg", "jpeg", "png", "gif", "webp", "bmp", "avif") \
                and st.st_size <= 16_000_000:
            import mimetypes as _mt
            try:
                return target.read_bytes(), \
                    _mt.guess_type(target.name)[0] or "image/jpeg"
            except OSError:
                return None
        return None
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(f".tmp{os.getpid()}")
        tmp.write_bytes(body)
        tmp.replace(cache)
        # keep the cache bounded: drop oldest beyond ~2000 thumbs
        thumbs = sorted(cache.parent.glob("*.jpg"),
                        key=lambda p: p.stat().st_mtime)
        for old in thumbs[:-2000]:
            old.unlink(missing_ok=True)
    except OSError:
        pass
    return body, "image/jpeg"

def list_files(raw):
    if DEMO:
        return {"path": raw or "/srv", "entries": [
            {"name": "tank", "dir": True, "size": None, "mtime": ""},
            {"name": "photos", "dir": True, "size": None, "mtime": ""},
            {"name": "readme.txt", "dir": False, "size": 1234, "mtime": "2026-12-23 21:00"}]}
    path = _safe_path(raw)
    if path is None:
        return {"ok": False, "error": "Path is outside the file manager roots (/srv, /mnt, /home)"}
    if not path.is_dir():
        return {"ok": False, "error": f"Not a folder: {path}"}
    entries = []
    for child in sorted(path.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower())):
        try:
            st = child.stat()
            entries.append({"name": child.name, "dir": child.is_dir(),
                            "size": None if child.is_dir() else st.st_size,
                            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})
        except OSError:
            entries.append({"name": child.name, "dir": False, "size": None, "mtime": ""})
    parent = str(path.parent) if _safe_path(str(path.parent)) else None
    return {"path": str(path), "parent": parent, "entries": entries}

# --- File Manager compress / extract (Rasel, 26 Dec 2026) ---
# Stdlib zipfile/tarfile only, so it works on 32-bit NAS-only too.
# Compress: selected files/folders -> .zip (or .tar.gz) beside the
# selection, never overwriting (auto-unique "name (2).zip"), originals
# untouched, symlinks skipped (never followed). Extract: .zip / .tar /
# .tar.gz / .tgz, preflighted before anything is written — absolute
# paths, ".." traversal (zip-slip) and link entries refuse the whole
# archive; "Extract here" refuses if anything would be overwritten,
# "Extract to folder" uses a new folder named after the archive
# (unique if taken). A failure mid-extract rolls back what was made.
ARCHIVE_UNSUPPORTED = (".7z", ".rar", ".tar.bz2", ".tar.xz", ".tbz2",
                       ".txz", ".bz2", ".xz", ".zst", ".gz", ".iso")
MAX_ARCHIVE_ENTRIES = 100000

def _archive_kind(name):
    low = (name or "").lower()
    if low.endswith(".zip"):
        return "zip"
    if low.endswith((".tar.gz", ".tgz")):
        return "targz"
    if low.endswith(".tar"):
        return "tar"
    if low.endswith(ARCHIVE_UNSUPPORTED):
        return "unsupported"
    return None

def _archive_stem(name):
    low = name.lower()
    for ext in (".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tbz2",
                ".txz", ".zip", ".tar", ".7z", ".rar", ".bz2", ".xz",
                ".zst", ".gz", ".iso"):
        if low.endswith(ext) and len(name) > len(ext):
            return name[:-len(ext)]
    return Path(name).stem or name

def _unique_path(parent, stem, suffix):
    cand = parent / f"{stem}{suffix}"
    n = 2
    while cand.exists() or cand.is_symlink():
        cand = parent / f"{stem} ({n}){suffix}"
        n += 1
    return cand

def _clean_archive_name(raw):
    name = (raw or "").strip()
    # user may type the extension too — strip it, we add the real one
    if _archive_kind(name):
        name = _archive_stem(name).strip()
    if (not name or name in (".", "..") or "/" in name or "\\" in name
            or "\x00" in name or len(name) > 180):
        return None
    return name

def compress_files(raw_paths, raw_name="", fmt="zip"):
    """Compress selected files/folders into an archive beside them."""
    fmt = {"zip": "zip", "targz": "targz", "tar.gz": "targz",
           "tgz": "targz"}.get((fmt or "zip").strip().lower())
    if not fmt:
        return {"ok": False, "error": "Choose ZIP or TAR.GZ for the archive."}
    if not raw_paths:
        return {"ok": False, "error": "Select at least one file or folder to compress."}
    items, seen = [], set()
    for raw in raw_paths:
        p = _safe_path(raw)
        if p is None:
            return {"ok": False, "error": "Path is outside the file manager roots (/srv, /mnt, /home)"}
        if str(p) in FILE_ROOTS or _safe_path(str(p.parent)) is None:
            return {"ok": False, "error": f"Cannot compress {p} itself — open it and select items inside."}
        if not (p.exists() or p.is_symlink()):
            return {"ok": False, "error": f"Not found: {p.name}"}
        if str(p) not in seen:
            seen.add(str(p)); items.append(p)
    dest = items[0].parent
    if any(p.parent != dest for p in items):
        return {"ok": False, "error": "Select items from one folder to compress them together."}
    if not dest.is_dir():
        return {"ok": False, "error": f"Not a folder: {dest}"}
    if raw_name and raw_name.strip():
        stem = _clean_archive_name(raw_name)
        if stem is None:
            return {"ok": False, "error": "Archive name cannot contain / or \\ and cannot be empty."}
    elif len(items) == 1:
        stem = _archive_stem(items[0].name) if items[0].is_file() else items[0].name
    else:
        stem = dest.name if str(dest) not in FILE_ROOTS else "Archive"
    suffix = ".zip" if fmt == "zip" else ".tar.gz"
    # walk the selection (never follow symlinks)
    entries, skipped = [], 0  # (fs path, archive name, is_dir)
    for item in items:
        if item.is_symlink() or not (item.is_dir() or item.is_file()):
            skipped += 1
            continue
        if item.is_file():
            entries.append((item, item.name, False))
            continue
        entries.append((item, item.name, True))
        for dirpath, dirnames, filenames in os.walk(item):
            dirnames.sort(); filenames.sort()
            keep = []
            for d in dirnames:
                full = Path(dirpath) / d
                if full.is_symlink():
                    skipped += 1
                else:
                    keep.append(d)
                    entries.append((full, str(full.relative_to(dest)), True))
            dirnames[:] = keep
            for f in filenames:
                full = Path(dirpath) / f
                if full.is_symlink() or not full.is_file():
                    skipped += 1
                else:
                    entries.append((full, str(full.relative_to(dest)), False))
    if not entries:
        return {"ok": False, "error": "Nothing to compress — symlinks and special files are skipped."}
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        return {"ok": False, "error": f"Too many items ({len(entries):,}) — compress a smaller selection."}
    files = sum(1 for _p, _a, d in entries if not d)
    tmp = None
    try:
        fd, tmp_name = tempfile.mkstemp(dir=str(dest),
                                        prefix=".kirra-compress-", suffix=".tmp")
        os.close(fd); tmp = Path(tmp_name)
        if fmt == "zip":
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED,
                                 allowZip64=True) as zf:
                for full, arc, is_dir in entries:
                    if is_dir:
                        zf.writestr(arc.rstrip("/") + "/", "")
                    else:
                        zf.write(full, arc)
        else:
            with tarfile.open(tmp, "w:gz") as tf:
                for full, arc, is_dir in entries:
                    tf.add(full, arcname=arc, recursive=False)
        # publish without ever overwriting: hard-link claims the name
        # atomically; filesystems without hard links fall back to a
        # checked rename.
        final = _unique_path(dest, stem, suffix)
        for _try in range(1000):
            try:
                os.link(tmp, final)
                break
            except FileExistsError:
                final = _unique_path(dest, stem, suffix)
            except OSError:
                if final.exists() or final.is_symlink():
                    final = _unique_path(dest, stem, suffix)
                    continue
                tmp.replace(final); tmp = None
                break
        else:
            return {"ok": False, "error": "Could not find a free archive name."}
        if tmp is not None:
            tmp.unlink(missing_ok=True); tmp = None
        size = final.stat().st_size
    except OSError as ex:
        return {"ok": False, "error": f"Compress failed: {ex}"}
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    note = f" ({skipped} symlink/special item(s) skipped)" if skipped else ""
    return {"ok": True, "archive": str(final), "name": final.name,
            "size": size, "files": files, "skipped": skipped,
            "message": f"🗜️ Created {final.name} — {files} file(s), "
                       f"{size:,} bytes{note}. Originals untouched."}

def _safe_member(name):
    """Archive member name -> safe relative Path, or None if it would
    escape the destination (absolute, drive, .., empty, NUL)."""
    raw = (name or "").replace("\\", "/")
    if not raw or "\x00" in raw or raw.startswith("/") \
            or re.match(r"^[A-Za-z]:", raw):
        return None
    parts = [x for x in raw.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts) or len(parts) > 64:
        return None
    return Path(*parts)

def extract_archive(raw_path, mode="folder"):
    """Safely extract a .zip/.tar/.tar.gz/.tgz beside the archive.
    mode 'folder': new folder named after the archive (unique).
    mode 'here': into the archive's folder, refusing any overwrite."""
    archive = _safe_path(raw_path)
    if archive is None:
        return {"ok": False, "error": "Path is outside the file manager roots (/srv, /mnt, /home)"}
    if not archive.is_file():
        return {"ok": False, "error": f"Not a file: {archive.name}"}
    kind = _archive_kind(archive.name)
    if kind == "unsupported" or kind is None:
        ext = "".join(archive.suffixes[-2:]) if archive.suffixes else "(no extension)"
        return {"ok": False, "error": f"{ext} archives are not supported yet — "
                "KirraNAS can extract .zip, .tar, .tar.gz and .tgz. "
                "Convert it to ZIP on a computer, then extract here."}
    mode = "here" if (mode or "").strip().lower() == "here" else "folder"
    parent = archive.parent
    # --- preflight: list every member before writing anything ---
    members = []  # (relative Path, is_dir, size, mtime, opener key)
    try:
        if kind == "zip":
            with zipfile.ZipFile(archive) as zf:
                infos = zf.infolist()
                if len(infos) > MAX_ARCHIVE_ENTRIES:
                    return {"ok": False, "error": f"Archive has too many items ({len(infos):,})."}
                for info in infos:
                    rel = _safe_member(info.filename)
                    if rel is None:
                        return {"ok": False, "error": f"Unsafe path in archive: {info.filename!r} — extraction refused, nothing written."}
                    unix_mode = (info.external_attr >> 16) & 0xFFFF
                    if stat.S_ISLNK(unix_mode):
                        return {"ok": False, "error": f"Archive contains a link ({info.filename}) — extraction refused, nothing written."}
                    is_dir = info.is_dir()
                    mtime = time.mktime(info.date_time + (0, 0, -1)) \
                        if info.date_time[0] >= 1980 else None
                    members.append((rel, is_dir, 0 if is_dir else info.file_size,
                                    mtime, info.filename))
        else:
            with tarfile.open(archive, "r:*") as tf:
                for m in tf:
                    if len(members) > MAX_ARCHIVE_ENTRIES:
                        return {"ok": False, "error": "Archive has too many items."}
                    rel = _safe_member(m.name)
                    if rel is None:
                        return {"ok": False, "error": f"Unsafe path in archive: {m.name!r} — extraction refused, nothing written."}
                    if m.issym() or m.islnk():
                        return {"ok": False, "error": f"Archive contains a link ({m.name}) — extraction refused, nothing written."}
                    if not (m.isfile() or m.isdir()):
                        return {"ok": False, "error": f"Archive contains a special file ({m.name}) — extraction refused, nothing written."}
                    members.append((rel, m.isdir(), m.size if m.isfile() else 0,
                                    m.mtime, m.name))
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError,
            RuntimeError, ValueError) as ex:
        return {"ok": False, "error": f"Cannot read {archive.name} — it may be corrupt or not really a {kind} archive. ({ex})"}
    if not members:
        return {"ok": False, "error": f"{archive.name} is empty — nothing to extract."}
    seen_files = set()
    for rel, is_dir, _s, _m, _k in members:
        if not is_dir:
            if rel in seen_files:
                return {"ok": False, "error": f"Archive lists {rel} twice — extraction refused so nothing is overwritten."}
            seen_files.add(rel)
    total = sum(s for _r, _d, s, _m, _k in members)
    try:
        free = shutil.disk_usage(parent).free
    except OSError:
        free = None
    if free is not None and total > free:
        return {"ok": False, "error": f"Not enough free space: archive needs {total:,} bytes, only {free:,} free here."}
    # --- destination ---
    if mode == "folder":
        dest = _unique_path(parent, _archive_stem(archive.name) or "extracted", "")
    else:
        dest = parent
        clashes = []
        for rel, is_dir, _s, _m, _k in members:
            target = dest / rel
            # a parent component that is an existing file blocks too
            probe = dest
            blocked = False
            for part in rel.parts[:-1]:
                probe = probe / part
                if probe.exists() and not probe.is_dir():
                    blocked = True
            if blocked or (target.exists() or target.is_symlink()) and not (is_dir and target.is_dir()):
                clashes.append(str(rel))
        if clashes:
            shown = ", ".join(clashes[:5]) + ("…" if len(clashes) > 5 else "")
            return {"ok": False, "error": f"Extract here would overwrite: {shown}. "
                    "Nothing was extracted — use “Extract to folder” instead."}
    # --- extract, rolling back everything created on failure ---
    created, files = [], 0
    def _mkdirs(path):
        missing = []
        p = path
        while not p.exists():
            missing.append(p); p = p.parent
        for d in reversed(missing):
            d.mkdir(); created.append(d)
    try:
        if mode == "folder":
            dest.mkdir(); created.append(dest)
        if kind == "zip":
            with zipfile.ZipFile(archive) as zf:
                by_name = {}
                for info in zf.infolist():
                    by_name.setdefault(info.filename, info)
                for rel, is_dir, _s, mtime, key in members:
                    target = dest / rel
                    if is_dir:
                        _mkdirs(target)
                        continue
                    _mkdirs(target.parent)
                    with zf.open(by_name[key]) as src, open(target, "xb") as out:
                        created.append(target)
                        shutil.copyfileobj(src, out, 1024 * 256)
                    if mtime:
                        os.utime(target, (mtime, mtime))
                    files += 1
        else:
            wanted = {key: (rel, is_dir, mtime)
                      for rel, is_dir, _s, mtime, key in members}
            with tarfile.open(archive, "r:*") as tf:
                for m in tf:
                    got = wanted.get(m.name)
                    if got is None:
                        continue
                    rel, is_dir, mtime = got
                    target = dest / rel
                    if is_dir:
                        _mkdirs(target)
                        continue
                    _mkdirs(target.parent)
                    src = tf.extractfile(m)
                    if src is None:
                        raise tarfile.TarError(f"cannot read {m.name}")
                    with src, open(target, "xb") as out:
                        created.append(target)
                        shutil.copyfileobj(src, out, 1024 * 256)
                    if mtime:
                        os.utime(target, (mtime, mtime))
                    files += 1
    except Exception as ex:
        for p in reversed(created):
            try:
                if p.is_dir() and not p.is_symlink():
                    p.rmdir()
                else:
                    p.unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(ex, RuntimeError) and "password" in str(ex).lower():
            return {"ok": False, "error": f"{archive.name} is password-protected — KirraNAS cannot extract encrypted archives yet. Nothing was extracted."}
        if isinstance(ex, (zipfile.BadZipFile, tarfile.TarError, EOFError,
                           RuntimeError, ValueError)):
            return {"ok": False, "error": f"{archive.name} appears corrupt ({ex}). Nothing was extracted."}
        return {"ok": False, "error": f"Extract failed: {ex}. Nothing was left behind."}
    where = dest.name if mode == "folder" else str(dest)
    return {"ok": True, "dest": str(dest), "files": files, "size": total,
            "message": f"📦 Extracted {files} file(s) from {archive.name} "
                       f"to {where}. Archive kept."}

def file_action(form):
    action = form.get("action", [""])[0]
    path = _safe_path(form.get("path", [""])[0])
    if path is None:
        return {"ok": False, "error": "Path is outside the file manager roots"}
    if DEMO:
        return {"ok": True, "message": f"DEMO simulated: {action} {path}"}
    if action == "compress":
        try:
            paths = json.loads(form.get("paths", ["[]"])[0])
        except ValueError:
            paths = []
        if not isinstance(paths, list):
            paths = []
        result = compress_files([str(x) for x in paths],
                                form.get("name", [""])[0],
                                form.get("format", ["zip"])[0])
        if result.get("ok"):
            audit("file.compress", result["archive"])
        return result
    if action == "extract":
        result = extract_archive(str(path), form.get("mode", ["folder"])[0])
        if result.get("ok"):
            audit("file.extract", f"{path} -> {result['dest']}")
        return result
    try:
        if action == "mkdir":
            (path / form.get("name", [""])[0].strip()).mkdir()
            return {"ok": True, "message": "Folder created"}
        if action == "rename":
            target = _safe_path(str(path.parent / form.get("name", [""])[0].strip()))
            if target is None:
                return {"ok": False, "error": "Invalid new name"}
            path.rename(target)
            return {"ok": True, "message": f"Renamed to {target.name}"}
        if action == "delete":
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
            audit("file.delete", str(path))
            return {"ok": True, "message": f"Deleted {path}"}
    except OSError as ex:
        return {"ok": False, "error": str(ex)}
    return {"ok": False, "error": "unknown action"}

# --- KirraOffice: open documents from File Manager (Rasel, 25 Dec 2026) ---
# KirraCloud = Nextcloud + OnlyOffice bundle; KirraOffice = the OnlyOffice
# document-editor integration inside it, with KirraNAS OIDC SSO. The NAS
# folders are already mounted into Nextcloud as external storage by
# configure_kirracloud() (Docker) / configure_kirracloud_native() (native): /srv -> "KirraNAS Storage (Pools & Shares)",
# /home/<user> -> "Home (<user>)" (that user only), /mnt -> "KirraNAS
# Mounts". So a File Manager path maps 1:1 to a Nextcloud path; we then
# deep-link through the SSO login endpoint with redirectUrl so the user
# lands straight in the OnlyOffice editor, signed in as themselves --
# no second password, edits save back to the real NAS file.
OFFICE_EXTS = {"doc","docx","odt","rtf","xls","xlsx","ods","csv",
               "ppt","pptx","odp","pdf"}

def office_nc_path(raw, username):
    """Map a NAS path to its KirraCloud (Nextcloud) path, or (None, why)."""
    path = _safe_path(raw)
    if path is None:
        return None, "Path is outside the file manager roots (/srv, /mnt, /home)"
    parts = path.parts
    if len(parts) >= 2 and parts[1] == "srv":
        return "/KirraNAS Storage (Pools & Shares)" + ("/" + "/".join(parts[2:]) if len(parts) > 2 else ""), ""
    if len(parts) >= 3 and parts[1] == "home":
        if parts[2] != username:
            return None, ("That file is in another user's home folder. KirraCloud mounts "
                          "each home only for its owner, so it cannot open it as you. "
                          "Move/copy it to a pool/share folder, or ask the owner to share it.")
        return f"/Home ({username})" + ("/" + "/".join(parts[3:]) if len(parts) > 3 else ""), ""
    if len(parts) >= 2 and parts[1] == "mnt":
        return "/KirraNAS Mounts" + ("/" + "/".join(parts[2:]) if len(parts) > 2 else ""), ""
    return None, "KirraCloud cannot see that location (pools /srv, your home, mounts /mnt only)"

def _office_file_id(username, nc_path):
    """Resolve the Nextcloud file id for a user path via KirraCloud
    container (best effort; None -> caller falls back to folder+scrollto).
    User/path pass via environment, never string-interpolated into PHP."""
    if DEMO:
        return None
    php = ("require 'lib/base.php';"
           "$u=getenv('KIRRA_NC_USER');$p=getenv('KIRRA_NC_PATH');"
           "try{$f=\\OC::$server->getUserFolder($u)->get($p);echo $f->getId();}"
           "catch(Throwable $e){exit(1);}")
    mode = state().get("apps", {}).get("nextcloud-onlyoffice", {}).get("mode", "docker")
    try:
        if mode == "native":
            env = dict(os.environ, KIRRA_NC_USER=username, KIRRA_NC_PATH=nc_path)
            r = subprocess.run(
                ["sudo","-u","www-data","php","-r",php],
                cwd="/var/www/nextcloud", env=env,
                capture_output=True,text=True,timeout=25)
        else:
            r = subprocess.run(
                ["docker","exec","-u","www-data","-e","KIRRA_NC_USER="+username,
                 "-e","KIRRA_NC_PATH="+nc_path,
                 "nextcloud-onlyoffice-nextcloud-1","php","-r",php],
                capture_output=True,text=True,timeout=25)
        out = (r.stdout or "").strip()
        return int(out) if r.returncode == 0 and out.isdigit() else None
    except Exception:
        return None

_OFFICE_SECRET=None
def _office_secret():
    global _OFFICE_SECRET
    if _OFFICE_SECRET: return _OFFICE_SECRET
    cfg=config(); nc=cfg.setdefault("nextcloud",{})
    _OFFICE_SECRET=nc.setdefault("onlyoffice_secret",secrets.token_hex(16))
    if not DEMO: save_json(CONFIG_PATH,cfg)
    return _OFFICE_SECRET

def _b64u(b):
    import base64 as _b
    return _b.urlsafe_b64encode(b).rstrip(b"=").decode()

def _office_jwt(payload):
    head=_b64u(json.dumps({"alg":"HS256","typ":"JWT"},separators=(",",":")).encode())
    body=_b64u(json.dumps(payload,separators=(",",":")).encode())
    sig=hmac.new(_office_secret().encode(),f"{head}.{body}".encode(),hashlib.sha256).digest()
    return f"{head}.{body}.{_b64u(sig)}"

def _office_token(path, username):
    payload={"p":str(path),"u":username,"exp":int(time.time())+86400}
    body=_b64u(json.dumps(payload,separators=(",",":")).encode())
    sig=hmac.new(_office_secret().encode(),body.encode(),hashlib.sha256).digest()
    return f"{body}.{_b64u(sig)}"

def _office_token_ok(token):
    try:
        import base64 as _b
        body,sig=token.split(".",1)
        expect=_b64u(hmac.new(_office_secret().encode(),body.encode(),hashlib.sha256).digest())
        if not hmac.compare_digest(sig,expect): return None
        payload=json.loads(_b.urlsafe_b64decode(body+"="*(-len(body)%4)))
        if payload.get("exp",0)<time.time(): return None
        path=_safe_path(payload.get("p",""))
        return path if path and path.is_file() else None
    except Exception:
        return None

OFFICE_INTERNAL_PORT=8767

def office_editor_config(raw, username, host):
    """Portal-hosted KirraOffice editor (standalone OnlyOffice, no
    KirraCloud/Nextcloud needed — Rasel hub12 docx refused-to-connect
    26 Dec 2026: the old path iframed Nextcloud :8443, which was down,
    even though KirraOffice itself is the default). DocumentServer
    fetches/saves via signed token URLs on the internal HTTP port
    (container cannot trust the portal self-signed cert)."""
    from urllib.parse import quote as _q
    path=_safe_path(raw)
    if path is None or (not DEMO and not path.is_file()):
        return None
    ext=path.suffix.lower().lstrip(".")
    if ext not in OFFICE_EXTS: return None
    token=_office_token(path,username)
    internal=f"http://{host}:{OFFICE_INTERNAL_PORT}"
    try: mtime=int(path.stat().st_mtime)
    except Exception: mtime=0
    key=hashlib.sha256(f"{path}:{mtime}".encode()).hexdigest()[:32]
    dtype={"xls":"cell","xlsx":"cell","ods":"cell","csv":"cell",
           "ppt":"slide","pptx":"slide","odp":"slide"}.get(ext,"word")
    cfg={"document":{"fileType":ext,"key":key,"title":path.name,
                     "url":f"{internal}/office/file?token={token}",
                     "permissions":{"edit":ext!="pdf","download":True,"print":True}},
         "documentType":dtype,
         "editorConfig":{"callbackUrl":f"{internal}/office/callback?token={token}",
                         "lang":"en","mode":"edit" if ext!="pdf" else "view",
                         "user":{"id":username or "kirranas","name":username or "KirraNAS user"},
                         "customization":{"autosave":True,"forcesave":True}}}
    cfg["token"]=_office_jwt(cfg)
    return cfg

def office_editor_page(raw, username, host):
    path=_safe_path(raw)
    if path is None or (not DEMO and not path.is_file()):
        return None
    cfg=office_editor_config(raw, username, host)
    if cfg is None:
        return None
    page=("<!doctype html><html><head><meta charset=utf-8>"
          f"<title>{html.escape(path.name)} — KirraOffice</title>"
          "<style>html,body{margin:0;height:100%;background:#17102b}"
          "#ed{width:100%;height:100vh}#msg{color:#f3efff;font-family:system-ui;"
          "padding:24px}</style></head><body><div id=msg>Opening KirraOffice…</div>"
          "<div id=ed></div>"
          f"<script src='https://{host}:8483/web-apps/apps/api/documents/api.js'></script>"
          "<script>var cfg="+json.dumps(cfg)+";"
          "function fail(m){document.getElementById('msg').innerHTML=m;}"
          "if(typeof DocsAPI==='undefined'){fail('KirraOffice document server is not answering on this NAS. '"
          "+'Open App Store → KirraOffice → reinstall/start it, wait a minute, then open the document again.');}"
          "else{document.getElementById('msg').remove();"
          "new DocsAPI.DocEditor('ed',cfg);}</script></body></html>")
    return page.encode()

def office_callback(token, payload, auth_header=""):
    """OnlyOffice save callback: status 2/6 -> download edited file
    from DocumentServer and write it back to the NAS file."""
    path=_office_token_ok(token)
    if path is None: return {"error":1}
    status=payload.get("status")
    if status in (2,6) and payload.get("url"):
        import urllib.request as _u
        try:
            data=_u.urlopen(payload["url"],timeout=60).read()
            tmp=path.with_name(path.name+".kirraoffice-tmp")
            tmp.write_bytes(data); tmp.replace(path)
            audit("office.save",str(path))
        except Exception as ex:
            audit("office.save.failed",f"{path}: {ex}")
            return {"error":1}
    return {"error":0}

class _OfficeInternalHandler(BaseHTTPRequestHandler):
    # Signed-token file/callback only, for the OnlyOffice container.
    def log_message(self,*a): pass
    def do_GET(self):
        u=urlparse(self.path)
        if u.path!="/office/file": return self.send_error(404)
        token=parse_qs(u.query).get("token",[""])[0]
        path=_office_token_ok(token)
        if path is None: return self.send_error(403)
        body=path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type","application/octet-stream")
        self.send_header("Content-Disposition",f'attachment; filename="{path.name}"')
        self.send_header("Content-Length",str(len(body)));self.end_headers()
        self.wfile.write(body)
    def do_POST(self):
        u=urlparse(self.path)
        if u.path!="/office/callback": return self.send_error(404)
        token=parse_qs(u.query).get("token",[""])[0]
        try: payload=json.loads(self.rfile.read(int(self.headers.get("Content-Length",0))) or b"{}")
        except Exception: payload={}
        out=json.dumps(office_callback(token,payload,self.headers.get("Authorization",""))).encode()
        self.send_response(200);self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(out)));self.end_headers()
        self.wfile.write(out)

def start_office_internal(host="0.0.0.0"):
    if DEMO: return
    try:
        srv=ThreadingHTTPServer((host,OFFICE_INTERNAL_PORT),_OfficeInternalHandler)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
    except Exception:
        pass

def office_open(raw, username, host):
    """Open one NAS document directly in KirraOffice (standalone
    OnlyOffice — the default). KirraCloud is NOT required; either
    bundle provides the document server on 8082."""
    from urllib.parse import quote as _q
    path = _safe_path(raw)
    if path is None:
        return {"ok": False, "error": "Path is outside the file manager roots"}
    ext = path.suffix.lower().lstrip(".")
    if ext not in OFFICE_EXTS:
        return {"ok": False, "error": f"KirraOffice does not open .{ext} files"}
    if not DEMO and not path.is_file():
        return {"ok": False, "error": f"File not found: {path}"}
    if not DEMO:
        apps=state().get("apps",{})
        installed=any(apps.get(b,{}).get("installed") for b in ("kirraoffice","nextcloud-onlyoffice"))
        if not installed:
            return {"ok": False, "error": "KirraOffice is not installed yet — App Store → KirraOffice → Install (it is the default office app; KirraCloud is not needed), then open the document again."}
        if not _port_open(8082):
            return {"ok": False, "error": "KirraOffice document server is installed but not answering (port 8082). It may still be starting — wait a minute and try again, or App Store → KirraOffice → reinstall to restart it. Your document is untouched."}
    audit("office.open", str(path))
    return {"ok": True, "url": "/office/edit?path="+_q(str(path),safe=""),
            "editor": True, "name": path.name,
            "api_js": f"https://{host}:8483/web-apps/apps/api/documents/api.js",
            "config": office_editor_config(str(path), username, host)}

# --- custom Docker apps ---
def custom_apps():
    return config().get("custom_apps", [])

def all_apps():
    return CATALOG + custom_apps()

def create_custom_app(form):
    if NAS_ONLY: return nas_only_error()
    name = form.get("name", [""])[0].strip()
    image = form.get("image", [""])[0].strip()
    if not name or not image:
        return {"ok": False, "error": "App name and Docker image are required"}
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,40}$", name):
        return {"ok": False, "error": "App name: letters, digits, spaces, - or _"}
    if not re.match(r"^[a-z0-9][a-z0-9._/-]*(:[A-Za-z0-9._-]+)?$", image):
        return {"ok": False, "error": "Image looks invalid (e.g. jellyfin/jellyfin:latest)"}
    try:
        port = int(form.get("port", ["0"])[0] or 0)
        container_port = int(form.get("container_port", ["0"])[0] or port)
    except ValueError:
        return {"ok": False, "error": "Ports must be numbers"}
    if not (1 <= port <= 65535 and 1 <= container_port <= 65535):
        return {"ok": False, "error": "Ports must be between 1 and 65535"}
    app_id = "custom-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    volumes = [v.strip() for v in form.get("volumes", [""])[0].splitlines() if v.strip()]
    env = [v.strip() for v in form.get("env", [""])[0].splitlines() if v.strip()]
    for v in volumes:
        if ":" not in v:
            return {"ok": False, "error": f"Volume must be host:container, got {v!r}"}
    for v in env:
        if "=" not in v:
            return {"ok": False, "error": f"Environment must be KEY=value, got {v!r}"}
    app = {"id": app_id, "name": name, "category": "Custom", "port": port,
           "container_port": container_port, "image": image,
           "description": form.get("description", [""])[0].strip() or "Custom Docker app",
           "volumes": volumes, "env": env, "custom": True}
    cfg = config()
    _custom_https_port(app, cfg)  # stable HTTPS proxy port (8500+)
    cfg["custom_apps"] = [a for a in cfg.get("custom_apps", []) if a["id"] != app_id] + [app]
    if not DEMO:
        save_json(CONFIG_PATH, cfg)
    audit("app.custom.create", app_id)
    result = install_app(app_id)
    return {"ok": result.get("ok", True),
            "message": f"Custom app {name} created. " + result.get("message", "")}

def create_custom_yaml(form):
    if NAS_ONLY: return nas_only_error()
    name = form.get("name", [""])[0].strip()
    yml = form.get("yaml", [""])[0]
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,40}$", name):
        return {"ok": False, "error": "App name: letters, digits, spaces, - or _"}
    if "services:" not in yml:
        return {"ok": False, "error": "YAML must contain a services: section"}
    app_id = "custom-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    folder = ROOT / "apps" / app_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "docker-compose.yml").write_text(yml)
    cfg = config()
    port = 0
    m = re.search(r'"(\d+):\d+"', yml)
    if m: port = int(m.group(1))
    app = {"id": app_id, "name": name, "category": "Custom", "port": port,
           "image": "compose", "description": "Custom Docker Compose app", "custom": True}
    if port: _custom_https_port(app, cfg)
    cfg["custom_apps"] = [a for a in cfg.get("custom_apps", []) if a["id"] != app_id] + [app]
    if not DEMO: save_json(CONFIG_PATH, cfg)
    audit("app.custom.yaml", app_id)
    result = install_app(app_id)
    return {"ok": result.get("ok", True),
            "message": f"Custom app {name} created from YAML. " + result.get("message", "")}

# --- v2: auth, audit, bundles, real shares ---
SESSIONS={}
NVR_PREVIEWS={}  # token->{cam,exp} ephemeral add-camera preview, creds server-side only
LOGIN_FAILS={}  # (user,ip) -> [count, lock_until]

# --- OS user sync (Webmin-style): portal login uses host accounts via PAM.
# The service itself must run as root for storage/share management; the
# installer sets that up. Portal-only config admin remains as a fallback
# when PAM is unavailable (e.g. demo/dev machines).
ADMIN_GROUPS = ("sudo", "admin", "wheel")

def system_info():
    gpu = ""
    try:
        out = subprocess.run(["lspci"], capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            if "VGA" in line or "3D controller" in line:
                gpu = line.split(": ", 1)[-1].strip(); break
    except Exception:
        pass
    os_name = ""
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip('"')
    except Exception:
        pass
    return {"hostname": socket.gethostname(), "os": os_name,
            "kernel": os.uname().release if hasattr(os, "uname") else "",
            "uptime": round((overview().get("uptime_s") or 0)/3600,1), "gpu": gpu}

def _rclone_config_paths():
    """All rclone.conf locations to look in. Portal runs as root, but users
    often add remotes as themselves (SSH/terminal), so root-only
    `rclone listremotes` misses theirs — scan every user's config."""
    paths=[]; seen=set()
    def add(path,owner):
        try: path=str(path)
        except Exception: return
        if path and path not in seen:
            seen.add(path); paths.append((path,owner))
    if os.environ.get("RCLONE_CONFIG"): add(os.environ["RCLONE_CONFIG"],"env")
    home=os.path.expanduser("~")
    add(Path(home)/".config"/"rclone"/"rclone.conf", Path(home).name or "root")
    add("/root/.config/rclone/rclone.conf","root")
    add("/etc/rclone/rclone.conf","system")
    try:
        for d in sorted(Path("/home").iterdir()):
            if d.is_dir(): add(d/".config"/"rclone"/"rclone.conf", d.name)
    except Exception: pass
    # passwd homes outside /home (e.g. /var/home, custom)
    try:
        for pw in pwd.getpwall():
            if 1000<=pw.pw_uid<60000 and pw.pw_dir and pw.pw_dir!="/nonexistent":
                add(Path(pw.pw_dir)/".config"/"rclone"/"rclone.conf", pw.pw_name)
    except Exception: pass
    return paths

def _parse_rclone_config(path,owner):
    """Remote names + types only — never secret values."""
    out=[]; cur=None
    try: lines=Path(path).read_text(errors="replace").splitlines()
    except Exception: return out
    for line in lines:
        line=line.strip()
        if line.startswith("[") and line.endswith("]"):
            cur={"name":line[1:-1].strip(),"type":"","owner":owner,"config":str(path)}
            if cur["name"]: out.append(cur)
        elif cur is not None and line.lower().startswith("type"):
            parts=line.split("=",1)
            if len(parts)==2: cur["type"]=parts[1].strip()
    return out

def rclone_remote_details():
    details=[]; seen=set()
    for path,owner in _rclone_config_paths():
        for d in _parse_rclone_config(path,owner):
            key=(d["name"].lower(),d["config"])
            if key in seen: continue
            seen.add(key); details.append(d)
    # fallback: ask rclone itself (covers exotic config locations)
    if not details:
        try:
            r=subprocess.run(["rclone","listremotes"],capture_output=True,text=True,timeout=20)
            for x in r.stdout.splitlines():
                name=x.strip().rstrip(":")
                if name: details.append({"name":name,"type":"","owner":"root","config":""})
        except Exception: pass
    return details

def rclone_remotes():
    details=rclone_remote_details()
    return {"remotes":[d["name"]+":" for d in details],"details":details,
            "configs_checked":[p for p,_ in _rclone_config_paths()],
            "note":"Remotes from root and every user account are shown. "
                   "Press Refresh after adding one in Shell/SSH."}

def rclone_config_for(endpoint):
    """Config file holding the remote in endpoint like gdrive:Backups.
    Root/shared config wins; otherwise the owning user's config, so jobs
    run by the root portal can use remotes added as a normal user."""
    m=re.match(r"^([A-Za-z0-9_-]+):",str(endpoint or ""))
    if not m: return None
    name=m.group(1).lower(); matches=[d for d in rclone_remote_details()
                                      if d["name"].lower()==name and d["config"]]
    if not matches: return None
    for pref in ("root","system","env"):
        for d in matches:
            if d["owner"]==pref: return d["config"]
    return matches[0]["config"]

def rclone_cmd(args, *endpoints):
    cmd=["rclone"]
    for ep in endpoints:
        cfg=rclone_config_for(ep)
        if cfg: cmd+=["--config",cfg]; break
    return cmd+list(args)

def backup_browse(endpoint=""):
    """Folder picker data: local pools/shares/home + rclone remote folders."""
    ep=str(endpoint or "").strip()
    shortcuts=[{"name":"🗄️ Pools (/srv)","path":"/srv"},{"name":"📦 App folders (/srv/kirra-apps)","path":"/srv/kirra-apps"},{"name":"🔗 Mounts & shares (/mnt)","path":"/mnt"},
               {"name":"🏠 Home folders (/home)","path":"/home"}]
    remotes=[{"name":"☁️ "+d["name"]+":","path":d["name"]+":","type":d.get("type",""),"owner":d.get("owner","")}
             for d in rclone_remote_details()]
    if DEMO and not remotes:
        remotes=[{"name":"☁️ gdrive:","path":"gdrive:","type":"drive","owner":"demo"}]
    if not ep:
        return {"ok":True,"path":"","parent":None,"shortcuts":shortcuts,"remotes":remotes,"entries":[]}
    if ep.startswith("/"):
        r=list_files(ep)
        if r.get("error"): return {"ok":False,"error":r["error"],"shortcuts":shortcuts,"remotes":remotes}
        dirs=[{"name":e["name"],"path":(r["path"].rstrip("/")+"/"+e["name"])} for e in r["entries"] if e["dir"]]
        return {"ok":True,"path":r["path"],"parent":r.get("parent"),"shortcuts":shortcuts,"remotes":remotes,"entries":dirs}
    m=re.match(r"^([A-Za-z0-9_-]+):(.*)$",ep)
    if not m: return {"ok":False,"error":"Pick a folder on this NAS or a cloud remote.","shortcuts":shortcuts,"remotes":remotes}
    name,rest=m.group(1),m.group(2).strip("/")
    if ".." in rest.split("/"): return {"ok":False,"error":"Invalid folder path."}
    known={d["name"].lower() for d in rclone_remote_details()} | ({"gdrive"} if DEMO else set())
    if name.lower() not in known:
        return {"ok":False,"error":f"Remote {name}: not found — add it in Cloud remotes, then Refresh.","shortcuts":shortcuts,"remotes":remotes}
    if DEMO:
        kids=["Backups","Photos","Documents"] if not rest else ["2026","Archive"]
        return {"ok":True,"path":name+":"+rest,"parent":(name+":"+ "/".join(rest.split("/")[:-1])) if rest else "",
                "shortcuts":shortcuts,"remotes":remotes,
                "entries":[{"name":k,"path":name+":"+(rest+"/" if rest else "")+k} for k in kids]}
    try:
        r=subprocess.run(rclone_cmd(["lsf","--dirs-only","--max-depth","1",name+":"+rest],name+":"),
                         capture_output=True,text=True,timeout=45)
    except Exception as e:
        return {"ok":False,"error":f"Could not list {name}: — {e}"}
    if r.returncode!=0:
        return {"ok":False,"error":"Could not list "+name+": "+(r.stderr.strip().splitlines() or ["rclone error"])[-1][:300]}
    entries=[]
    for line in r.stdout.splitlines():
        k=line.strip().rstrip("/")
        if k: entries.append({"name":k,"path":name+":"+(rest+"/" if rest else "")+k})
    parent=(name+":"+ "/".join(rest.split("/")[:-1])) if rest else ""
    return {"ok":True,"path":name+":"+rest,"parent":parent,"shortcuts":shortcuts,"remotes":remotes,"entries":entries}

def privilege_status():
    euid = os.geteuid() if hasattr(os, "geteuid") else None
    try:
        username = pwd.getpwuid(euid).pw_name if euid is not None else ""
    except Exception:
        username = ""
    return {"euid": euid, "username": username, "is_root": euid == 0,
            "storage_ready": euid == 0}

def user_groups(username):
    username = canonical_username(username)
    groups = set()
    try:
        pw = pwd.getpwnam(username)
        groups.add(grp.getgrgid(pw.pw_gid).gr_name)
    except Exception:
        pass
    for g in grp.getgrall():
        if username in g.gr_mem:
            groups.add(g.gr_name)
    return groups

def host_user_role(username):
    """'admin' for root/sudo-group host users, 'user' for other host
    accounts, None if the account does not exist on the host."""
    username = canonical_username(username)
    try:
        pw = pwd.getpwnam(username)
    except KeyError:
        return None
    if pw.pw_uid == 0 or user_groups(username) & set(ADMIN_GROUPS):
        return "admin"
    return "user"

def pam_authenticate(username, password, service="kirranas"):
    """Verify a host account password through PAM (libpam via ctypes).

    The username is canonicalised first (case-insensitive login, Rasel
    28 Dec) so PAM always sees the real host account name; the password
    is passed through exactly as typed — strictly case-sensitive.
    Returns True/False, or None when PAM is unavailable on this machine.
    """
    username = canonical_username(username)
    try:
        libpam = ctypes.CDLL("libpam.so.0")
        libc = ctypes.CDLL("libc.so.6")
        libc.calloc.restype = ctypes.c_void_p
        libc.strdup.restype = ctypes.c_void_p
    except OSError:
        return None

    class PamMessage(ctypes.Structure):
        _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]

    class PamResponse(ctypes.Structure):
        _fields_ = [("resp", ctypes.c_char_p), ("resp_retcode", ctypes.c_int)]

    conv_func_type = ctypes.CFUNCTYPE(
        ctypes.c_int, ctypes.c_int,
        ctypes.POINTER(ctypes.POINTER(PamMessage)),
        ctypes.POINTER(ctypes.POINTER(PamResponse)), ctypes.c_void_p)

    # Keep references alive until pam_end: PAM frees the responses itself.
    holder = {}

    def _conv(num_msg, msg, resp, _appdata):
        # PAM frees both the response array and each resp string, so both
        # must come from malloc/calloc/strdup — not Python-owned memory.
        raw = libc.calloc(num_msg, ctypes.sizeof(PamResponse))
        if not raw:
            return 19  # PAM_BUF_ERR
        responses = ctypes.cast(raw, ctypes.POINTER(PamResponse))
        for i in range(num_msg):
            style = msg[i].contents.msg_style
            text = password.encode() if style == 1 else b""
            responses[i].resp = ctypes.cast(libc.strdup(text), ctypes.c_char_p)
            responses[i].resp_retcode = 0
        resp[0] = responses
        return 0

    class PamConv(ctypes.Structure):
        _fields_ = [("conv", conv_func_type), ("appdata_ptr", ctypes.c_void_p)]

    conv = PamConv(conv_func_type(_conv), None)
    handle = ctypes.c_void_p()
    if libpam.pam_start(service.encode(), username.encode(),
                        ctypes.byref(conv), ctypes.byref(handle)) != 0:
        return None
    try:
        if libpam.pam_authenticate(handle, 0) != 0:
            return False
        return libpam.pam_acct_mgmt(handle, 0) == 0
    finally:
        libpam.pam_end(handle, 0)

def authenticate(username, password):
    """Return (role, source) or (None, None).

    Username case-insensitive (Rasel 28 Dec): any typed case resolves to
    the one canonical account. Password strictly case-sensitive, never
    folded. Host accounts first (PAM), then portal-only config admin.
    """
    username = canonical_username(username)
    role = host_user_role(username)
    if role:
        result = pam_authenticate(username, password)
        if result:
            return role, "host"
        if result is False:
            return None, None
        # PAM unavailable: fall through to config admin.
    rec = config().get("admin")
    if rec and _username_key(username) == _username_key(rec.get("username")) \
            and check_pw(password, rec):
        return "admin", "portal"
    return None, None

def _login_fail_key(username, ip):
    """Lockout bucket key: canonical account + IP, so case variants of
    the same username share one counter (never a fresh bucket)."""
    return (canonical_username(username), ip)

def login_attempt_allowed(username, ip):
    fails = LOGIN_FAILS.get(_login_fail_key(username, ip), [0, 0])
    return fails[1] <= time.time()

def record_login_result(username, ip, success):
    """Update the canonical lockout bucket. Returns True when this
    failure just tripped the lockout (5 failures -> 5 minutes)."""
    key = _login_fail_key(username, ip)
    if success:
        LOGIN_FAILS.pop(key, None)
        return False
    fails = LOGIN_FAILS.get(key, [0, 0])
    fails[0] += 1
    locked = False
    if fails[0] >= 5:
        fails[1] = time.time() + 300; fails[0] = 0; locked = True
    LOGIN_FAILS[key] = fails
    if locked:
        audit("login.lockout", f"{key[0]} from {ip}")
    return locked

def hash_pw(pw,salt=None):
    salt=salt or secrets.token_hex(16)
    h=hashlib.pbkdf2_hmac("sha256",pw.encode(),bytes.fromhex(salt),200000).hex()
    return {"salt":salt,"hash":h}
def check_pw(pw,rec):
    return hmac.compare_digest(hash_pw(pw,rec["salt"])["hash"],rec["hash"])
def admin_rec():
    return None if DEMO else config().get("admin")
def profile():
    rec = admin_rec() or {}
    return {"username": rec.get("username", "admin"), "display_name": rec.get("display_name", ""),
            "email": rec.get("email", ""), "accent": rec.get("accent", "#e8b64c")}
def update_profile(form):
    if DEMO: return {"ok": True, "message": "Demo: profile not saved."}
    cfg = config(); rec = cfg.get("admin")
    if not rec: return {"ok": False, "error": "no admin account"}
    rec["display_name"] = form.get("display_name", [""])[0].strip()[:80]
    rec["email"] = form.get("email", [""])[0].strip()[:120]
    accent = form.get("accent", ["#e8b64c"])[0].strip()
    if accent in ("#e8b64c", "#7c5cff", "#2ec4b6", "#ef476f", "#4cc9f0", "#90be6d"):
        rec["accent"] = accent
    save_json(CONFIG_PATH, cfg); audit("profile.update", rec["username"])
    return {"ok": True, "message": "Profile saved."}
def totp_code(secret_b32, when=None):
    import base64 as _b, hashlib as _h, hmac as _hm, struct as _st
    key=_b.b32decode(secret_b32)
    counter=int((when or time.time())//30)
    digest=_hm.new(key,_st.pack(">Q",counter),_h.sha1).digest()
    off=digest[-1]&0x0f
    return "%06d"%((int.from_bytes(digest[off:off+4],"big")&0x7fffffff)%1000000)

def totp_valid(secret_b32, code):
    code=(code or "").strip()
    return any(totp_code(secret_b32,time.time()+d*30)==code for d in (-1,0,1))

def totp_action(form, username):
    """Enrol/disable TOTP 2FA for the signed-in user (Essential Eight MFA)."""
    if DEMO: return {"ok":True,"message":"Demo: 2FA not changed."}
    username=canonical_username(username)
    cfg=config(); secrets_map=cfg.setdefault("totp",{})
    _legacy,_rec=_casefold_lookup(secrets_map,username)
    if _legacy and _legacy!=username:
        secrets_map[username]=secrets_map.pop(_legacy)
    action=form.get("action",[""])[0]
    if action=="setup":
        import base64 as _b
        secret=_b.b32encode(secrets.token_bytes(20)).decode()
        secrets_map[username]={"secret":secret,"enabled":False}
        save_json(CONFIG_PATH,cfg); audit("2fa.setup",username)
        return {"ok":True,"secret":secret,
                "otpauth":f"otpauth://totp/KirraNAS:{username}?secret={secret}&issuer=KirraNAS",
                "message":"Add this secret to your authenticator app, then enter a code to enable."}
    if action=="enable":
        rec=secrets_map.get(username)
        if not rec: return {"ok":False,"error":"Run setup first."}
        if not totp_valid(rec["secret"],form.get("code",[""])[0]):
            return {"ok":False,"error":"Code does not match. Check your authenticator time."}
        rec["enabled"]=True; save_json(CONFIG_PATH,cfg); audit("2fa.enable",username)
        return {"ok":True,"message":"Two-factor authentication enabled for "+username}
    if action=="disable":
        rec=secrets_map.get(username)
        if rec and not totp_valid(rec["secret"],form.get("code",[""])[0]):
            return {"ok":False,"error":"Enter a current code to disable 2FA."}
        secrets_map.pop(username,None); save_json(CONFIG_PATH,cfg)
        audit("2fa.disable",username)
        return {"ok":True,"message":"Two-factor authentication disabled."}
    rec=secrets_map.get(username)
    return {"ok":True,"enabled":bool(rec and rec.get("enabled"))}


# --- Passkeys (WebAuthn, ES256) ---
PASSKEY_CHALLENGES={}
def _b64u(b):
    import base64 as _b
    return _b.urlsafe_b64encode(b).decode().rstrip("=")
def _b64ud(s):
    import base64 as _b
    return _b.urlsafe_b64decode(s+"="*(-len(s)%4))
def _cbor(data, pos=0):
    """Minimal CBOR decoder for attestation objects / COSE keys."""
    ib=data[pos]; pos+=1; major=ib>>5; ai=ib&31
    if ai<24: val=ai
    elif ai==24: val=data[pos]; pos+=1
    elif ai==25: val=int.from_bytes(data[pos:pos+2],"big"); pos+=2
    elif ai==26: val=int.from_bytes(data[pos:pos+4],"big"); pos+=4
    elif ai==27: val=int.from_bytes(data[pos:pos+8],"big"); pos+=8
    else: raise ValueError("cbor ai")
    if major==0: return val,pos
    if major==1: return -1-val,pos
    if major==2: return data[pos:pos+val],pos+val
    if major==3: return data[pos:pos+val].decode(),pos+val
    if major==4:
        out=[]
        for _ in range(val):
            v,pos=_cbor(data,pos); out.append(v)
        return out,pos
    if major==5:
        out={}
        for _ in range(val):
            k,pos=_cbor(data,pos); v,pos=_cbor(data,pos); out[k]=v
        return out,pos
    if major==7:
        return {20:False,21:True,22:None}.get(ai,val),pos
    raise ValueError("cbor major")

def passkey_register_options(username, host):
    username=canonical_username(username)
    chal=secrets.token_bytes(32)
    PASSKEY_CHALLENGES[username]={"chal":chal,"exp":time.time()+300}
    return {"challenge":_b64u(chal),
            "rp":{"name":"KirraNAS OS","id":host.split(":")[0]},
            "user":{"id":_b64u(username.encode()),"name":username,
                    "displayName":username},
            "pubKeyCredParams":[{"type":"public-key","alg":-7}],
            "authenticatorSelection":{"residentKey":"preferred",
                                      "userVerification":"preferred"},
            "timeout":60000,"attestation":"none"}

def passkey_register_verify(username, payload):
    username=canonical_username(username)
    rec=PASSKEY_CHALLENGES.pop(username,None)
    if not rec or rec["exp"]<time.time():
        return {"ok":False,"error":"Challenge expired, try again."}
    import hashlib as _h, json as _j
    client=_j.loads(_b64ud(payload["clientDataJSON"]))
    if _b64ud(client["challenge"])!=rec["chal"]:
        return {"ok":False,"error":"Challenge mismatch."}
    att,_=_cbor(_b64ud(payload["attestationObject"]))
    auth=att["authData"]
    if not (auth[32]&0x40):
        return {"ok":False,"error":"No attested credential data."}
    cred_len=int.from_bytes(auth[53:55],"big")
    cred_id=auth[55:55+cred_len]
    cose,_=_cbor(auth,55+cred_len)
    x,y=cose[-2],cose[-3]
    cfg=config(); _store=cfg.setdefault("passkeys",{})
    _legacy,_old=_casefold_lookup(_store,username)
    if _legacy and _legacy!=username:
        _store[username]=_store.pop(_legacy)
    keys=_store.setdefault(username,[])
    keys.append({"id":_b64u(cred_id),"x":_b64u(x),"y":_b64u(y),
                 "created":time.strftime("%Y-%m-%d")})
    save_json(CONFIG_PATH,cfg); audit("passkey.register",username)
    return {"ok":True,"message":"Passkey registered for "+username}

def passkey_auth_options(username, host):
    username=canonical_username(username)
    cfg=config(); keys=_casefold_lookup(cfg.get("passkeys",{}),username)[1] or []
    if not keys: return {"ok":False,"error":"No passkey for this user."}
    chal=secrets.token_bytes(32)
    PASSKEY_CHALLENGES["auth:"+username]={"chal":chal,"exp":time.time()+300}
    return {"ok":True,"challenge":_b64u(chal),"rpId":host.split(":")[0],
            "allowCredentials":[{"type":"public-key","id":k["id"]} for k in keys],
            "userVerification":"preferred","timeout":60000}

def passkey_auth_verify(username, payload):
    username=canonical_username(username)
    rec=PASSKEY_CHALLENGES.pop("auth:"+username,None)
    if not rec or rec["exp"]<time.time():
        return None
    import hashlib as _h, json as _j
    client_raw=_b64ud(payload["clientDataJSON"])
    client=_j.loads(client_raw)
    if _b64ud(client["challenge"])!=rec["chal"]:
        return None
    cfg=config(); keys=_casefold_lookup(cfg.get("passkeys",{}),username)[1] or []
    key=next((k for k in keys if k["id"]==payload["id"]),None)
    if not key: return None
    try:
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
        pub=ec.EllipticCurvePublicNumbers(
            int.from_bytes(_b64ud(key["x"]),"big"),
            int.from_bytes(_b64ud(key["y"]),"big"),ec.SECP256R1()).public_key()
        auth=_b64ud(payload["authenticatorData"])
        sig=_b64ud(payload["signature"])
        pub.verify(sig,auth+_h.sha256(client_raw).digest(),
                   ec.ECDSA(hashes.SHA256()))
    except Exception:
        return None
    role="admin" if username in ("root",) or _is_admin_user(username) else "user"
    audit("passkey.login",username)
    return role

def _is_admin_user(username):
    username=canonical_username(username)
    rec=config().get("admin") or {}
    if rec.get("username") and _username_key(rec["username"])==_username_key(username):
        return True
    try:
        groups={g.gr_name for g in grp.getgrall()
                if username in g.gr_mem}
        return bool(groups & {"sudo","admin","wheel"})
    except Exception:
        return username=="admin"


def share_connect(form):
    """Step-by-step network share wizard backend: test/list, then mount."""
    action=form.get("action",[""])[0]; typ=form.get("type",["smb"])[0]
    host=form.get("host",[""])[0].strip()
    user=form.get("username",[""])[0].strip()
    pw=form.get("password",[""])[0]
    if not re.match(r"^[A-Za-z0-9._:/-]+$",host):
        return {"ok":False,"error":"Enter a valid server IP or hostname."}
    if action=="test":
        if typ=="smb":
            if DEMO: return {"ok":True,"shares":["Documents","Media","Backups"]}
            if not user:
                return {"ok":False,"error":"Enter the SMB username for that server."}
            if not shutil.which("smbclient"):
                return {"ok":False,"error":"smbclient not installed (apt install smbclient cifs-utils)."}
            env=dict(os.environ); env["PASSWD"]=pw
            try:
                r=subprocess.run(["smbclient","-L",host,"-U",user,"-g","-t","10"],
                                 capture_output=True,text=True,timeout=25,env=env)
            except subprocess.TimeoutExpired:
                return {"ok":False,"error":f"Timed out connecting to {host} — check IP and that SMB is reachable (port 445)."}
            shares=[l.split("|")[1] for l in r.stdout.splitlines()
                    if l.startswith("Disk|")]
            if r.returncode!=0 or not shares:
                return {"ok":False,"error":"Could not list shares: "+
                        (r.stderr or r.stdout).strip()[:300]}
            audit("share.test",f"smb {host}")
            return {"ok":True,"shares":shares,
                    "message":f"Connected to {host}: {len(shares)} share(s) found."}
        if typ=="nfs":
            if DEMO: return {"ok":True,"shares":["/volume1/data"]}
            try:
                r=subprocess.run(["showmount","-e",host],capture_output=True,
                                 text=True,timeout=25)
            except (subprocess.TimeoutExpired,FileNotFoundError):
                return {"ok":False,"error":f"Timed out / showmount unavailable for {host}."}
            shares=[l.split()[0] for l in r.stdout.splitlines()[1:] if l.strip()]
            if not shares:
                return {"ok":False,"error":"No NFS exports found: "+
                        (r.stderr or r.stdout).strip()[:300]}
            return {"ok":True,"shares":shares}
        # sftp/webdav via rclone test
        return {"ok":True,"shares":["/"],
                "message":"Use Add remote for full rclone sign-in."}
    if action=="mount":
        share=form.get("share",[""])[0].strip()
        if not re.match(r"^[A-Za-z0-9 ._/-]+$",share):
            return {"ok":False,"error":"Invalid share name."}
        name=re.sub(r"[^A-Za-z0-9_-]","-",share.strip("/").split("/")[-1] or host)
        mount=f"/mnt/{name}"
        if DEMO:
            return {"ok":True,"message":f"DEMO: would mount at {mount}"}
        Path(mount).mkdir(parents=True,exist_ok=True)
        if typ=="smb":
            cred=Path(f"/root/.kirra-{name}-creds")
            cred.write_text(f"username={user}\npassword={pw}\n")
            cred.chmod(0o600)
            cmd=["mount","-t","cifs",f"//{host}/{share}",mount,
                 "-o",f"credentials={cred},iocharset=utf8,vers=3.0"]
            fstab_line=f"//{host}/{share} {mount} cifs credentials={cred},_netdev,nofail,iocharset=utf8,vers=3.0 0 0\n"
        elif typ=="nfs":
            cmd=["mount","-t","nfs",f"{host}:{share}",mount]
            fstab_line=f"{host}:{share} {mount} nfs _netdev,nofail 0 0\n"
        else:
            return {"ok":False,"error":"Mount via rclone remote for this type."}
        try:
            r=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
        except subprocess.TimeoutExpired:
            return {"ok":False,"error":"Mount timed out — check server, share name and credentials."}
        if r.returncode!=0:
            return {"ok":False,"error":"Mount failed: "+
                    (r.stderr or r.stdout).strip()[:300]}
        try:
            fstab=Path("/etc/fstab"); text=fstab.read_text()
            if mount not in text:
                with fstab.open("a") as fh: fh.write(fstab_line)
        except Exception:
            pass
        audit("share.mount",f"{typ} {host}/{share} -> {mount}")
        return {"ok":True,"message":f"✅ Connected: {share} mounted at {mount} "
                "(survives reboot, visible in File Manager)."}
    return {"ok":False,"error":"unknown action"}


def vault_action(form, username):
    """KirraVault: KeePassXC (KDBX) frontend behind KirraNAS login.
    Vault file per user in their home; master password never stored."""
    action=form.get("action",[""])[0]
    vault=Path(f"/home/{username}/KirraVault.kdbx")
    if not re.match(r"^[A-Za-z0-9_-]+$",username):
        return {"ok":False,"error":"invalid user"}
    if DEMO:
        return {"ok":True,"message":"Demo vault","entries":["Email","Bank"]}
    if not shutil.which("keepassxc-cli"):
        return {"ok":False,"error":"keepassxc-cli not installed (apt install keepassxc)"}
    pw=form.get("password",[""])[0]
    def cli(*args, inp=None):
        return subprocess.run(["keepassxc-cli",*args],input=inp,
                              capture_output=True,text=True,timeout=60)
    if action=="status":
        return {"ok":True,"exists":vault.exists(),"path":str(vault)}
    if action=="create":
        if vault.exists(): return {"ok":False,"error":"Vault already exists."}
        if len(pw)<10: return {"ok":False,"error":"Master password at least 10 characters."}
        vault.parent.mkdir(parents=True,exist_ok=True)
        r=cli("db-create","-p",str(vault),inp=pw+"\n"+pw+"\n")
        if r.returncode!=0:
            return {"ok":False,"error":(r.stderr or r.stdout).strip()[:300]}
        audit("vault.create",username)
        return {"ok":True,"message":f"KirraVault created at {vault} (KDBX, KeePassXC compatible)"}
    if not vault.exists():
        return {"ok":False,"error":"No vault yet — create one first."}
    if action=="list":
        r=cli("ls","-R",str(vault),inp=pw+"\n")
        if r.returncode!=0:
            return {"ok":False,"error":"Wrong master password or vault error."}
        entries=[l.strip() for l in r.stdout.splitlines() if l.strip()]
        return {"ok":True,"entries":entries}
    if action=="add":
        title=form.get("title",[""])[0].strip()
        user=form.get("entry_user",[""])[0].strip()
        entry_pw=form.get("entry_password",[""])[0]
        url=form.get("url",[""])[0].strip()
        if not re.match(r"^[A-Za-z0-9 ._@/-]+$",title):
            return {"ok":False,"error":"Invalid title."}
        r=cli("add","-u",user,"--url",url,"-p",str(vault),title,
              inp=pw+"\n"+entry_pw+"\n"+entry_pw+"\n")
        if r.returncode!=0:
            return {"ok":False,"error":(r.stderr or r.stdout).strip()[:300]}
        audit("vault.add",f"{username}:{title}")
        return {"ok":True,"message":f"Entry '{title}' saved in KirraVault."}
    if action=="show":
        title=form.get("title",[""])[0].strip()
        r=cli("show","-s",str(vault),title,inp=pw+"\n")
        if r.returncode!=0:
            return {"ok":False,"error":"Entry not found or wrong password."}
        audit("vault.show",f"{username}:{title}")
        return {"ok":True,"message":r.stdout.strip()}
    return {"ok":False,"error":"unknown action"}

def change_password(form):
    if DEMO: return {"ok": True, "message": "Demo: password not changed."}
    cfg = config(); rec = cfg.get("admin")
    if not rec: return {"ok": False, "error": "no admin account"}
    cur = form.get("current", [""])[0]; new = form.get("new", [""])[0]
    if not check_pw(cur, rec): return {"ok": False, "error": "Current password is wrong."}
    if len(new) < 8: return {"ok": False, "error": "New password at least 8 characters."}
    rec.update(hash_pw(new)); save_json(CONFIG_PATH, cfg); audit("profile.password", rec["username"])
    return {"ok": True, "message": "Password changed."}
def audit(action,detail=""):
    if DEMO: return
    cfg=config(); cfg.setdefault("audit",[]).append({"t":time.strftime("%Y-%m-%d %H:%M:%S"),"action":action,"detail":detail})
    cfg["audit"]=cfg["audit"][-500:]; save_json(CONFIG_PATH,cfg)
def bundle_compose(bundle_id):
    if bundle_id=="kirraoffice":
        # KirraOffice standalone: OnlyOffice document server ONLY, for
        # office-only installs. By default KirraOffice comes inside
        # KirraCloud (one shared document server on port 8082, same
        # JWT secret slot), so this card is not installed beside it.
        cfg=config(); nc=cfg.setdefault("nextcloud",{})
        jwt=nc.setdefault("onlyoffice_secret",secrets.token_hex(16))
        if not DEMO: save_json(CONFIG_PATH,cfg)
        return f"""services:
  onlyoffice:
    image: onlyoffice/documentserver:latest
    ports: ["8082:80"]
    environment: ["JWT_ENABLED=true","JWT_SECRET={jwt}"]
    volumes: ["./onlyoffice-data:/var/www/onlyoffice/Data","./onlyoffice-logs:/var/log/onlyoffice"]
    restart: unless-stopped
# KirraOffice: OnlyOffice document server (upstream credited).
# Default-installed inside KirraCloud; this standalone bundle is for
# office-only installs. Gate front door, HTTPS 8483.
"""
    if bundle_id=="nextcloud-onlyoffice":
        # If standalone KirraOffice already owns port 8082, reuse it
        # instead of starting a second document server that would
        # fail to bind (existing systems updating to the new
        # KirraCloud-by-default set).
        _office_standalone = (APPS_DIR/"kirraoffice"/"docker-compose.yml").exists()
        cfg=config(); nc=cfg.setdefault("nextcloud",{})
        secret=nc.setdefault("onlyoffice_secret",secrets.token_hex(16))
        admin_pw=nc.setdefault("admin_password",secrets.token_hex(12))
        if not DEMO: save_json(CONFIG_PATH,cfg)
        # Precompute the conditional blocks: nested f-strings reusing
        # the same triple quotes inside an f-string expression are
        # Python 3.12+ only (PEP 701) and are a SyntaxError on
        # Debian 12 / Python 3.11 (LXC + 32-bit ISO) — portal
        # crash-looped there (27 Dec). Keep this 3.11-safe.
        _depends = "" if _office_standalone else "    depends_on: [onlyoffice]"
        if _office_standalone:
            _office_block = ("# KirraOffice document server reused from "
                             "standalone KirraOffice (port 8082).")
        else:
            _office_block = f'''  onlyoffice:
    image: onlyoffice/documentserver:latest
    ports: ["8082:80"]
    environment: ["JWT_ENABLED=true","JWT_SECRET={secret}"]
    volumes: ["./onlyoffice-data:/var/www/onlyoffice/Data","./onlyoffice-logs:/var/log/onlyoffice"]
    restart: unless-stopped'''
        return f"""services:
  nextcloud:
    image: nextcloud:latest
    ports: ["8080:80"]
    environment:
      - NEXTCLOUD_TRUSTED_DOMAINS=*
      - NEXTCLOUD_ADMIN_USER=admin
      - NEXTCLOUD_ADMIN_PASSWORD={admin_pw}
      - ONLYOFFICE_URL=http://onlyoffice:80
    volumes: ["./nextcloud:/var/www/html","/home:/mnt/home","/srv:/mnt/srv","/mnt:/mnt/mnt"]
{_depends}
    restart: unless-stopped
{_office_block}
  kirracloud-https:
    image: nginx:alpine
    ports: ["8443:8443"]
    volumes: ["./nginx-https.conf:/etc/nginx/conf.d/default.conf:ro","/opt/kirranas/cert.pem:/etc/nginx/cert.pem:ro","/opt/kirranas/key.pem:/etc/nginx/key.pem:ro"]
    depends_on: [nextcloud]
    restart: unless-stopped
# Auto-configured by KirraNAS. Nextcloud admin: admin (password in KirraNAS
# config). After first start, KirraNAS runs the occ setup in
# scripts/nextcloud-setup.sh: ONLYOFFICE app + server http://onlyoffice:80
# with the JWT secret above, PDF viewer enabled, OIDC login via KirraNAS.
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
    if bundle_id=="dockhand":
        return """services:
  dockhand:
    image: fnsys/dockhand:latest
    ports: ["3000:3000"]
    environment: ["OIDC_AUTOLOGIN=true","NODE_EXTRA_CA_CERTS=/kirranas-ca.pem","SSL_CERT_FILE=/kirranas-ca.pem"]
    volumes: ["/var/run/docker.sock:/var/run/docker.sock","./dockhand-data:/app/data","/opt/kirranas/ca.pem:/kirranas-ca.pem:ro"]
    restart: unless-stopped
"""
    if bundle_id=="kirraphotos":
        client=oidc_client_for("photoprism"); host=lan_ip()
        return f"""services:
  photoprism:
    image: photoprism/photoprism:latest
    ports: ["2342:2342"]
    environment:
      - PHOTOPRISM_ADMIN_USER=admin
      - PHOTOPRISM_ADMIN_PASSWORD=kirraphotos
      - PHOTOPRISM_AUTH_MODE=password
      - PHOTOPRISM_SITE_TITLE=KirraPhotos
      - PHOTOPRISM_OIDC_URI=https://{host}:8768
      - PHOTOPRISM_OIDC_PROVIDER=KirraNAS
      - PHOTOPRISM_OIDC_REGISTER=true
      - PHOTOPRISM_OIDC_REDIRECT=true
      - PHOTOPRISM_INDEX_SCHEDULE=@every 3h
      - PHOTOPRISM_OIDC_CLIENT={client['client_id']}
      - PHOTOPRISM_OIDC_SECRET={client['client_secret']}
      - PHOTOPRISM_OIDC_SCOPES=openid profile email
      - PHOTOPRISM_OIDC_USERNAME=preferred_username
      - PHOTOPRISM_SITE_URL=https://{host}:8446/
      - SSL_CERT_FILE=/kirranas-ca.pem
    volumes: ["./storage:/photoprism/storage","/srv:/photoprism/originals","/home:/photoprism/originals/home","/home:/home","/srv:/srv","/mnt:/mnt","/opt/kirranas/ca.pem:/kirranas-ca.pem:ro"]
    restart: unless-stopped
  kirraphotos-https:
    image: nginx:alpine
    ports: ["8446:443"]
    volumes: ["/opt/kirranas/cert.pem:/etc/nginx/cert.pem:ro","/opt/kirranas/key.pem:/etc/nginx/key.pem:ro"]
    command: [\"sh\","-c",\"printf 'server{{listen 443 ssl;ssl_certificate /etc/nginx/cert.pem;ssl_certificate_key /etc/nginx/key.pem;client_max_body_size 0;location /{{proxy_pass http://photoprism:2342;proxy_set_header Host $$host;proxy_set_header X-Forwarded-Proto https;}}}}' > /etc/nginx/conf.d/default.conf && nginx -g 'daemon off;'\"]
    depends_on: [photoprism]
    restart: unless-stopped
"""
    if bundle_id=="jellyfin":
        return """services:
  jellyfin:
    image: jellyfin/jellyfin:latest
    ports: ["8096:8096"]
    volumes: ["./config:/config","./cache:/cache","/srv:/srv","/mnt:/mnt","/home:/home","/opt/kirranas/ca.pem:/kirranas-ca.pem:ro"]
    restart: unless-stopped
"""
    if bundle_id=="cosmos":
        return """services:
  cosmos:
    image: azukaar/cosmos-server:latest
    container_name: cosmos-server
    hostname: cosmos-server
    ports: ["8084:80","8444:443"]
    volumes: ["/var/run/docker.sock:/var/run/docker.sock","./config:/config","/:/mnt/host:ro"]
    restart: unless-stopped
"""
    if bundle_id=="kirrateam-vault":
        client=oidc_client_for("vaultwarden")
        host=lan_ip()
        return f"""services:
  vaultwarden:
    image: vaultwarden/server:latest
    ports: ["8222:80"]
    environment:
      - DOMAIN=https://{host}:8445
      - SIGNUPS_ALLOWED=true
      - SSO_ENABLED=true
      - SSO_ONLY=false
      - SSO_AUTHORITY=https://{host}:8768
      - SSO_CLIENT_ID={client['client_id']}
      - SSO_CLIENT_SECRET={client['client_secret']}
      - SSO_SCOPES=openid profile email
      - SSL_CERT_FILE=/kirranas-ca.pem
    volumes: ["./data:/data","/opt/kirranas/ca.pem:/kirranas-ca.pem:ro"]
    entrypoint: ["/bin/sh","-c","cat /kirranas-ca.pem >> /etc/ssl/certs/ca-certificates.crt && exec /vaultwarden"]
    restart: unless-stopped
  kirrateam-https:
    image: nginx:alpine
    ports: ["8445:8445"]
    volumes: ["./nginx-https.conf:/etc/nginx/conf.d/default.conf:ro","/opt/kirranas/cert.pem:/etc/nginx/cert.pem:ro","/opt/kirranas/key.pem:/etc/nginx/key.pem:ro"]
    depends_on: [vaultwarden]
    restart: unless-stopped
# KirraTeam Vault (upstream Vaultwarden): team organizations, collections,
# admin password reset and emergency access. KirraNAS SSO prewired.
"""
    if bundle_id=="duplicati":
        return """services:
  duplicati:
    image: duplicati/duplicati:latest
    ports: ["8200:8200"]
    volumes: ["./config:/config","/srv:/srv","/home:/home","/mnt:/mnt"]
    restart: unless-stopped
# Upstream Duplicati (MIT core; proprietary modules not used): encrypted,
# deduplicated, versioned backup. KirraNAS gate front door; set a Duplicati
# web password on first open. Credit: duplicati.com
"""
    if bundle_id=="urbackup":
        return """services:
  urbackup:
    image: uroni/urbackup-server:latest
    ports: ["55414:55414","55415:55415/udp","35623:35623/udp"]
    volumes: ["./data:/var/urbackup","/srv:/srv","/home:/home"]
    restart: unless-stopped
# Upstream UrBackup (AGPL-3.0): client/server file+image backup for
# Windows/Linux/macOS clients. KirraNAS gate front door; create its admin
# on first open, then add clients. Credit: urbackup.org
"""
    if bundle_id=="adguard":
        return """services:
  adguard:
    image: adguard/adguardhome:latest
    ports: ["53:53/tcp","53:53/udp","3000:3000","8083:80"]
    volumes: ["./work:/opt/adguardhome/work","./conf:/opt/adguardhome/conf"]
    restart: unless-stopped
"""
    if bundle_id=="kirraphotos-app":
        # KirraPhotos own app (Phase 1 viewer/archive/locked folder,
        # Rasel 25 Dec 2026): stdlib Python, app.py ships inside
        # KirraNAS at apps/kirraphotos-app/app.py (synced copy of the
        # KirraPhotos repo) so Docker/native installs work offline and
        # on the ISO. 64-bit full; 32-bit limited viewer+archive with
        # in-app warning (native install there — Docker is 64-bit).
        # Library folder is chosen in its /setup wizard; pools, homes
        # and mounts are visible so it can point at /srv/<pool>/...
        # Continue with KirraNAS = real OIDC SSO (Rasel 26 Dec: it used
        # to land on KirraPhotos' own login). First SSO sign-in
        # auto-provisions and auto-finds gallery folders — no setup.
        host=lan_ip()
        client=oidc_client_for("kirraphotos-app",
                               redirect_uri=f"https://{host}:8481/oidc/callback")
        return f"""services:
  kirraphotos-app:
    image: python:3.12-slim
    ports: ["8771:8771"]
    environment:
      - KIRRAPHOTOS_HOME=/opt/kirraphotos-data
      - KIRRAPHOTOS_OIDC_ISSUER=https://{host}:8768
      - KIRRAPHOTOS_OIDC_CLIENT_ID={client['client_id']}
      - KIRRAPHOTOS_OIDC_CLIENT_SECRET={client['client_secret']}
      - KIRRAPHOTOS_OIDC_REDIRECT_URI=https://{host}:8481/oidc/callback
      - KIRRAPHOTOS_OIDC_CA_FILE=/kirranas-ca.pem
    volumes: ["./data:/opt/kirraphotos-data","./app.py:/opt/kirraphotos/app.py:ro","/srv:/srv","/home:/home","/mnt:/mnt","/opt/kirranas/ca.pem:/kirranas-ca.pem:ro","/etc/localtime:/etc/localtime:ro"]
    command: ["sh","-c","command -v ffmpeg >/dev/null || (apt-get update -qq && apt-get install -y -qq ffmpeg) || true; python3 -c 'import PIL' 2>/dev/null || pip install -q pillow || true; exec python3 /opt/kirraphotos/app.py --port 8771"]
    restart: unless-stopped
"""
    if bundle_id in KIRRAPLAY_APPS:
        _mode,_port,_https=KIRRAPLAY_APPS[bundle_id]
        # KirraPlay family (Rasel 25-26 Dec 2026): KirraPlay player +
        # KirraMedia library + KirraCast casting, the DEFAULT media
        # bundle (Jellyfin stays as alternative). Stdlib Python app.py
        # + static/ ship inside KirraNAS (apps/kirraplaysuite/, synced
        # copy of KirraSyncAU/KirraPlaySuite) so Docker/native installs
        # work offline and on the ISO. Host networking: speaker
        # discovery (UPnP/DLNA announcements) does not cross container
        # port mapping, and speakers must fetch streams back. Backend
        # port 8772 (8771 is KirraPhotos); gate/HTTPS proxy 8482.
        # OIDC env prewired; own login + /setup wizard always available.
        host=lan_ip()
        client=oidc_client_for(bundle_id,
                               redirect_uri=f"https://{host}:{_https}/auth/oidc/callback")
        return f"""services:
  {bundle_id}:
    image: python:3.12-slim
    network_mode: host
    environment:
      - KIRRAPLAY_MODE={_mode}
      - KIRRAPLAY_HOME=/opt/kirraplaysuite-data
      - KIRRAPLAY_PORT={_port}
      - KIRRAPLAY_PUBLIC_URL=https://{host}:{_https}
      - KIRRAPLAY_BROWSE_ROOTS=/srv:/home:/mnt
      - KIRRAPLAY_OIDC_ISSUER=https://{host}:8768
      - KIRRAPLAY_OIDC_CLIENT_ID={client['client_id']}
      - KIRRAPLAY_OIDC_CLIENT_SECRET={client['client_secret']}
      - KIRRAPLAY_OIDC_REDIRECT_URI=https://{host}:{_https}/auth/oidc/callback
      - KIRRAPLAY_OIDC_CA_FILE=/kirranas-ca.pem
      - PATH=/opt/kirraplaysuite-data/tools:/usr/local/bin:/usr/bin:/bin
    volumes: ["./data:/opt/kirraplaysuite-data","./app.py:/opt/kirraplaysuite/app.py:ro","./static:/opt/kirraplaysuite/static:ro","/srv:/srv","/home:/home","/mnt:/mnt","/opt/kirranas/ca.pem:/kirranas-ca.pem:ro","/etc/localtime:/etc/localtime:ro"]
    command: ["sh","-c","mkdir -p /opt/kirraplaysuite-data/tools; export PATH=/opt/kirraplaysuite-data/tools:$PATH; command -v ffmpeg >/dev/null || (apt-get update -qq && apt-get install -y -qq ffmpeg curl unzip) || true; command -v yt-dlp >/dev/null || pip install -q --root-user-action=ignore yt-dlp || true; if ! command -v deno >/dev/null && ! command -v node >/dev/null; then case $(uname -m) in x86_64) _da=x86_64-unknown-linux-gnu;; aarch64) _da=aarch64-unknown-linux-gnu;; *) _da=;; esac; if [ -n \"$_da\" ]; then curl -fsSL https://github.com/denoland/deno/releases/latest/download/deno-$_da.zip -o /tmp/deno.zip && python3 -c \"import zipfile;zipfile.ZipFile('/tmp/deno.zip').extractall('/opt/kirraplaysuite-data/tools')\" && chmod +x /opt/kirraplaysuite-data/tools/deno || true; fi; fi; exec python3 /opt/kirraplaysuite/app.py --port {_port} --mode {_mode}"]
    restart: unless-stopped
"""

    if bundle_id in ("kirraencode","kirrabackup","kirrawatch"):
        # KirraEncode/KirraBackup/KirraWatch (Rasel 26 Dec 2026 install
        # fail): these were catalog entries running `python3 app.py`
        # in a bare python image with NO code mounted, so install
        # could never work. Now real bundles: app.py ships inside
        # KirraNAS (apps/<id>/app.py) and is bind-mounted, data in
        # ./data, pools/homes/mounts visible, gate + HTTPS proxy.
        _spec={"kirraencode":(8765,"ffmpeg","--port 8765 --home /opt/kirraencode-data"),
               "kirrabackup":(8766,"rclone openssh-client",
                               "--config /opt/kirrabackup-data/config.json --port 8766"),
               "kirrawatch":(8767,"","--config /opt/kirrawatch-data/config.json --port 8767")}[bundle_id]
        _port,_pkgs,_args=_spec
        _extra='    ports: ["8767:8767","5514:5514/udp","5514:5514/tcp"]\n' if bundle_id=="kirrawatch" else f'    ports: ["{_port}:{_port}"]\n'
        _install=(f"command -v {_pkgs.split()[0]} >/dev/null || "
                  f"(apt-get update -qq && apt-get install -y -qq {_pkgs}) || true; "
                  if _pkgs else "")
        return f"""services:
  {bundle_id}:
    image: python:3.12-slim
{_extra}    environment: ["KIRRAENCODE_HOME=/opt/kirraencode-data"]
    volumes: ["./data:/opt/{bundle_id}-data","./app.py:/opt/{bundle_id}/app.py:ro","/srv:/srv","/home:/home","/mnt:/mnt","/etc/localtime:/etc/localtime:ro"]
    command: ["sh","-c","{_install}exec python3 /opt/{bundle_id}/app.py {_args}"]
    restart: unless-stopped
"""
    if bundle_id=="kirranvr":
        host=lan_ip()
        # /etc/localtime mount: segment filenames/schedule use NAS local
        # time, matching the date picker (container default UTC broke
        # full-day/summary date matching, Rasel 25 Dec 2026).
        # Register the SSO client AND its redirect URI for this host up
        # front; gate/authorize self-heal it later if config is lost or
        # the NAS address changes (invalid_client, Rasel 25 Dec 2026).
        client=oidc_client_for("kirranvr",
                               redirect_uri=f"https://{host}:8448/oidc/callback")
        return f"""services:
  kirranvr:
    build: https://github.com/KirraSyncAU/KirraNVR.git
    network_mode: host
    environment:
      - KIRRANVR_HOME=/opt/kirranvr-data
      - KIRRANVR_OIDC_ISSUER=https://{host}:8768
      - KIRRANVR_OIDC_CLIENT_ID={client['client_id']}
      - KIRRANVR_OIDC_CLIENT_SECRET={client['client_secret']}
      - KIRRANVR_OIDC_CA_FILE=/kirranas-ca.pem
    volumes: [\"./data:/opt/kirranvr-data\",\"/srv:/srv\",\"/mnt:/mnt\",\"/home:/home\",\"/opt/kirranas/ca.pem:/kirranas-ca.pem:ro\",\"/etc/localtime:/etc/localtime:ro\"]
    restart: unless-stopped
"""
    return None
BUNDLES=[{"id":"kirraoffice","name":"KirraOffice (OnlyOffice documents)","port":8082,"description":"⭐ Default installed: KirraOffice document editing (OnlyOffice document server, upstream credited). It comes installed with KirraCloud below — one shared document server on port 8082, so there is nothing extra to install. Background document service — no dashboard app; office documents open from File Manager. This standalone card is only for office-only installs without KirraCloud."},
{"id":"nextcloud-onlyoffice","name":"KirraCloud (Nextcloud + KirraOffice)","port":8080,"description":"⭐ Default installed: your cloud files (Nextcloud) + KirraOffice document editing (OnlyOffice), prewired SSO + NAS mounts, File Manager documents open in the editor. Docker or native."},
{"id":"immich","name":"Immich Photos","port":2283,"description":"Photos bundle with database + redis."},
{"id":"adguard","name":"AdGuard Home","port":8083,"description":"DNS ad/malware filtering."},
{"id":"dockhand","name":"Dockhand","port":3000,"description":"Docker management alternative panel."},
{"id":"kirraphotos","name":"PhotoPrism (alternative photos)","port":2342,"description":"Alternative photo browser (upstream PhotoPrism, credited, auto-configured; 64-bit only). No folder setup inside PhotoPrism: it already watches pools (/srv) and home folders — put photos in a pool folder or ~/Photos (~/Pictures works), then click 🔍 Scan / Index photos here."},
{"id":"kirraphotos-app","name":"KirraPhotos","port":8771,"description":"⭐ Default installed: KirraPhotos own app: Timeline, Albums, Search, Favourites, cached thumbnail previews (video poster frames too), viewer, archive and encrypted locked folder. 64-bit full features; ⚠️ 32-bit limited mode — viewer + archive only, smaller pages, locked folder and later features (face recognition, AI search, video transcoding, RAW) are 64-bit only. Continue with KirraNAS lands straight in your gallery (SSO, folders found automatically — Timeline/Albums/Search/Favourites); own login/setup only for standalone. HTTPS on 8481."},
{"id":"kirraplay","name":"KirraPlay","port":8773,"description":"Player: music and video in the app, queues, playlists, resume, Play on… rooms. Standalone KirraPlay (also in KirraPlay Suite). No subscription, online metadata off by default. Docker (host networking for speaker discovery) or native; Continue with KirraNAS SSO or its own login. HTTPS on 8484."},
{"id":"kirramedia","name":"KirraMedia","port":8774,"description":"Library server: Movies, TV Shows, Music and Audio libraries with poster walls, scanning and search — the Jellyfin-like Kirra library, standalone (also in KirraPlay Suite). Browse-and-select folders, home/pools/shares visible. Docker or native; Continue with KirraNAS SSO or its own login. HTTPS on 8485."},
{"id":"kirracast","name":"KirraCast","port":8775,"description":"Discover and cast to network speakers and TVs (Sonos via local UPnP/DLNA), rooms and groups — standalone KirraCast (also in KirraPlay Suite). Docker (host networking) or native (recommended for discovery); Continue with KirraNAS SSO or its own login. HTTPS on 8486."},
{"id":"kirraplaysuite","name":"KirraPlay Suite (all three)","port":8772,"description":"All three in one bundle: KirraPlay player + KirraMedia music library + KirraCast discover/cast to network speakers and TVs (Sonos via local UPnP/DLNA). No subscription, no cloud account, online metadata off by default; your files and open streams only. Docker (host networking for speaker discovery) or native; Continue with KirraNAS SSO or its own login/setup wizard; pools, homes and mounts visible in the folder picker. Open via gatekeeper, HTTPS on 8482."},
{"id":"jellyfin","name":"Jellyfin (alternative media)","port":8096,"description":"Alternative media server (upstream Jellyfin, credited): movies, TV and music streaming. KirraPlay Suite is the KirraNAS default media bundle."},
{"id":"kirrateam-vault","name":"KirraTeam Vault (Vaultwarden)","port":8222,"description":"Team password manager: organizations, shared collections, admin reset. Login: click Use single sign-on, enter <kirranas-username>@kirranas.local"},
{"id":"duplicati","name":"Duplicati (encrypted versioned backup)","port":8200,"description":"Upstream Duplicati, credited: AES-256 encrypted, deduplicated, versioned backups with retention. Gate front door; set its web password first open."},
{"id":"urbackup","name":"UrBackup (PC image+file backup)","port":55414,"description":"Upstream UrBackup (AGPL), credited: client/server file and whole-disk image backup for Windows/Linux/macOS PCs. Gate front door; create admin first open."},
{"id":"kirranvr","name":"KirraNVR (cameras)","port":8770,"description":"Auto-discover ONVIF/RTSP cameras, one-click add with brand suggestions, live view grid, recording to pool/share with schedule + retention. Continue with KirraNAS SSO. Standalone: github.com/KirraSyncAU/KirraNVR"},
{"id":"pikistudio","name":"PikiStudio (video editor)","port":8768,"builtin":True,"description":"Free open-source video editor by Arib Mahmud, built into KirraNAS — no Docker, no setup, no separate account. Opens behind your KirraNAS login; import media from your pools/shares/home and save projects and exported videos back to the NAS. Optional Python/FFmpeg render engine built in (v0.6.0): background renders on the NAS with progress, cancel and preflight warnings; browser export always stays available."},
{"id":"kirraencode","name":"KirraEncode","port":8765,"description":"Safe x265 encoding queue: browse-and-select source/output folders on pools, homes and mounts, originals untouched, progress per job. Docker or native (ffmpeg included); open via gatekeeper, HTTPS on 8477."},
{"id":"kirrabackup","name":"KirraBackup","port":8766,"description":"Scheduled rclone backup (incremental/full/mirror) with Immich preset and restore; pools, homes and mounts visible. Docker or native (rclone included); open via gatekeeper, HTTPS on 8478. The in-portal KirraBackup & Sync module stays too."},
{"id":"kirrawatch","name":"KirraWatch","port":8767,"description":"Optional — not installed by default. Install from this card only if you choose. Firewall log dashboard for any firewall/router/server log (syslog UDP+TCP 5514) with Investigate, Cases, Agent Actions and weekly report. Docker or native; open via gatekeeper, HTTPS on 8479."}]

# App Store sections (Rasel, 26 Dec 2026): the Default section shows
# ONLY Kirra apps; every other bundle/catalog app is a normal app in
# the Other apps section, installed only if chosen. Default-installed
# (Rasel, 26 Dec 2026): KirraCloud, KirraOffice and KirraPhotos.
# KirraPlay Suite, KirraNVR, PikiStudio, KirraEncode, KirraBackup and
# KirraWatch stay in the Default section, installed only if chosen —
# KirraPlay Suite fixes ship in upcoming releases.
KIRRA_BUNDLE_IDS = ("kirraoffice", "nextcloud-onlyoffice",
                    "kirraphotos-app", "kirraplay", "kirramedia",
                    "kirracast", "kirraplaysuite", "kirranvr",
                    "kirraencode", "kirrabackup", "kirrawatch",
                    "kirrateam-vault", "pikistudio")
DEFAULT_INSTALLED_BUNDLES = ("nextcloud-onlyoffice", "kirraoffice",
                             "kirraphotos-app")  # Cloud + Office + Photos
def is_kirra_app(a):
    """True for Kirra's own apps (Default section). Upstream alternatives
    that once carried a Kirra name (PhotoPrism id kirraphotos, Jellyfin)
    and custom apps are normal apps, never default."""
    if not isinstance(a, dict) or a.get("custom"):
        return False
    if a.get("id") in KIRRA_BUNDLE_IDS:
        return True
    return str(a.get("category", "")).startswith("Kirra")
def app_store_bundle_sections(bundles=None):
    """(default_kirra_bundles_in_order, other_normal_bundles)."""
    pool = list(BUNDLES if bundles is None else bundles)
    by_id = {b["id"]: b for b in pool}
    default = [by_id[i] for i in KIRRA_BUNDLE_IDS if i in by_id]
    other = [b for b in pool if b["id"] not in KIRRA_BUNDLE_IDS]
    return default, other

# Bundles shown on the Desktop even before install (installable card), because
# their in-portal module exists first — KirraNVR cameras can be added in the
# dock module before the bundle (live view/recording engine) is installed.

# Install choice (Rasel 25 Dec 2026): every app that can run directly on
# the OS should offer Native (systemd) beside Docker — lighter, and the
# only option on 32-bit. Audit: kirranvr native now (Python+ffmpeg);
# others native-capable upstream but not yet wired = "planned" (shown
# honestly, Docker offered); immich/dockhand/cosmos are Docker-only.
NATIVE_SUPPORT={
 "kirranvr":{"status":"available","note":"Python + ffmpeg systemd service; works on 32-bit, no Docker needed."},
 "jellyfin":{"status":"available","note":"Native systemd (upstream portable build); amd64/arm64 — upstream has no 32-bit build, Docker also unavailable there."},
 "adguard":{"status":"available","note":"Native single binary systemd service; works on 32-bit."},
 "kirrateam-vault":{"status":"available","note":"Native systemd via upstream apt package where available (amd64/arm64); no 32-bit upstream build."},
 "kirraphotos":{"status":"available","note":"Native PhotoPrism binary systemd; amd64/arm64 — upstream has no 32-bit build."},
 "kirraplaysuite":{"status":"available","note":"Native Python systemd service (recommended for speaker discovery), no Docker; works on 32-bit (library scan/audio conversion slower)."},
 "kirraplay":{"status":"available","note":"Native Python systemd service, no Docker; works on 32-bit."},
 "kirramedia":{"status":"available","note":"Native Python systemd service, no Docker; works on 32-bit (scanning slower)."},
 "kirracast":{"status":"available","note":"Native Python systemd service (recommended for speaker discovery), no Docker; works on 32-bit."},
 "kirraphotos-app":{"status":"available","note":"Native Python systemd service, no Docker; 64-bit full (viewer/archive/locked folder), ⚠️ 32-bit limited viewer + archive only with in-app warning — locked folder and later features are 64-bit only."},
 "duplicati":{"status":"available","note":"Native systemd (upstream package); amd64/arm64."},
 "urbackup":{"status":"available","note":"Native apt package systemd service."},
 "kirraoffice":{"status":"planned","note":"OnlyOffice document server native package is amd64-only upstream; Docker is the supported install for now (64-bit). No 32-bit build."},
 "nextcloud-onlyoffice":{"status":"available","note":"Native Nextcloud (PHP+web server) systemd; OnlyOffice document server native package amd64, otherwise Nextcloud office editing via Docker."},
 "immich":{"status":"docker-only","note":"Multi-service (DB/redis/ML); Docker only."},
 "dockhand":{"status":"docker-only","note":"Manages Docker itself; Docker only."},
 "cosmos":{"status":"docker-only","note":"Manages Docker itself; Docker only."},
 "kirraencode":{"status":"available","note":"Native Python + ffmpeg systemd service; works on 32-bit (encoding slower)."},
 "kirrabackup":{"status":"available","note":"Native Python + rclone systemd service; works on 32-bit."},
 "kirrawatch":{"status":"available","note":"Native Python systemd service; works on 32-bit."},
 "pikistudio":{"status":"builtin","note":"Built into KirraNAS — zero setup, no Docker, works on 32-bit. Render engine built in by default; native/Docker service optional."},
 # Catalog (Other apps) native — Rasel 27 Dec 2026: other apps must
 # offer native beside Docker too, e.g. MeTube.
 "metube":{"status":"available","note":"Native Python + yt-dlp/ffmpeg systemd service (upstream MeTube, credited); downloads to the app data folder. 64-bit (UI build needs Node 22)."},
 "filebrowser":{"status":"available","note":"Native single-binary systemd service; works on 32-bit."},
 "syncthing":{"status":"available","note":"Native apt package systemd service; works on 32-bit."},
 "qbittorrent":{"status":"available","note":"Native qbittorrent-nox systemd service; works on 32-bit."},
 "gitea":{"status":"available","note":"Native single-binary systemd service; amd64/arm64 (upstream also ships 32-bit)."},
 "uptimekuma":{"status":"available","note":"Native Node systemd service; 64-bit."},
 "vaultwarden":{"status":"available","note":"Native systemd via upstream apt package where available (amd64/arm64); no 32-bit upstream build."},
 "grafana":{"status":"available","note":"Native apt package systemd service (Grafana repo); amd64/arm64."},
 "photoprism":{"status":"available","note":"Native PhotoPrism binary systemd; amd64/arm64 — upstream has no 32-bit build."},
 "nextcloud":{"status":"available","note":"Native Nextcloud (PHP+web server) systemd; works on 32-bit."}}
def install_modes(bundle_id):
    """{'docker':bool,'native':'available|planned|docker-only|builtin','note':str}"""
    if bundle_id=="pikistudio":
        return {"docker":False,"native":"builtin",
                "note":"Built into KirraNAS — zero setup, no Docker, works on 32-bit NAS-only too. Python render engine built in (FFmpeg); optional native systemd/Docker service on loopback."}
    n=NATIVE_SUPPORT.get(bundle_id,{"status":"docker-only","note":"Docker install."})
    return {"docker":True,"native":n["status"],"note":n["note"]}
def native_available(bundle_id):
    return NATIVE_SUPPORT.get(bundle_id,{}).get("status")=="available"

DASHBOARD_ALWAYS_BUNDLES={"kirranvr"}
# Background services with no dashboard card (Rasel, 26 Dec 2026):
# KirraOffice only opens office documents from File Manager — it is
# not an app to launch from the dashboard.
DASHBOARD_HIDDEN_BUNDLES={"kirraoffice"}

def dashboard_bundle_apps(st, cfg, apps_dir=None, port_open=None, running_names=None):
    """Bundle cards for Desktop Installed Apps with live status.

    A bundle counts as installed when state says so, its compose file exists,
    or its port is already listening (e.g. installed outside the portal).
    KirraNVR also appears when cameras were added in the module, and always
    as an installable card so users can find/open it from the dashboard.
    Returns copies annotated _installed/_running/_configured."""
    base = Path(apps_dir) if apps_dir else APPS_DIR
    check_port = port_open if port_open is not None else _port_open
    names = running_names or set()
    cameras = bool((cfg or {}).get("nvr", {}).get("cameras"))
    out = []
    for b in BUNDLES:
        if b["id"] in DASHBOARD_HIDDEN_BUNDLES:
            continue
        rec = (st or {}).get(b["id"], {})
        compose = base / b["id"] / "docker-compose.yml"
        if b.get("builtin"):
            # Built-in apps (PikiStudio) ship with KirraNAS and are served
            # by the portal itself: installed+running whenever their
            # files are present, on every architecture (incl. NAS-only).
            installed = ((Path(apps_dir) if apps_dir else EMBEDDED_APPS_DIR)/b["id"]/"index.html").exists()
            running = installed
            configured = False
            if installed:
                out.append(dict(b, _installed=True, _running=True,
                                _configured=False, _mode="builtin"))
            continue
        running = bool(rec.get("running")) or any(b["id"].split("-")[0] in n for n in names) \
            or bool(check_port(b["port"]))
        installed = bool(rec.get("installed")) or compose.exists() or running or (base/b["id"]/"native"/"installed.json").exists()
        configured = cameras if b["id"] == "kirranvr" else False
        if installed or configured or b["id"] in DASHBOARD_ALWAYS_BUNDLES:
            out.append(dict(b, _installed=installed, _running=running and installed,
                            _configured=configured, _mode=rec.get("mode","docker")))
    return out

# --- KirraNAS gatekeeper landing (/gate/<app>) ---
# Design (Rasel, 24 Dec 2026): every app opens through a KirraNAS landing
# page with two choices:
#   [Continue with KirraNAS]  OIDC SSO as the NAS user. KirraNAS manages the
#                             account; NAS home folder, pools and shares are
#                             visible in the app where it supports them.
#   [Continue with <App> login] the app's original login. App-only account,
#                             no NAS user management, NAS mounts NOT visible
#                             to those users.
# Apps without OIDC: Continue with KirraNAS verifies the KirraNAS session
# first (front door), then opens the app's own login.
SSO_OPEN_PATHS={"nextcloud-onlyoffice":"/apps/user_oidc/login/1",
    "nextcloud":"/apps/user_oidc/login/1",
    "jellyfin":"/sso/OID/start/KirraNAS",
    "kirraphotos":"/api/v1/oidc/login","photoprism":"/api/v1/oidc/login",
    "grafana":"/login/generic_oauth","gitea":"/user/oauth2/KirraNAS",
    "paperless":"/accounts/oidc/kirranas/login/",
    "openwebui":"/oauth/oidc/login","dockhand":"/",
    "kirrateam-vault":"/#/sso","vaultwarden":"/#/sso","immich":"/","kirranvr":"/oidc/login","kirraplaysuite":"/auth/oidc/login","kirraplay":"/auth/oidc/login","kirramedia":"/auth/oidc/login","kirracast":"/auth/oidc/login","kirraphotos-app":"/oidc/login"}
# CasaOS itself only serves HTTP (3868). KirraNAS fronts it with an HTTPS
# reverse proxy on 8447 using the KirraNAS certificate (Rasel, 25 Dec 2026:
# "casaos is on http, should we leave it on http or https" — HTTPS via gate,
# plain HTTP 3868 kept as LAN fallback, never port-forward either).
CASAOS_HTTP_PORT=3868
CASAOS_HTTPS_PORT=8447
GATE_PORTS={"nextcloud-onlyoffice":(8443,"https"),"kirrateam-vault":(8445,"https"),
    "kirraphotos":(8446,"https"),"cosmos":(8444,"https"),
    "webmin":(10000,"https"),"casaos":(CASAOS_HTTPS_PORT,"https")}
# Everything HTTPS (Rasel, 25 Dec 2026: "we should have everything on
# https specially kirra apps"). Apps that only serve HTTP get a
# KirraNAS in-process HTTPS reverse proxy (KirraNAS certificate, same
# engine as CasaOS 8447) on a stable assigned port; the gate and
# Installed Apps always link HTTPS. Plain HTTP backend ports stay as
# LAN fallback only — never port-forward either. Already-HTTPS apps:
# portal 8768, KirraCloud 8443, Cosmos 8444, KirraTeam Vault 8445,
# KirraPhotos 8446, CasaOS proxy 8447, Webmin 10000, PikiStudio via
# portal. Non-web services (databases, Redis, Tailscale) have no web
# UI to proxy and keep their native protocol ports.
# id -> (https_port, [backend http ports in preference order])
HTTPS_PROXY_PORTS={
 "kirranvr":(8448,[8770]),"immich":(8449,[2283]),"jellyfin":(8450,[8096]),
 "dockhand":(8451,[3000]),"adguard":(8452,[8083,3000,8088]),
 "duplicati":(8453,[8200]),"urbackup":(8454,[55414]),
 "plex":(8455,[32400]),"emby":(8456,[8097]),"metube":(8457,[8087]),
 "onlyoffice":(8458,[8082]),"kirraoffice":(8483,[8082]),"filebrowser":(8459,[8084]),
 "paperless":(8460,[8000]),"syncthing":(8461,[8384]),"pihole":(8462,[8081]),
 "wazuh":(8463,[5601]),"homeassistant":(8464,[8123]),
 "qbittorrent":(8465,[8085]),"sonarr":(8466,[8989]),"radarr":(8467,[7878]),
 "prowlarr":(8468,[9696]),"gitea":(8469,[3002]),"wordpress":(8470,[8086]),
 "uptimekuma":(8471,[3003]),"grafana":(8472,[3004]),"portainer":(8473,[9000]),
 "ollama":(8474,[11434]),"openwebui":(8475,[3006]),
 "anythingllm":(8476,[3005]),"kirraencode":(8477,[8765]),
 "kirrabackup":(8478,[8766]),"kirrawatch":(8479,[8767]),
 "nextcloud":(8480,[8080]),"photoprism":(8446,[2342]),
 "kirraphotos-app":(8481,[8771]),"kirraplaysuite":(8482,[8772]),"kirraplay":(8484,[8773]),"kirramedia":(8485,[8774]),"kirracast":(8486,[8775]),
 "vaultwarden":(8445,[8083,8222])}
NON_WEB_APPS={"mariadb","postgresql","redis","tailscale"}
# Backends that themselves speak HTTPS (self-signed): proxy wraps TLS
# to them without verification (same NAS, loopback only).
HTTPS_BACKEND_TLS={"wazuh"}
CUSTOM_HTTPS_BASE=8500

def _custom_https_port(app, cfg=None):
    """Stable HTTPS proxy port for a custom app, allocated + persisted."""
    if app.get("https_port"):
        return int(app["https_port"])
    cfg=cfg if cfg is not None else config()
    used={int(a["https_port"]) for a in cfg.get("custom_apps",[])
          if isinstance(a,dict) and a.get("https_port")}
    port=CUSTOM_HTTPS_BASE
    while port in used: port+=1
    app["https_port"]=port
    if not DEMO:
        try:
            apps=[a for a in cfg.get("custom_apps",[]) if a.get("id")!=app["id"]]+[app]
            cfg["custom_apps"]=apps; save_json(CONFIG_PATH,cfg)
        except Exception: pass
    return port

def https_proxy_registry(cfg=None):
    """{app_id: {https_port, backends, name}} for every proxied app,
    including custom apps. CasaOS (8447) is included for uniformity;
    its supervisor remains the same engine."""
    reg={}
    names={}
    try:
        for a in all_apps()+BUNDLES+GATE_PANELS: names.setdefault(a["id"],a["name"])
    except Exception: pass
    for app_id,(https_port,backends) in HTTPS_PROXY_PORTS.items():
        reg[app_id]={"https_port":https_port,"backends":list(backends),
                     "name":names.get(app_id,app_id),
                     "backend_tls":app_id in HTTPS_BACKEND_TLS}
    reg["casaos"]={"https_port":CASAOS_HTTPS_PORT,"backends":[CASAOS_HTTP_PORT],
                   "name":"CasaOS","backend_tls":False}
    cfg=cfg if cfg is not None else config()
    for a in cfg.get("custom_apps",[]) or []:
        if isinstance(a,dict) and a.get("port"):
            reg[a["id"]]={"https_port":_custom_https_port(a,cfg),
                          "backends":[int(a["port"])],
                          "name":a.get("name",a["id"]),"backend_tls":False}
    return reg

def app_https_endpoint(app):
    """(port, scheme) the gate should link for an app dict."""
    app_id=app["id"]
    if app_id in GATE_PORTS: return GATE_PORTS[app_id]
    reg=https_proxy_registry()
    if app_id in reg: return (reg[app_id]["https_port"],"https")
    if app.get("custom") and app.get("port"):
        return (_custom_https_port(app),"https")
    return (app["port"],"http")  # non-web services only
GATE_PANELS=[]  # CasaOS/Webmin/Cosmos removed (Rasel 27 Dec): System Tools is KirraNAS own

# --- App icons (inline SVG, Lucide-style stroke icons, ISC-licensed style) ---
# No CDN: icons must render on an offline NAS and on the gatekeeper page.
# Rasel (25 Dec 2026): relevant app icon, never a bare letter initial.
_ICON_PATHS={
 "cctv":'<rect x="2" y="7" width="13" height="10" rx="2"/><path d="m15 10 7-3v10l-7-3"/><circle cx="8.5" cy="12" r="2"/>',
 "briefcase":'<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18"/>',
 "image":'<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/>',
 "film":'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m10 9 5 3-5 3z"/>',
 "key":'<circle cx="8" cy="16" r="4"/><path d="m11 13 9-9M17 5l3 3M14 8l2 2"/>',
 "shield":'<path d="M12 3l7 3v5c0 5-3.5 8-7 10-3.5-2-7-5-7-10V6z"/><path d="m9 12 2 2 4-4"/>',
 "box":'<path d="M12 3l9 5v8l-9 5-9-5V8z"/><path d="m3 8 9 5 9-5M12 13v8"/>',
 "house":'<path d="m3 11 9-8 9 8"/><path d="M5 10v10h14V10M10 20v-6h4v6"/>',
 "globe":'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a15 15 0 0 1 0 18 15 15 0 0 1 0-18"/>',
 "settings":'<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9 17 7M7 17l-2.1 2.1"/>',
 "database":'<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
 "cloud":'<path d="M6 19a4 4 0 0 1-.9-7.9A6 6 0 0 1 17.7 9 4.5 4.5 0 0 1 17 19z"/>',
 "download":'<path d="M12 3v12M7 11l5 5 5-5M4 21h16"/>',
 "activity":'<path d="M3 12h4l3 8 4-16 3 8h4"/>',
 "chart":'<path d="M5 20v-6M12 20V6M19 20v-9M3 20h18"/>',
 "bot":'<rect x="4" y="8" width="16" height="12" rx="2"/><path d="M12 8V4"/><circle cx="12" cy="3" r="1"/><circle cx="9" cy="14" r="1"/><circle cx="15" cy="14" r="1"/>',
 "git":'<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="8" r="2.5"/><path d="M6 8.5v7M18 10.5c0 5-6 3-9 5"/>',
 "layout":'<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M9 21V9"/>',
 "sync":'<path d="M21 12a9 9 0 1 1-2.6-6.4M21 3v6h-6"/>',
 "file":'<path d="M6 2h8l4 4v16H6z"/><path d="M14 2v4h4M9 13h6M9 17h6"/>',
 "eye":'<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
 "server":'<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>',
 "archive":'<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9M10 13h4"/>',
 "monitor":'<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',
 "wifi":'<path d="M5 12a10 10 0 0 1 14 0M8.5 15.5a5 5 0 0 1 7 0"/><circle cx="12" cy="19" r="1"/>',
}
_APP_ICON_BY_ID={
 "kirranvr":"cctv","kirraoffice":"briefcase","nextcloud-onlyoffice":"cloud","nextcloud":"cloud",
 "onlyoffice":"briefcase","kirraphotos":"image","photoprism":"image",
 "kirraphotos-app":"image","kirraplaysuite":"film","kirraplay":"film","kirramedia":"film","kirracast":"film",
 "immich":"image","jellyfin":"film","plex":"film","emby":"film",
 "metube":"download","kirrateam-vault":"key","vaultwarden":"key",
 "dockhand":"box","portainer":"box","adguard":"shield","pihole":"shield",
 "wazuh":"shield","casaos":"house","homeassistant":"house","cosmos":"globe",
 "webmin":"settings","duplicati":"archive","urbackup":"archive",
 "kirrabackup":"archive","filebrowser":"file","paperless":"file",
 "syncthing":"sync","tailscale":"wifi","qbittorrent":"download",
 "sonarr":"film","radarr":"film","prowlarr":"activity","gitea":"git",
 "wordpress":"layout","uptimekuma":"activity","grafana":"chart",
 "mariadb":"database","postgresql":"database","redis":"database",
 "ollama":"bot","openwebui":"bot","anythingllm":"bot",
 "kirraencode":"film","kirrawatch":"eye","pikistudio":"film",
}
_CATEGORY_ICONS={"Photos":"image","Media":"film","Files & Documents":"file",
 "Network & Security":"shield","Smart Home":"house","Downloads":"download",
 "Developer":"git","Monitoring":"activity","Database":"database","AI":"bot",
 "Kirra Built-in":"box"}

def app_icon_name(app_id="", name="", category=""):
    if app_id in _APP_ICON_BY_ID:
        return _APP_ICON_BY_ID[app_id]
    hay=(app_id+" "+name).lower()
    for key,icon in (("nvr","cctv"),("camera","cctv"),("photo","image"),
                     ("office","briefcase"),("vault","key"),("password","key"),
                     ("backup","archive"),("media","film"),("movie","film"),
                     ("docker","box"),("cloud","cloud"),("dns","shield"),
                     ("panel","monitor")):
        if key in hay:
            return icon
    return _CATEGORY_ICONS.get(category,"box")

def app_icon_svg(app_id="", name="", category="", size=18):
    """Inline SVG icon for an app — relevant type icon, never a letter."""
    paths=_ICON_PATHS[app_icon_name(app_id,name,category)]
    return (f'<svg class=licon width="{size}" height="{size}" viewBox="0 0 24 24" '
            f'fill="none" stroke="currentColor" stroke-width="2" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            f'{paths}</svg>')

def optional_bundle_not_installed(app_id):
    """True for an optional bundle (e.g. KirraWatch) that the user has
    not chosen to install yet. Opening it must show a friendly
    'optional, install from App Store' page — never redirect to the
    HTTPS proxy backend (8479 -> 8767) which answers 404/refused
    when nothing is installed. KirraWatch is optional, NOT default:
    it is not in DEFAULT_INSTALLED_BUNDLES and ensure_default_apps
    never installs it."""
    if DEMO or app_id in DEFAULT_INSTALLED_BUNDLES: return False
    bundle=next((b for b in BUNDLES if b["id"]==app_id),None)
    if not bundle or bundle.get("builtin"): return False
    try:
        st=(state().get("apps",{}) or {}).get(app_id,{})
        if st.get("installed"): return False
    except Exception: pass
    if (APPS_DIR/app_id/"native"/"installed.json").exists(): return False
    if (APPS_DIR/app_id/"docker-compose.yml").exists(): return False
    try:
        if _port_open(int(bundle["port"])): return False
    except Exception: pass
    return True

def gate_app(app_id):
    candidates=[a for a in all_apps()+BUNDLES+GATE_PANELS if a["id"]==app_id]
    if not candidates: return None
    a=candidates[0]
    if len(candidates)>1:
        # Bundle/catalog twins (adguard, immich, jellyfin…): prefer the
        # bundle when it is the installed one (its backend port differs
        # for AdGuard: bundle UI 8083 vs catalog setup 3000).
        try:
            st=(state().get("apps",{}) or {}).get(app_id,{})
            bundle=next((c for c in candidates if c in BUNDLES),None)
            if bundle and (st.get("bundle") or
                           (APPS_DIR/app_id/"native"/"installed.json").exists()):
                a=bundle
        except Exception: pass
    port,scheme=app_https_endpoint(a)
    return {"id":app_id,"name":a["name"],"port":port,"scheme":scheme,
            "backend_port":a["port"],
            "builtin":bool(a.get("builtin")),
            "logo":a.get("logo_url",""),
            "icon":app_icon_name(app_id,a["name"],a.get("category","")),
            "icon_svg":app_icon_svg(app_id,a["name"],a.get("category",""),44),
            "sso_path":SSO_OPEN_PATHS.get(app_id)}

APP_LOGIN_PATHS={"kirraphotos":"/library/login","photoprism":"/library/login","kirraphotos-app":"/login"}
def gate_url(app, host, go, username=""):
    if app["id"]=="pikistudio":
        # Built-in: served by this portal behind the KirraNAS session.
        return "/apps/pikistudio/"
    path=APP_LOGIN_PATHS.get(app["id"],"/") if go=="app" else "/"
    if go=="sso" and app["sso_path"]:
        path=app["sso_path"]
        if app["id"] in ("kirrateam-vault","vaultwarden") and username:
            from urllib.parse import quote as _q
            path="/#/sso?identifier="+_q(username+"@kirranas.local")
    return f"{app['scheme']}://{host}:{app['port']}{path}"

# --- PikiStudio built-in app (v0.5.0 editor, KirraNAS 0.3.3) ---
# Concept and creation: Arib Mahmud. The editor is a static web app
# shipped in apps/pikistudio/ and served by this portal at
# /apps/pikistudio/ behind the KirraNAS session — no Docker, no
# separate account, works in NAS-only mode. Its NAS picker uses the
# /api/pikistudio/* endpoints below, which enforce per-user rules on
# top of the File Manager roots: normal users see only their own home
# folder, configured share read/write permissions are honoured, and
# writes land atomically (temp file + rename) owned by the user.
PIKISTUDIO_DIR = EMBEDDED_APPS_DIR / "pikistudio"
_PIKI_MEDIA = {".mp4":"video",".webm":"video",".mov":"video",".mkv":"video",
    ".m4v":"video",".avi":"video",".png":"image",".jpg":"image",
    ".jpeg":"image",".gif":"image",".webp":"image",".svg":"image",
    ".mp3":"audio",".wav":"audio",".ogg":"audio",".m4a":"audio",
    ".aac":"audio",".flac":"audio"}

def _user_groups(username):
    username=canonical_username(username)
    groups=set()
    try:
        pw=pwd.getpwnam(username)
        groups.add(grp.getgrgid(pw.pw_gid).gr_name)
    except Exception:
        pass
    try:
        for g in grp.getgrall():
            if username in (g.gr_mem or []):
                groups.add(g.gr_name)
    except Exception:
        pass
    return groups

def pikistudio_allowed(raw, username, role, write=False):
    """(Path, error) — permission-respecting path check for PikiStudio."""
    path=_safe_path(raw)
    if path is None:
        return None, "Path is outside the NAS folders PikiStudio can use (pools /srv, mounts & shares /mnt, home folders /home)."
    if DEMO:
        return path, ""
    admin = (role=="admin")
    if str(path)=="/home" or str(path).startswith("/home/"):
        if not admin and str(path)!="/home/"+username \
                and not str(path).startswith("/home/"+username+"/"):
            return None, "You can only use your own home folder in PikiStudio."
    # Configured share permissions: the most specific matching share wins.
    best=None
    for sh in config().get("shares",[]):
        try:
            sp=str(Path(sh.get("path","")).resolve())
        except Exception:
            continue
        if str(path)==sp or str(path).startswith(sp+"/"):
            if best is None or len(sp)>len(str(Path(best.get("path","")).resolve())):
                best=sh
    if best is not None and not admin:
        if write and best.get("readonly"):
            return None, f"Share '{best.get('name','')}' is read-only."
        perms=_share_perms(best)
        if (perms["users"] or perms["groups"]) and not best.get("guest"):
            mode=_casefold_lookup(perms["users"],username)[1]
            if mode is None:
                ug=_user_groups(username)
                modes=[m for g,m in perms["groups"].items() if g in ug]
                mode="rw" if "rw" in modes else ("ro" if "ro" in modes else
                      ("deny" if "deny" in modes else None))
            if mode=="deny" or mode is None:
                return None, f"You do not have access to share '{best.get('name','')}'."
            if write and mode!="rw":
                return None, f"You have read-only access to share '{best.get('name','')}'."
    return path, ""

def pikistudio_me(username, role):
    home=f"/home/{username}" if username else "/home"
    shortcuts=[{"name":"🏠 My home","path":home},
               {"name":"🗄️ Pools (/srv)","path":"/srv"},
               {"name":"🔗 Mounts & shares (/mnt)","path":"/mnt"}]
    seen={s["path"] for s in shortcuts}
    for sh in config().get("shares",[]):
        sp=sh.get("path","")
        if sp and sp not in seen and _safe_path(sp) is not None:
            _,err=pikistudio_allowed(sp,username,role)
            if not err:
                shortcuts.append({"name":"📁 "+str(sh.get("name","Share")),"path":sp})
                seen.add(sp)
    return {"ok":True,"app":"pikistudio","username":username or "demo",
            "role":role or "user","home":home,"shortcuts":shortcuts,
            "credit":"Concept and creation: Arib Mahmud"}

def pikistudio_list(raw, username, role):
    if DEMO:
        r=list_files(raw or "/srv")
        for e in r.get("entries",[]):
            e["media"]=_PIKI_MEDIA.get(Path(e["name"]).suffix.lower())
        return {"ok":True,**r}
    path,err=pikistudio_allowed(raw or f"/home/{username}",username,role)
    if err:
        return {"ok":False,"error":err}
    if not path.is_dir():
        return {"ok":False,"error":f"Not a folder: {path}"}
    entries=[]
    for child in sorted(path.iterdir(),key=lambda c:(not c.is_dir(),c.name.lower())):
        try:
            st=child.stat()
            entries.append({"name":child.name,"dir":child.is_dir(),
                "size":None if child.is_dir() else st.st_size,
                "mtime":time.strftime("%Y-%m-%d %H:%M",time.localtime(st.st_mtime)),
                "media":None if child.is_dir() else _PIKI_MEDIA.get(child.suffix.lower())})
        except OSError:
            entries.append({"name":child.name,"dir":False,"size":None,"mtime":"","media":None})
    parent=str(path.parent)
    _,perr=pikistudio_allowed(parent,username,role)
    return {"ok":True,"path":str(path),"parent":None if perr else parent,
            "entries":entries}

# --- PikiStudio Python render engine (v0.6.0) ---
# Built-in by default: pikirender.py ships in apps/pikistudio/ and runs
# in-process (FFmpeg from the KirraNAS installer), zero setup, works in
# NAS-only mode. Optional native systemd / Docker service on loopback
# 127.0.0.1:8771: set config.json
#   "pikistudio_render": {"mode": "native"|"docker",
#                         "url": "http://127.0.0.1:8771", "token": "..."}
# and KirraNAS proxies render API calls to it with the shared token and
# the signed-in owner. Either way jobs are private (owner/admin only),
# media paths go through pikistudio_allowed, device media uploads into
# the job's private staging folder, and remote URLs are never fetched.
_PIKIRENDER = None
_RENDER_MANAGER = None

def _pikirender():
    global _PIKIRENDER
    if _PIKIRENDER is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "pikirender", PIKISTUDIO_DIR / "pikirender.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _PIKIRENDER = mod
    return _PIKIRENDER

def pikistudio_render_config():
    cfg = (config().get("pikistudio_render") or {}) if not DEMO else {}
    mode = str(cfg.get("mode") or "builtin").lower()
    if mode not in ("builtin", "native", "docker", "off"):
        mode = "builtin"
    return {"mode": mode, "url": str(cfg.get("url") or "http://127.0.0.1:8771"),
            "token": str(cfg.get("token") or "")}

def _render_validate(raw, write=False, owner=None, role=None):
    return pikistudio_allowed(raw, owner or ("demo" if DEMO else ""),
                              role or ("admin" if DEMO else "user"),
                              write=write)

def _render_mirror(public):
    # Generic label only: the shared task bar is visible to every
    # signed-in user, so never put owner/project/path here.
    JOBS[public["id"]] = {
        "id": public["id"], "kind": "pikistudio-render",
        "label": "PikiStudio render", "started": public.get("started"),
        "pct": public.get("pct", 0), "stage": public.get("stage", ""),
        "done": bool(public.get("done")), "ok": public.get("ok"),
        "finished": time.time() if public.get("done") else None}

def _render_chown(path, username):
    try:
        pw = pwd.getpwnam(username)
        os.chown(path, pw.pw_uid, pw.pw_gid)
    except Exception:
        pass

def pikistudio_render_manager():
    global _RENDER_MANAGER
    if _RENDER_MANAGER is None:
        data_dir = (Path("/tmp/kirranas-pikirender-demo") if DEMO
                    else PIKISTUDIO_DIR / "data" / "render")
        _RENDER_MANAGER = _pikirender().JobManager(
            data_dir, _render_validate, audit=audit,
            chown=_render_chown, mirror=_render_mirror)
    return _RENDER_MANAGER

def pikistudio_render_health():
    cfg = pikistudio_render_config()
    if cfg["mode"] == "off":
        return {"ok": False, "error": "Render engine is turned off in KirraNAS config.",
                "mode": "off"}
    if cfg["mode"] in ("native", "docker"):
        try:
            status, payload = _render_proxy("GET", "/api/pikistudio/render/health",
                                            "health", "user")
            payload = dict(payload or {})
            payload["mode"] = cfg["mode"]
            return payload
        except Exception as ex:
            return {"ok": False, "mode": cfg["mode"],
                    "error": f"Render service ({cfg['mode']}) is not reachable: {ex}"}
    health = _pikirender().health()
    health["mode"] = "builtin"
    return health

def _render_proxy(method, path, username, role, body=None, content_type=None):
    """Forward one render API call to the native/Docker service."""
    import http.client
    from urllib.parse import urlparse as _up
    cfg = pikistudio_render_config()
    u = _up(cfg["url"])
    conn = http.client.HTTPConnection(u.hostname or "127.0.0.1",
                                      u.port or 8771, timeout=120)
    headers = {"X-Piki-Token": cfg["token"], "X-Piki-Owner": username or "",
               "X-Piki-Role": role or "user"}
    if content_type:
        headers["Content-Type"] = content_type
    if body is not None:
        headers["Content-Length"] = str(len(body))
    conn.request(method, path, body=body, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        payload = json.loads(raw or b"{}")
    except Exception:
        payload = {"ok": False, "error": "render service returned invalid JSON"}
    return resp.status, payload

# --- CasaOS HTTPS reverse proxy (8447 -> http://127.0.0.1:3868) ---
# Stdlib only, in-process: no nginx/Docker dependency, works on a fresh
# install the moment CasaOS appears. Raw relay after header rewrite, so
# WebSockets, chunked responses and SSE all pass through. One request per
# TLS connection (Connection: close) except protocol upgrades.
def _read_http_head(sock, limit=65536):
    buf=b""
    while b"\r\n\r\n" not in buf:
        chunk=sock.recv(4096)
        if not chunk:
            break
        buf+=chunk
        if len(buf)>limit:
            raise ValueError("HTTP head too large")
    head,sep,rest=buf.partition(b"\r\n\r\n")
    return head,rest

def _rewrite_proxy_request(head, client_ip, backend_port=CASAOS_HTTP_PORT):
    lines=head.decode("iso-8859-1").split("\r\n")
    out=[lines[0]]; host=""; upgrade=False
    for line in lines[1:]:
        low=line.lower()
        if low.startswith("host:"):
            host=line.split(":",1)[1].strip(); continue
        if low.startswith(("x-forwarded-","connection:")):
            if "upgrade" in low: upgrade=True
            continue
        out.append(line)
    out.append(f"Host: 127.0.0.1:{backend_port}")
    if host: out.append(f"X-Forwarded-Host: {host}")
    out += ["X-Forwarded-Proto: https", f"X-Forwarded-For: {client_ip}",
            "Connection: Upgrade" if upgrade else "Connection: close"]
    return "\r\n".join(out).encode("iso-8859-1")+b"\r\n\r\n", upgrade

def _rewrite_proxy_response(head, backend_ports=(CASAOS_HTTP_PORT,),
                            https_port=CASAOS_HTTPS_PORT):
    lines=head.decode("iso-8859-1").split("\r\n")
    status=lines[0]; out=[status]
    for line in lines[1:]:
        low=line.lower()
        if low.startswith("location:"):
            # App redirects to its own http://<host>:<backend> — send
            # the browser back through the HTTPS proxy instead.
            for _bp in backend_ports:
                line=re.sub(r"https?://([^/:\s]+):"+str(_bp)+r"\b",
                            r"https://\1:"+str(https_port), line)
        elif low.startswith("set-cookie:") and "secure" not in low:
            line=line.rstrip()+"; Secure"
        elif low.startswith("connection:") and " 101 " not in status:
            continue
        out.append(line)
    if " 101 " not in status:
        out.append("Connection: close")
    return "\r\n".join(out).encode("iso-8859-1")+b"\r\n\r\n"

def _relay(a, b):
    try:
        while True:
            data=a.recv(65536)
            if not data: break
            b.sendall(data)
    except Exception:
        pass
    finally:
        try: b.shutdown(socket.SHUT_WR)
        except Exception: pass

def _https_proxy_conn(client, client_ip, app_id, spec):
    backend=None
    try:
        client.settimeout(120)
        head,rest=_read_http_head(client)
        if not head:
            return
        # First backend port that answers (AdGuard setup vs UI ports).
        backend_port=None
        for bp in spec["backends"]:
            try:
                backend=socket.create_connection(("127.0.0.1",bp),timeout=3)
                backend_port=bp; break
            except Exception:
                backend=None
        if backend is None:
            body=(f"{spec['name']} is not answering on port "
                  f"{'/'.join(str(b) for b in spec['backends'])} yet. "
                  f"Start it from KirraNAS Installed Apps (green/red "
                  f"dot), or use the LAN fallback "
                  f"http://<nas>:{spec['backends'][0]}. "
                  f"Never port-forward app ports.").encode()
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Type: text/plain\r\n"
                           b"Content-Length: "+str(len(body)).encode()+
                           b"\r\nConnection: close\r\n\r\n"+body)
            return
        if spec.get("backend_tls"):
            import ssl as _ssl
            _ctx=_ssl.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
            _ctx.check_hostname=False; _ctx.verify_mode=_ssl.CERT_NONE
            backend=_ctx.wrap_socket(backend,server_hostname="127.0.0.1")
        req,upgrade=_rewrite_proxy_request(head, client_ip, backend_port)
        backend.settimeout(120)
        backend.sendall(req+rest)
        up=threading.Thread(target=_relay,args=(client,backend),daemon=True)
        up.start()
        rhead,rrest=_read_http_head(backend)
        if rhead:
            client.sendall(_rewrite_proxy_response(
                rhead, spec["backends"], spec["https_port"])+rrest)
        _relay(backend,client)
    except Exception:
        pass
    finally:
        for sock in (backend,client):
            try:
                if sock: sock.close()
            except Exception: pass

def _casaos_proxy_conn(client, client_ip):
    return _https_proxy_conn(client, client_ip, "casaos",
        {"https_port":CASAOS_HTTPS_PORT,"backends":[CASAOS_HTTP_PORT],
         "name":"CasaOS","backend_tls":False})

def _casaos_present():
    return _port_open(CASAOS_HTTP_PORT) or _unit_state("casaos-gateway")["load"] not in ("not-found","error")

def _https_proxy_present(app_id, spec):
    """Bind the HTTPS proxy once the app exists: backend answering,
    installed state, compose file, or native install. CasaOS keeps its
    unit check. Already-HTTPS nginx bundles (KirraCloud/KirraPhotos/
    KirraTeam Vault/Cosmos/Webmin) are not in the registry, so no
    double-bind; catalog twins sharing their port bind only when the
    bundle nginx is absent (bind clash = that nginx is serving)."""
    if app_id=="casaos":
        return _casaos_present()
    if any(_port_open(bp) for bp in spec["backends"]):
        return True
    try:
        if (state().get("apps",{}) or {}).get(app_id,{}).get("installed"):
            return True
    except Exception: pass
    return ((APPS_DIR/app_id/"docker-compose.yml").exists() or
            (APPS_DIR/app_id/"native"/"installed.json").exists())

def start_https_proxies(host="0.0.0.0"):
    """Supervisor thread: HTTPS reverse proxy for every HTTP-only app
    (KirraNVR 8448, Jellyfin 8450, … custom apps 8500+), KirraNAS
    certificate. Runs in NAS-only mode too — native KirraNVR/AdGuard
    on 32-bit still get HTTPS. A port clash (app nginx already
    serving that HTTPS port) logs once and skips; never crashes the
    portal; HTTP backend remains LAN fallback either way."""
    if DEMO:
        return None
    def run():
        listeners={}   # https_port -> app_id
        warned=set()
        while True:
            try:
                cert,key=ROOT/"cert.pem",ROOT/"key.pem"
                if not (cert.exists() and key.exists()):
                    time.sleep(30); continue
                import ssl as _ssl
                ctx=_ssl.SSLContext(_ssl.PROTOCOL_TLS_SERVER)
                ctx.load_cert_chain(cert,key)
                for app_id,spec in https_proxy_registry().items():
                    hp=spec["https_port"]
                    if hp in listeners: continue
                    if not _https_proxy_present(app_id,spec): continue
                    try:
                        srv=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
                        srv.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                        srv.bind((host,hp)); srv.listen(64)
                    except Exception as e:
                        if hp not in warned:
                            warned.add(hp)
                            print(f"HTTPS proxy {app_id} :{hp}: {e} — "
                                  f"another HTTPS service may already "
                                  f"serve it; HTTP fallback kept",
                                  file=sys.stderr)
                        continue
                    listeners[hp]=app_id
                    print(f"HTTPS proxy {spec['name']} https://{host}:{hp}/ "
                          f"-> http://127.0.0.1:{spec['backends'][0]}/ "
                          f"(HTTP fallback kept)",file=sys.stderr)
                    def accept_loop(srv=srv,app_id=app_id,spec=dict(spec)):
                        while True:
                            try: raw,addr=srv.accept()
                            except Exception: return
                            try:
                                conn=ctx.wrap_socket(raw,server_side=True)
                            except Exception:
                                raw.close(); continue
                            threading.Thread(target=_https_proxy_conn,
                                args=(conn,addr[0],app_id,spec),
                                daemon=True).start()
                    threading.Thread(target=accept_loop,daemon=True,
                                     name=f"https-proxy-{app_id}").start()
            except Exception as e:
                print(f"HTTPS proxies: {e} — retrying in 60s",file=sys.stderr)
            time.sleep(15)
    t=threading.Thread(target=run,daemon=True,name="https-proxies")
    t.start(); return t

def start_casaos_https_proxy(host="0.0.0.0"):
    """Back-compat: CasaOS is one entry in the all-apps registry."""
    if DEMO or NAS_ONLY:
        return None
    return start_https_proxies(host)

def kirracloud_fix_permissions():
    """KirraCloud 'cannot write config' self-heal (Rasel, hub12):
    the Nextcloud bind mount (./nextcloud:/var/www/html) can end up
    root-owned (portal/installer created it, or an earlier root occ
    run), so www-data inside the container cannot write
    config/config.php and Nextcloud shows a config-write error /
    never finishes installing. Fix ownership to www-data (33:33 in
    the Nextcloud image) on the host folder AND inside the running
    container, then config/data/apps are writable again. Never
    raises; returns a short summary for audit/job log."""
    notes=[]
    base=APPS_DIR/"nextcloud-onlyoffice"/"nextcloud"
    try:
        base.mkdir(parents=True,exist_ok=True)
        for sub in ("config","data","apps","custom_apps"):
            (base/sub).mkdir(exist_ok=True)
        r=subprocess.run(["chown","-R","33:33",str(base)],
                         capture_output=True,text=True,timeout=300)
        notes.append("host-chown-ok" if r.returncode==0 else
                     "host-chown-failed:"+(r.stderr or "").strip()[:120])
        cfg=base/"config"/"config.php"
        if cfg.exists():
            try: os.chmod(cfg,0o640)
            except Exception: pass
    except Exception as ex:
        notes.append("host-fix-error:"+str(ex)[:120])
    try:
        r=subprocess.run(["docker","exec","-u","root",
                          "nextcloud-onlyoffice-nextcloud-1","sh","-c",
                          "mkdir -p /var/www/html/config /var/www/html/data "
                          "/var/www/html/apps /var/www/html/custom_apps && "
                          "chown -R www-data:www-data /var/www/html/config "
                          "/var/www/html/data /var/www/html/apps "
                          "/var/www/html/custom_apps && "
                          "chmod 750 /var/www/html/config && "
                          "test ! -f /var/www/html/config/config.php || "
                          "chmod 640 /var/www/html/config/config.php"],
                         capture_output=True,text=True,timeout=300)
        notes.append("container-chown-ok" if r.returncode==0 else
                     "container-chown-skipped")
    except Exception:
        notes.append("container-chown-skipped")
    return ",".join(notes)

def kirracloud_config_writable():
    """True/False/None: can www-data write Nextcloud config?
    None = container not reachable (unknown, heal anyway)."""
    try:
        r=subprocess.run(["docker","exec","-u","www-data",
                          "nextcloud-onlyoffice-nextcloud-1","sh","-c",
                          "test -w /var/www/html/config && "
                          "{ test ! -f /var/www/html/config/config.php || "
                          "test -w /var/www/html/config/config.php; }"],
                         capture_output=True,text=True,timeout=30)
        return r.returncode==0
    except Exception:
        return None

def ensure_kirracloud_configured():
    """Self-heal (Rasel, 26 Dec: KirraCloud login error on hub5 —
    Nextcloud status installed:false, auto-configure never completed,
    so no login could work). If KirraCloud is installed but Nextcloud
    is not configured (or answering 503 maintenance), re-run the
    idempotent configurator once in the background."""
    if DEMO or NAS_ONLY:
        return None
    compose = APPS_DIR/"nextcloud-onlyoffice"/"docker-compose.yml"
    if not compose.exists():
        return None
    def _run():
        import urllib.request as _u, json as _j
        # Permissions first, always: hub12 showed installed/config
        # present but www-data could not write config — status.php
        # alone must not declare it healthy.
        try:
            audit("kirracloud.permissions", kirracloud_fix_permissions())
        except Exception:
            pass
        try:
            with _u.urlopen("http://127.0.0.1:8080/status.php",
                            timeout=10) as resp:
                if _j.loads(resp.read()).get("installed") and \
                        kirracloud_config_writable():
                    return  # installed AND config writable: healthy
        except Exception:
            pass  # 503/unreachable/not writable: heal below
        try:
            audit("kirracloud.selfheal", configure_kirracloud()[:300])
        except Exception as ex:
            audit("kirracloud.selfheal.failed", str(ex)[:300])
    import threading as _th
    t=_th.Thread(target=_run, daemon=True); t.start(); return t

def configure_kirracloud():
    """Auto-configure KirraCloud: install Nextcloud, wire KirraOffice (ONLYOFFICE),
    PDF viewer and KirraNAS OIDC SSO. Idempotent."""
    cfg=config(); nc=cfg.get("nextcloud",{})
    oidc=cfg.get("oidc_clients",{}).get("nextcloud",{}).get("client_secret","")
    container="nextcloud-onlyoffice-nextcloud-1"
    audit("kirracloud.permissions", kirracloud_fix_permissions())
    def occ(*args):
        return subprocess.run(["docker","exec","-u","www-data",container,"php","occ",*args],
                              capture_output=True,text=True,timeout=900)
    import time as _t
    for _ in range(30):
        if occ("status").returncode==0:
            break
        _t.sleep(5)
    r=occ("maintenance:install","--database=sqlite","--admin-user=admin",
        "--admin-pass="+nc.get("admin_password","kirraoffice-admin"))
    if "installed: true" not in occ("status").stdout:
        # config-write failure is the usual cause: fix ownership and retry once
        audit("kirracloud.permissions.retry", kirracloud_fix_permissions())
        r=occ("maintenance:install","--database=sqlite","--admin-user=admin",
            "--admin-pass="+nc.get("admin_password","kirraoffice-admin"))
    if "installed: true" not in occ("status").stdout:
        audit("kirracloud.install.failed",
              (r.stderr or r.stdout).strip()[:300])
    occ("maintenance:mode","--off")
    host=lan_ip()
    occ("config:system:set","trusted_domains","1","--value="+host)
    occ("config:system:set","trusted_domains","2","--value=nextcloud")
    occ("config:system:set","allow_local_remote_servers","--value=true","--type=boolean")
    occ("app:install","onlyoffice")
    occ("config:app:set","onlyoffice","DocumentServerUrl","--value=http://"+host+":8082/")
    occ("config:app:set","onlyoffice","DocumentServerInternalUrl","--value=http://onlyoffice:80/")
    occ("config:app:set","onlyoffice","StorageUrl","--value=http://nextcloud/")
    occ("config:app:set","onlyoffice","jwt_secret","--value="+nc.get("onlyoffice_secret",""))
    occ("app:enable","files_pdfviewer")
    occ("app:enable","files_external")
    # Each host user gets their real home folder inside KirraCloud.
    try:
        import pwd as _pwd
        for entry in _pwd.getpwall():
            if entry.pw_uid>=1000 and entry.pw_dir.startswith("/home/"):
                occ("files_external:create","Home ("+entry.pw_name+")",
                    "local","null::null","-c","datadir=/mnt"+entry.pw_dir,
                    "--applicable-user="+entry.pw_name)
    except Exception:
        pass
    # All pools/shares visible to everyone as KirraNAS Storage.
    occ("files_external:create","KirraNAS Storage (Pools & Shares)",
        "local","null::null","-c","datadir=/mnt/srv")
    occ("files_external:create","KirraNAS Mounts",
        "local","null::null","-c","datadir=/mnt/mnt")
    print_queue_dir()  # /srv/KirraPrint drop folder (prints on copy)
    occ("files_external:create","🖨️ KirraPrint (drop files to print)",
        "local","null::null","-c","datadir=/mnt/srv/KirraPrint")
    occ("app:install","twofactor_totp")
    occ("app:enable","twofactor_totp")
    occ("app:install","user_oidc")
    if oidc:
        occ("user_oidc:provider","KirraNAS","--clientid=kirranas-nextcloud",
            "--clientsecret="+oidc,
            "--discoveryuri=https://"+host+":8768/.well-known/openid-configuration",
            "--scope=openid profile email","--unique-uid=0",
            "--mapping-groups=groups","--group-provisioning=1")
    occ("config:system:set","memcache.local","--value=\\OC\\Memcache\\APCu")
    occ("config:system:set","memcache.locking","--value=\\OC\\Memcache\\APCu")
    occ("config:system:set","overwriteprotocol","--value=https")
    occ("config:system:set","trusted_proxies","0","--value=172.16.0.0/12")
    # Trust KirraNAS self-signed cert inside Nextcloud for OIDC discovery.
    subprocess.run(["docker","cp",str(ROOT/"ca.pem"),
                    container+":/usr/local/share/ca-certificates/kirranas.crt"],
                   capture_output=True,text=True,timeout=60)
    subprocess.run(["docker","exec",container,"update-ca-certificates"],
                   capture_output=True,text=True,timeout=120)
    # Verify before reporting success: installed + OnlyOffice health.
    checks=[]
    st=occ("status")
    checks.append("nextcloud-installed" if "installed: true" in st.stdout
                  else "nextcloud-NOT-installed")
    checks.append("config-writable" if kirracloud_config_writable()
                  else "config-NOT-writable")
    try:
        import urllib.request as _u
        ok=_u.urlopen(f"http://{host}:8082/healthcheck",timeout=15).read().strip()==b"true"
    except Exception:
        ok=False
    checks.append("onlyoffice-healthy" if ok else "onlyoffice-NOT-healthy")
    audit("kirraoffice.configure",",".join(checks))
    return ("KirraCloud auto-configured: KirraOffice (ONLYOFFICE) documents, PDF viewer, "
            "KirraNAS SSO (admin role maps to app admin). Checks: "
            + ", ".join(checks) + ".")


def configure_kirracloud_native():
    # www-data must own config/data or occ cannot write config
    try:
        subprocess.run(["chown","-R","www-data:www-data",
                        "/var/www/nextcloud/config","/var/www/nextcloud/data",
                        "/var/www/nextcloud/apps","/var/www/nextcloud/custom_apps"],
                       capture_output=True,text=True,timeout=300)
    except Exception:
        pass
    """Native KirraCloud: same SSO/mounts/KirraOffice wiring as Docker,
    via local occ. OnlyOffice document server: uses http://<host>:8082
    (native onlyoffice-documentserver package on amd64, or the Docker
    document server if present); if neither answers, files/SSO still
    work and the check line says so plainly."""
    cfg=config(); nc=cfg.get("nextcloud",{})
    oidc=cfg.get("oidc_clients",{}).get("nextcloud",{}).get("client_secret","")
    def occ(*args):
        return subprocess.run(["sudo","-u","www-data","php","/var/www/nextcloud/occ",*args],
                              capture_output=True,text=True,timeout=900)
    import time as _t
    for _ in range(30):
        if occ("status").returncode==0: break
        _t.sleep(5)
    occ("maintenance:install","--database=sqlite","--admin-user=admin",
        "--admin-pass="+nc.get("admin_password","kirracloud-admin"))
    host=lan_ip()
    occ("config:system:set","trusted_domains","1","--value="+host)
    occ("config:system:set","allow_local_remote_servers","--value=true","--type=boolean")
    occ("app:install","onlyoffice"); occ("app:enable","onlyoffice")
    occ("config:app:set","onlyoffice","DocumentServerUrl","--value=http://"+host+":8082/")
    occ("config:app:set","onlyoffice","DocumentServerInternalUrl","--value=http://127.0.0.1:8082/")
    occ("config:app:set","onlyoffice","StorageUrl","--value=http://127.0.0.1:8080/")
    occ("config:app:set","onlyoffice","jwt_secret","--value="+nc.get("onlyoffice_secret",""))
    occ("app:enable","files_pdfviewer"); occ("app:enable","files_external")
    try:
        import pwd as _pwd
        for entry in _pwd.getpwall():
            if entry.pw_uid>=1000 and entry.pw_dir.startswith("/home/"):
                occ("files_external:create","Home ("+entry.pw_name+")",
                    "local","null::null","-c","datadir="+entry.pw_dir,
                    "--applicable-user="+entry.pw_name)
    except Exception:
        pass
    occ("files_external:create","KirraNAS Storage (Pools & Shares)",
        "local","null::null","-c","datadir=/srv")
    occ("files_external:create","KirraNAS Mounts",
        "local","null::null","-c","datadir=/mnt")
    print_queue_dir()
    occ("files_external:create","🖨️ KirraPrint (drop files to print)",
        "local","null::null","-c","datadir=/srv/KirraPrint")
    occ("app:install","user_oidc"); occ("app:enable","user_oidc")
    if oidc:
        occ("user_oidc:provider","KirraNAS","--clientid=kirranas-nextcloud",
            "--clientsecret="+oidc,
            "--discoveryuri=https://"+host+":8768/.well-known/openid-configuration",
            "--scope=openid profile email","--unique-uid=0",
            "--mapping-groups=groups","--group-provisioning=1")
    checks=[]
    st=occ("status")
    checks.append("nextcloud-installed" if "installed: true" in st.stdout else "nextcloud-NOT-installed")
    try:
        import urllib.request as _u
        ok=_u.urlopen(f"http://{host}:8082/healthcheck",timeout=15).read().strip()==b"true"
    except Exception:
        ok=False
    checks.append("onlyoffice-healthy" if ok else "onlyoffice-NOT-healthy (install onlyoffice-documentserver native amd64, or use Docker KirraCloud)")
    audit("kirracloud.native.configure",",".join(checks))
    return ("KirraCloud native auto-configured: KirraOffice (ONLYOFFICE) documents, "
            "PDF viewer, KirraNAS SSO, home/pool/mount folders. Checks: "
            + ", ".join(checks) + ".")

configure_kirraoffice = configure_kirracloud  # pre-rename alias

def _http_json(url, payload=None, method=None, timeout=20):
    import urllib.request
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method or ("POST" if data else "GET"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode(errors="replace")
        return r.status, (json.loads(body) if body.strip().startswith(("{","[")) else body)

def configure_jellyfin(folder):
    """Zero-config Jellyfin: SSO-Auth plugin + KirraNAS provider + CA trust +
    server name/locale + startup wizard + branding login button. Idempotent."""
    notes = []
    try:
        client = oidc_client_for("jellyfin"); host = lan_ip()
        cfgdir = folder/"config"; plugdir = cfgdir/"plugins"/"SSO Authentication_4.0.0.4"
        plugdir.mkdir(parents=True, exist_ok=True)
        (cfgdir/"plugins"/"configurations").mkdir(parents=True, exist_ok=True)
        if not (plugdir/"SSO-Auth.dll").exists():
            import urllib.request, zipfile, io
            url = ("https://github.com/9p4/jellyfin-plugin-sso/releases/download/"
                   "v4.0.0.4/sso-authentication_4.0.0.4.zip")
            blob = urllib.request.urlopen(url, timeout=120).read()
            zipfile.ZipFile(io.BytesIO(blob)).extractall(plugdir)
            notes.append("SSO-Auth plugin v4.0.0.4 installed")
        xml = f"""<?xml version="1.0" encoding="utf-8"?>
<PluginConfiguration xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <SamlConfigs />
  <OidConfigs>
    <item><key><string>KirraNAS</string></key><value><PluginConfiguration>
      <OidEndpoint>https://{host}:8768/.well-known/openid-configuration</OidEndpoint>
      <OidClientId>{client['client_id']}</OidClientId>
      <OidSecret>{client['client_secret']}</OidSecret>
      <Enabled>true</Enabled><EnableAuthorization>true</EnableAuthorization>
      <EnableAllFolders>true</EnableAllFolders>
      <AdminRoles><string>admin</string></AdminRoles>
      <Roles><string>users</string><string>admin</string></Roles>
      <RoleClaim>groups</RoleClaim>
      <OidScopes><string>openid</string><string>profile</string><string>email</string></OidScopes>
      <DisableHttps>true</DisableHttps>
    </PluginConfiguration></value></item>
  </OidConfigs>
</PluginConfiguration>
"""
        (cfgdir/"plugins"/"configurations"/"SSO-Auth.xml").write_text(xml)
        # branding login button (upstream-documented disclaimer HTML + CSS)
        branding = cfgdir/"config"/"branding.xml"
        branding.parent.mkdir(parents=True, exist_ok=True)
        btn = ('&lt;form action="/sso/OID/start/KirraNAS"&gt;'
               '&lt;button class="raised block emby-button button-submit"&gt;'
               'Sign in with KirraNAS&lt;/button&gt;&lt;/form&gt;')
        branding.write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n<BrandingOptions>\n'
            f'  <LoginDisclaimer>{btn}</LoginDisclaimer>\n'
            '  <CustomCss>a.raised.emby-button{padding:0.9em 1em;color:inherit !important}'
            '.disclaimerContainer{display:block}</CustomCss>\n'
            '  <SplashscreenEnabled>false</SplashscreenEnabled>\n</BrandingOptions>\n')
        # server name / locale in system.xml (created on first start)
        sysxml = cfgdir/"config"/"system.xml"
        if sysxml.exists():
            t = sysxml.read_text()
            t = re.sub(r"<ServerName>.*?</ServerName>", f"<ServerName>{socket.gethostname()}</ServerName>", t)
            t = re.sub(r"<UICulture>.*?</UICulture>", "<UICulture>en-AU</UICulture>", t)
            t = re.sub(r"<MetadataCountryCode>.*?</MetadataCountryCode>", "<MetadataCountryCode>AU</MetadataCountryCode>", t)
            t = re.sub(r"<PreferredMetadataLanguage>.*?</PreferredMetadataLanguage>", "<PreferredMetadataLanguage>en</PreferredMetadataLanguage>", t)
            sysxml.write_text(t)
        notes.append("KirraNAS SSO provider + login button configured")
        # CA trust inside container + wizard completion (best-effort, needs running server)
        subprocess.run(["docker","cp",str(ROOT/"ca.pem"),
                        "jellyfin-jellyfin-1:/usr/local/share/ca-certificates/kirranas-ca.crt"],
                       capture_output=True, timeout=60)
        subprocess.run(["docker","exec","-u","root","jellyfin-jellyfin-1","update-ca-certificates"],
                       capture_output=True, timeout=120)
        try:
            _, info = _http_json("http://127.0.0.1:8096/System/Info/Public")
            if isinstance(info, dict) and not info.get("StartupWizardCompleted"):
                _http_json("http://127.0.0.1:8096/Startup/Configuration",
                           {"UICulture":"en-AU","MetadataCountryCode":"AU",
                            "PreferredMetadataLanguage":"en"}, method="POST")
                cfg = config(); jf = cfg.setdefault("jellyfin", {})
                jf.setdefault("admin_password", secrets.token_hex(12))
                if not DEMO: save_json(CONFIG_PATH, cfg)
                _http_json("http://127.0.0.1:8096/Startup/User",
                           {"Name":"admin","Password":jf["admin_password"]}, method="POST")
                _http_json("http://127.0.0.1:8096/Startup/RemoteAccess",
                           {"EnableRemoteAccess":True,"EnableAutomaticPortMapping":False}, method="POST")
                _http_json("http://127.0.0.1:8096/Startup/Complete", {}, method="POST")
                notes.append("startup wizard completed (admin password in KirraNAS config)")
        except Exception as ex:
            notes.append(f"wizard check deferred ({ex})")
        audit("jellyfin.configure", "; ".join(notes))
        return "Jellyfin: " + "; ".join(notes) + "."
    except Exception as ex:
        return f"Jellyfin auto-setup partial ({ex}); SSO start: /sso/OID/start/KirraNAS"

def configure_dockhand():
    """Seed KirraNAS OIDC provider + enable auth via Dockhand local API.
    Only runs while auth is disabled (first install); never overwrites UI changes."""
    try:
        client = oidc_client_for("dockhand"); host = lan_ip()
        _, settings = _http_json("http://127.0.0.1:3000/api/auth/settings")
        _, providers = _http_json("http://127.0.0.1:3000/api/auth/oidc")
        if not any(isinstance(x, dict) and x.get("name") == "KirraNAS" for x in providers):
            _http_json("http://127.0.0.1:3000/api/auth/oidc", {
                "name":"KirraNAS","enabled":True,"issuerUrl":f"https://{host}:8768",
                "clientId":client["client_id"],"clientSecret":client["client_secret"],
                "redirectUri":f"https://{host}:8451/api/auth/oidc/callback",
                "scopes":"openid profile email groups","usernameClaim":"preferred_username",
                "emailClaim":"email","displayNameClaim":"name"})
        if isinstance(settings, dict) and not settings.get("authEnabled"):
            # Dockhand refuses auth with zero users: seed fallback local admin
            # (password only in KirraNAS config), then enable auth + OIDC default.
            cfg = config(); dh = cfg.setdefault("dockhand", {})
            dh.setdefault("admin_password", secrets.token_hex(12))
            if not DEMO: save_json(CONFIG_PATH, cfg)
            try:
                _http_json("http://127.0.0.1:3000/api/users",
                           {"username":"admin","password":dh["admin_password"],
                            "email":"admin@kirranas.local","displayName":"KirraNAS Admin"})
            except Exception:
                pass
            _http_json("http://127.0.0.1:3000/api/auth/settings",
                       {"authEnabled":True,"defaultProvider":"oidc"}, method="PUT")
        audit("dockhand.configure", "KirraNAS OIDC seeded")
        return "Dockhand: KirraNAS OIDC provider seeded, authentication enabled, autologin on."
    except Exception as ex:
        return f"Dockhand auto-setup deferred ({ex})"

def configure_gitea():
    """Zero-config Gitea: register KirraNAS as OAuth2 auth source via CLI.
    Idempotent; runs inside the gitea container as git user."""
    try:
        client = oidc_client_for("gitea"); host = lan_ip()
        base = ["docker","exec","-u","git","gitea-gitea-1","gitea","admin","auth"]
        lst = subprocess.run(base+["list"], capture_output=True, text=True, timeout=120)
        if "KirraNAS" in (lst.stdout or ""):
            return " Gitea: KirraNAS login already configured."
        r = subprocess.run(base+["add-oauth","--name","KirraNAS","--provider","openidConnect",
            "--key",client["client_id"],"--secret",client["client_secret"],
            "--auto-discover-url",f"https://{host}:8768/.well-known/openid-configuration",
            "--scopes","openid profile email"],
            capture_output=True, text=True, timeout=180)
        audit("gitea.configure", f"rc={r.returncode}")
        return (" Gitea: 'Sign in with KirraNAS' added (auto-registration on)."
                if r.returncode == 0 else
                " Gitea: finish OAuth source in Site Administration > Authentication.")
    except Exception as ex:
        return f" Gitea auto-setup deferred ({ex})"

def mirror_panel_login(username, password):
    if host_user_role(username)!="admin": return  # never hand a normal user the panel admin
    """Best-effort synced login for panels without external OIDC (CasaOS/Cosmos).
    CasaOS: POST /v1/users/login then register/update is admin-only and undocumented;
    Cosmos: own IdP, admin API requires its session. We attempt CasaOS register on
    uninitialised instances only; otherwise record limitation honestly."""
    results = []
    if DEMO or not password:
        return results
    try:
        _, st = _http_json("http://127.0.0.1:3868/v1/users/status", timeout=5)
        data = st.get("data", {}) if isinstance(st, dict) else {}
        if data and not data.get("initialized"):
            _http_json("http://127.0.0.1:3868/v1/users/register",
                       {"username":username,"password":password}, timeout=10)
            results.append("CasaOS initial admin mirrored")
        elif data:
            results.append("CasaOS already initialised: user sync needs CasaOS admin session (documented limitation)")
    except Exception:
        pass
    try:
        audit("panel.mirror", f"{username}: " + ("; ".join(results) or "no panel reachable"))
    except Exception:
        pass
    return results


def _kirranvr_native_unit(home, host, client):
    return f"""[Unit]
Description=KirraNVR cameras (native, KirraNAS)
After=network-online.target
Wants=network-online.target
[Service]
ExecStart=/usr/bin/python3 /opt/kirranvr/app.py --port 8770
WorkingDirectory=/opt/kirranvr
Environment=KIRRANVR_HOME={home}
Environment=KIRRANVR_OIDC_ISSUER=https://{host}:8768
Environment=KIRRANVR_OIDC_CLIENT_ID={client['client_id']}
Environment=KIRRANVR_OIDC_CLIENT_SECRET={client['client_secret']}
Environment=KIRRANVR_OIDC_CA_FILE=/opt/kirranas/ca.pem
Restart=on-failure
[Install]
WantedBy=multi-user.target
"""


# --- Generic native (systemd) installers for Kirra apps (Rasel 25 Dec) ---
# Every Kirra app offers Native beside Docker where upstream ships a
# runnable native build. Arch is checked honestly: several upstreams
# publish no 32-bit build at all (PhotoPrism/Jellyfin/Vaultwarden/
# OnlyOffice) — on i386 those report that plainly instead of failing
# mid-install. AdGuard, KirraNVR, PikiStudio (builtin), UrBackup and
# Nextcloud run natively on 32-bit.
NATIVE_SPECS={
 "adguard":{"port":8083,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"armv7"},
   "apt":"ca-certificates curl tar",
   "script":"mkdir -p /opt/adguardhome && curl -fsSL https://static.adguard.com/adguardhome/release/AdGuardHome_linux_{arch}.tar.gz | tar -xz -C /opt/adguardhome --strip-components=1",
   "exec":"/opt/adguardhome/AdGuardHome -s run --no-check-update -w {home} --host 0.0.0.0 --port 8083","env":{}},
 "jellyfin":{"port":8096,"arches":{"x86_64":"amd64","aarch64":"arm64"},
   "apt":"ca-certificates curl tar ffmpeg libfontconfig1",
   "script":"mkdir -p /opt/jellyfin && curl -fsSL https://repo.jellyfin.org/files/server/linux/latest-stable/{arch}/jellyfin-server-linux-{arch}.tar.gz | tar -xz -C /opt/jellyfin --strip-components=1 || (apt-get install -y jellyfin || true)",
   "exec":"/opt/jellyfin/jellyfin --datadir {home} --cachedir {home}/cache --configdir {home}/config --logdir {home}/log","env":{}},
 "kirraphotos":{"port":2342,"arches":{"x86_64":"amd64","aarch64":"arm64"},
   "apt":"ca-certificates curl tar ffmpeg exiftool libheif-examples",
   "script":"mkdir -p /opt/photoprism && curl -fsSL https://dl.photoprism.app/pkg/linux/{arch}/photoprism.tar.gz | tar -xz -C /opt/photoprism",
   "exec":"/opt/photoprism/bin/photoprism start",
   "env":{"PHOTOPRISM_HTTP_PORT":"2342","PHOTOPRISM_STORAGE_PATH":"{home}","PHOTOPRISM_ORIGINALS_PATH":"/srv","PHOTOPRISM_AUTH_MODE":"password","PHOTOPRISM_SITE_TITLE":"KirraPhotos","PHOTOPRISM_OIDC_URI":"https://{host}:8768","PHOTOPRISM_OIDC_PROVIDER":"KirraNAS","PHOTOPRISM_OIDC_REGISTER":"true","PHOTOPRISM_OIDC_REDIRECT":"true","PHOTOPRISM_SITE_URL":"https://{host}:8446/","PHOTOPRISM_INDEX_SCHEDULE":"@every 3h"}},
 "kirraphotos-app":{"port":8771,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"armv7","armv6l":"armv6"},
   "apt":"ca-certificates curl python3 ffmpeg python3-pil",
   "script":"mkdir -p /opt/kirraphotos && (cp /opt/kirranas/apps/kirraphotos-app/app.py /opt/kirraphotos/app.py 2>/dev/null || cp apps/kirraphotos-app/app.py /opt/kirraphotos/app.py 2>/dev/null || curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraPhotos/main/app.py -o /opt/kirraphotos/app.py)",
   "exec":"/usr/bin/python3 /opt/kirraphotos/app.py --port 8771",
   "env":{"KIRRAPHOTOS_HOME":"{home}","KIRRAPHOTOS_OIDC_ISSUER":"https://{host}:8768","KIRRAPHOTOS_OIDC_REDIRECT_URI":"https://{host}:8481/oidc/callback","KIRRAPHOTOS_OIDC_CA_FILE":"/opt/kirranas/ca.pem"}},
 "kirraplaysuite":{"port":8772,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"armv7","armv6l":"armv6"},
   "apt":"ca-certificates curl python3 ffmpeg yt-dlp nodejs unzip",
   "script":"mkdir -p /opt/kirraplaysuite && (if [ -f /opt/kirranas/apps/kirraplaysuite/app.py ] && [ -f /opt/kirranas/apps/kirraplaysuite/static/index.html ]; then cp /opt/kirranas/apps/kirraplaysuite/app.py /opt/kirraplaysuite/app.py && rm -rf /opt/kirraplaysuite/static && mkdir -p /opt/kirraplaysuite/static && cp -a /opt/kirranas/apps/kirraplaysuite/static/. /opt/kirraplaysuite/static/; else mkdir -p /opt/kirraplaysuite/static && curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraPlaySuite/main/app.py -o /opt/kirraplaysuite/app.py && for f in index.html app.js style.css sw.js manifest.webmanifest icon-play.svg icon-media.svg icon-cast.svg icon-suite.svg; do curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraPlaySuite/main/static/$f -o /opt/kirraplaysuite/static/$f; done; fi); (command -v deno >/dev/null || case $(uname -m) in x86_64) _da=x86_64-unknown-linux-gnu;; aarch64) _da=aarch64-unknown-linux-gnu;; *) _da=;; esac; if [ -n \"$_da\" ]; then curl -fsSL https://github.com/denoland/deno/releases/latest/download/deno-$_da.zip -o /tmp/deno.zip && unzip -qo /tmp/deno.zip -d /usr/local/bin && chmod +x /usr/local/bin/deno; fi) || true",
   "exec":"/usr/bin/python3 /opt/kirraplaysuite/app.py --port 8772",
   "env":{"KIRRAPLAY_MODE":"suite","KIRRAPLAY_HOME":"{home}","KIRRAPLAY_PORT":"8772","KIRRAPLAY_PUBLIC_URL":"https://{host}:8482","KIRRAPLAY_BROWSE_ROOTS":"/srv:/home:/mnt","KIRRAPLAY_OIDC_ISSUER":"https://{host}:8768","KIRRAPLAY_OIDC_REDIRECT_URI":"https://{host}:8482/auth/oidc/callback","KIRRAPLAY_OIDC_CA_FILE":"/opt/kirranas/ca.pem"}},
 "kirrateam-vault":{"port":8222,"arches":{"x86_64":"amd64","aarch64":"arm64"},
   "apt":"ca-certificates curl",
   "script":"apt-get install -y vaultwarden || (echo 'No vaultwarden apt package on this distro release; use Docker install.' >&2; exit 1)",
   "exec":"/usr/bin/vaultwarden",
   "env":{"DATA_FOLDER":"{home}","ROCKET_PORT":"8222","ROCKET_ADDRESS":"0.0.0.0","DOMAIN":"https://{host}:8445","SSO_ENABLED":"true","SSO_ONLY":"false","SSO_AUTHORITY":"https://{host}:8768"}},
 "duplicati":{"port":8200,"arches":{"x86_64":"amd64","aarch64":"arm64"},
   "apt":"ca-certificates curl libicu-dev",
   "script":"curl -fsSL -o /tmp/duplicati.deb https://updates.duplicati.com/beta/duplicati-2.1.0.5_beta_2025-03-04-linux-x64-gui.deb && apt-get install -y /tmp/duplicati.deb || apt-get install -y duplicati",
   "exec":"/usr/bin/duplicati-server --webservice-port=8200 --webservice-interface=any --server-datafolder={home}","env":{}},
 "urbackup":{"port":55414,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"i386","i686":"i386"},
   "apt":"ca-certificates curl gnupg",
   "script":"apt-get install -y urbackup-server || (echo 'deb http://download.opensuse.org/repositories/home:/uroni/xUbuntu_24.04/ /' > /etc/apt/sources.list.d/urbackup.list && curl -fsSL https://download.opensuse.org/repositories/home:uroni/xUbuntu_24.04/Release.key | gpg --dearmor -o /etc/apt/trusted.gpg.d/urbackup.gpg && apt-get update -qq && apt-get install -y urbackup-server)",
   "exec":"/usr/sbin/urbackupsrv run --config /etc/default/urbackupsrv","env":{}},
 "nextcloud-onlyoffice":{"port":8080,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"i386","i686":"i386"},
   "apt":"apache2 libapache2-mod-php php php-gd php-mysql php-curl php-mbstring php-intl php-gmp php-bcmath php-imagick php-xml php-zip curl tar unzip sqlite3 php-sqlite3",
   "script":"mkdir -p /var/www/nextcloud {home} && (curl -fsSL https://download.nextcloud.com/server/releases/latest.tar.bz2 | tar -xj -C /var/www --strip-components=1 nextcloud 2>/dev/null || (curl -fsSL https://download.nextcloud.com/server/releases/latest.zip -o /tmp/nc.zip && unzip -qo /tmp/nc.zip -d /var/www)) && chown -R www-data:www-data /var/www/nextcloud {home} && a2enmod rewrite headers env dir mime setenvif ssl || true; printf 'Listen 8080\\n<VirtualHost *:8080>\\n DocumentRoot /var/www/nextcloud\\n <Directory /var/www/nextcloud>\\n  Require all granted\\n  AllowOverride All\\n </Directory>\\n</VirtualHost>\\n' > /etc/apache2/conf-available/kirracloud.conf && a2enconf kirracloud || true",
   "exec":"/usr/sbin/apache2ctl -D FOREGROUND","env":{}},
 "kirraencode":{"port":8765,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"armv7"},
   "apt":"ca-certificates curl python3 ffmpeg",
   "script":"mkdir -p /opt/kirraencode && (cp /opt/kirranas/apps/kirraencode/app.py /opt/kirraencode/app.py 2>/dev/null || cp apps/kirraencode/app.py /opt/kirraencode/app.py)",
   "exec":"/usr/bin/python3 /opt/kirraencode/app.py --port 8765 --home {home}","env":{"KIRRAENCODE_HOME":"{home}"}},
 "kirrabackup":{"port":8766,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"armv7"},
   "apt":"ca-certificates curl python3 rclone openssh-client",
   "script":"mkdir -p /opt/kirrabackup && (cp /opt/kirranas/apps/kirrabackup/app.py /opt/kirrabackup/app.py 2>/dev/null || cp apps/kirrabackup/app.py /opt/kirrabackup/app.py || curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/kirrabackup/main/app.py -o /opt/kirrabackup/app.py)",
   "exec":"/usr/bin/python3 /opt/kirrabackup/app.py --config {home}/config.json --port 8766","env":{}},
 "kirrawatch":{"port":8767,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"armv7"},
   "apt":"ca-certificates curl python3",
   "script":"mkdir -p /opt/kirrawatch && (cp /opt/kirranas/apps/kirrawatch/app.py /opt/kirrawatch/app.py 2>/dev/null || cp apps/kirrawatch/app.py /opt/kirrawatch/app.py || curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraWatch/main/app.py -o /opt/kirrawatch/app.py)",
   "exec":"/usr/bin/python3 /opt/kirrawatch/app.py --config {home}/config.json --port 8767","env":{}},
}
for _bid,(_mode,_port,_https) in KIRRAPLAY_APPS.items():
    if _bid not in NATIVE_SPECS:
        _spec=dict(NATIVE_SPECS["kirraplaysuite"])
        _spec["port"]=_port
        _spec["exec"]=f"/usr/bin/python3 /opt/kirraplaysuite/app.py --port {_port} --mode {_mode}"
        _env=dict(_spec["env"]); _env["KIRRAPLAY_MODE"]=_mode
        _env["KIRRAPLAY_PORT"]=str(_port)
        _env["KIRRAPLAY_PUBLIC_URL"]="https://{host}:"+str(_https)
        _env["KIRRAPLAY_OIDC_REDIRECT_URI"]="https://{host}:"+str(_https)+"/auth/oidc/callback"
        _spec["env"]=_env; NATIVE_SPECS[_bid]=_spec

# Catalog native specs (Other apps) — same generic systemd installer
# as bundles. Upstream credited, never forked/rebranded.
CATALOG_NATIVE_SPECS={
 "metube":{"port":8087,"arches":{"x86_64":"x64","aarch64":"arm64"},
   "apt":"ca-certificates curl tar python3 python3-venv ffmpeg git aria2 unzip",
   "script":"mkdir -p /opt/metube {home}/downloads {home}/state && (test -d /opt/metube/app || git clone --depth 1 https://github.com/alexta69/metube /opt/metube-src && cp -a /opt/metube-src/. /opt/metube/) && (test -x /opt/metube/.venv/bin/python || python3 -m venv /opt/metube/.venv) && /opt/metube/.venv/bin/pip install -q --upgrade pip 'yt-dlp[default,curl-cffi,deno]' aiohttp 'python-socketio>=5,<6' watchfiles && (test -d /opt/metube/ui/dist/metube/browser || (curl -fsSL https://nodejs.org/dist/v22.14.0/node-v22.14.0-linux-{arch}.tar.xz | tar -xJ -C /opt && mv /opt/node-v22.14.0-linux-{arch} /opt/node22 2>/dev/null; cd /opt/metube/ui && PATH=/opt/node22/bin:$PATH corepack enable && PATH=/opt/node22/bin:$PATH CI=true pnpm install && PATH=/opt/node22/bin:$PATH pnpm run build)) && (command -v deno >/dev/null || case $(uname -m) in x86_64) _da=x86_64-unknown-linux-gnu;; aarch64) _da=aarch64-unknown-linux-gnu;; *) _da=;; esac; if [ -n \"$_da\" ]; then curl -fsSL https://github.com/denoland/deno/releases/latest/download/deno-$_da.zip -o /tmp/deno.zip && unzip -qo /tmp/deno.zip -d /usr/local/bin && chmod +x /usr/local/bin/deno; fi) || true",
   "exec":"/opt/metube/.venv/bin/python /opt/metube/app/main.py",
   "env":{"DOWNLOAD_DIR":"{home}/downloads","STATE_DIR":"{home}/state","TEMP_DIR":"{home}/downloads","HOST":"0.0.0.0","PORT":"8087","URL_PREFIX":""}},
 "filebrowser":{"port":8084,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"armv7"},
   "apt":"ca-certificates curl tar",
   "script":"mkdir -p /opt/filebrowser {home} && curl -fsSL https://github.com/filebrowser/filebrowser/releases/latest/download/linux-{arch}-filebrowser.tar.gz | tar -xz -C /opt/filebrowser filebrowser && chmod +x /opt/filebrowser/filebrowser",
   "exec":"/opt/filebrowser/filebrowser --address 0.0.0.0 --port 8084 --root /srv --database {home}/filebrowser.db","env":{}},
 "syncthing":{"port":8384,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"armv7"},
   "apt":"syncthing",
   "script":"mkdir -p {home}",
   "exec":"/usr/bin/syncthing serve --no-browser --home={home} --gui-address=0.0.0.0:8384","env":{}},
 "qbittorrent":{"port":8085,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"armv7"},
   "apt":"qbittorrent-nox",
   "script":"mkdir -p {home}/downloads",
   "exec":"/usr/bin/qbittorrent-nox --webui-port=8085 --profile={home} --save-path={home}/downloads","env":{}},
 "gitea":{"port":3002,"arches":{"x86_64":"amd64","aarch64":"arm64","i386":"386","i686":"386","armv7l":"arm-6"},
   "apt":"ca-certificates curl git sqlite3",
   "script":"mkdir -p /opt/gitea {home} && curl -fsSL https://dl.gitea.com/gitea/1.22.6/gitea-1.22.6-linux-{arch} -o /opt/gitea/gitea && chmod +x /opt/gitea/gitea",
   "exec":"/opt/gitea/gitea web --port 3002 --work-path {home}","env":{"GITEA_WORK_DIR":"{home}"}},
 "uptimekuma":{"port":3003,"arches":{"x86_64":"x64","aarch64":"arm64"},
   "apt":"ca-certificates curl tar git python3 make g++",
   "script":"mkdir -p /opt/uptimekuma {home} && (curl -fsSL https://nodejs.org/dist/v22.14.0/node-v22.14.0-linux-{arch}.tar.xz | tar -xJ -C /opt && mv /opt/node-v22.14.0-linux-{arch} /opt/node22 2>/dev/null || true) && (test -d /opt/uptimekuma/server || git clone --depth 1 https://github.com/louislam/uptime-kuma /opt/uptimekuma-src && cp -a /opt/uptimekuma-src/. /opt/uptimekuma/) && cd /opt/uptimekuma && PATH=/opt/node22/bin:$PATH npm install --no-audit --no-fund && PATH=/opt/node22/bin:$PATH npm run download-dist || true",
   "exec":"/opt/node22/bin/node /opt/uptimekuma/server/server.js",
   "env":{"DATA_DIR":"{home}","UPTIME_KUMA_PORT":"3003","UPTIME_KUMA_HOST":"0.0.0.0"}},
 "vaultwarden":{"port":8083,"arches":{"x86_64":"amd64","aarch64":"arm64"},
   "apt":"ca-certificates curl",
   "script":"apt-get install -y vaultwarden || (echo 'No vaultwarden apt package on this distro release; use Docker install.' >&2; exit 1)",
   "exec":"/usr/bin/vaultwarden",
   "env":{"DATA_FOLDER":"{home}","ROCKET_PORT":"8083","ROCKET_ADDRESS":"0.0.0.0","DOMAIN":"https://{host}:8445"}},
 "grafana":{"port":3004,"arches":{"x86_64":"amd64","aarch64":"arm64"},
   "apt":"ca-certificates curl gnupg",
   "script":"mkdir -p /etc/apt/keyrings && curl -fsSL https://apt.grafana.com/gpg.key | gpg --dearmor -o /etc/apt/keyrings/grafana.gpg && echo 'deb [signed-by=/etc/apt/keyrings/grafana.gpg] https://apt.grafana.com stable main' > /etc/apt/sources.list.d/grafana.list && apt-get update -qq && apt-get install -y grafana && systemctl disable --now grafana-server || true",
   "exec":"/usr/sbin/grafana server --homepath=/usr/share/grafana --config=/etc/grafana/grafana.ini",
   "env":{"GF_SERVER_HTTP_PORT":"3004","GF_PATHS_DATA":"{home}","GF_PATHS_LOGS":"{home}/log","GF_PATHS_PLUGINS":"{home}/plugins"}},
}
# Catalog twins reuse bundle specs where the app is the same upstream.
for _cid,_bid in (("photoprism","kirraphotos"),("jellyfin","jellyfin"),
                  ("nextcloud","nextcloud-onlyoffice"),("adguard","adguard")):
    if _bid in NATIVE_SPECS:
        CATALOG_NATIVE_SPECS.setdefault(_cid, dict(NATIVE_SPECS[_bid]))
def native_spec_for(app_id):
    return NATIVE_SPECS.get(app_id) or CATALOG_NATIVE_SPECS.get(app_id)
def _native_arch(spec):
    import platform
    return spec["arches"].get(platform.machine())
def _generic_native_unit(bundle_id, spec, home, host):
    env="\n".join(f"Environment={k}={v.format(home=home,host=host)}" for k,v in spec.get("env",{}).items())
    if bundle_id in KIRRAPLAY_APPS:
        # OIDC client registered up front (redirect on its HTTPS
        # proxy); gate/authorize self-heals on host change.
        _c=oidc_client_for(bundle_id,
                           redirect_uri=f"https://{host}:{KIRRAPLAY_APPS[bundle_id][2]}/auth/oidc/callback")
        env+=(f"\nEnvironment=KIRRAPLAY_OIDC_CLIENT_ID={_c['client_id']}"
              f"\nEnvironment=KIRRAPLAY_OIDC_CLIENT_SECRET={_c['client_secret']}")
    if bundle_id=="kirraphotos-app":
        # Continue with KirraNAS SSO (redirect on HTTPS proxy 8481);
        # first sign-in auto-provisions the gallery, no own setup.
        _c=oidc_client_for("kirraphotos-app",
                           redirect_uri=f"https://{host}:8481/oidc/callback")
        env+=(f"\nEnvironment=KIRRAPHOTOS_OIDC_CLIENT_ID={_c['client_id']}"
              f"\nEnvironment=KIRRAPHOTOS_OIDC_CLIENT_SECRET={_c['client_secret']}")
    return f"""[Unit]
Description={bundle_id} (native, KirraNAS)
After=network-online.target
Wants=network-online.target
[Service]
ExecStart={spec['exec'].format(home=home,host=host)}
WorkingDirectory={home}
{env}
Restart=on-failure
[Install]
WantedBy=multi-user.target
"""
# Rasel 25 Dec 2026: after successful installation, tell the user how
# first sign-in works — Kirra apps have a setup wizard (own account)
# for people who do not use KirraNAS login; SSO skips it.
SETUP_WIZARD_NOTE=(" First time opening it? Choose Continue with KirraNAS "
  "(one login, skips setup) — or, if you do not use KirraNAS login, open "
  "the app and run its setup wizard (/setup on Kirra apps) to create "
  "your own app admin account.")
def install_bundle_native_generic(bundle_id, job_id=None):
    meta=next((b for b in BUNDLES if b["id"]==bundle_id),None) or next((a for a in CATALOG if a["id"]==bundle_id),None)
    spec=native_spec_for(bundle_id)
    if not meta or not spec: return {"ok":False,"error":"unknown app"}
    log=[]
    def upd(pct,stage,line=None):
        if line: log.append(str(line)[-300:])
        if job_id: _job_update(job_id,pct=pct,stage=stage,log=list(log[-40:]))
    arch=_native_arch(spec)
    if not arch and not DEMO:
        import platform
        return {"ok":False,"message":f"{meta['name']}: upstream publishes no native build for {platform.machine()} (32-bit). This is an upstream limit, not KirraNAS — Docker is also unavailable on 32-bit. Use a 64-bit NAS for this app, or a native 32-bit app (KirraNVR, AdGuard, PikiStudio, UrBackup, Nextcloud).","log":log}
    host=lan_ip(); folder=APPS_DIR/bundle_id; home=folder/"data"
    home.mkdir(parents=True,exist_ok=True)
    unit=_generic_native_unit(bundle_id,spec,home,host)
    native_dir=folder/"native"; native_dir.mkdir(parents=True,exist_ok=True)
    (native_dir/f"{bundle_id}.service").write_text(unit)
    if DEMO:
        (native_dir/"installed.json").write_text(json.dumps({"mode":"native","demo":True,"port":spec["port"],"home":str(home)}))
        st=state(); st.setdefault("apps",{})[bundle_id]={"installed":True,"running":True,"name":meta["name"],"port":spec["port"],"bundle":bundle_id in {b["id"] for b in BUNDLES},"mode":"native"}
        save_state(st); upd(100,"Done",f"DEMO native {bundle_id} simulated")
        return {"ok":True,"message":f"✅ {meta['name']} native (systemd) install simulated in demo — unit written, no Docker.","log":log}
    upd(15,f"Installing native packages for {meta['name']}…")
    if shutil.which("apt-get"):
        r=subprocess.run(f"apt-get update -qq && apt-get install -y -qq {spec['apt']}",shell=True,capture_output=True,text=True,timeout=1200)
        log+=(r.stdout+r.stderr).splitlines()[-10:]
        if r.returncode!=0: return {"ok":False,"message":"Native package install failed — check internet/DNS, then Retry.","log":log}
    upd(45,f"Downloading/installing {meta['name']} natively…")
    script=spec["script"].format(arch=arch,home=home,host=host)
    r=subprocess.run(script,shell=True,capture_output=True,text=True,timeout=1800)
    log+=(r.stdout+r.stderr).splitlines()[-15:]
    if r.returncode!=0: return {"ok":False,"message":f"{meta['name']} native download/install failed — see log, then Retry or use Docker.","log":log}
    compose=folder/"docker-compose.yml"
    if compose.exists() and shutil.which("docker"):
        upd(65,"Stopping Docker version (same port/data)…")
        subprocess.run(["docker","compose","-f",str(compose),"down"],capture_output=True,text=True,timeout=300)
    Path(f"/etc/systemd/system/{bundle_id}.service").write_text(unit)
    upd(80,f"Enabling {bundle_id}.service…")
    r=subprocess.run(f"systemctl daemon-reload && systemctl enable {bundle_id} && systemctl restart {bundle_id}",shell=True,capture_output=True,text=True,timeout=300)
    log+=(r.stdout+r.stderr).splitlines()[-10:]
    if r.returncode!=0: return {"ok":False,"message":f"{bundle_id}.service failed to start — journalctl -u {bundle_id} for detail.","log":log}
    upd(92,f"Waiting for {meta['name']} on port {spec['port']}…")
    deadline=time.time()+90
    while time.time()<deadline and not _port_open(spec["port"]): time.sleep(2)
    extra=""
    if bundle_id in KIRRAPLAY_APPS:
        _ok,_vmsg=_verify_kirraplay_backend(bundle_id,upd=upd,wait=120)
        upd(97,"Backend verification",_vmsg)
        if not _ok:
            return {"ok":False,"message":f"{meta['name']} service started but {_vmsg}","log":log}
        extra+=" "+_vmsg
    if bundle_id=="nextcloud-onlyoffice":
        upd(95,"Auto-configuring KirraCloud native (SSO + mounts + KirraOffice)…")
        try: extra=" "+configure_kirracloud_native()
        except Exception as ex: extra=f" KirraCloud native configure failed: {ex}"
    (native_dir/"installed.json").write_text(json.dumps({"mode":"native","port":spec["port"],"home":str(home)}))
    st=state(); st.setdefault("apps",{})[bundle_id]={"installed":True,"running":_port_open(spec["port"]),"name":meta["name"],"port":spec["port"],"bundle":bundle_id in {b["id"] for b in BUNDLES},"mode":"native"}
    save_state(st)
    msg=f"✅ {meta['name']} installed natively (systemd {bundle_id}.service, no Docker)"+(" and answering." if _port_open(spec["port"]) else " — service enabled, port not answering yet, give it a minute.")+extra+SETUP_WIZARD_NOTE
    upd(100,"Done",msg)
    return {"ok":True,"message":msg,"log":log}

def install_bundle_native(bundle_id, job_id=None):
    """Native-OS (systemd) install — no Docker, works on 32-bit.
    KirraNVR first (Rasel 25 Dec 2026). Data home is shared with the
    Docker bundle (apps/kirranvr/data) so switching modes keeps
    cameras/recordings config."""
    meta=next((b for b in BUNDLES if b["id"]==bundle_id),None) or next((a for a in CATALOG if a["id"]==bundle_id),None)
    if not meta: return {"ok":False,"error":"unknown app"}
    if not native_available(bundle_id):
        m=install_modes(bundle_id)
        return {"ok":False,"error":f"{meta['name']} native install is {m['native']}. {m['note']} Use Docker install."}
    if native_spec_for(bundle_id):
        return install_bundle_native_generic(bundle_id, job_id=job_id)
    log=[]
    def upd(pct,stage,line=None):
        if line: log.append(line[-300:])
        if job_id: _job_update(job_id,pct=pct,stage=stage,log=list(log[-40:]))
    host=lan_ip(); folder=APPS_DIR/bundle_id; home=folder/"data"
    home.mkdir(parents=True,exist_ok=True)
    client=oidc_client_for("kirranvr",redirect_uri=f"https://{host}:8448/oidc/callback")
    unit=_kirranvr_native_unit(home,host,client)
    native_dir=folder/"native"; native_dir.mkdir(parents=True,exist_ok=True)
    (native_dir/"kirranvr.service").write_text(unit)
    if bundle_id in KIRRAPLAY_APPS:
        _shipped=EMBEDDED_APPS_DIR/"kirraplaysuite"/"app.py"
        if not _shipped.exists() or not (EMBEDDED_APPS_DIR/"kirraplaysuite"/"static"/"index.html").exists():
            return {"ok":False,"error":"KirraPlay Suite app files are missing from this KirraNAS install (apps/kirraplaysuite). Update/reinstall KirraNAS, then try again."}
    if bundle_id=="kirranvr" and not DEMO:
        _nvr=config().get("nvr",{})
        if _nvr.get("cameras") or _nvr.get("storage_path"):
            sync_nvr_to_bundle(_nvr,create=True)
    if DEMO:
        (native_dir/"installed.json").write_text(json.dumps(
            {"mode":"native","demo":True,"port":8770,"home":str(home)}))
        st=state(); st.setdefault("apps",{})[bundle_id]={
            "installed":True,"running":True,"name":meta["name"],"port":8770,
            "bundle":True,"mode":"native"}
        save_state(st); upd(100,"Done","DEMO native install simulated")
        return {"ok":True,"message":"✅ KirraNVR native (systemd) install simulated in demo — unit written, no Docker. On a real NAS: apt python3/ffmpeg, /opt/kirranvr/app.py, kirranvr.service enabled.","log":log}
    # Real install
    upd(15,"Installing native packages (python3, ffmpeg)…")
    if shutil.which("apt-get"):
        r=subprocess.run("apt-get update -qq && apt-get install -y -qq python3 ffmpeg avahi-utils libpam0g",
                         shell=True,capture_output=True,text=True,timeout=900)
        log += (r.stdout+r.stderr).splitlines()[-10:]
        if r.returncode!=0:
            return {"ok":False,"message":"Native package install failed — check internet/DNS, then Retry. Log below.","log":log}
    upd(45,"Downloading KirraNVR…")
    Path("/opt/kirranvr").mkdir(parents=True,exist_ok=True)
    r=subprocess.run(["curl","-fsSL","https://raw.githubusercontent.com/KirraSyncAU/KirraNVR/main/app.py",
                      "-o","/opt/kirranvr/app.py"],capture_output=True,text=True,timeout=300)
    if r.returncode!=0:
        return {"ok":False,"message":"Could not download KirraNVR from GitHub — check internet/DNS, then Retry.","log":log+[r.stderr[-300:]]}
    # free port 8770 from Docker bundle if running
    compose=folder/"docker-compose.yml"
    if compose.exists() and shutil.which("docker"):
        upd(60,"Stopping Docker KirraNVR (same port/data)…")
        subprocess.run(["docker","compose","-f",str(compose),"down"],
                       capture_output=True,text=True,timeout=300)
    Path("/etc/pam.d/kirranvr").write_text("auth required pam_unix.so\naccount required pam_unix.so\n")
    Path("/etc/systemd/system/kirranvr.service").write_text(unit)
    upd(75,"Enabling kirranvr.service…")
    r=subprocess.run("systemctl daemon-reload && systemctl enable kirranvr && systemctl restart kirranvr",
                     shell=True,capture_output=True,text=True,timeout=300)
    log += (r.stdout+r.stderr).splitlines()[-10:]
    if r.returncode!=0:
        return {"ok":False,"message":"kirranvr.service failed to start — see log; journalctl -u kirranvr for detail.","log":log}
    upd(92,"Waiting for KirraNVR on port 8770…")
    deadline=time.time()+60
    while time.time()<deadline and not _port_open(8770): time.sleep(2)
    (native_dir/"installed.json").write_text(json.dumps(
        {"mode":"native","port":8770,"home":str(home)}))
    st=state(); st.setdefault("apps",{})[bundle_id]={
        "installed":True,"running":_port_open(8770),"name":meta["name"],
        "port":8770,"bundle":True,"mode":"native"}
    save_state(st)
    msg=("✅ KirraNVR installed natively (systemd kirranvr.service, no Docker) "
         +("and answering on port 8770." if _port_open(8770) else "— service enabled, port 8770 not answering yet, give it a minute.")
         +" Cameras/config shared with the Docker bundle data folder."
         +" First time? Open it: Continue with KirraNAS, or run the "
           "KirraNVR setup wizard (/setup) to create your own KirraNVR "
           "admin account — no KirraNAS login needed.")
    upd(100,"Done",msg)
    return {"ok":True,"message":msg,"log":log}

# Bundles whose code ships inside KirraNAS (bind-mounted app.py/static):
# a plain `compose up -d` after a KirraNAS update leaves the OLD
# container running old code (Rasel hub12: KirraPlay stuck loading
# rooms on pre-fix shell v2). Update = pull (best-effort, offline keeps
# local image) + force-recreate; ./data and the adopted OIDC client
# secret in the regenerated compose are preserved.
EMBEDDED_CODE_BUNDLES={"kirraplaysuite","kirraplay","kirramedia","kirracast","kirraphotos-app","kirraencode","kirrabackup","kirrawatch"}
def _bundle_up_cmd(bundle_id, compose):
    cmd=["docker","compose","-f",str(compose),"up","-d"]
    if bundle_id=="kirranvr": cmd.append("--build")
    if bundle_id in EMBEDDED_CODE_BUNDLES: cmd.append("--force-recreate")
    return cmd
def _bundle_pull_cmd(bundle_id, compose):
    return ["docker","compose","-f",str(compose),"pull"]


def install_bundle(bundle_id, job_id=None, mode="docker"):
    if bundle_id=="pikistudio":
        # Built-in zero-setup install: files ship with KirraNAS, the
        # portal serves them behind the KirraNAS login. No Docker, no
        # native service, works in 32-bit NAS-only mode too.
        if not (EMBEDDED_APPS_DIR/"pikistudio"/"index.html").exists():
            return {"ok":False,"error":"PikiStudio files are missing from this KirraNAS install (apps/pikistudio). Update/reinstall KirraNAS, then try again."}
        st=state(); st.setdefault("apps",{})["pikistudio"]={
            "installed":True,"running":True,"name":"PikiStudio (video editor)",
            "port":8768,"bundle":True,"mode":"builtin"}
        save_state(st); audit("bundle.install","pikistudio (builtin)")
        return {"ok":True,"message":"✅ PikiStudio is built into KirraNAS — nothing to install. Open it from Installed Apps (Continue with KirraNAS) or /apps/pikistudio/ on this portal. Concept and creation: Arib Mahmud."}
    if mode=="native": return install_bundle_native(bundle_id, job_id=job_id)
    if NAS_ONLY: return nas_only_error()
    if job_id:
        _job_update(job_id,pct=10,stage="Preparing compose file and KirraNAS SSO…",
                    log=(JOBS.get(job_id,{}).get("log") or [])+
                        ["Preparing compose file and KirraNAS SSO…"])
    text=bundle_compose(bundle_id)
    if not text: return {"ok":False,"error":"unknown bundle"}
    folder=APPS_DIR/bundle_id; folder.mkdir(parents=True,exist_ok=True)
    if bundle_id in KIRRAPLAY_APPS and bundle_id!="kirraplaysuite":
        # Separate KirraPlay/Media/Cast folders get the shipped engine
        # copied in (compose mounts ./app.py + ./static); data/ and
        # OIDC secret are preserved across updates.
        _src=EMBEDDED_APPS_DIR/"kirraplaysuite"
        if not (_src/"app.py").exists():
            return {"ok":False,"error":"KirraPlay app files are missing from this KirraNAS install (apps/kirraplaysuite). Update/reinstall KirraNAS, then try again."}
        shutil.copy2(_src/"app.py",folder/"app.py")
        if (_src/"static").exists():
            shutil.copytree(_src/"static",folder/"static",dirs_exist_ok=True)
    compose=folder/"docker-compose.yml"; compose.write_text(text)
    if bundle_id in ("kirraencode","kirrabackup","kirrawatch"):
        # Compose mounts ./app.py shipped inside KirraNAS; copy it into
        # the bundle folder so the container never mounts an empty dir.
        _shipped=EMBEDDED_APPS_DIR/bundle_id/"app.py"
        if not _shipped.exists():
            return {"ok":False,"error":f"{bundle_id} app files are missing from this KirraNAS install (apps/{bundle_id}/app.py). Update/reinstall KirraNAS, then try again."}
        if _shipped.resolve() != (folder/"app.py").resolve():
            shutil.copy2(_shipped,folder/"app.py")
    if bundle_id=="kirraphotos-app":
        # Compose mounts ./app.py (shipped inside KirraNAS); if an older
        # install folder lost it, restore from the shipped copy so the
        # container never mounts an empty directory over app.py.
        _shipped=EMBEDDED_APPS_DIR/"kirraphotos-app"/"app.py"
        if not _shipped.exists():
            return {"ok":False,"error":"KirraPhotos app files are missing from this KirraNAS install (apps/kirraphotos-app/app.py). Update/reinstall KirraNAS, then try again."}
    if bundle_id=="kirranvr" and not DEMO:
        # Seed the bundle config from module cameras/settings (quality,
        # retention, storage) so what was set in the module is what the
        # recording engine runs with from first start.
        _nvr=config().get("nvr",{})
        if _nvr.get("cameras") or _nvr.get("storage_path"):
            sync_nvr_to_bundle(_nvr,create=True)
    # SSO bundles: verify the KirraNAS client registration actually
    # persisted (a clobbered config write must not leave the app with
    # a compose secret the portal does not know -> invalid_client).
    # ensure_oidc_client adopts the compose secret when healing.
    if bundle_id in SSO_OPEN_PATHS:
        _key=OIDC_CLIENT_ALIASES.get(bundle_id,bundle_id)
        _cb=OIDC_CALLBACK_PATHS.get(_key)
        _meta=next((b for b in BUNDLES if b["id"]==bundle_id),{})
        _port,_scheme=app_https_endpoint(_meta) if _meta else (None,"https")
        _redirect=(f"{_scheme}://{lan_ip()}:{_port}{_cb}"
                   if _cb and _port else "")
        ensure_oidc_client(bundle_id,redirect_uri=_redirect)
        if not DEMO and _key not in (config().get("oidc_clients") or {}):
            ensure_oidc_client(bundle_id,redirect_uri=_redirect)
            audit("oidc.client.heal",_key)
    if bundle_id=="kirrateam-vault":
        (folder/"nginx-https.conf").write_text(
            "server {\n listen 8445 ssl;\n"
            " ssl_certificate /etc/nginx/cert.pem;\n"
            " ssl_certificate_key /etc/nginx/key.pem;\n"
            " client_max_body_size 525M;\n"
            " error_page 497 =301 https://$host:8445$request_uri;\n"
            " location / {\n  proxy_pass http://vaultwarden:80;\n"
            "  proxy_set_header Host $host:8445;\n"
            "  proxy_set_header X-Forwarded-Proto https;\n"
            "  proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n"
            "  proxy_http_version 1.1;\n"
            "  proxy_set_header Upgrade $http_upgrade;\n"
            "  proxy_set_header Connection \"upgrade\";\n }\n}\n")
    if bundle_id=="nextcloud-onlyoffice":
        # Pre-create the Nextcloud bind mount owned by www-data (33:33)
        # so the container can write config from first start (hub12).
        audit("kirracloud.permissions", kirracloud_fix_permissions())
        (folder/"nginx-https.conf").write_text(
            "server {\n listen 8443 ssl;\n"
            " ssl_certificate /etc/nginx/cert.pem;\n"
            " ssl_certificate_key /etc/nginx/key.pem;\n"
            " client_max_body_size 10G;\n"
            " error_page 497 =301 https://$host:8443$request_uri;\n"
            " location / {\n  proxy_pass http://nextcloud:80;\n"
            "  proxy_set_header Host $host:8443;\n"
            "  proxy_set_header X-Forwarded-Proto https;\n"
            "  proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n"
            "  proxy_http_version 1.1; proxy_set_header Connection \"\";\n"
            "  proxy_connect_timeout 300s; proxy_read_timeout 300s; proxy_send_timeout 300s;\n }\n}\n")
    audit("bundle.install",bundle_id)
    st=state(); meta=next((b for b in BUNDLES if b["id"]==bundle_id),{})
    name=meta.get("name",bundle_id)
    log=list(JOBS.get(job_id,{}).get("log") or []) if job_id else []
    _cont_cache={"at":0,"rows":[]}
    def upd(pct,stage,line=None):
        if line: log.append(line[-300:])
        if job_id:
            # throttle `docker compose ps`: it can take seconds and must
            # not stall live log lines during a long image build/pull
            if time.time()-_cont_cache["at"]>5:
                _cont_cache["at"]=time.time()
                _cont_cache["rows"]=_app_containers(bundle_id,compose)
            _job_update(job_id,pct=pct,stage=stage,log=list(log[-40:]),
                        containers=_cont_cache["rows"])
    upd(15,"Writing compose file…",f"Compose written to {compose}")
    if not (shutil.which("docker") and not DEMO):
        st.setdefault("apps",{})[bundle_id]={"installed":True,"running":False,
            "name":name,"port":meta.get("port"),"compose":str(compose),"bundle":True,"mode":"docker"}
        save_state(st)
        return {"ok":True,"message":f"Bundle compose written to {compose} (demo/no-docker mode — start it where Docker runs)."}
    upd(25,"Pulling/building images and starting containers… (first install can take minutes)",
        "$ docker compose up -d")
    rc=1
    try:
        # KirraNVR builds from its GitHub repo: --build on every install/
        # reinstall so an old image is replaced, not reused. Embedded-code
        # bundles (KirraPlay/KirraPhotos): pull + --force-recreate so a
        # KirraNAS update actually replaces the running code; ./data and
        # OIDC secret preserved. Pull is best-effort (offline: local image).
        if bundle_id in EMBEDDED_CODE_BUNDLES:
            upd(28,"Updating images (data and KirraNAS login preserved)…",
                "$ docker compose pull")
            try:
                _pr=subprocess.run(_bundle_pull_cmd(bundle_id,compose),
                    capture_output=True,text=True,timeout=900)
                if _pr.returncode!=0:
                    upd(30,"Image pull did not complete — continuing with local image…",
                        ((_pr.stdout+_pr.stderr).splitlines() or ["pull failed"])[-1])
            except Exception as _ex:
                upd(30,"Image pull skipped — continuing with local image…",str(_ex)[:200])
        _up=_bundle_up_cmd(bundle_id,compose)
        upd(32,"Starting containers…","$ "+" ".join(_up))
        proc=subprocess.Popen(_up,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,bufsize=1)
        deadline=time.time()+1800
        for line in proc.stdout:
            line=line.rstrip()
            if line: upd(min(80,25+len(log)//2),"Pulling/building images and starting containers…",line)
            if time.time()>deadline:
                proc.kill()
                return {"ok":False,"message":f"{name} install timed out after 30 minutes. Last output in the log — check internet/DNS and disk space, then Retry.","log":log}
        rc=proc.wait()
    except Exception as ex:
        return {"ok":False,"message":f"Could not run Docker: {ex}. Check Docker service in Services, then Retry.","log":log}
    if rc!=0:
        tail=[]
        try:
            r=subprocess.run(["docker","compose","-f",str(compose),"logs","--tail","30"],
                             capture_output=True,text=True,timeout=60)
            tail=(r.stdout+r.stderr).splitlines()[-30:]
        except Exception: pass
        reason=next((x for x in reversed(log) if any(k in x.lower() for k in
                     ("error","failed","denied","no such","port is already","bind","pull access","manifest"))),
                    log[-1] if log else f"docker compose exited {rc}")
        st.setdefault("apps",{})[bundle_id]={"installed":True,"running":False,
            "name":name,"port":meta.get("port"),"compose":str(compose),"bundle":True,"mode":"docker"}
        save_state(st)
        return {"ok":False,"message":f"{name} did not install. Reason: {reason}\n\nCommon causes: port already used, image pull/build failed (internet/DNS), missing volume folder, or config error. Full output + container logs below.","log":log+["— container logs —"]+tail}
    msg=f"Bundle {bundle_id} started"
    if bundle_id=="nextcloud-onlyoffice":
        upd(85,"Auto-configuring KirraCloud (Nextcloud + KirraOffice/OnlyOffice + SSO)…")
        msg+=" "+configure_kirracloud()
    if bundle_id=="jellyfin":
        upd(85,"Auto-configuring Jellyfin (admin, language, KirraNAS sign-in)…")
        msg+=" "+configure_jellyfin(folder)
        subprocess.run(["docker","compose","-f",str(compose),"restart"],
                       capture_output=True,timeout=300)
    if bundle_id=="dockhand":
        upd(85,"Auto-configuring Dockhand KirraNAS login…")
        time.sleep(5); msg+=" "+configure_dockhand()
    if bundle_id=="kirraphotos":
        upd(85,"Auto-configuring KirraPhotos (SSO auto-login, roles, auto-index)…")
        time.sleep(5); msg+=" "+promote_photoprism_sso_users()
    upd(92,"Checking container status…")
    containers=_app_containers(bundle_id,compose)
    running=[c for c in containers if c["state"].lower()=="running"]
    if containers and not running:
        tail=[]
        try:
            r=subprocess.run(["docker","compose","-f",str(compose),"logs","--tail","30"],
                             capture_output=True,text=True,timeout=60)
            tail=(r.stdout+r.stderr).splitlines()[-30:]
        except Exception: pass
        st.setdefault("apps",{})[bundle_id]={"installed":True,"running":False,
            "name":name,"port":meta.get("port"),"compose":str(compose),"bundle":True,"mode":"docker"}
        save_state(st)
        return {"ok":False,"message":f"{name} containers exited immediately ({'; '.join(c['name']+': '+c['status'] for c in containers)}). Container logs below show why.","log":log+["— container logs —"]+tail}
    # health: wait briefly for the bundle port where one is declared
    port=meta.get("port")
    if port:
        upd(96,f"Waiting for {name} on port {port}…")
        deadline=time.time()+90
        while time.time()<deadline and not _port_open(port): time.sleep(2)
        if _port_open(port): msg+=f" — answering on port {port}."
        else: msg+=f" — containers running; port {port} not answering yet, give it a minute."
    if bundle_id in KIRRAPLAY_APPS:
        # Never mark an update current on compose rc=0 alone: the
        # shipped backend must answer and report yt-dlp state.
        _ok,_vmsg=_verify_kirraplay_backend(bundle_id,upd=upd,wait=300)
        upd(98,"Backend verification",_vmsg)
        if not _ok:
            st.setdefault("apps",{})[bundle_id]={"installed":True,"running":False,
                "name":name,"port":port,"compose":str(compose),"bundle":True,"mode":"docker"}
            save_state(st)
            return {"ok":False,"message":f"{name} containers started but {_vmsg}","log":log}
        msg+=" "+_vmsg
    st.setdefault("apps",{})[bundle_id]={"installed":True,"running":True,
        "name":name,"port":port,"compose":str(compose),"bundle":True,"mode":"docker"}
    save_state(st)
    if bundle_id=="kirraphotos":
        r=start_photos_index()  # auto-index on install; then @every 3h schedule
        msg+=" Auto-index started (then every 3 hours)." if r.get("ok") else f" Auto-index: {r.get('error','')}"
    upd(100,"Done",msg)
    return {"ok":True,"message":f"✅ {name} installed and running. Click Open ↗ / its green-dot button (Continue with KirraNAS). {msg}"+SETUP_WIZARD_NOTE,"log":log}

# --- KirraPhotos (PhotoPrism) scan/index from the portal ---
# Rasel (25 Dec 2026): PhotoPrism showed no images and no visible
# add-folder/scan option. KirraNAS already mounts pools (/srv) and homes
# (/home -> originals/home) as PhotoPrism originals, so users never add
# folders inside PhotoPrism: put photos in a pool folder or ~/Photos
# (~/Pictures works too), then one-click Scan here runs `photoprism index`
# in the container as a background job with progress + task-bar entry.
PHOTO_EXTS={".jpg",".jpeg",".png",".heic",".heif",".gif",".webp",".tif",".tiff",
            ".bmp",".raw",".dng",".cr2",".cr3",".nef",".arw",".mp4",".mov",".m4v"}

def photoprism_container():
    """Running PhotoPrism container name, or '' (never raises)."""
    try:
        r=subprocess.run(["docker","ps","--format","{{.Names}}"],
                         capture_output=True,text=True,timeout=15)
        for n in r.stdout.split():
            if "photoprism" in n and "https" not in n:
                return n
    except Exception:
        pass
    return ""

def _count_photos(root, cap=20000):
    n=0
    try:
        for dirpath,dirnames,filenames in os.walk(root):
            dirnames[:]=[d for d in dirnames if not d.startswith(".")]
            n+=sum(1 for f in filenames if Path(f).suffix.lower() in PHOTO_EXTS)
            if n>=cap: return n
    except Exception:
        pass
    return n

def promote_photoprism_sso_users():
    """PhotoPrism registers OIDC users as Guest (no library access).
    Promote: KirraNAS admins -> Admin, other SSO users -> User."""
    cont=photoprism_container()
    if not cont: return ""
    try:
        r=subprocess.run(["docker","exec",cont,"photoprism","users","ls"],
                         capture_output=True,text=True,timeout=120)
    except Exception:
        return ""
    import grp as _grp, pwd as _pwd
    admins=set()
    for g in ("sudo","admin","wheel"):
        try: admins.update(_grp.getgrnam(g).gr_mem)
        except Exception: pass
    try:
        admins.update(e.pw_name for e in _pwd.getpwall() if e.pw_uid==0)
    except Exception: pass
    done=[]
    for line in r.stdout.splitlines():
        cells=[c.strip() for c in line.split("│")]
        # cells: ['',uid,username,email,role,auth,super,web,webdav,mcp,path,'']
        if len(cells)<7 or cells[5]!="OIDC" or cells[4] not in ("Guest","Viewer"):
            continue
        user=cells[2]
        base="".join(ch for ch in user if not ch.isdigit()) or user
        role="admin" if user in admins or base in admins else "user"
        try:
            subprocess.run(["docker","exec",cont,"photoprism","users","mod",
                            "-r",role,user],capture_output=True,text=True,timeout=120)
            done.append(f"{user}->{role}")
        except Exception: pass
    if done: audit("photos.promote",",".join(done))
    return ("SSO users promoted: "+", ".join(done)) if done else ""

def photos_status():
    """Where KirraPhotos looks, how many photos are there, container state."""
    pools=sorted(d.name for d in Path("/srv").iterdir() if d.is_dir()) \
        if Path("/srv").is_dir() else []
    homes=[]
    if Path("/home").is_dir():
        for h in sorted(Path("/home").iterdir()):
            if h.is_dir():
                homes.append({"user":h.name,
                              "photos_dir":(h/"Photos").is_dir(),
                              "pictures_dir":(h/"Pictures").is_dir()})
    return {"ok":True,"container":photoprism_container(),
            "running":bool(photoprism_container()),
            "pools":pools,"homes":homes,
            "pool_photos":_count_photos("/srv"),
            "home_photos":_count_photos("/home"),
            "guidance":("KirraPhotos already watches your pools (/srv/<pool>) and "
                        "home folders (home/<username>). Put photos in a pool "
                        "folder or ~/Photos (~/Pictures also works), then click "
                        "Scan / Index photos — no folder setup inside PhotoPrism.")}

def start_photos_index(role="admin"):
    """One-click PhotoPrism index as a background job (admin only)."""
    if NAS_ONLY: return nas_only_error()
    if not DEMO and role!="admin":
        return {"ok":False,"error":"admin only — ask a KirraNAS admin to scan photos"}
    if any(j.get("kind")=="photos.index" and not j.get("done") for j in JOBS.values()):
        return {"ok":False,"error":"A photo scan is already running — see the task bar"}
    job_id=secrets.token_hex(6)
    JOBS[job_id]={"id":job_id,"kind":"photos.index","name":"KirraPhotos",
                  "pct":5,"stage":"Starting photo scan…","done":False,"ok":None,
                  "message":"","log":[],"containers":[],"started":time.time(),
                  "label":"Scan / Index KirraPhotos"}
    def run():
        audit("photos.index","photoprism index")
        if DEMO:
            for pct,stage in ((30,"Scanning pools (/srv)… (demo)"),
                              (65,"Scanning home folders (~/Photos, ~/Pictures)… (demo)"),
                              (100,"Done")):
                _job_update(job_id,pct=pct,stage=stage,
                            log=JOBS[job_id]["log"]+[stage]); time.sleep(0.6)
            _job_update(job_id,pct=100,done=True,ok=True,stage="Done",
                        message="DEMO simulated scan. On a real NAS this runs "
                                "`photoprism index` over pools + home folders.")
            return
        cont=photoprism_container()
        if not cont:
            _job_update(job_id,pct=100,done=True,ok=False,stage="Failed",
                        message="KirraPhotos is not running. Install/start the "
                                "KirraPhotos bundle in App Store first, then Scan again.")
            return
        st=photos_status()
        _job_update(job_id,pct=15,stage="Indexing pools + home folders…",
                    log=[f"Container: {cont}",
                         f"Photos found on disk: {st['pool_photos']} in pools, "
                         f"{st['home_photos']} in home folders",
                         "Running: photoprism index"])
        try:
            proc=subprocess.Popen(["docker","exec",cont,"photoprism","index"],
                                  stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                  text=True,bufsize=1)
            lines=[]
            for line in proc.stdout:
                line=line.rstrip()
                if line:
                    lines.append(line)
                    _job_update(job_id,pct=min(95,15+len(lines)),
                                stage="Indexing… "+line[:90],log=lines[-40:])
            rc=proc.wait(timeout=3600)
        except Exception as ex:
            _job_update(job_id,pct=100,done=True,ok=False,stage="Failed",
                        message=f"Photo scan failed: {ex}")
            return
        if rc==0:
            promote_photoprism_sso_users()
            _job_update(job_id,pct=100,done=True,ok=True,stage="Done",
                        message="✅ Scan complete. Open KirraPhotos — new photos "
                                "appear in Search / Library. Still empty? Put photos "
                                "in a pool folder (/srv/<pool>) or ~/Photos, then Scan again.")
        else:
            _job_update(job_id,pct=100,done=True,ok=False,stage="Failed",
                        message=f"photoprism index exited {rc} — see log above. "
                                "Check Docker logs for the PhotoPrism container.")
    threading.Thread(target=run,daemon=True).start()
    return {"ok":True,"job":job_id,"message":"Scanning photos…"}


def start_catalog_install(app_id, mode="docker"):
    """Catalog (Other apps) install as background job with progress.
    mode docker (default) or native (systemd, no Docker) where
    native_available — Rasel 27 Dec 2026 (MeTube example)."""
    if mode not in ("docker","native"): mode="docker"
    app=next((a for a in all_apps() if a["id"]==app_id),None)
    if not app: return {"ok":False,"error":"unknown app"}
    if mode=="native" and not native_available(app_id):
        m=install_modes(app_id)
        return {"ok":False,"error":f"{app['name']} native install is {m['native']}. {m['note']} Use Docker install."}
    if NAS_ONLY and mode!="native": return nas_only_error()
    name=app["name"]; job_id=secrets.token_hex(6)
    JOBS[job_id]={"id":job_id,"kind":"app.install","name":name,"app_id":app_id,
                  "action":"install","pct":5,"stage":f"Installing {name} ({mode}) — preparing…",
                  "done":False,"ok":None,"message":"",
                  "log":[f"Install requested for {name} ({mode}) — preparing…"],
                  "containers":[],"started":time.time(),
                  "label":f"Install {name} ({mode})"}
    def run():
        try:
            r=(install_bundle_native(app_id,job_id=job_id) if mode=="native"
               else install_app(app_id))
        except Exception as ex:
            r={"ok":False,"message":f"{name} install failed: {ex}","log":[]}
        _job_update(job_id,pct=100,done=True,ok=bool(r.get("ok")),
                    stage="Done" if r.get("ok") else "Failed",
                    message=r.get("message") or r.get("error") or "",
                    log=(r.get("log") or JOBS[job_id].get("log") or [])[-40:])
    threading.Thread(target=run,daemon=True).start()
    return {"ok":True,"job":job_id,"message":f"Installing {name} ({mode})…"}

def start_bundle_install(bundle_id, mode="docker"):
    """Bundle install as background job: progress popup + bottom task bar.
    mode: "docker" (default) or "native" (systemd, no Docker, 32-bit OK
    where native_available)."""
    if mode not in ("docker","native"): mode="docker"
    if bundle_id=="pikistudio":
        r=install_bundle(bundle_id,mode="builtin")
        job_id=secrets.token_hex(6)
        JOBS[job_id]={"id":job_id,"kind":"bundle.install","name":"PikiStudio (video editor)",
            "app_id":bundle_id,"action":"install","pct":100,"stage":"Done" if r.get("ok") else "Failed",
            "done":True,"ok":bool(r.get("ok")),"started":time.time(),"finished":time.time(),
            "label":"Install PikiStudio (built-in, zero setup)",
            "message":r.get("message") or r.get("error",""),"log":[]}
        return {"ok":r.get("ok",False),"job":job_id,
                "message":r.get("message") or r.get("error",""),
                "error":r.get("error",""),"builtin":True}
    if NAS_ONLY and mode!="native": return nas_only_error()
    meta=next((b for b in BUNDLES if b["id"]==bundle_id),None)
    if not meta or (mode=="docker" and not bundle_compose(bundle_id)):
        return {"ok":False,"error":"unknown bundle"}
    if mode=="native" and not native_available(bundle_id):
        m=install_modes(bundle_id)
        return {"ok":False,"error":f"{meta['name']} native install is {m['native']}. {m['note']}"}
    name=meta["name"]
    job_id=secrets.token_hex(6)
    JOBS[job_id]={"id":job_id,"kind":"bundle.install","name":name,"app_id":bundle_id,
                  "action":"install","pct":5,"stage":f"Installing {name} — preparing…",
                  "done":False,"ok":None,"message":"",
                  "log":[f"Install requested for {name} ({mode}) — preparing…"],
                  "containers":[],
                  "started":time.time(),"label":f"Install {name} ({mode})"}
    def run():
        try:
            r=install_bundle(bundle_id,job_id=job_id,mode=mode)
        except Exception as ex:
            r={"ok":False,"message":f"{name} install failed: {ex}","log":[]}
        if r.get("ok"):
            _mark_embedded_bundle_current(bundle_id)
        _job_update(job_id,pct=100,done=True,ok=bool(r.get("ok")),
                    stage="Done" if r.get("ok") else "Failed",
                    message=r.get("message") or r.get("error") or "",
                    log=(r.get("log") or JOBS[job_id].get("log") or [])[-40:])
    threading.Thread(target=run,daemon=True).start()
    return {"ok":True,"job":job_id,"message":f"Installing {name}…"}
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
        return (f"Samba apply failed ({ex}). The KirraNAS service must run as root "
                f"to write /etc/samba — reinstall/update with install.sh, which sets "
                f"that up. Snippet:\n{text}")

def apply_nfs_shares():
    cfg = config()
    shares = [x for x in cfg.get("shares", []) if x.get("protocol") == "nfs"]
    text = "# KirraNAS NFS shares\n" + "".join(nfs_snippet(x) for x in shares)
    if DEMO:
        return "NFS exports simulated in demo mode."
    try:
        d = Path("/etc/exports.d")
        d.mkdir(parents=True, exist_ok=True)
        (d / "kirranas.exports").write_text(text)
        if shutil.which("exportfs"):
            r = subprocess.run(["exportfs", "-ra"], capture_output=True,
                               text=True, timeout=30)
            if r.returncode:
                return "NFS exports written, exportfs reload failed: " + \
                    (r.stderr or r.stdout).strip()[:300]
            return "NFS exports written and reloaded (exportfs -ra)."
        return "NFS exports written; install nfs-kernel-server to serve them."
    except Exception as ex:
        return f"NFS apply failed ({ex}). Snippet:\n{text}"

def apply_all_shares():
    if DEMO:
        return "Samba/NFS reload simulated in demo mode."
    return apply_smb_shares() + "\n" + apply_nfs_shares()

# --- storage disk setup ---
def _disk_in_use(d):
    """Why a disk cannot be used for a new pool (mounted/system/member).
    Walks the whole device tree: partitions, LUKS, LVM and RAID layers."""
    reasons, mounts = [], []
    for node in _flatten_block([d]):
        mounts += [m for m in (node.get("mountpoints") or []) if m]
        fs = node.get("fstype") or ""
        if fs in _MEMBER_FSTYPES:
            kind = {"btrfs": "btrfs pool", "zfs_member": "ZFS pool",
                    "crypto_LUKS": "LUKS encrypted volume",
                    "LVM2_member": "LVM volume group",
                    "linux_raid_member": "md RAID array"}[fs]
            reasons.append(f"part of an existing {kind}")
        if node.get("type") in ("lvm", "crypt", "raid0", "raid1", "raid5", "raid6", "raid10"):
            reasons.append(f"holds a {node['type']} device")
    if "/" in mounts:
        reasons.insert(0, "system disk (mounted at /)")
    elif mounts:
        reasons.append("mounted at " + ", ".join(sorted(set(mounts))))
    return "; ".join(dict.fromkeys(reasons))

def _smart_info(name):
    """Brand/model/serial/firmware/health from smartctl -i -H -A -j (best effort)."""
    if not shutil.which("smartctl"):
        return {}
    try:
        sr = subprocess.run(["smartctl", "-i", "-H", "-A", "-j", "/dev/" + name],
                            capture_output=True, text=True, timeout=20)
        sj = json.loads(sr.stdout)
    except Exception:
        return {}
    passed = sj.get("smart_status", {}).get("passed")
    return {"brand": (sj.get("model_family") or "").strip(),
            "model": (sj.get("model_name") or "").strip(),
            "serial": (sj.get("serial_number") or "").strip(),
            "firmware": (sj.get("firmware_version") or "").strip(),
            "health": "PASSED" if passed else ("FAILED" if passed is False else "unknown"),
            "temp_c": sj.get("temperature", {}).get("current"),
            "power_on_hours": sj.get("power_on_time", {}).get("hours")}

def detect_disks():
    if DEMO:
        return [{"name":"sda","brand":"Samsung","model":"Samsung SSD 870 EVO 500GB","size":"500G","size_bytes":500_000_000_000,"serial":"S5Y1DEMO001","firmware":"SVT02B6Q","tran":"sata","rota":False,"type":"disk","health":"PASSED","temp_c":34,"power_on_hours":1234,"fstype":"ext4","mountpoint":"/","in_use":"system disk (mounted at /)"},
                {"name":"sdb","brand":"Seagate","model":"Seagate IronWolf ST4000VN006","size":"4T","size_bytes":4_000_000_000_000,"serial":"ZDEMO002","firmware":"SC60","tran":"sata","rota":True,"type":"disk","health":"PASSED","temp_c":36,"power_on_hours":8420,"fstype":"","mountpoint":"","in_use":""},
                {"name":"sdc","brand":"Seagate","model":"Seagate IronWolf ST4000VN006","size":"4T","size_bytes":4_000_000_000_000,"serial":"ZDEMO003","firmware":"SC60","tran":"sata","rota":True,"type":"disk","health":"PASSED","temp_c":37,"power_on_hours":8412,"fstype":"","mountpoint":"","in_use":""},
                {"name":"sdd","brand":"Western Digital","model":"WDC WD40EFRX-68N32N0","size":"4T","size_bytes":4_000_000_000_000,"serial":"WD-DEMO004","firmware":"82.00A82","tran":"sata","rota":True,"type":"disk","health":"PASSED","temp_c":35,"power_on_hours":12040,"fstype":"","mountpoint":"","in_use":""}]
    try:
        r=subprocess.run(["lsblk","-J","-b","-o","NAME,VENDOR,MODEL,SIZE,SERIAL,REV,TRAN,ROTA,TYPE,FSTYPE,MOUNTPOINTS,RM,RO,WWN,DISC-GRAN"],
                         capture_output=True,text=True,timeout=20)
        data=json.loads(r.stdout); out=[]
        for d in data.get("blockdevices",[]):
            if d.get("type")=="disk":
                size_b=d.get("size") or 0
                sm = _smart_info(d.get("name") or "")
                out.append({"name":d.get("name"),
                            "brand":sm.get("brand") or (d.get("vendor") or "").strip(),
                            "model":sm.get("model") or (d.get("model") or "").strip(),
                            "size":fmt_bytes(size_b),"size_bytes":size_b,
                            "serial":sm.get("serial") or d.get("serial") or "",
                            "firmware":sm.get("firmware") or (d.get("rev") or "").strip(),
                            "tran":(d.get("tran") or "").strip(),"rota":bool(d.get("rota")),
                            "health":sm.get("health") or "unknown",
                            "temp_c":sm.get("temp_c"),"power_on_hours":sm.get("power_on_hours"),
                            "fstype":d.get("fstype") or "",
                            "removable":bool(d.get("rm")),"readonly":bool(d.get("ro")),
                            "wwn":d.get("wwn") or "",
                            "trim":bool(d.get("disc-gran") and str(d.get("disc-gran")) not in ("0","0B")),
                            "mountpoint":next((m for m in (d.get("mountpoints") or []) if m),""),
                            "in_use":_disk_in_use(d)})
        return out
    except Exception as ex:
        return [{"name":"error","model":str(ex),"size":"","serial":"","health":"","in_use":""}]

def list_pools():
    """Pools KirraNAS created (config) plus discovered mounted data
    filesystems under /srv or /mnt (btrfs/ZFS/ext4/xfs/ntfs/exfat/vfat),
    each with live mount state and capacity."""
    out = []
    seen = set()
    for pool in config().get("pools", []):
        mount = pool.get("mountpoint", "")
        mounted = DEMO or (bool(mount) and os.path.ismount(mount))
        entry = {**pool, "mounted": mounted}
        if DEMO:
            entry.update(total_bytes=20_000_000_000, used_bytes=2_000_000_000,
                         free_bytes=18_000_000_000, pct=10.0)
        elif mounted and mount:
            try:
                u = shutil.disk_usage(mount)
                entry.update(total_bytes=u.total, used_bytes=u.used, free_bytes=u.free,
                             pct=round(u.used / u.total * 100, 1) if u.total else 0)
            except Exception:
                pass
        out.append(entry)
        seen.add(pool.get("name"))
    if not DEMO:
        try:
            r = subprocess.run(["findmnt", "-J", "-t", "btrfs,zfs,ext4,ext3,xfs,ntfs,ntfs3,exfat,vfat,f2fs", "-o", "SOURCE,TARGET,FSTYPE"],
                               capture_output=True, text=True, timeout=15)
            for fs in json.loads(r.stdout).get("filesystems", []):
                target = fs.get("target", "")
                name = target.rstrip("/").rsplit("/", 1)[-1] or fs.get("source", "")
                if name in seen or target in ("/", "/boot", "/boot/efi"):
                    continue
                if fs.get("fstype") not in ("btrfs", "zfs") and not target.startswith(("/srv/", "/mnt/")):
                    continue
                seen.add(name)
                disks = []
                src = fs.get("source", "")
                if src.startswith("/dev/"):
                    disks = [src[5:].split("[")[0]]
                entry = {"name": name, "fs": fs.get("fstype", ""), "raid": "",
                         "disks": disks, "mountpoint": target}
                # Remember it so mount/unmount still works after unmounting.
                cfg = config(); cfg.setdefault("pools", []).append(entry)
                save_json(CONFIG_PATH, cfg)
                discovered = {**entry, "mounted": True, "discovered": True}
                try:
                    u = shutil.disk_usage(target)
                    discovered.update(total_bytes=u.total, used_bytes=u.used,
                                      free_bytes=u.free,
                                      pct=round(u.used / u.total * 100, 1) if u.total else 0)
                except Exception:
                    pass
                out.append(discovered)
        except Exception:
            pass
    return out

def _blkid_uuid(pool):
    for d in pool.get("disks") or []:
        try:
            r = subprocess.run(["blkid", "-s", "UUID", "-o", "value", "/dev/" + d],
                               capture_output=True, text=True, timeout=15)
            if r.stdout.strip():
                return r.stdout.strip()
        except Exception:
            pass
    return ""

def ensure_pools_automount():
    """Automount registered pools at portal startup (Rasel 27 Dec,
    hub5 btrfs pool not mounted after reboot): btrfs/ext4/xfs by
    UUID/LABEL + fstab persist (nofail), ZFS import+mount. Root and
    already-mounted pools are left alone; failures are audited, never
    fatal. Runs as root (portal service); no-op in demo/live."""
    done = []
    try:
        if DEMO or is_live_mode() or os.geteuid() != 0:
            return done
        # btrfs multi-device: make sure all member devices are scanned
        subprocess.run(["btrfs", "device", "scan"], capture_output=True, timeout=60)
        for pool in config().get("pools", []):
            mount = pool.get("mountpoint", "")
            name = pool.get("name", "")
            if not mount or mount == "/" or os.path.ismount(mount):
                continue
            try:
                if pool.get("fs") == "zfs":
                    subprocess.run(["zpool", "import", name],
                                   capture_output=True, timeout=120)
                    r = subprocess.run(["zfs", "mount", name],
                                       capture_output=True, text=True, timeout=120)
                else:
                    src = ("UUID=" + pool["uuid"]) if pool.get("uuid") else \
                          ("LABEL=" + name if pool.get("fs") == "btrfs"
                           else "/dev/" + (pool.get("disks") or [""])[0])
                    opts = ("compress=zstd:3,noatime" if pool.get("fs") == "btrfs"
                            else "defaults")
                    Path(mount).mkdir(parents=True, exist_ok=True)
                    r = subprocess.run(["mount", "-t", pool.get("fs") or "auto",
                                        "-o", opts, src, mount],
                                       capture_output=True, text=True, timeout=120)
                if r.returncode == 0 and os.path.ismount(mount):
                    done.append(name)
                    if pool.get("fs") == "btrfs":
                        uuid = pool.get("uuid") or _blkid_uuid(pool)
                        if uuid:
                            _fstab_persist(uuid, mount, "btrfs",
                                           "compress=zstd:3,noatime,nofail")
                else:
                    audit("pool.automount.failed",
                          f"{name} {mount}: {(r.stdout + r.stderr).strip()[:300]}")
            except Exception as ex:
                audit("pool.automount.failed", f"{name} {mount}: {ex}")
        if done:
            audit("pool.automount", ", ".join(done))
    except Exception:
        pass
    return done

def pool_mount_action(name, action):
    pool = next((x for x in list_pools() if x.get("name") == name), None)
    if not pool:
        return {"ok": False, "error": f"unknown pool {name!r}"}
    mount = pool.get("mountpoint", "")
    if DEMO:
        return {"ok": True, "message": f"DEMO simulated: {action} {name} ({mount})"}
    if os.geteuid() != 0:
        return {"ok": False, "error": "KirraNAS service is not running as root, so it cannot mount/unmount pools."}
    if pool.get("fs") == "zfs":
        steps = [["zfs", "mount", name]] if action == "mount" else [["zfs", "umount", name]]
    elif action == "mount":
        src = ("UUID=" + pool["uuid"]) if pool.get("uuid") else \
              ("LABEL=" + name if pool.get("fs") == "btrfs" and pool.get("disks")
               else "/dev/" + pool["disks"][0])
        opts = "compress=zstd:3,noatime" if pool.get("fs") == "btrfs" else "defaults"
        steps = [["mkdir", "-p", mount],
                 ["mount", "-t", pool.get("fs") or "auto", "-o", opts, src, mount]]
    else:
        steps = [["umount", mount]]
    audit(f"pool.{action}", name)
    for step in steps:
        r = subprocess.run(step, capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            return {"ok": False, "message": (r.stdout + r.stderr).strip()[:1000]}
    if action == "mount" and pool.get("fs") == "btrfs":
        uuid = pool.get("uuid") or _blkid_uuid(pool)
        if uuid:
            _fstab_persist(uuid, mount, "btrfs", "compress=zstd:3,noatime,nofail")
    return {"ok": True, "message": f"Pool {name} {action}ed at {mount}"}

# --- import / export existing pools (move disks between systems safely) ---
# Import never formats: ZFS uses `zpool import`, btrfs mounts by UUID and
# registers the pool. Export never destroys: ZFS `zpool export`, btrfs
# unmounts and unregisters. Discovery is re-run server-side before any
# action; client-supplied device lists are never trusted.
def _parse_zpool_import(text):
    pools, cur = [], None
    for line in (text or "").splitlines():
        m = re.match(r"\s*pool:\s*(\S+)", line)
        if m:
            cur = {"fs": "zfs", "name": m.group(1), "id": "", "state": "",
                   "action": "", "devices": [], "mounted": False}
            pools.append(cur); continue
        if cur is None: continue
        m = re.match(r"\s*id:\s*(\d+)", line)
        if m: cur["id"] = m.group(1); continue
        m = re.match(r"\s*state:\s*(\S+)", line)
        if m: cur["state"] = m.group(1); continue
        m = re.match(r"\s*action:\s*(.+)", line)
        if m: cur["action"] = m.group(1).strip(); continue
        m = re.match(r"\s+(\S+)\s+(ONLINE|DEGRADED|FAULTED|UNAVAIL|REMOVED)\b", line)
        if m and m.group(1) not in (cur["name"], "mirror", "raidz1", "raidz2", "raidz3", "spare", "logs", "cache") \
                and not m.group(1).startswith(("mirror-", "raidz")):
            cur["devices"].append(m.group(1))
    return pools

def _parse_btrfs_show(text):
    pools, cur = [], None
    for line in (text or "").splitlines():
        m = re.match(r"Label:\s*(?:'([^']*)'|(\S+))\s+uuid:\s*([0-9a-fA-F-]{36})", line)
        if m:
            cur = {"fs": "btrfs", "name": m.group(1) or "", "id": m.group(3),
                   "state": "", "devices": [], "mounted": False}
            pools.append(cur); continue
        if cur is None: continue
        m = re.search(r"Total devices\s+(\d+)\s+FS bytes used\s+(\S+)", line)
        if m: cur["state"] = f"{m.group(1)} device(s), {m.group(2)} used"; continue
        m = re.search(r"devid\s+\d+\s+size\s+\S+\s+used\s+\S+\s+path\s+(\S+)", line)
        if m: cur["devices"].append(m.group(1))
    return pools

def discover_importable_pools():
    """Existing ZFS/btrfs pools on attached disks that KirraNAS is not
    already managing — safe to offer for import (nothing is formatted)."""
    if DEMO:
        return [{"fs": "zfs", "name": "oldpool", "id": "12345678901234567890",
                 "state": "ONLINE", "action": "The pool can be imported using its name or numeric identifier.",
                 "devices": ["sdb", "sdc"], "mounted": False},
                {"fs": "btrfs", "name": "mediapool", "id": "11111111-2222-3333-4444-555555555555",
                 "state": "2 device(s), 1.20TiB used", "devices": ["/dev/sdd", "/dev/sde"],
                 "mounted": False}]
    known = {x.get("name") for x in config().get("pools", [])}
    out = []
    if shutil.which("zpool"):
        try:
            imported = subprocess.run(["zpool", "list", "-H", "-o", "name"],
                                      capture_output=True, text=True, timeout=15).stdout.split()
            r = subprocess.run(["zpool", "import"], capture_output=True, text=True, timeout=60)
            for pool in _parse_zpool_import(r.stdout + r.stderr):
                if pool["name"] not in imported:
                    pool["name_taken"] = pool["name"] in known
                    out.append(pool)
        except Exception:
            pass
    if shutil.which("btrfs"):
        try:
            mounted_src = subprocess.run(["findmnt", "-rn", "-t", "btrfs", "-o", "SOURCE"],
                                         capture_output=True, text=True, timeout=15).stdout
            r = subprocess.run(["btrfs", "filesystem", "show"],
                               capture_output=True, text=True, timeout=60)
            for pool in _parse_btrfs_show(r.stdout + r.stderr):
                if any(d in mounted_src for d in pool["devices"]):
                    continue  # already mounted somewhere — leave it alone
                if not pool["name"]:
                    pool["name"] = "btrfs-" + pool["id"][:8]
                pool["name_taken"] = pool["name"] in known
                out.append(pool)
        except Exception:
            pass
    return out

def _register_pool(entry):
    cfg = config()
    cfg["pools"] = [x for x in cfg.get("pools", []) if x.get("name") != entry["name"]]
    cfg["pools"].append(entry); save_json(CONFIG_PATH, cfg)

def _unregister_pool(name):
    cfg = config()
    cfg["pools"] = [x for x in cfg.get("pools", []) if x.get("name") != name]
    save_json(CONFIG_PATH, cfg)

def pool_import(form):
    fs = form.get("fs", [""])[0].strip().lower()
    ident = form.get("id", [""])[0].strip()
    confirm = form.get("confirm", [""])[0].strip()
    force = form.get("force", [""])[0].strip() == "FORCE"
    found = next((x for x in discover_importable_pools()
                  if x["fs"] == fs and x["id"] == ident), None)
    if not found:
        return {"ok": False, "error": "That pool is no longer detected. Re-scan and try again — nothing was changed."}
    name = found["name"]
    if confirm != name:
        return {"ok": False, "error": f"Type pool name '{name}' to confirm importing it (import never formats)."}
    if found.get("name_taken"):
        return {"ok": False, "error": f"A pool named '{name}' is already registered. Export/rename it first."}
    mount = "/srv/" + name
    if DEMO:
        return {"ok": True, "message": f"DEMO simulated: import {fs} pool {name} at {mount} (no formatting)."}
    if os.geteuid() != 0:
        return {"ok": False, "error": "KirraNAS service is not running as root, so it cannot import pools."}
    if os.path.ismount(mount) or (os.path.isdir(mount) and os.listdir(mount)):
        return {"ok": False, "error": f"{mount} already exists and is not empty — move it aside first."}
    steps = []
    if fs == "zfs":
        steps.append(["zpool", "import"] + (["-f"] if force else []) + [ident])
        steps.append(["zfs", "set", "mountpoint=" + mount, name])
        steps.append(["zfs", "mount", name])
    else:
        steps.append(["mkdir", "-p", mount])
        steps.append(["mount", "-t", "btrfs", "-o", "compress=zstd:3,noatime",
                      "UUID=" + ident, mount])
    audit("pool.import", f"{fs} {name}" + (" FORCE" if force else ""))
    for step in steps:
        r = subprocess.run(step, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            hint = ""
            if fs == "zfs" and not force and "in use" in (r.stdout + r.stderr):
                hint = ("\nThis pool was last used by another system and was not exported there. "
                        "Only force-import if that system is off / the disks are moved for good: "
                        "tick Force and type FORCE in the dialog.")
            return {"ok": False, "message": ((r.stdout + r.stderr).strip()[:1000] + hint)}
    disks = [d.replace("/dev/", "") for d in found.get("devices", [])]
    _register_pool({"name": name, "fs": fs, "raid": "", "disks": disks,
                    "mountpoint": mount, "imported": True, "uuid": ident if fs == "btrfs" else ""})
    if fs == "btrfs":
        try:
            with open("/etc/fstab", "a") as fh:
                fh.write(f"UUID={ident} {mount} btrfs compress=zstd:3,noatime,nofail 0 0\n")
        except Exception:
            pass
    return {"ok": True, "message": f"Imported {fs} pool '{name}' at {mount}. Nothing was formatted — your data is as it was."}

def pool_export(form):
    name = form.get("pool", [""])[0].strip()
    confirm = form.get("confirm", [""])[0].strip()
    force = form.get("force", [""])[0].strip() == "FORCE"
    pool = next((x for x in list_pools() if x.get("name") == name), None)
    if not pool:
        return {"ok": False, "error": f"unknown pool {name!r}"}
    if pool.get("fs") not in ("zfs", "btrfs"):
        return {"ok": False, "error": "Export applies to ZFS/btrfs pools (use Unmount for others)."}
    if confirm != name:
        return {"ok": False, "error": f"Type pool name '{name}' to confirm exporting it (data is not deleted)."}
    if DEMO:
        return {"ok": True, "message": f"DEMO simulated: export {pool['fs']} pool {name} (data untouched, can re-import)."}
    if os.geteuid() != 0:
        return {"ok": False, "error": "KirraNAS service is not running as root, so it cannot export pools."}
    mount = pool.get("mountpoint", "")
    if pool["fs"] == "zfs":
        steps = [["zpool", "export"] + (["-f"] if force else []) + [name]]
    else:
        steps = [["umount", mount]] if mount and os.path.ismount(mount) else []
    audit("pool.export", f"{pool['fs']} {name}" + (" FORCE" if force else ""))
    for step in steps:
        r = subprocess.run(step, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            return {"ok": False, "message": (r.stdout + r.stderr).strip()[:1000] +
                    "\nPool is busy — stop apps/shares using it, then retry. Nothing was changed."}
    if pool["fs"] == "btrfs":
        try:
            lines = Path("/etc/fstab").read_text().splitlines()
            keep = [l for l in lines if not (mount and f" {mount} " in l and "btrfs" in l)]
            Path("/etc/fstab").write_text("\n".join(keep) + "\n")
        except Exception:
            pass
    _unregister_pool(name)
    return {"ok": True, "message": f"Exported {pool['fs']} pool '{name}'. Data untouched — move the disks and Import it on the other system (or re-import here)."}

# Pool inputs end up in root disk-formatting commands, so every field is
# strictly validated against an allowlist before any command is built, and
# commands run as argv lists — never through a shell.
_POOL_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")
_DISK_RE = re.compile(r"^(?:sd[a-z]+|hd[a-z]+|vd[a-z]+|xvd[a-z]+|nvme\d+n\d+|mmcblk\d+)$")
_MOUNT_RE = re.compile(r"^/[A-Za-z0-9][A-Za-z0-9/_.-]*$")

def pool_plan(form):
    """Validate pool form input and return (steps, display, error).

    steps is a list of argv lists to execute in order; display is the same
    plan as one shell-quoted string for the UI, demo mode and audit log.
    """
    name = form.get("pool", [""])[0].strip()
    fs = form.get("fs", ["btrfs"])[0].strip().lower()
    raid = form.get("raid", ["single"])[0].strip().lower()
    disks = [d.strip() for d in form.get("disks", [""])[0].split(",") if d.strip()]
    mount = form.get("mountpoint", [""])[0].strip() or ("/srv/" + name)
    if not name or not disks:
        return None, None, "pool name and disks required"
    if not _POOL_NAME_RE.match(name):
        return None, None, "pool name must start with a letter and contain only letters, digits, '-' or '_' (max 32 chars)"
    if fs not in ("zfs", "btrfs", "ext4", "xfs", "ntfs", "exfat"):
        return None, None, "filesystem must be zfs, btrfs, ext4, xfs, ntfs or exfat"
    if raid not in ("single", "mirror", "raidz1", "raid5", "raidz2", "raid6", "raid10"):
        return None, None, "raid level must be single, mirror, raidz1/raid5, raidz2/raid6 or raid10"
    if fs in ("ext4", "xfs", "ntfs", "exfat") and (raid != "single" or len(disks) != 1):
        return None, None, f"{fs} pools are single-disk here — choose exactly 1 disk and Single, or use btrfs/ZFS for RAID"
    for d in disks:
        if not _DISK_RE.match(d):
            return None, None, f"invalid disk name: {d!r} (expected e.g. sdb, nvme0n1)"
    if len(set(disks)) != len(disks):
        return None, None, "duplicate disks listed"
    if raid == "mirror" and len(disks) < 2:
        return None, None, "mirror needs at least 2 disks"
    if raid == "raid10" and (len(disks) < 4 or len(disks) % 2):
        return None, None, "raid10 needs an even number of disks, at least 4"
    if raid in ("raidz1", "raid5") and len(disks) < 3:
        return None, None, f"{raid} needs at least 3 disks"
    if raid in ("raidz2", "raid6") and len(disks) < 4:
        return None, None, f"{raid} needs at least 4 disks (survives 2 failures)"
    if not _mountpoint_safe(mount):
        return None, None, "mountpoint must be a safe absolute path like /srv/poolname"
    devs = ["/dev/" + d for d in disks]
    if fs == "zfs":
        if raid == "raid10":
            mode = []
            for i in range(0, len(devs), 2):
                mode += ["mirror", devs[i], devs[i + 1]]
            devs = []
        else:
            mode = {"single": [], "mirror": ["mirror"], "raidz1": ["raidz1"],
                    "raid5": ["raidz1"], "raidz2": ["raidz2"],
                    "raid6": ["raidz2"]}[raid]
        enc = form.get("encrypt", [""])[0] == "1"
        steps = [["zpool", "create", "-f", "-O", "compression=lz4"] +
                 (["-O", "encryption=aes-256-gcm", "-O", "keyformat=passphrase",
                   "-O", "keylocation=prompt"] if enc else []) + [
                   "-O", "atime=off", "-O", f"mountpoint={mount}", name] + mode + devs]
    elif fs == "btrfs":
        prof = {"single": "single", "mirror": "raid1", "raid5": "raid5",
                "raidz1": "raid5", "raid6": "raid6", "raidz2": "raid6",
                "raid10": "raid10"}[raid]
        steps = [["mkfs.btrfs", "-f", "-L", name, "-d", prof, "-m", prof] + devs,
                 ["mkdir", "-p", mount],
                 ["mount", "-o", "compress=zstd:3,noatime", devs[0], mount]]
    else:
        mkfs = {"ext4": ["mkfs.ext4", "-F", "-L", name],
                "xfs": ["mkfs.xfs", "-f", "-L", name[:12]],
                "ntfs": ["mkfs.ntfs", "-f", "-L", name],
                "exfat": ["mkfs.exfat", "-L", name[:15]]}[fs]
        steps = [mkfs + [devs[0]], ["mkdir", "-p", mount],
                 ["mount", devs[0], mount]]
    display = " && ".join(" ".join(shlex.quote(a) for a in step) for step in steps)
    return steps, display, None

def pool_commands(form):
    """Backwards-compatible wrapper: (display command, error)."""
    _steps, display, err = pool_plan(form)
    return display, err

def create_pool(form):
    steps, cmd, err = pool_plan(form)
    if err:
        return {"ok": False, "error": err}
    name = form.get("pool", [""])[0].strip()
    if form.get("confirm", [""])[0].strip() != name:
        return {"ok": False, "error": f"Type pool name '{name}' to confirm destructive format"}
    if not DEMO:
        by_name = {d["name"]: d for d in detect_disks()}
        chosen = [d.strip() for d in form.get("disks", [""])[0].split(",") if d.strip()]
        busy = [f"/dev/{d} — {by_name[d]['in_use']}" for d in chosen
                if d in by_name and by_name[d].get("in_use")]
        if busy:
            return {"ok": False, "error": "These disks are already in use and cannot be "
                    "formatted into a new pool:\n" + "\n".join(busy) +
                    "\nUnmount the pool / choose free disks, or wipe the disk first "
                    "if you really want to reuse it."}
    audit("pool.create", cmd)
    if DEMO:
        return {"ok": True, "message": "DEMO simulated, nothing formatted. Command would be:\n" + cmd}
    if os.geteuid() != 0:
        return {"ok": False, "error": "KirraNAS service is not running as root, so it cannot create filesystems. Reinstall/update with install.sh (service runs as root, portal login uses your OS account). Command:\n" + cmd}
    out = []
    for step in steps:
        r = subprocess.run(step, capture_output=True, text=True, timeout=600)
        out.append((r.stdout + r.stderr).strip())
        if r.returncode != 0:
            return {"ok": False, "message": ("\n".join(x for x in out if x) or cmd)[:2000]}
    # Record the pool so the portal can list/mount/unmount it, and persist
    # the mount across reboots via fstab (nofail so boot never blocks).
    fs = form.get("fs", ["btrfs"])[0].strip().lower()
    raid = form.get("raid", ["single"])[0].strip().lower()
    disks = [d.strip() for d in form.get("disks", [""])[0].split(",") if d.strip()]
    mount = form.get("mountpoint", [""])[0].strip() or ("/srv/" + name)
    cfg = config(); pools = [x for x in cfg.get("pools", []) if x.get("name") != name]
    pools.append({"name": name, "fs": fs, "raid": raid, "disks": disks, "mountpoint": mount})
    cfg["pools"] = pools; save_json(CONFIG_PATH, cfg)
    if fs in ("btrfs", "ext4", "xfs", "ntfs", "exfat"):
        try:
            fstab = Path("/etc/fstab"); text = fstab.read_text() if fstab.exists() else ""
            if mount not in text:
                with fstab.open("a") as fh:
                    fh.write(f"LABEL={name[:12] if fs=='xfs' else name[:15] if fs=='exfat' else name} {mount} {fs} " + ("compress=zstd:3,noatime,nofail" if fs=="btrfs" else "defaults,nofail") + " 0 0\n")
        except Exception:
            pass
    return {"ok": True, "message": ("\n".join(x for x in out if x) or cmd)[:2000]}

def system_links():
    defaults = {}  # panel links removed with CasaOS/Webmin/Cosmos
    links = dict(defaults)
    links.update(config().get("system_links", {}) or {})
    # Migrate the old saved HTTP default to the HTTPS proxy; a URL the user
    # deliberately customised to something else is left untouched.
    return links


# --- in-portal Help / How-to (mirrors docs/HELP.md) ---
# --- KirraBackup & Sync: unique combination (Rasel design, 24 Dec 2026) ---
# rclone (MIT) = transport/sync/mount to 70+ clouds; Duplicati (MIT core,
# proprietary modules excluded) = encrypted dedup versioned backup;
# UrBackup (AGPL-3.0) = client/server PC file+image backup. All upstream,
# credited, never forked/rebranded. KirraNAS adds: one job model, gatekeeper
# login, Essential Eight backup mapping, 3-2-1 checks, Windows rclone agent.
BACKUP_ENGINES=("rclone-sync","rclone-versioned","duplicati","urbackup")
def backup_job_validate(job):
    name=str(job.get("name","")).strip(); src=str(job.get("source","")).strip()
    dst=str(job.get("dest","")).strip(); eng=job.get("engine","rclone-versioned")
    if not re.match(r"^[A-Za-z0-9 _-]{1,60}$",name): return "Job name: letters, numbers, space, - _ (max 60)"
    if eng not in BACKUP_ENGINES: return "Unknown backup engine"
    if not src or not dst: return "Source and destination are required"
    if src==dst: return "Source and destination must differ"
    for v in (src,dst):
        if not re.match(r"^[A-Za-z0-9_-]+:",v) and not v.startswith(("/srv/","/mnt/","/home/")):
            return "Use a pool/share/home path (/srv, /mnt, /home) or remote:path"
    try: ret=int(job.get("retention_days",30))
    except Exception: return "Retention must be a number of days"
    if not 1<=ret<=3650: return "Retention 1-3650 days"
    if job.get("encryption") in ("1","true",True) and eng.startswith("rclone") and "crypt" not in dst.split(":")[0].lower():
        return "Encryption on: destination must be an rclone crypt remote (name containing 'crypt'), e.g. crypt:Backups — create it in Shell: rclone config create crypt crypt remote=<remote>:<path>"
    return None
def backup_job_command(job, stamp="latest"):
    eng=job.get("engine","rclone-versioned"); src=job["source"]; dst=job["dest"]
    if eng=="duplicati": return ["docker","exec","duplicati-duplicati-1","duplicati-cli","backup",dst,src,"--encryption-module=aes","--compression-module=zip","--dblock-size=50mb",f"--retention-policy={int(job.get('retention_days',30))}D"]
    if eng=="urbackup": return ["urbackupclientctl","start","-f","-d",src]
    if eng=="rclone-sync": return rclone_cmd(["sync",src,dst,"--transfers","4","--checkers","8"],dst,src)
    return rclone_cmd(["copy",src,dst,"--backup-dir",dst.rstrip("/")+"/.kirra-versions/"+stamp,"--transfers","4","--checkers","8"],dst,src)
def backup_verify_command(job):
    if job.get("engine")=="duplicati": return ["docker","exec","duplicati-duplicati-1","duplicati-cli","test",job["dest"],"all"]
    return rclone_cmd(["check",job["source"],job["dest"],"--one-way"],job["dest"],job["source"])
def backup_path_capacity(path):
    """Capacity of the filesystem holding a local path (walk up to an
    existing ancestor); cloud remotes report kind=remote, no fake numbers."""
    path=str(path or "")
    if not path.startswith("/"):
        return {"kind":"remote","label":path.split(":")[0] or "remote"}
    cur=Path(path)
    while not cur.exists() and cur.parent!=cur: cur=cur.parent
    try:
        u=shutil.disk_usage(cur)
        return {"kind":"local","used":u.used,"free":u.free,"total":u.total,
                "pct":round(u.used/u.total*100,1) if u.total else 0}
    except Exception:
        return {"kind":"local"}
def backup_job_visual(job):
    j=dict(job); runs=int(j.get("runs") or 0); ok=int(j.get("successes") or 0)
    j["success_pct"]=round(ok/runs*100) if runs else (100 if j.get("last_run_ok") else 0)
    j["src_cap"]=backup_path_capacity(j.get("source")); j["dst_cap"]=backup_path_capacity(j.get("dest"))
    try: j["retention_days"]=int(j.get("retention_days") or 30)
    except Exception: j["retention_days"]=30
    return j
def backup_visual_jobs(jobs): return [backup_job_visual(j) for j in jobs]
def backup_e8_checklist(jobs):
    return {"regular_backups": bool(jobs),
      "scheduled": any(j.get("schedule") for j in jobs),
      "versioned_or_encrypted": any(j.get("engine") in ("rclone-versioned","duplicati","urbackup") or j.get("encryption") for j in jobs),
      "offsite_cloud": any(":" in str(j.get("dest","")) and not str(j.get("dest","")).startswith("/") for j in jobs),
      "restore_tested": any(j.get("last_verify_ok") for j in jobs),
      "guidance":"Essential Eight (regular backups): back up important data/settings regularly, keep versioned + offline/immutable copies ransomware cannot reach, and test restores. 3-2-1: 3 copies, 2 media, 1 off-site."}
def windows_agent_script(nas="kirranas",share="backups",source=r"C:\Users\%USERNAME%\Documents",time="02:00"):
    nas=re.sub(r"[^A-Za-z0-9._-]","",nas) or "kirranas"; share=re.sub(r"[^A-Za-z0-9._-]","",share) or "backups"
    if not re.match(r"^\d{2}:\d{2}$",time): time="02:00"
    return f"""# KirraBackup Windows Agent (rclone) - generated by KirraNAS
# Installs rclone, creates an SMB remote to KirraNAS, syncs with versions,
# and registers a daily Scheduled Task. Run in PowerShell as your user.
$ErrorActionPreference='Stop'
winget install --id Rclone.Rclone -e --accept-source-agreements --accept-package-agreements
$cred=Get-Credential -Message 'KirraNAS username/password for \\{nas}\\{share}'
$pass=rclone obscure $cred.GetNetworkCredential().Password
rclone config create kirranas smb host={nas} user=$cred.UserName pass=$pass
$src='{source}'; $dst='kirranas:{share}/%COMPUTERNAME%'
$stamp=Get-Date -Format yyyy-MM-dd
rclone copy $src $dst --backup-dir "$dst/.kirra-versions/$stamp" --transfers 4 --checkers 8 --log-file "$env:USERPROFILE\kirrabackup.log" --log-level INFO
# Mount option (needs WinFsp): rclone mount kirranas:{share} K: --vfs-cache-mode writes
$action=New-ScheduledTaskAction -Execute 'rclone' -Argument "copy `"$src`" $dst --backup-dir $dst/.kirra-versions/{{{{date}}}} --transfers 4"
$trigger=New-ScheduledTaskTrigger -Daily -At {time}
Register-ScheduledTask -TaskName 'KirraBackup' -Action $action -Trigger $trigger -Description 'KirraBackup & Sync (rclone) to KirraNAS' -Force
Write-Host 'KirraBackup agent installed. Daily at {time}. Log: kirrabackup.log'
"""
def backup_jobs_action(form, role="admin"):
    cfg=config(); jobs=cfg.setdefault("backup_jobs",[])
    act=form.get("action",["list"])[0]
    if act=="list": return {"ok":True,"jobs":backup_visual_jobs(jobs),"e8":backup_e8_checklist(jobs)}
    if role!="admin" and not DEMO: return {"ok":False,"error":"Backup jobs are admin only"}
    if act=="add":
        job={k:form.get(k,[""])[0].strip() for k in ("name","source","dest","engine","schedule")}
        job["retention_days"]=form.get("retention_days",["30"])[0]; job["encryption"]=form.get("encryption",["0"])[0]=="1"
        err=backup_job_validate(job)
        if err: return {"ok":False,"error":err}
        if any(j["name"]==job["name"] for j in jobs): return {"ok":False,"error":"A job with that name exists"}
        jobs.append(job)
        if not DEMO: save_json(CONFIG_PATH,cfg)
        audit("backup.job.add",job["name"]); return {"ok":True,"message":f"Backup job '{job['name']}' saved","jobs":backup_visual_jobs(jobs),"e8":backup_e8_checklist(jobs)}
    if act in ("run","verify","delete"):
        name=form.get("name",[""])[0]; job=next((j for j in jobs if j["name"]==name),None)
        if not job: return {"ok":False,"error":"Job not found"}
        if act=="delete":
            cfg["backup_jobs"]=[j for j in jobs if j["name"]!=name]
            if not DEMO: save_json(CONFIG_PATH,cfg)
            audit("backup.job.delete",name); return {"ok":True,"message":f"Deleted {name}"}
        import datetime as _dt
        cmd=backup_verify_command(job) if act=="verify" else backup_job_command(job,_dt.date.today().isoformat())
        audit("backup.job."+act,name+" "+" ".join(cmd[:2]))
        job_id=secrets.token_hex(6)
        JOBS[job_id]={"id":job_id,"kind":"backup."+act,"name":name,"pct":10,
                      "stage":f"Backup {act} {name}…","done":False,"ok":None,
                      "message":"","log":[" ".join(cmd)],"containers":[],
                      "started":time.time(),
                      "label":f"Backup {'verify' if act=='verify' else 'run'}: {name}"}
        if DEMO:
            _job_update(job_id,pct=100,stage="Done",done=True,ok=True,
                        message="DEMO simulated: "+" ".join(cmd))
            return {"ok":True,"job":job_id,"message":"DEMO simulated: "+" ".join(cmd)}
        def _run():
            _job_update(job_id,pct=50,stage=f"Backup {act} running…")
            r=subprocess.run(cmd,capture_output=True,text=True,timeout=86400)
            _job_update(job_id,pct=100,stage="Done" if r.returncode==0 else "Failed",
                        done=True,ok=r.returncode==0,
                        message=(f"✅ Backup {act} {name} finished." if r.returncode==0
                                 else f"❌ Backup {act} {name} failed (exit {r.returncode}). Output below."),
                        log=(r.stdout+r.stderr).splitlines()[-40:])
            job["last_"+act+"_ok"]=r.returncode==0
            import datetime as _d2
            c2=config()
            for j in c2.get("backup_jobs",[]):
                if j["name"]==name:
                    j["last_"+act+"_ok"]=r.returncode==0; j["last_"+act+"_at"]=_d2.datetime.now().strftime("%Y-%m-%d %H:%M")
                    if act=="run":
                        j["runs"]=int(j.get("runs") or 0)+1
                        j["successes" if r.returncode==0 else "failures"]=int(j.get("successes" if r.returncode==0 else "failures") or 0)+1
            save_json(CONFIG_PATH,c2); audit("backup.job."+act+".done",f"{name} rc={r.returncode}")
        threading.Thread(target=_run,daemon=True).start()
        return {"ok":True,"job":job_id,"message":f"{act} started for {name} (background). Essential Eight: test restores regularly."}
    return {"ok":False,"error":"Unknown action"}

# --- KirraNVR module (cameras: discovery, suggestions, recording config) ---
# Clean-room; feature ideas from iSpy/Agent DVR, Frigate (MIT), OpenNVR
# (AGPL) as reference only. Standalone home: github.com/KirraSyncAU/KirraNVR
NVR_PROFILES=[
 {"brand":"Hikvision","match":["hikvision"],"ports":[554,8000],"main":"rtsp://{host}:554/Streaming/Channels/101","sub":"rtsp://{host}:554/Streaming/Channels/102","note":"Enable RTSP/ONVIF in camera web UI."},
 {"brand":"Dahua / Amcrest","match":["dahua","amcrest"],"ports":[554,37777],"main":"rtsp://{host}:554/cam/realmonitor?channel=1&subtype=0","sub":"rtsp://{host}:554/cam/realmonitor?channel=1&subtype=1","note":""},
 {"brand":"Reolink","match":["reolink"],"ports":[554,80],"main":"rtsp://{host}:554/h264Preview_01_main","sub":"rtsp://{host}:554/h264Preview_01_sub","note":"Enable RTSP in Reolink app network settings."},
 {"brand":"Axis","match":["axis"],"ports":[554,80],"main":"rtsp://{host}:554/axis-media/media.amp","sub":"rtsp://{host}:554/axis-media/media.amp?resolution=640x480","note":""},
 {"brand":"TP-Link Tapo / VIGI","match":["tapo","tp-link","vigi"],"ports":[554,2020],"main":"rtsp://{host}:554/stream1","sub":"rtsp://{host}:554/stream2","note":"Create a camera account in the Tapo app first."},
 {"brand":"ONVIF (generic)","match":["onvif"],"ports":[80,554],"main":"rtsp://{host}:554/stream1","sub":"rtsp://{host}:554/stream2","note":"ONVIF camera — exact stream URI can be confirmed after credentials."},
 {"brand":"Generic RTSP","match":[],"ports":[554,8554],"main":"rtsp://{host}:554/stream1","sub":"rtsp://{host}:554/stream2","note":"Wizard can test common paths."}]
NVR_DEMO=[{"ip":"192.168.11.141","source":"onvif","ports":[80,554,8000],"name":"Front Door","hostname":"hikvision-cam","title":"Hikvision"},
 {"ip":"192.168.11.142","source":"scan","ports":[554,80],"name":"","hostname":"reolink-rlc","title":"Reolink"},
 {"ip":"192.168.11.143","source":"mdns","ports":[554,2020],"name":"Tapo C210","hostname":"tapo-cam.local","title":""}]
def nvr_suggest(dev):
    hay=" ".join(str(dev.get(k,"")) for k in ("hostname","title","name","banner")).lower()
    ports=set(dev.get("ports",[])); cands=[]
    for prof in NVR_PROFILES[:-2]:
        if any(m in hay for m in prof["match"]): cands.append((prof,95,"brand identified"))
    if dev.get("source","").startswith("onvif"): cands.append((NVR_PROFILES[5],88,"ONVIF WS-Discovery reply"))
    if 37777 in ports: cands.append((NVR_PROFILES[1],82,"port 37777 open"))
    if 8000 in ports: cands.append((NVR_PROFILES[0],80,"port 8000 open"))
    if 2020 in ports or 8800 in ports: cands.append((NVR_PROFILES[4],80,"Tapo ports 2020/8800 open"))
    rtsp_port=dev.get("rtsp_port") or next((x for x in (554,8554,10554,5544,7070,7447,2020) if x in ports),None)
    if rtsp_port: cands.append((NVR_PROFILES[6],65,f"RTSP port {rtsp_port} open"))
    out=[]; seen=set()
    for prof,conf,why in sorted(cands,key=lambda c:-c[1]):
        if prof["brand"] in seen: continue
        seen.add(prof["brand"])
        out.append({"brand":prof["brand"],"confidence":conf,"why":why,"ip":dev["ip"],
          "name_suggestion":dev.get("name") or prof["brand"].split(" ")[0]+" "+dev["ip"].rsplit(".",1)[-1],
          "main_rtsp":prof["main"].format(host=dev["ip"]).replace(":554/",f":{rtsp_port}/") if rtsp_port and rtsp_port!=554 else prof["main"].format(host=dev["ip"]),
          "sub_rtsp":prof["sub"].format(host=dev["ip"]).replace(":554/",f":{rtsp_port}/") if rtsp_port and rtsp_port!=554 else prof["sub"].format(host=dev["ip"]),"note":prof["note"]})
    return out
def nvr_discover(cidr=""):
    if DEMO:
        devices=[dict(d) for d in NVR_DEMO]
    else:
        devices=[]; found={}
        # ONVIF WS-Discovery
        try:
            import socket as _s
            sock=_s.socket(_s.AF_INET,_s.SOCK_DGRAM,_s.IPPROTO_UDP)
            sock.settimeout(3)
            probe=('<?xml version="1.0"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
              'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
              'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
              'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header>'
              '<w:MessageID>uuid:'+secrets.token_hex(16)+'</w:MessageID>'
              '<w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
              '<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>'
              '<e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>').encode()
            sock.sendto(probe,("239.255.255.250",3702)); end=time.time()+3
            while time.time()<end:
                try: data,addr=sock.recvfrom(65535)
                except OSError: break
                text=data.decode("utf-8","ignore")
                if "ProbeMatch" in text:
                    m=re.search(r"<[^>]*Scopes[^>]*>([^<]+)</",text)
                    scopes=m.group(1) if m else ""
                    nm=re.search(r"/name/([^\s]+)",scopes)
                    found[addr[0]]={"ip":addr[0],"source":"onvif","ports":[80,554],
                      "name":nm.group(1).replace("_"," ") if nm else "","hostname":"","title":scopes}
            sock.close()
        except OSError: pass
        # subnet RTSP scan: one/many CIDRs comma separated (blank = local /24)
        cidrs=[]; scan_error=""
        for part in [x.strip() for x in re.split(r"[,;\s]+",cidr or "") if x.strip()]:
            cand=part
            if "/" not in cand:
                o=cand.split(".")
                if len(o)==3 and all(x.isdigit() for x in o): cand+=".0/24"
                elif len(o)==4 and all(x.isdigit() for x in o): cand+="/32"
            try:
                import ipaddress as _ip
                net=_ip.ip_network(cand,strict=False)
                if net.num_addresses>1024: scan_error=f"Network {part} too large — /22 or smaller"; break
                cidrs.append(str(net))
            except ValueError:
                scan_error=f"Invalid network '{part}' — use e.g. 192.168.22.0/24"; break
        if scan_error:
            return {"ok":False,"error":scan_error,"devices":[]}
        if not cidrs: cidrs=[lan_ip().rsplit(".",1)[0]+".0/24"]
        try:
            import ipaddress as _ip, socket as _s
            from concurrent.futures import ThreadPoolExecutor as _TPE
            hosts=[]
            for one in cidrs: hosts += [str(h) for h in _ip.ip_network(one).hosts()]
            hosts=hosts[:2048]
            RTSP=(554,8554,10554,5544,7070,7447,2020)
            def _rtsp(ip,port):
                try:
                    with _s.create_connection((ip,port),timeout=2.5) as sk:
                        sk.sendall(f"OPTIONS rtsp://{ip}:{port}/stream1 RTSP/1.0\r\nCSeq: 1\r\nUser-Agent: KirraNVR\r\n\r\n".encode())
                        return "RTSP" in sk.recv(1024).decode("utf-8","ignore")
                except OSError: return False
            def _check(ip):
                ports=[]
                for port in RTSP+(80,443,8000,8080,8081,8899,37777,34567,88,6036,8800):
                    for _att in range(2 if port in (554,2020,8800) else 1):
                        try:
                            with _s.create_connection((ip,port),timeout=1.2): ports.append(port); break
                        except OSError: pass
                if not ports: return None
                rtsp_ok=[p for p in RTSP if p in ports and _rtsp(ip,p)]
                if not rtsp_ok and not ({37777,34567,8000,8899,6036,2020,7447,8800} & set(ports)): return None
                return {"ip":ip,"source":"scan","ports":ports,"name":"","hostname":"","title":"",
                        "rtsp_responds":bool(rtsp_ok),
                        "rtsp_port":rtsp_ok[0] if rtsp_ok else next((p for p in RTSP if p in ports),554)}
            with _TPE(max_workers=48) as ex:
                for dev in ex.map(_check,hosts):
                    if dev:
                        if dev["ip"] in found: found[dev["ip"]].update({k:v for k,v in dev.items() if v})
                        else: found[dev["ip"]]=dev
        except Exception: pass
        devices=list(found.values())
    for d in devices: d["suggestions"]=nvr_suggest(d)
    scanned=", ".join(cidrs) if not DEMO else "demo"
    return {"ok":True,"devices":devices,"cidrs":cidrs if not DEMO else [],
            "message":f"Scanned {scanned} — found {len(devices)} possible camera(s). Pick a suggestion to add in one click."}
def nvr_make_preview(url,username="",password="",sub_rtsp="",name="Camera"):
    now=time.time()
    for k in [k for k,v in NVR_PREVIEWS.items() if v["exp"]<now]: NVR_PREVIEWS.pop(k,None)
    token=secrets.token_urlsafe(24)
    NVR_PREVIEWS[token]={"exp":now+300,"cam":{"name":name or "Camera","main_rtsp":url,
      "sub_rtsp":sub_rtsp or "","username":username or "","password":password or ""}}
    return f"/api/nvr/preview/{token}/live"
def nvr_preview_cam(token):
    rec=NVR_PREVIEWS.get(token)
    if not rec or rec["exp"]<time.time():
        NVR_PREVIEWS.pop(token,None); return None
    return rec["cam"]
def nvr_snapshot(cam):
    if DEMO:
        svg=(f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360">'
             f'<rect width="100%" height="100%" fill="#241a45"/>'
             f'<text x="50%" y="50%" fill="#fff" font-family="sans-serif" font-size="24" text-anchor="middle">'
             f'{html.escape(cam["name"])} live preview (demo) {time.strftime("%H:%M:%S")}</text></svg>').encode()
        return svg,"image/svg+xml"
    ffmpeg=shutil.which("ffmpeg")
    if not ffmpeg: return None,None
    from urllib.parse import quote as _q
    urls=[]
    for u in (cam.get("sub_rtsp"),cam.get("main_rtsp")):
        if u and u not in urls: urls.append(u)
    for raw in urls:  # sub first, main fallback (Tapo stream2 can refuse); H.264/H.265 -> MJPEG
        url=raw
        if cam.get("username") and "@" not in url.split("://",1)[1].split("/",1)[0]:
            url=url.replace("rtsp://",f"rtsp://{_q(cam['username'],safe='')}:{_q(cam.get('password',''),safe='')}@",1)
        try:
            r=subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-rtsp_transport","tcp",
                "-i",url,"-an","-vf","scale=960:-2","-frames:v","1","-pix_fmt","yuvj420p",
                "-c:v","mjpeg","-f","image2","-"],capture_output=True,timeout=8)
            if r.returncode==0 and r.stdout[:2]==b"\xff\xd8": return r.stdout,"image/jpeg"
        except Exception: pass
    return None,None
def nvr_test_stream(url,username="",password="",sub_rtsp="",name="Camera"):
    """Real authenticated probe (ffprobe) — OPTIONS alone answers even on 401."""
    if DEMO:
        pv=nvr_make_preview(url,username,password,sub_rtsp,name)
        return {"ok":True,"message":"DEMO: stream looks good (simulated) h264 1920x1080 — live preview below","preview_url":pv,"preview_snapshot_url":pv.replace("/live","/snapshot")}
    if not url.startswith("rtsp://"): return {"ok":False,"error":"Invalid RTSP URL"}
    from urllib.parse import quote as _q
    full=url
    if username and "@" not in url.split("://",1)[1].split("/",1)[0]:
        full=url.replace("rtsp://",f"rtsp://{_q(username,safe='')}:{_q(password,safe='')}@",1)
    ffprobe=shutil.which("ffprobe")
    if ffprobe:
        try:
            r=subprocess.run([ffprobe,"-v","error","-rtsp_transport","tcp","-show_entries",
                "stream=codec_name,width,height","-of","json",full],capture_output=True,text=True,timeout=12)
            streams=(json.loads(r.stdout or "{}").get("streams") or [])
            if streams:
                s=streams[0]; pv=nvr_make_preview(url,username,password,sub_rtsp,name)
                return {"ok":True,"codec":s.get("codec_name"),"resolution":f"{s.get('width')}x{s.get('height')}",
                        "message":f"✅ Stream works ({s.get('codec_name')} {s.get('width')}x{s.get('height')}) — live preview below",
                        "preview_url":pv,"preview_snapshot_url":pv.replace("/live","/snapshot")}
            err=r.stderr or ""
            if "401" in err:
                return {"ok":False,"error":"Camera rejected the username/password (401). Use the camera-account credentials (Tapo app → Advanced → Camera Account), not your Tapo/cloud login."}
            return {"ok":False,"error":"No video stream found. Check camera account and stream path. "+err.strip()[-200:]}
        except subprocess.TimeoutExpired:
            return {"ok":False,"error":"Camera did not answer the stream probe in time — check camera-account username/password (Tapo delays/rejects wrong logins) and that RTSP is enabled."}
        except Exception as ex:
            return {"ok":False,"error":f"Probe failed: {ex}"}
    return {"ok":False,"error":"ffmpeg/ffprobe not installed on this NAS — install it (or the KirraNVR bundle) to test and preview cameras."}

def nvr_recordings(camera="", date=""):
    """Real recordings from the KirraNVR storage folder (bundle writes
    <storage>/<CameraName>/YYYY-MM-DD_HH-MM-SS.mp4). Empty/failed segments
    are cleaned up and never listed."""
    cfg=config(); nvr=cfg.get("nvr",{})
    base=Path(nvr.get("storage_path","/srv/kirranvr")); out=[]; folders=[]
    if DEMO:
        today=time.strftime("%Y-%m-%d")
        return {"recordings":[{"camera":"Front Door","folder":"Front-Door",
            "file":f"{today}_18-00-00.mp4","date":today,"time":"18:00:00","size_mb":182.4,
            "url":f"/api/nvr/recording/Front-Door/{today}_18-00-00.mp4"}],
            "coverage":nvr_day_coverage([{"time":"18:00:00"}]),"cameras":["Front Door"]}
    if not base.exists(): return {"recordings":[],"cameras":[]}
    now=time.time()
    for folder in sorted(x for x in base.iterdir() if x.is_dir() and not x.name.startswith('.')):
        folders.append(folder.name)
        if camera and folder.name!=camera: continue
        for f in sorted(folder.glob("*.mp4"),reverse=True):
            m=re.match(r"(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-(\d{2})\.mp4$",f.name)
            try: st=f.stat()
            except OSError: continue
            if st.st_size<1024:
                if now-st.st_mtime>120:
                    try: f.unlink()
                    except OSError: pass
                continue
            if date and m and m.group(1)!=date: continue
            out.append({"camera":folder.name,"folder":folder.name,"file":f.name,
                "date":m.group(1) if m else "","time":f"{m.group(2)}:{m.group(3)}:{m.group(4)}" if m else "",
                "size_mb":round(st.st_size/1048576,1),
                "url":f"/api/nvr/recording/{folder.name}/{f.name}"})
    out.sort(key=lambda r:(r["date"],r["time"]),reverse=True)
    return {"recordings":out[:500],"coverage":nvr_day_coverage(out),"cameras":folders}
def nvr_recording_file(folder, filename):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+",folder or "") or ".." in folder: return None
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.mp4",filename or "") or ".." in filename: return None
    cfg=config(); base=Path(cfg.get("nvr",{}).get("storage_path","/srv/kirranvr"))
    f=base/folder/filename
    return f if f.is_file() and f.stat().st_size>=1024 else None

# --- KirraNVR full-day playback + quick summary (mirror of KirraNVR bundle) ---
NVR_SUMMARY_SPEEDS=(60,300,900)  # 24h -> ~24 min / ~5 min / ~1.6 min
NVR_SUMMARY_JOBS={}
def nvr_day_coverage(recordings):
    def start_s(r):
        t=r.get("time","")
        try: return int(t[0:2])*3600+int(t[3:5])*60+int(t[6:8])
        except Exception: return None
    recs=sorted([r for r in recordings if start_s(r) is not None],key=start_s)
    if not recs: return {"segments":0,"recorded_minutes":0,"first":"","last":"","gaps":[]}
    recorded=0; gaps=[]
    for i,r in enumerate(recs):
        start=start_s(r); nxt=start_s(recs[i+1]) if i+1<len(recs) else None
        recorded+=max(0,min(600,nxt-start) if nxt is not None else 600)
        if nxt is not None and nxt-(start+600)>120:
            gaps.append({"from":f"{(start+600)//3600:02d}:{(start+600)%3600//60:02d}",
                         "to":recs[i+1]["time"][:5],"minutes":round((nxt-(start+600))/60)})
    return {"segments":len(recs),"recorded_minutes":round(recorded/60),
            "first":recs[0]["time"][:5],"last":recs[-1]["time"][:5],"gaps":gaps}
def nvr_summary_file(folder, filename):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+",folder or "") or ".." in folder: return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}-(60|300|900)x\.mp4",filename or ""): return None
    cfg=config(); base=Path(cfg.get("nvr",{}).get("storage_path","/srv/kirranvr"))
    f=base/".summaries"/folder/filename
    return f if f.is_file() and f.stat().st_size>=1024 else None
def nvr_generate_summary(folder, date, speed, progress=None):
    """Timelapse of one camera/day: keyframe-only decode, timestamps compressed
    by speed, 720p max, cached under <storage>/.summaries/<folder>/."""
    if speed not in NVR_SUMMARY_SPEEDS: speed=300
    if not re.fullmatch(r"[A-Za-z0-9_.-]+",folder or "") or ".." in folder:
        return {"ok":False,"error":"Pick one camera for the summary (not All cameras)."}
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",date or ""):
        return {"ok":False,"error":"Pick a date first."}
    if DEMO:
        return {"ok":True,"cached":True,
                "url":f"/api/nvr/recording/Front-Door/{date}_18-00-00.mp4",
                "download":f"/api/nvr/recording/Front-Door/{date}_18-00-00.mp4?download=1",
                "message":"DEMO summary (sample clip)"}
    cfg=config(); base=Path(cfg.get("nvr",{}).get("storage_path","/srv/kirranvr"))
    cam_dir=base/folder; segs=[]
    if cam_dir.exists():
        segs=[f for f in sorted(cam_dir.glob(f"{date}_*.mp4"))
              if re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.mp4",f.name)
              and f.stat().st_size>=1024]
    if not segs:
        return {"ok":False,"error":f"No recordings for {folder} on {date} yet — nothing to summarise."}
    out=base/".summaries"/folder/f"{date}-{speed}x.mp4"
    url=f"/api/nvr/summary/file/{folder}/{out.name}"
    if out.is_file() and out.stat().st_size>=1024 and \
       out.stat().st_mtime>=max(f.stat().st_mtime for f in segs):
        return {"ok":True,"cached":True,"url":url,"download":url+"?download=1",
                "size_mb":round(out.stat().st_size/1048576,1),
                "message":f"⚡ {speed}× summary ready (already made)"}
    ffmpeg=shutil.which("ffmpeg")
    if not ffmpeg:
        return {"ok":False,"error":"ffmpeg not installed on this NAS — install it (or the KirraNVR bundle) to make summaries."}
    out.parent.mkdir(parents=True,exist_ok=True)
    list_file=out.with_suffix(".txt"); tmp=out.with_name(out.stem+".tmp.mp4")
    list_file.write_text("".join("file '%s'\n" % str(f).replace("'","'\\''") for f in segs))
    expected_s=max(1.0,len(segs)*600/speed)
    try:
        proc=subprocess.Popen([ffmpeg,"-hide_banner","-loglevel","error","-y",
            "-skip_frame","nokey","-f","concat","-safe","0","-i",str(list_file),
            "-an","-vf",f"setpts=PTS/{speed},fps=25,scale='min(1280,iw)':-2,format=yuv420p",
            "-c:v","libx264","-preset","veryfast","-crf","26","-maxrate","1500k",
            "-bufsize","3000k","-movflags","+faststart","-progress","pipe:1","-nostats",str(tmp)],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        for line in proc.stdout:
            m=re.match(r"out_time_ms=(\d+)",line.strip())
            if m and progress: progress(min(99,int(int(m.group(1))/1e6/expected_s*100)))
        err=proc.stderr.read() if proc.stderr else ""
        if proc.wait()!=0 or not tmp.is_file() or tmp.stat().st_size<1024:
            tmp.unlink(missing_ok=True)
            return {"ok":False,"error":"Summary failed: "+err.strip()[-300:]}
        tmp.replace(out)
    finally:
        list_file.unlink(missing_ok=True)
    if progress: progress(100)
    return {"ok":True,"cached":False,"url":url,"download":url+"?download=1",
            "size_mb":round(out.stat().st_size/1048576,1),"segments":len(segs),
            "message":f"⚡ {speed}× summary ready — {len(segs)} segments, "
                      f"about {max(1,round(len(segs)*10/speed))} min"}
def nvr_start_summary(form):
    folder=form.get("camera",[""])[0]; date=form.get("date",[""])[0]
    try: speed=int(form.get("speed",["300"])[0])
    except Exception: speed=300
    if speed not in NVR_SUMMARY_SPEEDS: speed=300
    job_id=secrets.token_urlsafe(8)
    job={"state":"running","pct":0,"message":f"Making {speed}× day summary…"}
    NVR_SUMMARY_JOBS[job_id]=job
    def run():
        try:
            r=nvr_generate_summary(folder,date,speed,progress=lambda p: job.update(pct=p))
        except Exception as ex:
            r={"ok":False,"error":f"Summary failed: {ex}"}
        job.update(state="done" if r.get("ok") else "error",
                   pct=100 if r.get("ok") else job["pct"],
                   message=r.get("message") or r.get("error",""),
                   url=r.get("url",""),download=r.get("download",""),
                   size_mb=r.get("size_mb"))
    threading.Thread(target=run,daemon=True).start()
    return {"ok":True,"job":job_id}

# --- KirraNVR module <-> bundle config sync ---
# The bundle (recording engine) keeps its own config at
# apps/kirranvr/data/config.json (compose volume ./data:/opt/kirranvr-data).
# Cameras are usually added in the bundle, so the module must import them
# (otherwise no per-camera Quality dropdown here — Rasel, 25 Dec 2026) and
# module saves must write through, or quality/mode/retention set here would
# never reach the recorder. Match cameras by main RTSP URL (fallback
# name+IP); bundle passwords/OIDC/layout are always preserved.
NVR_SYNC_FIELDS=("name","brand","ip","main_rtsp","sub_rtsp","username",
                 "record_mode","record_quality","retention_days",
                 "schedule_hours","detect")
def nvr_bundle_config_path():
    return APPS_DIR/"kirranvr"/"data"/"config.json"
def _nvr_cam_key(c):
    return (c.get("main_rtsp") or "").strip()
def _nvr_find_cam(cams, cam):
    key=_nvr_cam_key(cam)
    for c in cams:
        if key and _nvr_cam_key(c)==key: return c
    for c in cams:
        if c.get("name")==cam.get("name") and c.get("ip") and c.get("ip")==cam.get("ip"):
            return c
    return None
def _nvr_bundle_config():
    path=nvr_bundle_config_path()
    if DEMO or not path.exists(): return None
    try:
        cfg=json.loads(path.read_text())
        return cfg if isinstance(cfg,dict) else None
    except Exception:
        return None
def merge_nvr_from_bundle(cfg):
    """Import bundle cameras/settings into the module config (engine is
    truth for recording fields). Returns True if cfg changed."""
    bundle=_nvr_bundle_config()
    if not bundle: return False
    nvr=cfg.setdefault("nvr",{"cameras":[],"storage_path":"/srv/kirranvr",
                              "retention_days":14,"alerts":{}})
    changed=False
    for key in ("storage_path","retention_days"):
        if bundle.get(key) and nvr.get(key)!=bundle[key]:
            nvr[key]=bundle[key]; changed=True
    for bc in bundle.get("cameras",[]):
        mc=_nvr_find_cam(nvr["cameras"],bc)
        if mc is None:
            mc={"id":bc.get("id") or secrets.token_hex(4)}
            for f in NVR_SYNC_FIELDS+("password",):
                if f in bc: mc[f]=bc[f]
            mc.setdefault("record_quality","original")
            mc.setdefault("detect",{"motion":True,"person":False,"vehicle":False})
            nvr["cameras"].append(mc); changed=True
        else:
            for f in NVR_SYNC_FIELDS:
                if f in bc and mc.get(f)!=bc[f]:
                    mc[f]=bc[f]; changed=True
            if bc.get("password") and not mc.get("password"):
                mc["password"]=bc["password"]; changed=True
        if mc.get("record_quality") not in ("original","h265","web720"):
            mc["record_quality"]="original"; changed=True
    return changed
def sync_nvr_to_bundle(nvr, create=False):
    """Write module recording settings into the bundle config.
    Only when the bundle is installed (config or compose exists), unless
    create=True (bundle install seeding). Returns a short note."""
    if DEMO: return ""
    path=nvr_bundle_config_path()
    compose=APPS_DIR/"kirranvr"/"docker-compose.yml"
    if not path.exists() and not compose.exists() and not create:
        return " Saved in KirraNAS — applies when the KirraNVR bundle is installed."
    bundle=_nvr_bundle_config() or {"cameras":[],"storage_path":"/srv/kirranvr",
        "retention_days":14,"alerts":{"webhook":"","email":""}}
    if not bundle.get("oidc",{}).get("issuer"):
        # A config file without OIDC would disable Continue-with-KirraNAS
        # in the bundle (env defaults only apply when no file exists).
        client=oidc_client_for("kirranvr",
            redirect_uri=f"https://{lan_ip()}:8448/oidc/callback")
        bundle["oidc"]={"issuer":f"https://{lan_ip()}:8768",
            "client_id":client["client_id"],
            "client_secret":client["client_secret"],
            "ca_file":"/kirranas-ca.pem"}
    bundle["storage_path"]=nvr.get("storage_path","/srv/kirranvr")
    bundle["retention_days"]=nvr.get("retention_days",14)
    alerts=dict(bundle.get("alerts") or {})
    alerts.update({k:v for k,v in (nvr.get("alerts") or {}).items() if v})
    bundle["alerts"]=alerts
    bcams=bundle.setdefault("cameras",[])
    module_keys={_nvr_cam_key(c) for c in nvr.get("cameras",[])}
    # cameras removed in the module leave the bundle too (recordings kept)
    bcams[:]=[c for c in bcams if _nvr_cam_key(c) in module_keys
              or _nvr_find_cam(nvr.get("cameras",[]),c) is not None]
    for mc in nvr.get("cameras",[]):
        bc=_nvr_find_cam(bcams,mc)
        if bc is None:
            bc={"id":mc.get("id") or secrets.token_hex(4),"enabled":True}
            bcams.append(bc)
        for f in NVR_SYNC_FIELDS:
            if f in mc: bc[f]=mc[f]
        if mc.get("password"): bc["password"]=mc["password"]
        bc.setdefault("record_quality","original")
    try:
        save_json(path,bundle)
    except Exception as ex:
        return f" ⚠️ Could not sync to KirraNVR bundle config: {ex}"
    return " Synced to KirraNVR bundle (recording restarts at new quality within a minute)."

def nvr_state():
    cfg=config()
    if not DEMO and merge_nvr_from_bundle(cfg):
        save_json(CONFIG_PATH,cfg)
    nvr=cfg.get("nvr",{})
    cams=[]
    for c in nvr.get("cameras",[]):
        cam={k:v for k,v in c.items() if k!="password"}
        if cam.get("record_quality") not in ("original","h265","web720"):
            cam["record_quality"]="original"
        cam.setdefault("detect",{"motion":True,"person":False,"vehicle":False})
        cam.setdefault("schedule_hours",list(range(24)))
        cam.setdefault("retention_days",nvr.get("retention_days",14))
        cams.append(cam)
    return {"cameras":cams,"storage_path":nvr.get("storage_path","/srv/kirranvr"),
            "retention_days":nvr.get("retention_days",14),
            "alerts":nvr.get("alerts",{"webhook":"","email":""})}
def nvr_action(form, role="admin"):
    act=form.get("action",[""])[0]
    if act=="discover": return nvr_discover(form.get("cidr",[""])[0].strip())
    if act=="summary": return nvr_start_summary(form)
    if act=="summary_status":
        job=NVR_SUMMARY_JOBS.get(form.get("job",[""])[0])
        if not job: return {"ok":False,"error":"Summary job not found — press Make summary again."}
        return {"ok":True,**job}
    if role!="admin" and not DEMO: return {"ok":False,"error":"Admin only"}
    cfg=config(); nvr=cfg.setdefault("nvr",{"cameras":[],"storage_path":"/srv/kirranvr","retention_days":14,"alerts":{}})
    if act=="add":
        name=form.get("name",[""])[0].strip(); main=form.get("main_rtsp",[""])[0].strip()
        if not name or not main.startswith("rtsp://"):
            return {"ok":False,"error":"Name and rtsp:// main stream required"}
        if any(c["main_rtsp"]==main for c in nvr["cameras"]):
            return {"ok":False,"error":"That stream is already added"}
        cam={"id":secrets.token_hex(4),"name":name,"brand":form.get("brand",["Generic RTSP"])[0],
             "ip":form.get("ip",[""])[0],"main_rtsp":main,"sub_rtsp":form.get("sub_rtsp",[""])[0],
             "username":form.get("username",[""])[0],"password":form.get("password",[""])[0],
             "record_mode":"always","record_quality":"original","retention_days":nvr.get("retention_days",14),
             "schedule_hours":list(range(24)),"detect":{"motion":True,"person":False,"vehicle":False}}
        nvr["cameras"].append(cam)
        if not DEMO: save_json(CONFIG_PATH,cfg)
        audit("nvr.camera.add",name)
        note="" if DEMO else sync_nvr_to_bundle(nvr)
        return {"ok":True,"message":f"📷 {name} added. Recording config below; install/open KirraNVR bundle for live view + recording engine."+note}
    if act=="delete":
        nvr["cameras"]=[c for c in nvr["cameras"] if c["id"]!=form.get("id",[""])[0]]
        if not DEMO: save_json(CONFIG_PATH,cfg)
        note="" if DEMO else sync_nvr_to_bundle(nvr)
        return {"ok":True,"message":"Camera removed (recordings kept)."+note}
    if act=="update":
        for c in nvr["cameras"]:
            if c["id"]==form.get("id",[""])[0]:
                mode=form.get("record_mode",["always"])[0]
                c["record_mode"]=mode if mode in ("always","schedule","motion","off") else "always"
                qual=form.get("record_quality",["original"])[0]
                c["record_quality"]=qual if qual in ("original","h265","web720") else "original"
                try: c["retention_days"]=max(1,min(365,int(form.get("retention_days",["14"])[0])))
                except ValueError: pass
                hours=form.get("schedule_hours",[""])[0]
                c["schedule_hours"]=[int(h) for h in re.findall(r"\d+",hours) if 0<=int(h)<=23] or list(range(24))
                c["detect"]={"motion":form.get("detect_motion",["0"])[0]=="1",
                             "person":form.get("detect_person",["0"])[0]=="1",
                             "vehicle":form.get("detect_vehicle",["0"])[0]=="1"}
                if not DEMO: save_json(CONFIG_PATH,cfg)
                audit("nvr.camera.update",c["name"])
                note="" if DEMO else sync_nvr_to_bundle(nvr)
                return {"ok":True,"message":"Recording settings saved for "+c["name"]+"."+note}
        return {"ok":False,"error":"Camera not found"}
    if act=="settings":
        if form.get("storage_path",[""])[0].strip(): nvr["storage_path"]=form["storage_path"][0].strip()
        try: nvr["retention_days"]=max(1,min(365,int(form.get("retention_days",["14"])[0])))
        except ValueError: pass
        # The top Keep-days value is the DEFAULT for new cameras; each
        # camera's own Keep days overrides it. Apply-to-all is explicit.
        applied=0
        if form.get("apply_retention_all",["0"])[0]=="1":
            for c in nvr["cameras"]:
                c["retention_days"]=nvr["retention_days"]; applied+=1
        nvr["alerts"]={"webhook":form.get("webhook",[""])[0].strip(),"email":form.get("email",[""])[0].strip()}
        if not DEMO: save_json(CONFIG_PATH,cfg)
        note="" if DEMO else sync_nvr_to_bundle(nvr)
        msg="KirraNVR settings saved."
        if applied: msg+=f" Keep {nvr['retention_days']} days applied to {applied} camera(s)."
        return {"ok":True,"message":msg+note}
    if act=="test":
        return nvr_test_stream(form.get("url",[""])[0].strip(),form.get("username",[""])[0],
            form.get("password",[""])[0],form.get("sub_rtsp",[""])[0],form.get("name",["Camera"])[0])
    return {"ok":False,"error":"Unknown KirraNVR action"}


HELP_TOPICS = [('getting-started', 'Start here', 'Getting started with KirraNAS', 'first setup login portal address install', 'Welcome! KirraNAS is your home for files, photos, documents and apps — one login for everything, no subscription.\n1. Open `https://<your-nas-address>:8768` in your browser. Accept the certificate warning once (self-signed on your home network; see Remote Access for a real certificate).\n2. Sign in with your KirraNAS/OS username and password. Root/sudo users are admins; everyone else is a normal user.\n3. The Desktop shows system widgets and Installed Apps. The dock on the left opens every module.\n4. New NAS? Follow this order: create users → create a storage pool → add shares → install apps → set up backup.\n**Golden rule:** test with spare disks first. Creating pools and partitions formats disks — KirraNAS always asks you to type a confirmation, and never formats anything by itself.'), ('live-install', 'Start here', 'Install KirraNAS — all ways (live portal graphical, boot menu, or existing Debian)', 'live iso install disk partition guided whole disk manual erase wizard progress boot menu console debian ubuntu mint curl shell way c', 'Three ways — Way A/B from the ISO (same installer, same safety checks, only the disk you choose + confirm is erased), Way C on existing Debian/Ubuntu/Mint. Full illustrated guide: docs/INSTALL.md in the repo.\n**Way A — Graphical installer in the live portal (recommended):** booted Live you are in **LIVE MODE** — nothing installed yet, changes lost on reboot. Click the gold **Install KirraNAS to disk** banner for the 5-step wizard:\n1. **Choose disk** — model, serial, size and current partition layout as a visual bar. Live install media cannot be chosen; pool/data disks are not touched.\n2. **Partitioning** — Guided whole disk (recommended) or Manual sizes (system GB, optional data at `/srv/data`, optional swap), with proposed-layout preview bar.\n3. **Hostname & admin** — name the NAS, create its admin (portal + SMB + sudo after reboot).\n4. **Summary** — check model/serial + layout, type `ERASE /dev/<disk>` to enable Install. **Everything on that disk is permanently erased** — backup first.\n5. **Install** — progress bar, stage and live log; remove USB, reboot, sign in at `https://<machine-ip>:8768` with the new admin.\n**Way B — Direct install from the boot menu:** reboot, choose **Install KirraNAS to disk (erases chosen disk only)** (menu waits 10 seconds then auto-boots Live), answer console prompts: disk (`sda` or `/dev/sda`) → type exactly `ERASE /dev/<disk>` → hostname → admin. Wrong entries re-prompt; Ctrl+C cancels safely. Already booted Live? `sudo kirranas-install` in Shell/console is the same installer. Console stuck at boot messages? Ctrl+Alt+F2. Installed systems never show the banner/installer.\n**Way C — Existing Debian/Ubuntu/Mint (no ISO):** in a terminal run `curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash`. Shell success looks like: stages print `==> …`, then `Portal answering on https://127.0.0.1:8768/`, ending `KirraNAS installed.` with your Dashboard address (shell-output screenshot in docs/INSTALL.md). Sign in with your Linux account; re-running repairs/upgrades in place.'), ('desktop', 'Start here', 'Desktop, widgets and windows', 'dashboard widgets theme minimise maximise', '- **Widgets:** click **Add widget** to add CPU, memory, storage, network, GPU, services, Docker and history charts. Remove a widget with its ✕.\n- **Windows:** modules open as windows you can move, minimise, maximise and close. They stay open while you work — no page reloads.\n- **Task bar (bottom):** every job (app start, service, pool, backup) appears with time and status — running/done/error; click a row to expand its output, like a task log.\n- **Installed Apps:** green dot = running, red dot = stopped (click ▶ Start). Clicking a running app opens the KirraNAS sign-in choice page (gatekeeper).\n- **Themes:** pick an accent in My Profile; the portal remembers it.\n- **Phone:** open the portal in your phone browser and choose **Add to Home Screen** — KirraNAS installs as a full-screen app (PWA).'), ('users', 'People', 'Users and roles', 'create user admin password host smb ssh', 'KirraNAS uses your system (Debian/Ubuntu) accounts — the same username/password works for the portal, SMB shares and SSH. Portal-only users are marked in the list.\n1. Open **Users** (admin only).\n2. **Create user:** username, password (also sets the SMB password), role `user` or `admin`. Admins get sudo and full portal control.\n3. **Edit:** change groups, shell or password; lock/unlock an account; delete (home folder is kept).\n- Give every family member their own account — shares, KirraCloud home folders and vaults are per-user.\n- Forgot a password? An admin can reset it in Users. Locked out after failed logins? Wait 5 minutes (login lockout) or ask an admin.'), ('security', 'People', 'Security: 2FA, passkeys, lockout', 'totp authenticator passkey essential eight audit', 'KirraNAS is Essential Eight aligned. Protect your login:\n1. **2FA (authenticator app):** My Profile → Two-factor authentication → Set up 2FA, scan/enter the secret in your authenticator app, then Enable with a 6-digit code. Login then asks for the code.\n2. **Passkey:** My Profile → Register passkey, then use **Sign in with passkey** (fingerprint/face/PIN). Needs HTTPS on this NAS address.\n3. **Lockout:** 5 failed logins = 5-minute lock for that user/address. Sessions expire after 12 hours.\n4. **Audit Log** (dock) records logins and changes; admins can export it.\n- SSO apps inherit this protection: one strong KirraNAS login guards everything.\n- Keep automatic security updates on (System Tools) and check the Audit Log weekly if the portal is reachable remotely.'), ('pools', 'Storage', 'Creating a storage pool', 'btrfs zfs raid mirror raidz format wizard', 'A pool combines disks into one storage space with protection if a disk dies.\n1. Open **Storage**. In the guided wizard, drag disks into **New pool** (or tap to select). Disks in use are greyed out with the reason.\n2. Choose filesystem: **btrfs** (flexible, snapshots, compression on), **ZFS** (checksums, raidz, compression on, optional encryption) or **ext4** (simple single disk).\n3. Choose protection: **Mirror** (2+ disks, safest), **RAIDZ1/RAID5** (3+ disks), **RAID10** (4+ disks) or **Single** (no protection).\n4. Name the pool, check the usable-capacity summary, type the pool name to confirm, and create. **This formats the selected disks.** Watch the progress bar.\n- Pools mount under `/srv/<name>` and survive reboots. Mount/unmount and destroy (typed confirmation) are in the pools list.\n- Usable space: Mirror ≈ smallest disk; RAIDZ1 ≈ (disks−1) × smallest; RAID10 ≈ half.'), ('zfs-manager', 'Storage', 'ZFS Manager: datasets, snapshots, scrub', 'zfs snapshot rollback clone dataset compression quota scrub schedule health', 'Storage module, ZFS Manager section (inspired by modern ZFS web managers, clean-room KirraNAS implementation):\n- **Pool health:** ONLINE/errors, capacity, fragmentation, last scrub result; schedule scrubs weekly/monthly.\n- **Datasets:** create pool/name datasets; set compression (lz4 default, zstd), quota, recordsize (1M for media), atime.\n- **Snapshots:** Snapshot now with a label; schedule hourly/daily/weekly with keep-count retention; clone to a new dataset; rollback/destroy need typed confirmation. Snapshots are instant and space-efficient — but they live on the same pool, so keep KirraBackup off-site too.\n- **Rollback warning:** returns dataset to snapshot time; newer data and snapshots are lost.'), ('btrfs-manager', 'Storage', 'Btrfs Manager: subvolumes, snapshots, compression', 'btrfs subvolume snapshot rollback compression zstd quota scrub balance replicate send receive', 'Storage module, Btrfs Manager section (parity with ZFS Manager):\n- **Subvolumes:** create per-folder subvolumes (photos, documents) so each snapshots separately. Delete needs typed path confirmation.\n- **Snapshots:** Snapshot now (readonly, stored in `.kirra-snapshots`), schedule hourly/daily/weekly with keep-count retention, rollback (previous version kept as `.pre-rollback`), delete. Snapshots are instant/space-efficient but live on the same pool — keep KirraBackup off-site too.\n- **Compression:** zstd:3 default on KirraNAS pools; set per subvolume up to zstd:15 (more CPU), lzo (fast), or none. Defrag recompresses existing files.\n- **Quota:** enable quotas and set per-subvolume limits (500G, 2T).\n- **Scrub/balance:** status shown; schedule scrub weekly and balance monthly (balance reclaims space after adding/removing disks).\n- **Disks:** Add disk (formats it into pool, then Balance), Remove disk, Replace disk — typed confirmation, never the system disk.\n- **Replication:** send/receive a snapshot to another pool or mounted NAS folder under `/srv` or `/mnt` for a second copy.'), ('disk-manager', 'Storage', 'Disk Manager: partitions and health', 'partition format wipe smart mount fsck label', "Disk Manager is the one place for individual disks (Storage module, lower half).\n1. Pick a disk — model, size, serial and **SMART health/temperature** are shown.\n2. **Create partition:** choose size; then **Format** as ext4/btrfs/xfs/ntfs/vfat with a label.\n3. **Mount/unmount** partitions; mounts persist across reboots.\n4. **Wipe whole disk** needs you to type the disk name. The system disk is protected and cannot be wiped or formatted.\n- SMART warning or failing health? Back up that disk's data now and plan replacement — see Troubleshooting: storage.\n- New disk not visible? Check cables/power, then Refresh. USB disks appear here too."), ('shares', 'Storage', 'Shares: SMB and NFS', 'samba windows mac linux share readonly', 'Shares make a folder available to other computers on your network.\n1. Open **Shares** → name (e.g. `photos`), path (Browse to pick, usually under `/srv/<pool>`), protocol **SMB** (Windows/Mac) or **NFS** (Linux), read-only if needed → **Add share**. Samba reloads automatically.\n2. **Edit permissions:** click **🔐 Edit permissions** on Photos/Media/any share — set each user/group to read/write, read only or deny, toggle guest access, list NFS clients (address + rw/ro), then **Save & apply**. KirraNAS reloads Samba + NFS and mirrors the rules into folder ACLs (recursive optional). Delete share keeps the folder.\n3. Connect from Windows: `\\<nas-address>\\photos` with your KirraNAS username/password. Mac: Finder → Go → Connect to Server → `smb://<nas-address>/photos`. Linux: `smb://` in Files, or NFS mount.\n- SMB uses mandatory signing and encryption where supported.\n- Share not visible? Same network? Correct username (SMB password is set when the user is created/reset)? See Troubleshooting.'), ('acl', 'Storage', 'Folder permissions (ACLs)', 'permissions access rwx family group', 'ACLs give fine-grained access beyond owner/group/other — e.g. family can read photos, only you can write.\n1. Open **Users → ACL setup**. Browse to the folder.\n2. Who: `u:username` or `g:groupname`. Permissions: `rwx` full, `r-x` read+enter, `rw-` read/write files, `---` no access.\n3. Tick **recursive** to apply to existing contents, **default** so new files inherit it → **Set ACL**.\n4. **View ACL** shows current entries; **Remove entry** deletes one.\n- Tip: share the folder (Shares) + ACL per user = private family folders on one share.'), ('files', 'Files & apps', 'File Manager', 'upload download drag drop viewer editor rename compress zip extract archive unzip', "Browse pools (`/srv`), mounts (`/mnt`) and home folders (`/home`).\n- **Upload:** drag & drop files or whole folders anywhere in the grid (folder structure kept, progress window shows each file), or use Upload files / Upload folder. **Download/rename/delete** from each file tile.\n- **Compress:** tick files/folders (or ⋯ on one item) → **🗜️ Compress to ZIP**, name it (ZIP or TAR.GZ); created beside the selection, originals untouched, never overwrites (`name (2).zip`).\n- **Extract:** ⋯ on `.zip`/`.tar`/`.tar.gz`/`.tgz` → **📦 Extract here** (refuses overwrites) or **Extract to folder** (new folder named after the archive). Unsafe/corrupt archives are refused plainly; `.7z`/`.rar` not supported yet.\n- **Open:** text/config/code files open in an editor (Save writes back); PDF, images, video and audio open in the viewer; other types download.\n- **New folder** and inline rename — windows stay open, nothing reloads.\n- Can't see a pool? It may be unmounted — check Storage. Can't write? Check share/ACL permissions for your user."), ('app-store', 'Files & apps', 'App Store and bundles', 'install uninstall remove apps catalog docker bundle zero config keep data delete data', '- **Default — Kirra apps** (top): only Kirra apps — KirraOffice, KirraCloud, KirraPhotos, KirraPlay, KirraMedia, KirraCast, KirraPlay Suite, KirraNVR, KirraEncode, KirraBackup, KirraWatch, KirraTeam Vault, PikiStudio. **KirraCloud, KirraOffice and KirraPhotos are installed by default** on 64-bit systems, once, in the background with task-bar progress (KirraOffice comes inside KirraCloud); KirraPlay Suite, KirraNVR, PikiStudio, KirraEncode, KirraBackup and KirraWatch install from their cards when you choose. Install self-configures everything, including KirraNAS login, and health-checks before reporting success. Normal users never hit setup pain: Continue with KirraNAS just works. Prefer your own app account instead? Kirra apps offer a setup wizard (`/setup`) after installation / from their login screen to create an app admin — SSO is always optional.\n- **Uninstall (admin):** installed cards have **🗑️ Uninstall** — **Keep data** (default; containers/service removed, folder/config kept, reinstall picks up) or **Completely remove data** (type `REMOVE <app-id>`; app folder, database/config, Docker volumes and SSO client deleted). Pools, shares, home folders and mounted media are never deleted; Docker images/OS packages stay (shared). PikiStudio is built in and cannot be uninstalled.\n- **Other apps:** normal upstream apps (Immich, PhotoPrism/Jellyfin alternatives, Dockhand and the catalog) — credited, never defaults, installed only if you choose. Search/filter, Install, Open, Start/Stop. Apps marked SSO get a KirraNAS login client created automatically.\n- Installs can take a few minutes (image downloads). Green dot on the Desktop = running.\n- Upstream apps are credited and never forked/rebranded; Kirra bundles prewire them for you.\n- 32-bit NAS-only mode has no App Store/Docker (see that topic).'), ('gatekeeper', 'Files & apps', 'KirraNAS sign-in choice (gatekeeper)', 'continue with kirranas sso login app account mounts', "Clicking an installed app opens a choice page with the app icon:\n- **Continue with KirraNAS** — sign in once with your KirraNAS account (SSO). Your home folder, pools and shares are visible inside the app. Admins get admin rights in the app too.\n- **Continue with <App> login** — the app's own login page. Use an app-only account; no KirraNAS user needed — but NAS folders/mounts are **not** visible to that account.\nThis gives flexibility: family uses KirraNAS login, guests can use app accounts.\n- **First time / no KirraNAS login?** Kirra apps (KirraNVR, KirraDisk, KirraBackup, KirraWatch, KirraMedia) have a **setup wizard** at `/setup`, linked from their login screen and shown right after installation: create your own app admin account there. Choosing Continue with KirraNAS skips the wizard. On an existing KirraNVR/KirraDisk install, sign in with KirraNAS/Linux first, then open `/setup` — so a stranger on the LAN cannot claim admin.\n- Every app opens over HTTPS (KirraNAS certificate): apps that only serve HTTP, like KirraNVR (HTTPS 8448), are fronted by a KirraNAS HTTPS proxy — plain HTTP ports are LAN fallback only, never port-forward them. Apps without SSO (CasaOS, Cosmos, Webmin) still pass the KirraNAS front door first, then their own login — use the same username/password there for a smooth experience."), ('kirraoffice', 'Files & apps', 'KirraCloud (files) + KirraOffice (documents)', 'nextcloud onlyoffice documents pdf home folder', "KirraCloud is the bundle: Nextcloud (cloud files) + KirraOffice (OnlyOffice document editing), auto-configured with KirraNAS SSO. Docker or native — File Manager opening works either way.\n1. Install the bundle in App Store, then open via Installed Apps → **Continue with KirraNAS**. No separate password.\n2. Documents (Word/Excel/PowerPoint) edit in the browser via KirraOffice; PDFs open in the viewer. From **File Manager**, click a document or its 📘 button → open in browser tab (recommended) or KirraNAS window; SSO signs you in and edits save to the NAS file.\n3. **Home (<username>)** folder = your NAS home folder. **KirraNAS Storage (Pools & Shares)** = your pools. **KirraNAS Mounts** = /mnt. Files saved there are real NAS files, also visible in File Manager/shares.\n4. Phone/desktop sync: use the Nextcloud app with this server address and KirraNAS login.\n- Fallback admin exists for emergencies (App Store notes). Document won't open? See Troubleshooting: apps."), ('photos-media', 'Files & apps', 'KirraPhotos and Jellyfin', 'photoprism photos jellyfin movies music', '- **KirraPhotos** (own app): install Docker or native, open via gate (HTTPS 8481). Continue with KirraNAS signs straight into your gallery (SSO, home/pool folders auto-found, scan progress). Timeline, Albums, Folders, Places, Search, Favourites, metadata edit, viewer, archive, encrypted locked folder. **64-bit full; ⚠️ 32-bit limited** viewer + archive only with in-app warning — locked folder and later features are 64-bit only.\n- **PhotoPrism** (alternative photos, upstream credited): install bundle, open via gate → Continue with KirraNAS. It indexes photos from your pools (`/srv`, originals) and every user home folder (`/home/<username>` appears as `home/<username>` in the library — put photos in `~/Photos`). Originals stay in place. **Privacy note:** PhotoPrism has one shared library, so home photos indexed there are visible to other PhotoPrism users; keep private photos out of `~/Photos` or restrict PhotoPrism accounts. OIDC maps each KirraNAS username to its own PhotoPrism account, but the library itself is shared. First login if asked: admin / kirraphotos — change it in Settings → Account.\n- **No images / how to add folders?** There is no add-folder step inside PhotoPrism — KirraNAS already mounts pools and homes as its library. Put photos in a pool folder (`/srv/<pool>/…`) or `~/Photos` (`~/Pictures` also works), PhotoPrism indexes automatically on install and every 3 hours; to index right now, click **🔍 Scan / Index photos** on the App Store PhotoPrism card (progress in a window + task bar), then open PhotoPrism and photos appear in Search/Library. Inside PhotoPrism, Library → Index does the same scan.\n- **Jellyfin**: movies/TV/music server. Bundle pre-creates admin, language and the KirraNAS sign-in button, and mounts `/srv`, `/mnt`, `/home` so libraries can point at pool folders (e.g. `/srv/tank/movies`).\n- New media not showing? Jellyfin → Dashboard → Scan library; KirraPhotos indexes every 3 hours automatically; for immediate indexing use **🔍 Scan / Index photos** on the App Store KirraPhotos card (or PhotoPrism Library → Index).'), ('vault', 'Files & apps', 'KirraVault (personal passwords)', 'keepass kdbx master password entries', 'Your personal KeePass vault, behind your KirraNAS login + 2FA/passkey.\n1. Open **KirraVault**, choose a strong master password (10+ characters) → **Create vault**. The master password is never stored — if you forget it, the vault cannot be opened.\n2. **Unlock / list entries** with the master password; **Add entry** for title/username/password/URL.\n3. Vault file `KirraVault.kdbx` lives in your home folder — desktop/mobile KeePass apps can open the same file (sync via KirraCloud/share).\n- Back up the .kdbx file with KirraBackup like any important file.'), ('team-vault', 'Files & apps', 'KirraTeam Vault (shared passwords)', 'vaultwarden organisations collections emergency', 'KirraTeam Vault (Vaultwarden) is for teams/families sharing logins.\n1. Install bundle; open via gate → **Continue with KirraNAS** (identifier looks like `username@kirranas.local` if asked).\n2. First time: create your **master password** — SSO proves who you are; the master password encrypts your vault. Never share it.\n3. Create an **Organisation** + collections, invite members, assign who sees what. Admins can manage members and recovery.\n4. Browser/mobile Bitwarden-compatible apps connect to `https://<nas>:8445`.\n- Stuck on login page? See Troubleshooting: login & SSO (cache/redirect).'), ('backup', 'Backup', 'KirraBackup & Sync', 'rclone duplicati urbackup windows encrypted versioned essential eight restore', 'One backup centre combining three upstream engines (credited, never forked): rclone sync/mount to 70+ clouds, Duplicati encrypted deduplicated versioned backup, UrBackup PC file+whole-disk image backup.\n1. Unified job: name, source and destination via 📁 Browse (floating window: pools, mounted shares, home folders and cloud-remote folders — click through, Select this folder; optional new sub-folder name for destination), engine, encryption (rclone crypt remote), retention, schedule - Add, Run, Verify (restore test).\n2. Bundles: install Duplicati/UrBackup from App Store; open via gate front door (HTTPS: Duplicati 8453, UrBackup 8454; HTTP ports are LAN fallback only).\n3. Windows agent: PowerShell download installs rclone, versioned copy + daily Scheduled Task; optional mount K: (WinFsp).\n- Essential Eight: regular scheduled, versioned/encrypted, offline/immutable copy, test restores. 3-2-1: 3 copies, 2 media, 1 off-site.'), ('connect-share', 'Backup', 'Connect another NAS / network share', 'smb nfs sftp webdav mount wizard remote', 'Mount shares from another NAS/server into KirraNAS (they appear under `/mnt` in File Manager, apps and backup jobs).\n1. KirraBackup & Sync → **Connect a network share** → SMB / NFS / SFTP / WebDAV.\n2. Enter server IP/hostname, username, password → **1️⃣ Test connection** (status shows while testing) → available shares are listed in a window → pick one → **2️⃣ Connect / Mount**. Success shows the /mnt path. No shares listed? Check credentials and that SMB is enabled on that server.\n3. Mount persists across reboots; credentials are stored root-only.\n- Great for migrating from an old NAS: connect it, then sync jobs copy everything to your new pool.'), ('network', 'System', 'Network settings', 'hostname static ip dhcp dns gateway', 'Open **Network** to see interfaces, IP, MAC, DNS and gateway.\n- **Hostname:** set a friendly name (e.g. `kirranas`); KirraNAS updates `/etc/hosts` so SSO addresses stay correct.\n- **Static IP:** interface + address like `192.168.1.50/24` + gateway/DNS → Apply. Or **Use DHCP**. Changing IP disconnects this session — reconnect at the new address:8768.\n- **After an IP change** KirraNAS repairs itself: on startup and when you open an app it rewrites the old address in app sign-in URLs, recreates those apps, updates SSO redirects and re-issues its certificate for the new IP. No reinstall — open the app from Installed Apps, Continue with KirraNAS (first open may take a few seconds).\n- Recommendation: reserve the NAS address in your router (DHCP reservation) so it never changes — apps and SSO stay stable.'), ('services', 'System', 'Services', 'systemd start stop restart enable smbd', "Open **Services**, filter by name, and Start/Stop/Restart/Enable/Disable system services (smbd, nfs, docker, kirranas…).\n- Enable = starts at boot. Restart after config changes if an app asks.\n- Don't stop `kirranas`, `ssh` or networking unless you have console access — you could lock yourself out.\n- Status icons: 🟢 running, 🟠 starting/degraded, 🔴 stopped/failed. Start/Stop/Restart opens a progress window with process status (PID, boot state, memory) or the error + journal. Every task also appears in the bottom task bar — click a row to expand its output. Service keeps failing? Check Logs for that unit."), ('scheduler', 'System', 'Scheduler (tasks & cron)', 'cron schedule script run command', 'Open **Scheduler** to automate jobs.\n1. Add scheduled task: cron schedule + command. Examples: `0 3 * * *` daily 03:00; `30 2 * * 0` Sundays 02:30; `*/15 * * * *` every 15 minutes.\n2. **Run script/command now** tests a command immediately and shows output.\n- Backup jobs scheduled in KirraBackup appear here too.\n- Commands run as root — double-check paths; test manually first.'), ('logs-audit', 'System', 'Logs and Audit Log', 'journalctl search errors audit history', '- **Logs:** pick a service (optional, e.g. `smbd`), search text, line count → View logs. Start here when something misbehaves.\n- **Audit Log:** who logged in and what changed in KirraNAS (users, shares, apps, security). Export for records.\n- Sharing logs for support? Remove passwords/tokens first — KirraNAS never prints secrets, but commands you ran might.'), ('shell', 'System', 'Web Shell', 'terminal command line ssh admin', 'Admin-only terminal in the browser (real shell on the NAS).\n- Type commands, Enter to run; Ctrl+C interrupts; Restart shell starts fresh. Actions are audit-logged.\n- Use for advanced tasks only — the portal covers normal work safely. Destructive commands (`rm`, `mkfs`, `dd`) have no undo.\n- Prefer SSH from your computer for long jobs; the shell is for quick fixes.'), ('docker', 'System', 'Docker Manager & custom apps', 'containers images logs compose yaml custom', "- **Docker Manager:** containers/images list, start/stop/restart/remove, and logs in a maximised searchable window.\n- **Custom Docker App** (App Store): form (name/image/ports/volumes/env) or paste YAML compose → install. Mount pool folders like `/srv/tank/myapp:/data`.\n- SSO-capable apps: KirraNAS creates the login client; finish OIDC in the app's settings with the client details if the bundle doesn't prewire it.\n- Container won't start? Docker logs first — usually port clash or missing volume folder."), ('panels', 'System', 'System Tools (KirraNAS own)', 'system tools network storage services logs shell settings', 'System Tools is KirraNAS own: Network, Storage, Services, Scheduler, Logs, Audit, Shell, Users, Shares, Docker, Backup and Settings — all built in, one login. CasaOS, Webmin and Cosmos were removed; nothing extra to install.'), ('remote-access', 'System', 'Remote Access (from anywhere)', 'tailscale cloudflare tunnel ssl domain ddns vpn', "Settings → 🌐 Remote Access wizard. Safest first:\n1. **Tailscale (recommended):** admin installs + connects once; every user then opens the portal via MagicDNS/`100.x` address from anywhere. No open ports.\n2. **Cloudflare Tunnel:** your own hostname (e.g. `nas.example.com`), token stored securely, no port forwarding. Add a Cloudflare Access policy.\n3. **Real SSL:** Let's Encrypt DNS-01 or bring-your-own certificate — removes browser warnings.\n4. **DDNS + port forward:** last resort only, with real SSL + 2FA/passkeys + updates.\nStatus is readable by all users; changes are admin only. Full guide: docs/REMOTE-ACCESS.md in the repo."), ('settings-updates', 'System', 'Settings, updates and about', 'portal port theme version upgrade install', '- **Settings:** portal port (default 8768; changing restarts portal), panel URLs, Remote Access wizard, About/version.\n- **Updates:** System Tools checks/applies OS updates; enable automatic security updates. KirraNAS itself updates by re-running the installer or pulling the new release — settings and data stay.\n- Before big updates: ensure backup job is current. Reboot/poweroff (typed confirmation) live in System Tools.\n- About shows version, GitHub/releases links and KirraSyncAU credit.'), ('nas-only', 'System', '32-bit NAS-only mode', 'i386 old pc no docker limitations', "On 32-bit hardware (or `KIRRANAS_NAS_ONLY=1`), KirraNAS runs NAS-only because Docker doesn't support 32-bit:\n- **Available:** users, Directory & Domain (Active Directory — Samba AD DC runs natively on 32-bit, no Docker needed), disks/pools, shares, File Manager, network, services, scheduler, logs, shell, KirraBackup, security.\n- **Hidden:** App Store, bundles, Docker, alternative panels.\nEverything else — including SSO identity for other machines — works the same. Perfect second life for an old PC."), ('trouble-login', 'Troubleshooting', 'Troubleshooting: login problems', 'password locked cache certificate 2fa passkey', "- **Password rejected:** Caps Lock? Correct username? 5 failures = 5-min lockout — wait, or admin reset in Users.\n- **2FA code rejected:** phone clock must be automatic/time-synced; codes rotate every 30s.\n- **Passkey fails:** use the exact HTTPS NAS address you registered on; accept/trust the certificate; try password login, re-register passkey.\n- **Certificate warning:** expected with self-signed on LAN — accept once, or install real SSL (Remote Access).\n- **Page stuck/old:** hard-refresh (Ctrl+Shift+R). KirraNAS login now clears its own cache; one manual clear may be needed after very old versions.\n- **Can't reach portal:** NAS powered? Same network/VPN? Correct IP:8768? Try the IP from the boot banner/console."), ('trouble-sso', 'Troubleshooting', 'Troubleshooting: app sign-in / SSO', 'gate continue kirranas redirect vaultwarden nextcloud 504', "- **App asks its own login:** you chose **Continue with <App> login** at the gate — go back and choose **Continue with KirraNAS** for SSO + NAS folders.\n- **Redirect loop / stuck on KirraNAS login:** hard-refresh once; ensure you open apps via the gate/Installed Apps (same NAS address everywhere — don't mix IP and hostname).\n- **Vaultwarden master password page:** normal after SSO — SSO = identity, master password = vault encryption.\n- **Nextcloud 504/timeout:** NAS busy or app starting — wait a minute, retry; check Docker logs; heavy first-sync/indexing slows small VMs.\n- **SSO broke after IP/domain/port change / invalid_client:** open the app from Installed Apps and choose **Continue with KirraNAS** — KirraNAS re-registers the app login and updates its redirect address automatically. If it persists, reinstall the bundle from the App Store (data kept). Keep the NAS address stable (DHCP reservation) where possible."), ('trouble-storage', 'Troubleshooting', 'Troubleshooting: disks, pools, shares', 'smart failing mount share not visible permission full', "- **Disk missing:** cables/power, Refresh in Disk Manager; check Logs for errors.\n- **SMART warning:** back up now, replace disk, rebuild mirror/raidz. Don't ignore reallocated/pending sectors.\n- **Pool not mounted:** Storage → mount; if it refuses, check Logs (disk errors) before forcing anything.\n- **Share not visible/connect fails:** same network, `\\\\\\\\<nas>\\<share>` spelling, KirraNAS username/password (SMB password set at user create/reset), service `smbd` running.\n- **Permission denied:** ACL/share read-only setting; check Users → View ACL on the folder.\n- **Pool full:** File Manager largest folders, empty app trash (Nextcloud), expand pool with larger disks per filesystem rules — backup first."), ('kirranvr', 'Files & apps', 'KirraNVR cameras', 'camera nvr onvif rtsp discover record motion ai frigate', 'KirraNVR finds and records your cameras — no RTSP path hunting, no YAML.\n1. Open **KirraNVR** in the dock → **Discover cameras**. It searches ONVIF, mDNS and your network.\n2. Pick a suggestion (brand + confidence shown), enter the camera username/password, **Test**, then **Add this camera**.\n3. Recording: **Record to** folder via 📁 Browse (a `kirranvr` folder is added under the folder you pick), per camera always/schedule (tap hours)/motion/off and **Quality** — Original copy (~15–25 GB/day), H.265 compressed (~6–14 GB/day) or Web 720p (~3–7 GB/day). Cameras added in the bundle appear here automatically, and saving here syncs to the bundle recording engine (that camera restarts at the new quality within a minute). The top **Default keep days** is only for new cameras — the per-camera **Keep days** overrides it; use **Apply keep-days to all cameras** to set them all at once. Install/open the KirraNVR bundle for live view grid and the recording engine; it opens through the gate with **Continue with KirraNAS** over HTTPS (8448; HTTP 8770 is LAN fallback only).\n4. Playback: in the KirraNVR module or bundle Playback tab, pick camera + date, click a gold timeline bar or a recording to play it in the preview window (prev/next, speed, download). **▶ Play full day** plays continuously across every segment (gaps skipped, moving playhead + day clock, coverage shown). **⚡ Quick summary** makes a timelapse of the whole recorded day — 60× (~24 min), 300× (~5 min) or 900× (~1½ min) — with progress, then plays it and offers ⬇ Export summary (MP4). Motion-only highlights arrive with AI detection (phase 2). Empty failed segments are cleaned up automatically; a recording problem shows on the camera tile with the reason.\n- Motion/person/vehicle AI detection is phase 2 (local, Frigate-style).\n- Safety: only record cameras you own; put cameras on a separate VLAN with no internet where possible; change default camera passwords; never port-forward cameras — use Remote Access.'), ('directory', 'People', 'Directory & Domain (Active Directory)', 'active directory ad domain samba kerberos ldap gpo rsat join windows zentyal', 'KirraNAS can be your Active Directory domain controller (Samba AD DC: DNS, Kerberos, LDAP, Group Policy), managed in the portal — no Windows Server needed. RSAT also works.\n1. Open **Directory** (admin only). Read the warnings: domain/realm and hostname cannot be renamed later; use a subdomain you control (ad.example.com, not .local), static/reserved IP, client DNS pointing to this NAS.\n2. Wizard: domain, NetBIOS name, DNS forwarder, strong Administrator password, type the domain to confirm. Progress shows in the task bar. Existing smb.conf is backed up; local SMB users/shares do not become AD objects automatically.\n3. Manage domain users (create/enable/disable/reset/delete), groups + members, OUs, computers, password policy and DNS records in the portal.\n4. Join Windows: DNS = NAS IP, then join domain ad.example.com as Administrator. Linux workstations: realmd/SSSD; Samba file servers: Winbind.\n5. Group Policy: author in RSAT GPMC on a joined Windows PC; Samba delivers via SYSVOL.\n- Larger sites: run the DC on its own VM/host and join the NAS as member file server (recommended). Keep a local break-glass admin. Back up the domain (samba-tool domain backup) and test restores. Full guide: docs/DIRECTORY.md.'), ('trouble-apps', 'Troubleshooting', 'Troubleshooting: apps and Docker', 'container stopped port logs install failed update', '- **Red dot / stopped:** click ▶ Start on Desktop — a progress window shows each step, live container status, and the exact error + logs with Retry if it fails.\n- **Install failed:** internet/DNS on NAS, disk space, port already used by another app — logs name the cause.\n- **App opens blank/502:** still starting (give it a minute), or wrong scheme — open via Installed Apps/gate, not a typed http/https guess.\n- **OnlyOffice document error:** reopen via KirraCloud SSO; ensure NAS address unchanged since install.\n- **Update an app:** App Store reinstall/update keeps data volumes; backup first for important apps.'), ('pikistudio', 'Files & apps', 'PikiStudio (video editor)', 'video editor pikistudio export import media timeline captions', 'PikiStudio is a free open-source video editor (concept and creation: Arib Mahmud) built into KirraNAS — no Docker, no setup, no separate account, works in NAS-only mode.\n1. Installed Apps → **PikiStudio** → **Continue with KirraNAS** (or open `https://<nas>:8768/apps/pikistudio/` — direct access asks for your KirraNAS login first).\n2. **Import from NAS** (Media tab / NAS button): browse your home, pools, mounts and shares you can access; tap media to add it to the timeline.\n3. **Save project to NAS** and **Export → KirraNAS** save the project file / rendered video to a folder you pick, with progress and the exact saved path shown. Rendering is in your browser by default; in Export you can also pick **KirraNAS engine** (Python/FFmpeg on the NAS, built in, up to 2160p): preflight lists any approximations for you to confirm, then progress/ETA/cancel show while the NAS renders in the background and saves to your chosen folder. Jobs are private to you; browser export always stays available.\n- Normal users see only their own home; share read-only rules are honoured; saved files are owned by you and visible in File Manager/shares.')]
HELP_TOPICS += [('storage-filesystems', 'Storage', 'Storage & filesystems — every filesystem, safe actions', 'storage filesystem ext4 xfs ntfs exfat vfat f2fs zfs btrfs raid lvm luks smart trim label check resize quota scrub snapshot', '''Storage shows every disk, partition, pool, RAID array, LVM volume, LUKS volume and swap KirraNAS can see.
**Pools:** btrfs/ZFS with Single, Mirror, RAIDZ1/RAID5, RAIDZ2/RAID6 or RAID10; ext4/xfs/ntfs/exfat are single-disk pools. Creating a pool formats the chosen disks — type the pool name to confirm. Existing ZFS/Btrfs pools can be imported/exported from the pools list (never formats).
**Filesystem Manager:** capacity + inode use, warnings at 80%/90% full, SMART failures and hot disks. Safe actions per filesystem: **Label**, **Check** (read-only, offline — unmount first), **TRIM** (SSD), **Grow** (grow-only resize to fill the partition), **Defrag** (ext4/xfs/btrfs).
**Disk Manager:** partition table (GPT/MBR), create/delete partitions, format ext4/ext3/ext2/btrfs/xfs/ntfs/exfat/vfat/f2fs/swap, mount/unmount saved in fstab by UUID, wipe, SMART attributes + short/long tests + schedule, rescan for new disks, spin down idle disks. System, mounted and pool-member targets are refused; destructive actions need typed confirmation. Storage changes are admin only.
**ZFS Manager:** datasets, zvols, snapshots/clone/rollback, compression/quota/reservation/recordsize/readonly/sync/copies/checksum/dedup, scrub + schedules, autotrim/autoexpand, clear error counts.
**Btrfs Manager:** subvolumes, snapshots/rollback/replication, compression, quota, scrub/balance + schedules, add/remove/replace disks, convert RAID profile, grow to fill disks.
**RAID/LVM/LUKS:** discovered and protected from formatting. Creating md RAID/LVM or unlocking LUKS from the portal is roadmap — KirraNAS will not guess at encrypted/array layouts.
**Not portal buttons on purpose:** filesystem repair, shrink, secure-erase/sanitize and bad-block destructive tests. These can destroy data if interrupted; use a backup + Shell/console with the exact device name. Full matrix: docs/STORAGE.md in the repo.''')]
HELP_IMAGES = {'getting-started': ('login', 'KirraNAS login page — sign in with your NAS username and password'), 'desktop': ('desktop', 'KirraNAS desktop with widgets, Installed Apps and the dock'), 'users': ('users', 'Users module — accounts, roles and ACL setup'), 'security': ('settings', 'Settings and profile — 2FA, passkeys and security options'), 'pools': ('storage', 'Storage wizard — drag disks into a new pool'), 'zfs-manager': ('storage', 'ZFS Manager — pool health, datasets and snapshots'), 'btrfs-manager': ('storage', 'Btrfs Manager — subvolumes, snapshots and compression'), 'disk-manager': ('storage', 'Disk Manager — partitions, formatting and SMART health'), 'shares': ('shares', 'Shares module — add SMB/NFS shares for Windows, Mac and Linux'), 'acl': ('users', 'ACL setup in Users — per-folder permissions'), 'files': ('files', 'File Manager — drag-and-drop upload, viewer and editor'), 'app-store': ('appstore', 'App Store — zero-config bundles with KirraNAS SSO'), 'gatekeeper': ('gatekeeper', "Sign-in choice — Continue with KirraNAS or the app's own login"), 'kirraoffice': ('kirraoffice', 'Opening KirraOffice — Continue with KirraNAS for SSO'), 'photos-media': ('dashboard', 'Installed Apps on the dashboard — KirraPhotos and Jellyfin'), 'vault': ('vault', 'KirraVault — personal KeePass vault'), 'team-vault': ('gatekeeper', 'KirraTeam Vault sign-in via Continue with KirraNAS'), 'backup': ('backup', 'KirraBackup & Sync — rclone jobs and visual scheduling'), 'connect-share': ('backup', 'Connect a network share wizard in KirraBackup & Sync'), 'network': ('network', 'Network module — interfaces, hostname, static IP/DHCP'), 'services': ('dashboard', 'Dashboard — system status at a glance'), 'scheduler': ('scheduler', 'Scheduler — cron tasks and run-now commands'), 'logs-audit': ('dashboard', 'Dashboard and Audit Log — who did what'), 'shell': ('desktop', 'Web Shell opens from the dock (admin only)'), 'docker': ('appstore', 'App Store and Docker apps'), 'panels': ('dashboard', 'System Tools — KirraNAS own built-in tools'), 'remote-access': ('remote-access', 'Remote Access wizard — Tailscale, Cloudflare, SSL'), 'settings-updates': ('settings', 'Settings — portal port, panels, Remote Access, About'), 'nas-only': ('desktop', 'NAS-only mode desktop — no Docker/App Store on 32-bit'), 'trouble-login': ('login', 'Login page — check username, 2FA code and lockout'), 'trouble-sso': ('gatekeeper', 'Gatekeeper — choose Continue with KirraNAS for SSO'), 'trouble-storage': ('storage', 'Storage — check disks, pools and SMART health'), 'kirranvr': ('dashboard', 'KirraNVR — discover cameras and one-click add'), 'directory': ('users', 'Directory & Domain — Active Directory users, groups and join'), 'trouble-apps': ('help', 'Help guide — searchable troubleshooting topics')}
def _md_lite(text):
    import re as _re, html as _html
    def inline(s):
        s = _html.escape(s)
        s = _re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = _re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        return s
    out, in_list = [], None
    for line in text.strip().splitlines():
        line = line.rstrip()
        kind = "ul" if line.startswith("- ") else "ol" if _re.match(r"\d+\. ", line) else None
        if kind != in_list:
            if in_list: out.append(f"</{in_list}>")
            if kind: out.append(f"<{kind}>")
            in_list = kind
        if kind == "ul": out.append(f"<li>{inline(line[2:])}</li>")
        elif kind == "ol": out.append(f"<li>{inline(_re.sub(r'^[0-9]+[.] ', '', line))}</li>")
        elif line: out.append(f"<p>{inline(line)}</p>")
    if in_list: out.append(f"</{in_list}>")
    return "".join(out)

def help_html():
    from html import escape as _esc
    cats, seen = [], []
    for tid, cat, title, kw, body in HELP_TOPICS:
        if cat not in seen: seen.append(cat); cats.append((cat, []))
        cats[-1][1].append((tid, title, kw, body))
    nav, articles = "", ""
    for cat, items in cats:
        nav += f"<h3>{_esc(cat)}</h3>"
        for tid, title, kw, body in items:
            nav += (f"<p class=helpnav data-search=\"{_esc((title+' '+kw+' '+cat).lower())}\">"
                    f"<button class=ghost style='width:100%;text-align:left' onclick=\"showHelp('{tid}')\">{_esc(title)}</button></p>")
            img = HELP_IMAGES.get(tid)
            fig = (f"<figure style='margin:10px 0'><img src='/help-img/{img[0]}' alt=\"{_esc(img[1])}\" "
                   f"loading=lazy style='max-width:100%;border-radius:12px;border:1px solid #4a3a7a'>"
                   f"<figcaption class=muted>{_esc(img[1])}</figcaption></figure>") if img else ""
            articles += (f"<article class=helpart id=help-{tid} style=display:none>"
                         f"<p class=muted>{_esc(cat)}</p><h2>{_esc(title)}</h2>{fig}{_md_lite(body)}</article>")
    return (f"<h2>❓ Help — How-to Guide</h2><p class=muted>{len(HELP_TOPICS)} topics covering everything KirraNAS does. "
            "Search, pick a topic, follow the steps. Full guide also at docs/HELP.md in the repo.</p>"
            "<p><input id=helpSearch placeholder='Search help… e.g. share, pool, 2fa, backup' style='width:100%' oninput=filterHelp()></p>"
            f"<div style='display:grid;grid-template-columns:260px 1fr;gap:18px;align-items:start'>"
            f"<div id=helpNav>{nav}<p class=muted id=helpNone style=display:none>No topics match — try fewer words.</p></div>"
            f"<div id=helpBody><p class=muted>👈 Choose a topic. New here? Start with <b>Getting started</b>.</p>{articles}</div></div>")

def app_status_icon(installed, running):
    """App Store status icon per card: (icon, label, dot class)."""
    if running:
        return ("🟢", "Running", "on")
    if installed:
        return ("🟠", "Installed · stopped", "mid")
    return ("⚪", "Not installed", "off")

def page(username="admin"):
    ov = overview(); cfg = config(); st = state().get("apps", {})
    e = html.escape; links = system_links()
    def _cap(used, total):
        if not total:
            return ""
        pct = min(100, round((used or 0) / total * 100, 1))
        return (f"<div class=capbar><div class='seg used' style='width:{pct}%'>"
                f"{pct}% used</div><div class='seg free' style='width:{100-pct}%'>"
                f"{fmt_bytes(total-(used or 0))} free</div></div>"
                f"<div class=muted style='font-size:12px'>{fmt_bytes(used)} used · "
                f"{fmt_bytes(total-(used or 0))} free · {fmt_bytes(total)} total</div>")
    vols = "".join(
        f"<div class=vcard><div class=vhead><b>💾 {e(v['name'])}</b>"
        f"<span class='badge info'>{e(v['path'])}</span></div>{_cap(v.get('used'), v.get('total'))}</div>"
        for v in ov["volumes"]) or "<p class=muted>No volumes configured.</p>"
    def _share_card(sh):
        cap = ""
        try:
            u = shutil.disk_usage(sh["path"])
            cap = _cap(u.used, u.total)
        except Exception:
            pass
        perms = _share_perms(sh)
        perm_count = len(perms["users"]) + len(perms["groups"])
        guest_badge = "<span class='badge warn'>guest</span>" if sh.get("guest") else ""
        perm_badge = (f"<span class='badge info'>{perm_count} permission"
                      f"{'s' if perm_count != 1 else ''}</span>") if perm_count else ""
        nfs_badge = (f"<span class='badge info'>{len(sh.get('nfs_clients') or [])} NFS client"
                     f"{'s' if len(sh.get('nfs_clients') or []) != 1 else ''}</span>"
                     ) if sh.get("protocol") == "nfs" and sh.get("nfs_clients") else ""
        edit_btn = (f"<button class=ghost onclick='editShare({json.dumps(sh['name'])},"
                    f"{json.dumps(sh['protocol'])})'>🔐 Edit permissions</button>")
        return (f"<div class=vcard><div class=vhead><b>📁 {e(sh['name'])}</b>"
                f"<span class='badge info'>{e(sh['protocol'].upper())}</span>"
                f"<span class='badge {'warn' if sh.get('readonly') else 'ok'}'>"
                f"{'read-only' if sh.get('readonly') else 'read/write'}</span>"
                f"{guest_badge}{perm_badge}{nfs_badge}</div>"
                f"<div class=muted>{e(sh['path'])}</div>{cap}"
                f"<div class=btnrow>{edit_btn}</div></div>")
    shares = "".join(_share_card(sh) for sh in cfg.get("shares", [])) or "<p class=muted>No shares yet — add one below.</p>"
    users = "".join(f"<tr><td>{e(u['name'])}</td><td>{e(u.get('role','user'))}</td></tr>" for u in cfg.get("users", [])) or "<tr><td colspan=2>No users yet</td></tr>"
    palette = ["#7c5cff", "#e8b64c", "#2ec4b6", "#ef476f", "#4cc9f0", "#90be6d", "#f9844a"]
    apps = ""; kirra_apps = ""; _catalog_cards=[]
    for a in all_apps():
        rec = st.get(a["id"], {})
        _icon, status, dot = app_status_icon(rec.get("installed"), rec.get("running"))
        _cm=install_modes(a['id'])
        if rec.get("installed"):
            btn = (f"<button class=ghost onclick=\"act('{a['id']}','stop')\">Stop</button>" if rec.get("running")
                   else f"<button onclick=\"act('{a['id']}','start')\">Start</button>")
            if _cm['native']=="available" and rec.get("mode")!="native":
                btn += f"<button class=ghost title='Switch to native OS install (systemd, no Docker); data kept' onclick=\"act('{a['id']}','install','native')\">🖥️ Install native (OS)</button>"
            btn += f"<button class=ghost title='Uninstall (admin): keep data, or completely remove data' onclick=\"uninstallApp('{a['id']}')\">🗑️ Uninstall</button>"
        else:
            btn = f"<button onclick=\"act('{a['id']}','install','docker')\">🐳 Install Docker</button>"
            if _cm['native']=="available":
                btn += f"<button class=ghost title='Install directly on the OS as a systemd service — lighter, no Docker' onclick=\"act('{a['id']}','install','native')\">🖥️ Install native (OS)</button>"
        _mode_note=(f"<p class=muted>🐳 <b>Docker</b>: isolated container. "
                    +("🖥️ <b>Native</b>: systemd service on the OS, lighter. " if _cm['native']=="available"
                      else f"🖥️ Native: {_cm['native']} — {_cm['note']} ")
                    +"Your choice; data kept if you switch.</p>")
        open_btn = (f"<button class=ghost onclick=\"openApp('{e(a['name'])}',{a['port']},'{a['id']}')\">Open</button>"
                    f"<button class=ghost title='Open in new browser tab' onclick=\"window.open('/gate/{a['id']}','_blank')\">↗ Tab</button>")
        initial = app_icon_svg(a["id"], a["name"], a.get("category",""), 24)
        color = palette[sum(a["id"].encode()) % len(palette)]
        search_text = e((a["name"] + " " + a.get("category", "") + " " + a.get("description", "")).lower())
        logo = a.get("logo_url", "")
        logo_img = (f"<img class=applogo src=\"{e(logo)}\" alt=\"\" loading=lazy "
                    f"onerror=\"this.remove()\">") if logo else ""
        site = a.get("website", "")
        site_link = f"<a class=sitelink href=\"{e(site)}\" target=_blank rel=noopener>Official site ↗</a>" if site else ""
        _card = (f"<div class=appcard data-cat=\"{e(a.get('category',''))}\" data-search=\"{search_text}\">"
                 f"<div class=apphead><div class=appicon style='background:{color}'>{initial}{logo_img}</div>"
                 f"<div><h3>{e(a['name'])}</h3><p class=muted>{e(a.get('category',''))} · HTTPS {app_https_endpoint(a)[0]}</p></div>"
                 f"<span class='dot {dot}' title='{status}'></span></div>"
                 f"<p class=desc>{e(a.get('description',''))}</p>"
                 f"<p class=muted><span class='statusicon' title='{status}'>{_icon}</span> {status}{' · Built-in' if a.get('builtin') else ''}{' · Custom' if a.get('custom') else ''}{' · Native (OS)' if rec.get('mode')=='native' else ''}</p>{_mode_note}"
                 f"<div class=btnrow>{btn}{open_btn}{site_link}</div></div>")
        _catalog_cards.append((a,_card))
        if is_kirra_app(a): kirra_apps += _card
        else: apps += _card
    if NAS_ONLY:
        # 32-bit: no Docker, but native catalog apps still install.
        apps = "".join(c for a,c in _catalog_cards if native_available(a["id"]) and not is_kirra_app(a))
        kirra_apps = "".join(c for a,c in _catalog_cards if native_available(a["id"]) and is_kirra_app(a))
    installed_apps = [a for a in all_apps() if st.get(a["id"], {}).get("installed") and (not NAS_ONLY or st.get(a["id"],{}).get("mode")=="native")]
    https_ports={8443,8444,8445,8446,8447,10000}|{v[0] for v in HTTPS_PROXY_PORTS.values()}|set(range(8500,8600))
    running_names=set()
    try:
        r=subprocess.run(["docker","ps","--format","{{.Names}}"],
                         capture_output=True,text=True,timeout=15)
        running_names=set(r.stdout.split())
    except Exception:
        pass
    bundle_apps=dashboard_bundle_apps(st, cfg, running_names=running_names)
    if NAS_ONLY: bundle_apps=[b for b in bundle_apps if native_available(b["id"]) or b.get("builtin")]
    def _bundle_btn(b):
        port=app_https_endpoint(b)[0]
        if b.get("_installed"):
            # No Scan button on dashboard (Rasel 25 Dec): auto-index on
            # install + every 3h; manual Scan lives in App Store card.
            return _open_btn(b["name"], port, b["id"], alive=b.get("_running"))
        note="cameras added — install for live view + recording" if b.get("_configured") else "not installed yet"
        _mode="native" if NAS_ONLY else "docker"
        _lbl="Install native (no Docker)" if NAS_ONLY else "Install bundle"
        return (f"<button class=ghost title='{note} — click to install ({_mode})' "
                f"onclick=\"bundle('{b['id']}','{_mode}')\">🟠 {app_icon_svg(b['id'],b['name'],size=16)} {e(b['name'])} ▶ {_lbl}</button>"
                f"<button class=ghost title='Opens sign-in choice in a new tab (install bundle first)' "
                f"onclick=\"window.open('/gate/{b['id']}','_blank')\">Open ↗</button>")
    def _open_btn(name,port,app_id="",alive=None):
        scheme="https" if port in https_ports else "http"
        icon=app_icon_svg(app_id,name,size=16)
        if alive is None:
            alive=any(app_id.split("-")[0] in n for n in running_names) if app_id else True
        dot="🟢" if alive else "🔴"
        if alive:
            return (f"<button class=ghost title='Running — opens the KirraNAS sign-in choice page' "
                    f"onclick=\"window.open('/gate/{app_id}','_blank')\">"
                    f"{dot} {icon} {e(name)} ↗</button>")
        return (f"<button class=ghost title='Stopped — click to start' "
                f"onclick=\"act('{app_id}','start')\">"
                f"{dot} {icon} {e(name)} ▶ Start</button>")
    installed_html = (""
        + "".join(_open_btn(a["name"],a["port"],a["id"]) for a in installed_apps)
        + "".join(_bundle_btn(b) for b in bundle_apps)
        ) or ("<span class=muted>32-bit NAS-only mode — no Docker apps on this machine.</span>" if NAS_ONLY
              else "<span class=muted>No apps installed yet — open the App Store.</span>")
    def _bundle_card(b):
        if b.get("builtin"):
            _inst=(EMBEDDED_APPS_DIR/b["id"]/"index.html").exists()
            return (f"<div class=appcard bundle><div class=apphead><div class=appicon style='background:#e8b64c;color:#241a45'>{app_icon_svg(b['id'],b['name'],size=24)}</div>"
            f"<div><h3>{b['name']}</h3><p class=muted>Built-in app · zero setup · no Docker</p></div>"
            f"<span class='dot {'on' if _inst else 'off'}' title='{'Installed and running' if _inst else 'Files missing'}'></span></div>"
            f"<p class=desc>{b['description']}</p>"
            f"<p class=muted>{'🟢 Installed (built into KirraNAS) · opens behind your KirraNAS login — no separate account. Import media from pools/shares/home; save projects and exports back to the NAS.' if _inst else '⚠ App files missing — update/reinstall KirraNAS.'}</p>"
            f"<div class=btnrow><button onclick=\"window.open('/gate/{b['id']}','_blank')\">Open PikiStudio ↗</button>"
            f"<button class=ghost onclick=\"bundle('{b['id']}','builtin')\">Install (zero setup)</button></div></div>")
        scan=("<button class=ghost title='Run PhotoPrism index over pools + home folders' "
              "onclick=\"scanPhotos()\">🔍 Scan / Index photos</button>"
              "<p class=muted>📁 Where photos go: a pool folder (<code>/srv/&lt;pool&gt;/…</code>) "
              "or your home <code>~/Photos</code> (<code>~/Pictures</code> also works). "
              "KirraPhotos watches both automatically — there is no add-folder step inside "
              "PhotoPrism. New photos index automatically on install and every 3 hours; click <b>Scan / Index photos</b> here to index right now.</p>"
              ) if b['id']=="kirraphotos" else ""
        _m=install_modes(b['id'])
        _native_btn=(f"<button class=ghost title='Install directly on the OS as a systemd service — lighter, no Docker, works on 32-bit' onclick=\"bundle('{b['id']}','native')\">🖥️ Install native (OS)</button>"
                     if _m['native']=="available" else "")
        _mode_note=(f"<p class=muted>🐳 <b>Docker</b>: isolated container, easy update/remove. "
                    +("🖥️ <b>Native</b>: systemd service on the OS, lighter, works on 32-bit. " if _m['native']=="available" else f"🖥️ Native: {_m['native']} — {_m['note']} ")
                    +"Your choice; data/config is kept if you switch.</p>")
        _docker_btn="" if NAS_ONLY else f"<button onclick=\"bundle('{b['id']}','docker')\">🐳 Install Docker</button>"
        _badge=("⭐ Default installed" if b['id'] in DEFAULT_INSTALLED_BUNDLES
                else "Kirra app" if is_kirra_app(b) else "Normal app")
        _ann=next((x for x in bundle_apps if x["id"]==b["id"]),None)
        if _ann is not None:
            _inst,_run=bool(_ann.get("_installed")),bool(_ann.get("_running"))
        else:
            _rec=st.get(b["id"],{})
            _run=bool(_rec.get("running")) or any(b["id"].split("-")[0] in n for n in running_names) or _port_open(b["port"])
            _inst=bool(_rec.get("installed")) or (APPS_DIR/b["id"]/"docker-compose.yml").exists() or _run or (APPS_DIR/b["id"]/"native"/"installed.json").exists()
            _run=_run and _inst
        _icon,_status,_dot=app_status_icon(_inst,_run)
        _uninstall_btn=(f"<button class=ghost title='Uninstall (admin): keep data, or completely remove data' onclick=\"uninstallApp('{b['id']}')\">🗑️ Uninstall</button>"
                        if _inst else "")
        return (f"<div class=appcard bundle><div class=apphead><div class=appicon style='background:#e8b64c;color:#241a45'>{app_icon_svg(b['id'],b['name'],size=24)}</div>"
        f"<div><h3>{b['name']}</h3><p class=muted>{_badge} · Zero-config bundle · Port {b['port']}</p></div>"
        f"<span class='dot {_dot}' title='{_status}'></span></div>"
        f"<p class=desc>{b['description']}</p>"
        f"<p class=muted><span class='statusicon' title='{_status}'>{_icon}</span> {_status}</p>{_mode_note}{scan}<div class=btnrow>{_docker_btn}{_native_btn}{_uninstall_btn}"
        f"<button class=ghost title='Opens sign-in choice in a new tab' onclick=\"window.open('/gate/{b['id']}','_blank')\">Open ↗</button></div></div>")
    _visible_bundles = [b for b in BUNDLES if not NAS_ONLY or native_available(b['id']) or b.get('builtin')]
    _default_bundles, _other_bundles = app_store_bundle_sections(_visible_bundles)
    default_bundles_html = ''.join(_bundle_card(b) for b in _default_bundles)
    other_bundles_html = ''.join(_bundle_card(b) for b in _other_bundles)
    bundles_html = default_bundles_html + other_bundles_html
    disks_html = ''.join(f"<tr><td>{e(str(d['name']))}</td><td>{e(str(d['model']))}</td><td>{e(str(d['size']))}</td><td>{e(str(d['serial']))}</td><td>{e(str(d['health']))}</td></tr>" for d in detect_disks())
    cats = sorted({a.get("category", "") for a in CATALOG})
    cat_opts = "".join(f"<option>{e(c)}</option>" for c in cats)
    audit_html = e("\n".join(str(x) for x in cfg.get("audit", [])[-30:]) or "No audit entries yet")
    installed_count = sum(1 for v in st.values() if v.get("installed"))
    running_count = sum(1 for v in st.values() if v.get("running"))
    first_vol = ov["volumes"][0] if ov["volumes"] else {}
    tpl = r"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><link rel=manifest href=/manifest.json><meta name=theme-color content="#17102b"><meta name=mobile-web-app-capable content=yes><meta name=apple-mobile-web-app-capable content=yes><meta name=apple-mobile-web-app-title content=KirraNAS><link rel=apple-touch-icon href=/icon.webp>
<title>KirraNAS Desktop</title><link rel=icon href=/icon.webp><style>
*{box-sizing:border-box}html,body{height:100%}body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;color:#f6f2ff;overflow:hidden;
background:radial-gradient(900px 600px at 85% -10%,rgba(232,182,76,.35),transparent 60%),radial-gradient(1000px 700px at -10% 110%,rgba(124,92,255,.55),transparent 60%),linear-gradient(135deg,#120826,#2a1656 55%,#17102b)}
#topbar{position:fixed;top:0;left:0;right:0;height:46px;display:flex;align-items:center;gap:14px;padding:0 16px;z-index:500;
background:rgba(18,8,38,.72);backdrop-filter:blur(14px);border-bottom:1px solid rgba(255,255,255,.12)}
#topbar img{width:30px;height:30px;border-radius:8px}#topbar b{font-size:17px;letter-spacing:.2px}
#topbar .sp{flex:1}#clock{font-variant-numeric:tabular-nums;color:#e8dcff}
.pill{background:rgba(255,255,255,.1);border:1px solid rgba(255,255,255,.16);padding:4px 10px;border-radius:999px;font-size:13px}
#topbar a{color:#e8b64c;text-decoration:none;font-weight:600}
body{--dockw:92px}body.menu-max{--dockw:252px}body.menu-hidden{--dockw:8px}
#menuBtn{width:44px;height:40px;flex:0 0 44px;padding:0;font-size:20px;background:rgba(255,255,255,.12);color:#fff;border:1px solid rgba(255,255,255,.2)}
#dock{position:fixed;left:12px;top:54px;bottom:60px;max-height:calc(100dvh - 114px);z-index:490;display:flex;flex-direction:column;gap:6px;padding:8px;
width:74px;overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;touch-action:pan-y;scrollbar-width:thin;
background:rgba(18,8,38,.82);backdrop-filter:blur(16px);border:1px solid rgba(255,255,255,.14);border-radius:20px;transition:width .2s,transform .2s}
body.menu-max #dock{width:min(232px,80vw)}
body.menu-hidden #dock{transform:translateX(-130%);pointer-events:none}
.dockhead{position:sticky;top:-8px;z-index:2;display:flex;gap:5px;justify-content:center;padding:6px 0 8px;background:rgba(18,8,38,.96);border-bottom:1px solid rgba(255,255,255,.14)}
.dockhead button{width:34px;height:34px;min-height:34px;padding:0;border-radius:9px;background:rgba(255,255,255,.13);color:#fff;font-size:14px}
.dockhead .menutitle{display:none;flex:1;align-self:center;font-weight:750;padding-left:6px}
body.menu-max .dockhead .menutitle{display:block}
body.menu-min .dockhead button:nth-of-type(1),body.menu-min .dockhead button:nth-of-type(3){display:none}
.dockbtn{width:100%;min-height:52px;flex:0 0 auto;border:0;background:transparent;color:#efe9ff;cursor:pointer;border-radius:14px;padding:7px 2px;font-size:10.5px;touch-action:pan-y}
body.menu-max .dockbtn{display:flex;align-items:center;gap:12px;text-align:left;padding:8px 12px;font-size:14.5px;font-weight:650}
.dockbtn:hover,.dockbtn.active{background:rgba(232,182,76,.22)}
.dockgroup{display:flex;flex-direction:column;gap:6px}
.dockgrouphead{display:none;width:100%;border:0;background:transparent;color:#b9aede;cursor:pointer;text-align:left;padding:10px 12px 2px;font-size:11px;font-weight:800;letter-spacing:.14em;text-transform:uppercase}
.dockgrouphead .chev{float:right}
body.menu-max .dockgrouphead{display:block}
body.menu-max .dockgroup.collapsed .dockbtn{display:none}
body:not(.menu-max) .dockgroup{border-top:1px solid rgba(255,255,255,.14);padding-top:6px}.dockbtn .ic{display:block;font-size:23px;line-height:1.15}
body.menu-max .dockbtn .ic{font-size:24px;width:30px;text-align:center;flex:0 0 30px}
#desktop{position:fixed;inset:46px 0 52px var(--dockw);padding:22px;overflow:auto;-webkit-overflow-scrolling:touch}
#desktop h1{margin:2px 0 4px;font-size:30px;text-shadow:0 2px 18px rgba(0,0,0,.45)}
.sub{color:#d9ceff;margin:0 0 18px}
html[data-theme=midnight] body{background:linear-gradient(160deg,#05070f,#0b1020 60%,#111a33)}
html[data-theme=ocean] body{background:linear-gradient(160deg,#04263b,#065a60 60%,#0b8a7a)}
html[data-theme=sunset] body{background:linear-gradient(160deg,#2b0a2e,#7a1e3f 55%,#e86a33)}
html[data-theme=light] body{background:linear-gradient(160deg,#eef1f8,#dbe4f5 60%,#c9d8f2);color:#1c2440}
html[data-theme=light] .widget,html[data-theme=light] .win{background:rgba(255,255,255,.92);color:#1c2440}
.widgets{display:grid;grid-template-columns:repeat(auto-fill,minmax(215px,1fr));gap:14px;max-width:1180px}
.widget{background:rgba(30,18,66,.72);backdrop-filter:blur(14px);border:1px solid rgba(255,255,255,.14);border-radius:18px;padding:16px;box-shadow:0 14px 34px rgba(0,0,0,.3)}
.widget h3{margin:0 0 8px;font-size:13px;text-transform:uppercase;letter-spacing:.12em;color:#cbbcff}
.big{font-size:30px;font-weight:750}.muted{color:#b9aede}.bar{height:8px;background:rgba(255,255,255,.12);border-radius:99px;overflow:hidden;margin:8px 0}
.bar div{background:linear-gradient(90deg,#7c5cff,#e8b64c);height:10px;border-radius:6px;transition:width .5s}
.quick{display:flex;flex-wrap:wrap;gap:10px;margin-top:18px}
button{background:__ACCENT__;color:#241a45;border:0;border-radius:9px;padding:8px 14px;font-weight:650;cursor:pointer}
button:hover{filter:brightness(1.07)}button.ghost{background:rgba(255,255,255,.12);color:#f6f2ff;border:1px solid rgba(255,255,255,.2)}
.win{position:fixed;z-index:300;background:rgba(24,14,52,.96);border:1px solid rgba(255,255,255,.18);border-radius:16px;overflow:hidden;
box-shadow:0 24px 60px rgba(0,0,0,.55);display:flex;flex-direction:column;min-width:340px;min-height:240px}
.win.max{inset:52px 8px 58px calc(var(--dockw) + 4px)!important;width:auto!important;height:auto!important}
.titlebar{height:42px;flex:0 0 42px;display:flex;align-items:center;gap:8px;padding:0 10px;cursor:move;user-select:none;
background:linear-gradient(90deg,rgba(124,92,255,.5),rgba(232,182,76,.28));border-bottom:1px solid rgba(255,255,255,.14)}
.titlebar b{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.winbtn{width:30px;height:28px;padding:0;border-radius:8px;background:rgba(255,255,255,.14);color:#fff}
.winbtn.close:hover{background:#ef476f}.winbody{flex:1;overflow:auto;padding:18px}.winbody iframe{width:100%;height:100%;border:0;background:#fff}
.winbody.iframewrap{padding:0}.resize{position:absolute;right:0;bottom:0;width:20px;height:20px;cursor:nwse-resize}
.dlgwin{min-height:0}.dlgwin .winbody{display:flex;flex-direction:column;gap:10px}
.dlgexplain{color:#d9d0ff;line-height:1.5;margin:0}.dlgfield label{display:block;font-weight:650;margin-bottom:4px}
.dlgfield input,.dlgfield select{width:100%;box-sizing:border-box;margin:0}
.dlghelp{color:#b9aede;font-size:12.5px;margin:4px 0 0;line-height:1.45}
.dlgerr{display:none;color:#ff8fa3;font-weight:650}.dlgbtns{display:flex;gap:10px;justify-content:flex-end;margin-top:6px}
button.danger{background:#ef476f;color:#fff}
#taskbar{position:fixed;left:0;right:0;bottom:0;height:52px;z-index:500;display:flex;align-items:center;gap:8px;padding:6px 12px;
background:rgba(18,8,38,.78);backdrop-filter:blur(14px);border-top:1px solid rgba(255,255,255,.12);overflow-x:auto}
.task{background:rgba(255,255,255,.12);color:#fff;border:1px solid rgba(255,255,255,.16);white-space:nowrap}
.task.active{background:#e8b64c;color:#241a45}
#tasklog{margin-left:auto;display:flex;align-items:center;gap:8px;cursor:pointer;background:rgba(255,255,255,.08);
border:1px solid rgba(255,255,255,.16);border-radius:9px;padding:6px 10px;font-size:12.5px;white-space:nowrap;color:#f6f2ff}
#tasklog:hover{background:rgba(232,182,76,.22)}
#jobPanel{position:fixed;left:0;right:0;bottom:52px;z-index:499;max-height:42vh;overflow:auto;display:none;
background:rgba(14,7,34,.97);border-top:2px solid #e8b64c;padding:8px 14px;font-size:13px}
#jobPanel table{width:100%}#jobPanel tr.jobrow{cursor:pointer}#jobPanel tr.jobrow:hover{background:rgba(255,255,255,.06)}
.jobout{white-space:pre-wrap;background:rgba(8,4,20,.85);border-radius:8px;padding:10px;max-height:200px;overflow:auto;font-size:12px}
table{width:100%;border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid rgba(255,255,255,.12);text-align:left}
input,select{padding:9px;border-radius:9px;border:1px solid rgba(255,255,255,.22);background:rgba(10,5,26,.75);color:#f6f2ff;margin:3px}
form.inline{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:12px}
.appgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:14px}
.appcard{background:rgba(255,255,255,.06);border:1px solid rgba(255,255,255,.13);border-radius:16px;padding:15px}
.appcard.bundle{border-color:rgba(232,182,76,.55);background:rgba(232,182,76,.08)}
.apphead{display:flex;gap:11px;align-items:center}.apphead h3{margin:0}.apphead p{margin:2px 0}
.licon{vertical-align:-3px;flex:0 0 auto}.appicon{width:46px;height:46px;flex:0 0 46px;border-radius:13px;display:grid;place-items:center;font-size:22px;font-weight:800;color:#fff;box-shadow:0 8px 20px rgba(0,0,0,.35)}
.desc{min-height:42px;color:#e4dcff}.appicon{position:relative;overflow:hidden}.applogo{position:absolute;inset:7px;width:32px;height:32px;object-fit:contain;background:rgba(255,255,255,.92);border-radius:8px;padding:3px}.sitelink{color:#e8b64c;font-size:13px;font-weight:650;text-decoration:none;align-self:center}canvas.graph{width:100%;height:90px;display:block}canvas.donut{width:110px;height:110px;display:block;margin:auto}.btnrow{display:flex;gap:8px;flex-wrap:wrap}
.dot{margin-left:auto;width:11px;height:11px;border-radius:50%}.dot.on{background:#2ee66b}.dot.mid{background:#e8b64c}.dot.off{background:#6f6395}
pre{white-space:pre-wrap;background:rgba(8,4,20,.8);padding:12px;border-radius:10px;max-height:320px;overflow:auto}
#toast{position:fixed;right:16px;bottom:64px;z-index:900;max-width:480px;background:rgba(16,8,36,.97);border:1px solid #e8b64c;border-radius:14px;padding:14px;display:none;white-space:pre-wrap}
@media(max-width:760px){
body{--dockw:80px}body.menu-max{--dockw:80px}body.menu-hidden{--dockw:4px}
#dock{left:6px;top:52px;bottom:58px;width:68px;max-height:calc(100dvh - 110px);border-radius:16px}
body.menu-max #dock{width:min(248px,82vw);z-index:620;box-shadow:0 24px 60px rgba(0,0,0,.6)}
#desktop{padding:14px 12px 70px}
#desktop h1{font-size:24px}.widgets{grid-template-columns:1fr 1fr;gap:10px}
.widget[style]{grid-column:span 2!important}
#topbar{gap:8px;padding:0 8px}#topbar .pill.host,#clock{display:none}#topbar .profile{max-width:46px;overflow:hidden;white-space:nowrap}
#topbar b{font-size:15px}
.win{min-width:0;max-width:calc(100dvw - 12px)}
.win.max{inset:50px 4px 56px calc(var(--dockw) + 2px)!important}
.winbody{padding:12px;-webkit-overflow-scrolling:touch}
button{min-height:42px}input,select{font-size:16px;min-height:42px}
.appgrid{grid-template-columns:1fr}.wizgrid{grid-template-columns:1fr}
table{display:block;overflow-x:auto;-webkit-overflow-scrolling:touch}
#toast{left:10px;right:10px;max-width:none}
}
@media(max-width:430px){.widgets{grid-template-columns:1fr}.widget[style]{grid-column:span 1!important}}
.wizgrid{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.diskzone{min-height:90px;border:1px dashed #6b5ca5;border-radius:12px;padding:8px}
.dropzone.dragover{border-color:#e8b64c;background:rgba(232,182,76,.12)}
.diskcard{border:1px solid #4a3a7a;border-radius:10px;padding:8px 10px;margin:6px 0;cursor:grab;background:rgba(255,255,255,.04)}
.diskcard.selected{border-color:#e8b64c}
.diskcard.inuse{opacity:.55;cursor:not-allowed}
.diskcard b{font-size:15px}.diskcard .muted{font-size:12px}
.poolcard{border:1px solid #4a3a7a;border-radius:10px;padding:10px;margin:8px 0}
.vcard{border:1px solid #4a3a7a;border-radius:14px;padding:14px;margin:10px 0;background:rgba(255,255,255,.04)}
.vhead{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.vhead b{font-size:16px}
.badge{display:inline-block;padding:2px 9px;border-radius:99px;font-size:11.5px;font-weight:700}
.badge.ok{background:rgba(46,230,107,.18);color:#2ee66b}.badge.warn{background:rgba(232,182,76,.2);color:#e8b64c}
.badge.bad{background:rgba(239,71,111,.2);color:#ff8fa3}.badge.info{background:rgba(76,201,240,.18);color:#4cc9f0}
.capbar{display:flex;height:26px;border-radius:8px;overflow:hidden;background:rgba(255,255,255,.08);margin:10px 0 4px;border:1px solid rgba(255,255,255,.15)}
.capbar .used{background:linear-gradient(90deg,#7c5cff,#e8b64c);min-width:2px}
.capbar .free{background:repeating-linear-gradient(45deg,rgba(255,255,255,.05) 0 8px,rgba(255,255,255,.1) 8px 16px)}
.capbar .seg{display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:700;color:#fff;overflow:hidden;white-space:nowrap;border-right:2px solid rgba(10,5,26,.6)}
.partbar{display:flex;height:44px;border-radius:10px;overflow:hidden;border:1px solid rgba(255,255,255,.2);margin:10px 0}
.partbar .seg{display:flex;flex-direction:column;align-items:center;justify-content:center;font-size:11px;font-weight:700;color:#fff;min-width:34px;overflow:hidden;white-space:nowrap;border-right:2px solid rgba(10,5,26,.7);padding:2px}
.partbar .unalloc{background:repeating-linear-gradient(45deg,rgba(255,255,255,.04) 0 8px,rgba(255,255,255,.1) 8px 16px);color:#b9aede}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px;margin:10px 0}
.kv div{background:rgba(255,255,255,.05);border-radius:10px;padding:8px 10px}.kv small{display:block;color:#b9aede;font-size:11px;text-transform:uppercase;letter-spacing:.06em}
.kv b{font-size:14px}.donutwrap{display:flex;align-items:center;gap:14px}.legend{font-size:12.5px;line-height:1.9}
details.raw{margin-top:8px}details.raw summary{cursor:pointer;color:#b9aede;font-size:12.5px}
details.raw pre{font-size:11.5px}
.fmgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:12px;margin-top:12px}
.fmgrid.s{grid-template-columns:repeat(auto-fill,minmax(84px,1fr))}.fmgrid.s .fmthumb{height:58px}.fmgrid.s .fmitem .ic{font-size:28px}
.fmgrid.l{grid-template-columns:repeat(auto-fill,minmax(170px,1fr))}.fmgrid.l .fmthumb{height:132px}.fmgrid.l .fmitem .ic{font-size:52px}
.fmgrid.list{display:flex;flex-direction:column;gap:6px}
.fmgrid.list .fmitem{display:flex;align-items:center;gap:12px;text-align:left;padding:8px 44px 8px 40px;min-height:56px}
.fmgrid.list .fmthumbwrap{flex:0 0 64px}.fmgrid.list .fmthumb{width:64px;height:44px;margin:0}
.fmgrid.list .fmitem .ic{font-size:30px;flex:0 0 44px;text-align:center}
.fmgrid.list .fmitem .nm{flex:1;font-size:14px}.fmgrid.list .fmitem .mt{white-space:nowrap}
.fmviewbtn.active{background:#e8b64c;color:#241a45}
.fmitem{border:1px solid #4a3a7a;border-radius:14px;padding:14px 8px;text-align:center;cursor:pointer;background:rgba(255,255,255,.03)}
.fmitem:hover{border-color:#e8b64c}.fmitem{position:relative}.fmitem.sel{outline:2px solid #e8b64c;background:rgba(232,182,76,.12)}.fmitem .tick{position:absolute;top:6px;left:6px;width:20px;height:20px;accent-color:#e8b64c;cursor:pointer;z-index:2}.fmitem .dots{position:absolute;top:4px;right:4px;padding:2px 8px;z-index:2}.fmmenu{position:fixed;z-index:9999;background:#1d1433;border:1px solid #7c5cff;border-radius:12px;padding:6px;min-width:210px;box-shadow:0 12px 32px rgba(0,0,0,.55)}.fmmenu button{display:block;width:100%;text-align:left;background:none;border:0;color:#fff;padding:9px 10px;border-radius:8px;cursor:pointer}.fmmenu button:hover{background:rgba(124,92,255,.35)}.fmbottom{position:sticky;bottom:0;z-index:5;display:flex;gap:8px;flex-wrap:wrap;align-items:center;background:#1d1433;border:1px solid #e8b64c;border-radius:14px;padding:10px;margin-top:12px}.fmitem .ic{font-size:38px;display:block}
.fmitem .nm{font-size:13px;word-break:break-all}.fmitem .mt{font-size:11px;color:#cbbcff}
.fmitem .fmthumb{width:100%;height:86px;object-fit:cover;border-radius:10px;display:block;background:#170f2e;margin-bottom:6px}
.fmitem .fmthumbwrap{position:relative;display:block}.fmitem .fmthumbwrap .play{position:absolute;right:6px;bottom:12px;background:rgba(10,5,26,.75);color:#fff;border-radius:999px;padding:1px 8px;font-size:12px}
.crumbs a{color:#e8b64c;text-decoration:none;cursor:pointer}
.picker{position:fixed;inset:0;background:rgba(5,2,16,.7);z-index:950;display:grid;place-items:center}
.pickercard{background:#241a45;border:1px solid #e8b64c;border-radius:16px;padding:18px;width:min(640px,92vw);max-height:84vh;overflow:auto}
.pickrow{display:flex;justify-content:space-between;padding:8px;border-bottom:1px solid #3a2a6a;cursor:pointer}
.pickrow:hover{background:rgba(255,255,255,.05)}

.li-steps{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:10px 0 16px}
.li-steps span{padding:5px 10px;border-radius:999px;background:rgba(255,255,255,.06);color:#b9aede;font-size:13px}
.li-steps span.on{background:#e8b64c;color:#241a45;font-weight:700}.li-steps span.done{background:#2e7d5b;color:#fff}
.li-steps .li-arrow{background:none;padding:0}
.li-disk,.li-opt{border:1px solid #4a3a7a;border-radius:14px;padding:12px 14px;margin:10px 0;background:rgba(255,255,255,.03)}
.li-disk.sel{border-color:#e8b64c;background:rgba(232,182,76,.08)}
.li-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:12px 0}
.li-grid label{display:block}.li-grid input,.li-grid select{width:100%;margin-top:4px}
.li-pw{display:flex;gap:6px}.li-pw input{flex:1}
.li-warn{border:1px solid #e8b64c;border-radius:12px;padding:12px;margin:12px 0;background:rgba(232,182,76,.08)}
button.danger{background:#b3233a;color:#fff}button:disabled{opacity:.45;cursor:not-allowed}
</style></head><body>
<div id=topbar><button id=menuBtn onclick="toggleMenu()" aria-label="Show or hide menu" title="Menu">☰</button><img src=/icon.webp><b>KirraNAS</b><span class="pill host">__HOST__</span>__DEMO____NASONLY____PRIV__
<span class=sp></span><span id=clock></span><button class="pill profile" style="cursor:pointer" onclick="openModule('profile','My Profile')" title="My profile & settings">👤 __USER__</button><a href=/logout>Logout</a></div>
<nav id=dock aria-label="KirraNAS menu">
<div class=dockhead><span class=menutitle>Menu</span><button onclick="setMenu('min')" aria-label="Minimise menu to icons" title="Minimise menu (icons only)">—</button><button onclick="setMenu('max')" aria-label="Maximise menu with labels" title="Maximise menu (labels)">▢</button><button onclick="setMenu('hidden')" aria-label="Hide menu" title="Hide menu">✕</button></div>
<div class=dockgroup data-group=system><button class=dockgrouphead onclick="toggleDockGroup(this)" aria-label="Toggle Kirra System group">🛠️ Kirra System <span class=chev>▾</span></button>
<button class=dockbtn data-win=desktop onclick="showDesktop()"><span class=ic>🖥️</span>Desktop</button>
<button class=dockbtn data-win=system onclick="openModule('system','System Tools')"><span class=ic>🛠️</span>System Tools</button>
<button class=dockbtn data-win=network onclick="openModule('network','Network')"><span class=ic>🌐</span>Network</button>
<button class=dockbtn data-win=storage onclick="openModule('storage','Storage & Disks',1200,800,true)"><span class=ic>🗄️</span>Storage</button>
<button class=dockbtn data-win=services onclick="openModule('services','Services',980,680)"><span class=ic>🧩</span>Services</button>
<button class=dockbtn data-win=tasks onclick="openModule('tasks','Scheduler — Tasks & Cron')"><span class=ic>⏰</span>Scheduler</button>
<button class=dockbtn data-win=logs onclick="openModule('logs','Logs',980,680)"><span class=ic>📜</span>Logs</button>
<button class=dockbtn data-win=audit onclick="openModule('audit','Audit Log')"><span class=ic>🧾</span>Audit</button>
<button class=dockbtn data-win=shell onclick="openModule('shell','Shell',980,640)"><span class=ic>⌨️</span>Shell</button>
<button class=dockbtn data-win=settings onclick="openModule('settings','Settings')"><span class=ic>⚙️</span>Settings</button>
</div>
<div class=dockgroup data-group=files><button class=dockgrouphead onclick="toggleDockGroup(this)" aria-label="Toggle Files and Sharing group">🗂️ Files &amp; Sharing <span class=chev>▾</span></button>
<button class=dockbtn data-win=files onclick="openModule('files','File Manager',1200,800,true)"><span class=ic>🗂️</span>Files</button>
<button class=dockbtn data-win=shares onclick="openModule('shares','Shares')"><span class=ic>📁</span>Shares</button>
<button class=dockbtn data-win=users onclick="openModule('users','Users')"><span class=ic>👥</span>Users</button>
<button class=dockbtn data-win=directory onclick="openModule('directory','Directory &amp; Domain (AD)',1100,760,true)"><span class=ic>🏢</span>Directory</button>
</div>
<div class=dockgroup data-group=apps><button class=dockgrouphead onclick="toggleDockGroup(this)" aria-label="Toggle Kirra Apps group">📦 Kirra Apps <span class=chev>▾</span></button>
__STORE_DOCK__
<button class=dockbtn data-win=backup onclick="openModule('backup','KirraBackup & Sync',980,680,true)"><span class=ic>🔄</span>KirraBackup</button>
<button class=dockbtn data-win=vault onclick="openModule('vault','KirraVault — KeePass',980,680,true)"><span class=ic>🔐</span>KirraVault</button>
<button class=dockbtn data-win=nvr onclick="openModule('nvr','KirraNVR — Cameras',1100,760,true)"><span class=ic>📹</span>KirraNVR</button>
__DOCKER_DOCK__
</div>
<div class=dockgroup data-group=help><button class=dockgrouphead onclick="toggleDockGroup(this)" aria-label="Toggle Help group">❓ Help <span class=chev>▾</span></button>
<button class=dockbtn data-win=help onclick="openModule('help','Help — How-to Guide',1100,760,true)"><span class=ic>❓</span>Help</button>
</div>
</nav>
<main id=desktop>
__LIVE_BANNER__<h1>Welcome, __USER__</h1><p class=sub>Your NAS desktop — apps and management in windows, no console needed.</p>
<p><button onclick="openWidgetWizard()">➕ Add widget</button>
<button class=ghost onclick="openThemePicker()">🎨 Theme</button></p>
<div class=widgets id=widgetGrid>
<div class=widget data-widget="gpu" style=display:none><h3>GPU</h3><div class=big id=wGpu>—</div><span class=muted id=wGpuTxt>detecting…</span></div>
<div class=widget data-widget="services" style=display:none><h3>Services</h3><div class=big id=wSvc>—</div><span class=muted id=wSvcTxt></span></div>
<div class=widget data-widget="docker" style=display:none><h3>Docker</h3><div class=big id=wDocker>—</div><span class=muted id=wDockerTxt></span></div>
<div class=widget data-widget="sysinfo" style=display:none><h3>System info</h3><div id=wSys style="font-size:13px;line-height:1.7">—</div></div>
<div class=widget data-widget="cpu"><h3>CPU</h3><div class=big id=wCpu>__CPU__%</div><div class=bar><div id=wCpuBar style="width:__CPU__%"></div></div><span class=muted>__CORES__ cores · load</span></div>
<div class=widget data-widget="memory"><h3>Memory</h3><div class=big id=wMem>__MEMUSED__</div><div class=bar><div id=wMemBar style="width:__MEMPCT__%"></div></div><span class=muted>of __MEMTOTAL__</span></div>
<div class=widget data-widget="storage"><h3>Storage</h3><div class=big id=wStore>__STOREPCT__%</div><div class=bar><div id=wStoreBar style="width:__STOREPCT__%"></div></div><span class=muted id=wStoreTxt>__STORETXT__</span><div id=wStoreVols></div></div>
<div class=widget data-widget="network"><h3>Network</h3><div class=big id=wNet>↓ __NETRX__</div><span class=muted id=wNetTxt>↑ __NETTX__ · since boot</span></div>
<div class=widget data-widget="apps"><h3>Apps</h3><div class=big id=wApps>__RUNNING__ running</div><span class=muted>__INSTALLED__ installed · 35 in catalog</span></div>
<div class=widget data-widget="system"><h3>System</h3><div class=big>__UPTIME__h</div><span class=muted>uptime · Docker __DOCKER__</span></div>
<div class=widget data-widget="history" style="grid-column:span 2"><h3>CPU & Memory history</h3><canvas class=graph id=gCpu width=520 height=110></canvas><span class=muted><span style="color:#e8b64c">— CPU %</span> · <span style="color:#4cc9f0">— Memory %</span> · last ~15 min</span></div>
<div class=widget data-widget="nethistory" style="grid-column:span 2"><h3>Network history</h3><canvas class=graph id=gNet width=520 height=110></canvas><span class=muted id=gNetTxt><span style="color:#2ee66b">— Download</span> · <span style="color:#ef476f">— Upload</span></span></div>
<div class=widget data-widget="donut"><h3>Storage use</h3><canvas class=donut id=gStore width=220 height=220></canvas><span class=muted id=gStoreTxt>__STORETXT__</span></div>
</div>
<h2 style="margin-top:22px">Installed Apps</h2>
<div class=quick id=installedApps>__INSTALLED_APPS__</div>
<div class=quick>
__STORE_BTN__
<button class=ghost onclick="openModule('files','File Manager',1200,800,true)">🗂️ File Manager</button>
<button class=ghost onclick="openModule('storage','Storage & Disks',1200,800,true)">💾 Disk Setup</button>
<button class=ghost onclick="openModule('system','System Tools')">🛠️ System Tools</button>
</div>
</main>
<div id=jobPanel><b>Tasks</b> <span class=muted>— click a row to expand output</span>
<table><tr><th>Time</th><th>Task</th><th>Status</th><th>Stage</th></tr><tbody id=jobRows></tbody></table></div>
<div id=taskbar><span class=pill>KirraNAS</span><span id=tasks></span>
<button id=tasklog title="Task log — click to expand" onclick="toggleJobPanel()">🧾 <span id=tasklogTxt>No tasks yet</span> <span id=tasklogArrow>▲</span></button></div>
<div id=toast></div>

<template id=tpl-storage>
<h2>Storage & Filesystems <button class=ghost title='Help: how this works' onclick="openHelp('pools')">❓</button></h2><div id=storageWarn></div><div id=poolList><p class=muted>Loading pools…</p></div><div id=importPools></div><div id=zfsMgr></div><div id=btrfsMgr></div>
<h2>Filesystem Manager — every filesystem</h2>
<p class=muted>All disks, partitions, RAID, LVM, LUKS and swap KirraNAS can see, with capacity, inodes and safe actions per filesystem: label, read-only check (offline), TRIM, grow-only resize and defrag where supported. Repair, shrink and secure-erase are deliberately not portal buttons — see Help → Storage.</p>
<p><button class=ghost id=storageRefresh>↻ Refresh filesystems</button> <button class=ghost id=diskRescan>🔎 Rescan disks (new disk not showing?)</button></p>
<div id=fsMgr><p class=muted>Loading filesystems…</p></div><div id=blockLayers></div>
<h2>Create a Pool — guided</h2>
<p class=muted>Step 1: drag disks into the pool (or tap to select). Disks already in use are marked and cannot be selected. Step 2: choose filesystem + protection. Step 3: name it and confirm. <b>Creating a pool formats the selected disks.</b></p>
<div class=wizgrid>
<div><h3>Available disks</h3><div id=diskCards class=diskzone></div></div>
<div><h3>New pool</h3><div id=poolDrop class=diskzone dropzone><p class=muted id=dropHint>Drag disks here</p></div>
<div id=poolSummary class=muted></div></div>
</div>
<form class=inline id=poolForm>
<input name=pool placeholder="Pool name e.g. tank" required>
<select name=fs id=fsSel><option value=btrfs>btrfs — snapshots, flexible RAID</option><option value=zfs>ZFS — checksums, raidz</option><option value=ext4>ext4 — simple single disk</option><option value=xfs>xfs — large files, single disk</option><option value=ntfs>ntfs — Windows compatible, single disk</option><option value=exfat>exfat — removable/Windows, single disk</option></select>
<select name=raid id=raidSel>
<option value=single>Single — no protection</option>
<option value=mirror>Mirror (RAID1) — 2+ disks, survives 1 failure</option>
<option value=raidz1>RAIDZ1/RAID5 — 3+ disks, survives 1 failure</option>
<option value=raidz2>RAIDZ2/RAID6 — 4+ disks, survives 2 failures</option>
<option value=raid10>RAID10 — even disks, 4+, survives 1 per pair</option></select>
<input name=mountpoint placeholder="Mount point (default /srv/poolname)">
<input name=confirm placeholder="Type pool name to confirm format" required>
<button>Create pool (formats selected disks)</button></form>
<div id=poolProgress style="display:none;margin:12px 0">
<div class=bar style="height:18px"><div id=poolBar style="width:0%;height:100%"></div></div>
<p class=muted id=poolStage>Starting…</p></div>
<div id=poolMsg></div>
<p class=muted>Guide: Mirror = safest for 2 disks (usable = smallest disk). RAIDZ1/RAID5 = usable ≈ (disks−1) × smallest. RAIDZ2/RAID6 = usable ≈ (disks−2) × smallest. RAID10 = usable ≈ half. Single = full size, no protection if the disk dies. ext4/xfs/ntfs/exfat pools are single-disk only — use btrfs/ZFS for RAID.</p>
<h2>Disk Manager</h2>
<p class=muted>Partitions, formatting, wiping, mount/unmount, SMART tests and health — everything in one place. System disk and mounted/pool-member targets are protected; destructive actions need typed confirmation.</p>
<p><select id=dmDisk></select> <button class=ghost id=dmRefresh>Refresh</button></p>
<div id=dmHead></div><div id=dmBar></div>
<table><tr><th>Partition</th><th>Size</th><th>Filesystem</th><th>Label</th><th>Mount</th><th>Actions</th></tr>
<tbody id=dmParts></tbody></table>
<div class=btnrow>
<button class=ghost id=dmPartCreate>➕ Create partition</button>
<button class=ghost id=dmPartTable>🗂️ New partition table (GPT/MBR)</button>
<button class=ghost id=dmSmartShort>🩺 SMART short test</button>
<button class=ghost id=dmSmartLong>🩺 SMART long test</button>
<button class=ghost id=dmSmartSched>⏰ SMART test schedule</button>
<button class=ghost id=dmStandby>💤 Spin down (idle disk)</button>
<button class=ghost id=dmWipe>🧹 Wipe whole disk</button>
</div>
<div id=dmMsg></div>
<h2>Volumes</h2>__VOLS__
</template>

<template id=tpl-files>
<h2>File Manager <button class=ghost title='Help: how this works' onclick="openHelp('files')">❓</button></h2>
<p class=muted>Browse pools, mounts and home folders (/srv, /mnt, /home). Drag & drop files <b>or whole folders</b> anywhere in the grid to upload — folder structure is kept. Tick items (or use ⋯) to <b>🗜️ Compress to ZIP</b>; archives get <b>📦 Extract here / to folder</b>.</p>
<div class=btnrow>
<button class=ghost onclick="fmGo('/srv')">💾 /srv (pools)</button>
<button class=ghost onclick="fmGo('/mnt')">🔌 /mnt (mounts)</button>
<button class=ghost onclick="fmGo('/home')">🏠 /home</button>
<button class=ghost id=fmUp>⬆ Up</button>
<button class=ghost id=fmMkdir>➕ New folder</button>
<label class=ghost style="cursor:pointer">⬆ Upload files<input type=file id=fmUpload multiple style="display:none"></label>
<label class=ghost style="cursor:pointer">📁 Upload folder<input type=file id=fmUploadDir webkitdirectory style="display:none"></label>
<span style="margin-left:auto"></span>
<button class="ghost fmviewbtn" id=fmViewThumb title="Thumbnail view">🖼️ Thumbnails</button>
<button class="ghost fmviewbtn" id=fmViewList title="List view">☰ List</button>
<button class="ghost fmviewbtn" id=fmSizeS title="Small thumbnails">S</button>
<button class="ghost fmviewbtn" id=fmSizeM title="Medium thumbnails">M</button>
<button class="ghost fmviewbtn" id=fmSizeL title="Large thumbnails">L</button>
</div>
<p><b id=fmPath>/srv</b></p>
<div id=fmList></div><div id=fmBottom></div>
</template>

<template id=tpl-shell>
<h2>Shell <button class=ghost title='Help: how this works' onclick="openHelp('shell')">❓</button></h2><p class=muted>Host shell (admin only). Runs as the KirraNAS service user on this machine.</p>
<pre id=shellOut style="background:#0a0618;border:1px solid #4a3a7a;border-radius:12px;padding:12px;height:380px;overflow:auto;white-space:pre-wrap;font:13px/1.45 monospace;color:#d7f9e3"></pre>
<form id=shellForm style="display:flex;gap:8px;margin-top:8px">
<input id=shellIn placeholder="Type a command and press Enter…" autocomplete=off style="flex:1">
<button>Run</button><button type=button class=ghost id=shellCtrlC>Ctrl+C</button>
<button type=button class=ghost id=shellRestart>Restart shell</button></form>
</template>
<template id=tpl-network><h2>Network <button class=ghost title='Help: how this works' onclick="openHelp('network')">❓</button></h2><div id=netInfo>Loading…</div>
<h3>Hostname</h3><form class=inline id=hostForm><input name=hostname placeholder="kirranas" required><button>Set hostname</button></form>
<h3>Static IP / DHCP</h3><form class=inline id=staticForm>
<input name=interface placeholder="eth0" required><input name=address placeholder="192.168.1.50/24" required>
<input name=gateway placeholder="Gateway"><input name=dns placeholder="DNS e.g. 1.1.1.1">
<button>Apply static IP</button><button type=button class=ghost id=dhcpBtn>Use DHCP</button></form>
<p class=muted>Changing IP may disconnect this session — reconnect at the new address:8768.</p><div id=netMsg></div></template>
<template id=tpl-services><h2>Services <button class=ghost title='Help: how this works' onclick="openHelp('services')">❓</button></h2>
<p class=muted>🟢 running &nbsp; 🟠 starting / degraded &nbsp; 🔴 stopped / failed &nbsp;·&nbsp; Start/Stop/Restart shows a progress window and appears in the bottom task bar.</p>
<p><input id=svcSearch placeholder="Filter services…"> <button class=ghost id=svcRefresh>↻ Refresh</button></p>
<table><tr><th></th><th>Service</th><th>State</th><th>PID</th><th>At boot</th><th>Description</th><th>Actions</th></tr><tbody id=svcList></tbody></table><div id=svcMsg></div></template>
<template id=tpl-backup><h2>🔄 KirraBackup & Sync <button class=ghost title='Help: how this works' onclick="openHelp('backup')">❓</button></h2>
<p class=muted>Powered by <b>rclone</b> — sync to local folders, NAS shares and 70+ cloud storages (Google Drive, OneDrive, S3, Backblaze, WebDAV, SFTP and more).</p>
<h3>Cloud remotes <button class=ghost id=bkRefreshRemotes>↻ Refresh remotes</button></h3><div id=bkRemotes class=muted>Loading…</div>
<div class=btnrow><input id=bkRemoteName placeholder="Remote name e.g. gdrive" style=flex:1>
<select id=bkRemoteType><option>drive</option><option>onedrive</option><option>s3</option>
<option>b2</option><option>webdav</option><option>sftp</option><option>smb</option>
<option>dropbox</option><option>box</option><option>pcloud</option></select>
<button class=ghost id=bkAddRemote>➕ Add remote</button></div>
<p class=muted>Adding a remote opens rclone config in the Shell for sign-in; then press <b>↻ Refresh remotes</b> and it appears here, usable as source/destination like <code>gdrive:Backups</code>. Remotes added as your own user (SSH/terminal) and as root are both shown, with the owning account.</p>
<h3>Connect a network share</h3>
<p class=muted>Step by step: choose type, enter details, test, pick the share, connect — it mounts under /mnt and appears in File Manager and sync jobs.</p>
<div class=btnrow><button class=ghost onclick="shareWizard('smb')">🪟 SMB / Windows share</button>
<button class=ghost onclick="shareWizard('nfs')">🐧 NFS share</button>
<button class=ghost onclick="shareWizard('sftp')">🔐 SFTP server</button>
<button class=ghost onclick="shareWizard('webdav')">🌐 WebDAV</button></div>
<div id=shareWiz></div>
<h3>Unified backup jobs (rclone + Duplicati + UrBackup)</h3>
<p class=muted>One job model, three upstream engines (credited, never forked): <b>rclone</b> cloud sync/mount, <b>Duplicati</b> encrypted deduplicated versioned backup, <b>UrBackup</b> PC file+image backup. Essential Eight: regular, versioned/encrypted, offline/immutable copy, tested restores. 3-2-1: 3 copies, 2 media, 1 off-site.</p>
<div id=bkJobs class=muted>Loading jobs…</div><div id=bkE8 class=muted></div>
<div class=btnrow><input id=bkJobName placeholder="Job name e.g. Family photos"></div>
<div class=btnrow><input id=bkJobSrc placeholder="Source — browse pools, shares, home or cloud" style=flex:1><button type=button class=ghost onclick="pickBackup('bkJobSrc','Choose backup source')">📁 Browse source</button></div>
<div class=btnrow><input id=bkJobDst placeholder="Destination — browse pools, shares, home or cloud" style=flex:1><button type=button class=ghost onclick="pickBackup('bkJobDst','Choose backup destination')">📁 Browse destination</button></div>
<p class=muted>No path typing needed: Browse opens a window with pools, mounted shares, home folders and your cloud remotes — click through folders, then <b>Select this folder</b>. You can also name a new sub-folder there (e.g. Backups) for the destination.</p>
<div class=btnrow><select id=bkJobEngine><option value=rclone-versioned>rclone versioned copy</option><option value=rclone-sync>rclone sync/mirror</option><option value=duplicati>Duplicati encrypted dedup</option><option value=urbackup>UrBackup PC image+file</option></select>
<label><input type=checkbox id=bkJobEnc> Encryption (crypt remote)</label><input id=bkJobRet type=number value=30 min=1 max=3650 title="Retention days" style=width:90px><input id=bkJobSched placeholder="Schedule 0 2 * * *" style=width:130px><button id=bkJobAdd>➕ Add job</button></div>
<div class=btnrow><button class=ghost onclick="installBundle('duplicati')">Install Duplicati bundle</button><button class=ghost onclick="installBundle('urbackup')">Install UrBackup bundle</button><span class=muted>Open via Installed Apps gate after install.</span></div>
<h3>Windows agent (rclone)</h3><p class=muted>Download a PowerShell script: installs rclone on Windows, connects to this NAS, versioned backup + daily Scheduled Task. Optional mount as drive K: with WinFsp.</p>
<div class=btnrow><input id=bkWinShare placeholder="Share e.g. backups" value=backups><input id=bkWinTime value=02:00 style=width:80px><a class=btnlink id=bkWinDl href="/api/backup/windows-agent.ps1" download>⬇ Download Windows agent (.ps1)</a></div>
<h3>Sync job</h3>
<p class=muted>Folder-to-folder and share-to-share sync with rsync. Pick source and destination, run now or schedule it. Works with local pools and mounted NAS shares (/mnt/nas3, /mnt/hub4, /mnt/hub6).</p>
<div class=btnrow><input id=bkSrc placeholder="Source folder" style=flex:1>
<button class=ghost onclick="pickBackup('bkSrc','Choose sync source')">📁 Browse</button></div>
<div class=btnrow><input id=bkDst placeholder="Destination folder" style=flex:1>
<button class=ghost onclick="pickBackup('bkDst','Choose sync destination')">📁 Browse</button></div>
<p><label><input type=checkbox id=bkDelete> Mirror (delete files at destination that are gone from source)</label></p>
<p><select id=bkMode><option value=sync>Sync (mirror)</option>
<option value=copy>Copy (add/update only)</option><option value=move>Move</option>
<option value=check>Check (verify)</option></select></p>
<div class=btnrow><button id=bkRun>▶ Run now</button>
<select id=bkFreq onchange="bkCron()"><option value=daily>Daily</option><option value=weekly>Weekly</option><option value=monthly>Monthly</option><option value=hourly>Hourly</option><option value=custom>Custom cron</option></select>
<span id=bkDays><label class=pill style="cursor:pointer"><input type=checkbox class=bkDay value=0> Sun</label><label class=pill style="cursor:pointer"><input type=checkbox class=bkDay value=1> Mon</label><label class=pill style="cursor:pointer"><input type=checkbox class=bkDay value=2> Tue</label><label class=pill style="cursor:pointer"><input type=checkbox class=bkDay value=3> Wed</label><label class=pill style="cursor:pointer"><input type=checkbox class=bkDay value=4> Thu</label><label class=pill style="cursor:pointer"><input type=checkbox class=bkDay value=5> Fri</label><label class=pill style="cursor:pointer"><input type=checkbox class=bkDay value=6> Sat</label></span>
<input id=bkTime type=time value="02:00" onchange="bkCron()">
<input id=bkSched placeholder="0 2 * * *" style=flex:1>
<button class=ghost id=bkAddSched>⏰ Schedule</button></div>
<pre id=bkOut style="background:#0a0618;border:1px solid #4a3a7a;border-radius:12px;padding:12px;max-height:300px;overflow:auto;white-space:pre-wrap;font:12px monospace"></pre>
</template>
<template id=tpl-nvr><h2>📹 KirraNVR — Cameras <button class=ghost title='Help: how this works' onclick="openHelp('kirranvr')">❓</button></h2>
<p class=muted>Auto-discover cameras, one-click add with brand suggestions, record to your pool/share. No RTSP path hunting, no YAML. Live view + recording engine: install/open the <b>KirraNVR bundle</b> (App Store) — it opens through the gate with <b>Continue with KirraNAS</b>.</p><div class=btnrow><button onclick=\"window.open('/gate/kirranvr','_blank')\">📹 Open KirraNVR ↗ (new tab)</button><span class=muted>Continue with KirraNAS = auto-login; or KirraNVR login.</span></div>
<h3>➕ Add a camera — the easy way</h3>
<div class=btnrow><span class=card style=padding:6px>1 · Discover</span><span class=card style=padding:6px>2 · Choose camera</span><span class=card style=padding:6px>3 · Username & test</span><span class=card style=padding:6px>4 · Done 🎉</span></div>
<div class=btnrow><input id=nvrCidr placeholder="Networks e.g. 192.168.11.0/24, 192.168.22.0/24" size=42 title="One or more camera networks, comma separated. Blank = this network."><button id=nvrDiscover>🔍 Discover cameras</button><input id=nvrBrandSearch placeholder="Search brand e.g. Hikvision, Reolink, Tapo…"><span id=nvrMsg class=muted></span></div>
<div id=nvrFound></div>
<details><summary>Manual add (paste an RTSP URL)</summary>
<div class=btnrow><input id=nvrMName placeholder="Name e.g. Driveway"><input id=nvrMUrl placeholder="rtsp://192.168.1.50:554/stream1" style=flex:1>
<input id=nvrMUser placeholder=Username><input id=nvrMPass type=password placeholder=Password>
<button id=nvrMAdd>Add</button><button class=ghost id=nvrMTest>Test stream</button></div><div id=nvrMMsg class=muted></div></details>
<h3>🎞️ Playback</h3>
<div class=btnrow><label>Camera</label><select id=nvrPbCam><option value="">All cameras</option></select>
<label>Date</label><input id=nvrPbDate type=date><button class=ghost id=nvrPbRefresh>↻ Refresh</button>
<span id=nvrPbMsg class=muted></span></div>
<div class=btnrow><button id=nvrFullDay>▶ Play full day</button>
<span class=muted>Continuous play across every segment (gaps skipped). Or</span>
<label>⚡ Quick summary</label><select id=nvrSumSpeed>
<option value=60>60× — full day in ~24 min</option>
<option value=300 selected>300× — full day in ~5 min</option>
<option value=900>900× — full day in ~1½ min</option></select>
<button id=nvrMakeSummary>⚡ Make summary</button>
<a id=nvrSumDl href=# download style=display:none><button class=ghost>⬇ Export summary</button></a>
<span id=nvrSumMsg class=muted></span></div>
<div id=nvrSumBar style="height:12px;background:#241a45;border-radius:7px;overflow:hidden;display:none;margin:6px 0"><div id=nvrSumBarFill style="height:100%;width:0;background:#e8b64c;transition:width .5s"></div></div>
<div id=nvrCoverage class=muted></div>
<video id=nvrPlayer controls preload=metadata playsinline style="width:100%;max-height:52vh;background:#000;border-radius:12px"></video>
<div class=btnrow><button class=ghost id=nvrPbPrev>⏮ Previous</button><button id=nvrPbToggle>▶ / ⏸</button>
<button class=ghost id=nvrPbNext>Next ⏭</button><b id=nvrNowPlaying>Pick a recording below, click a gold bar, or ▶ Play full day.</b> <b id=nvrClock style=color:#7ee787></b></div>
<div id=nvrTimeline style="position:relative;height:40px;background:#120b26;border-radius:10px;margin:8px 0"></div>
<p class=muted>00:00 ——— 06:00 ——— 12:00 ——— 18:00 ——— 24:00 · gold bars = recordings on the chosen date (green line = where you are in the day), click to play. Quick summary = timelapse of the whole recorded day in a few minutes, exportable as MP4. Motion-only highlights arrive with AI detection (phase 2). Full live wall in the KirraNVR bundle.</p>
<div id=nvrRecs class=muted>Loading recordings…</div>
<h3>🔔 Alerts</h3><div id=nvrAlerts class=muted>No alerts yet — motion/person AI phase 2; offline alerts via webhook/email below.</div><h3>⚙️ Settings — Recording & storage</h3>
<div class=btnrow><label>Record to</label><input id=nvrStorage style=flex:1 placeholder="/srv/kirranvr">
<button class=ghost id=nvrBrowseStorage>📁 Browse</button></div>
<div class=btnrow><label>Default keep days (new cameras)</label><input id=nvrRetention type=number min=1 max=365 value=14 style=width:80px>
<button id=nvrSaveSettings>Save</button>
<button class=ghost id=nvrApplyRetention>Apply keep-days to all cameras</button>
<span class=muted>Each camera below has its own Keep days, which overrides this default. Per-camera Quality (Original / H.265 / Web 720p) is on each camera card and syncs to the KirraNVR bundle recording engine.</span></div>
<div class=btnrow><input id=nvrWebhook placeholder="Alert webhook URL (optional)" style=flex:1>
<input id=nvrEmail placeholder="Alert email (optional)" style=flex:1></div>
<p class=muted>Motion/person/vehicle AI detection: phase 2 (local). Only record cameras you own; camera VLAN with no internet recommended.</p>
<div id=nvrCams class=muted>Loading cameras…</div>
</template>
<template id=tpl-vault><h2>🔐 KirraVault <button class=ghost title='Help: how this works' onclick="openHelp('vault')">❓</button></h2>
<p class=muted>Your KeePass vault (KDBX, KeePassXC compatible), behind your KirraNAS login + 2FA/passkey. Master password is never stored. Vault file lives in your home folder, so desktop/mobile KeePass apps can open the same file.</p>
<div class=btnrow><input id=vaultPw type=password placeholder="Vault master password" style=flex:1>
<button onclick="vaultAct('create')">Create vault</button>
<button class=ghost onclick="vaultAct('list')">Unlock / list entries</button></div>
<h3>Add entry</h3>
<div class=btnrow><input id=vTitle placeholder="Title e.g. Email"><input id=vUser placeholder="Username">
<input id=vPass type=password placeholder="Password"><input id=vUrl placeholder="URL">
<button onclick="vaultAdd()">➕ Save entry</button></div>
<pre id=vaultOut style="background:#0a0618;border:1px solid #4a3a7a;border-radius:12px;padding:12px;max-height:300px;overflow:auto;white-space:pre-wrap"></pre>
</template>
<template id=tpl-tasks><h2>Tasks & Cron Jobs <button class=ghost title='Help: how this works' onclick="openHelp('scheduler')">❓</button></h2>
<table><tr><th>Schedule</th><th>Command</th><th></th></tr><tbody id=cronList></tbody></table>
<h3>Add scheduled task</h3><form class=inline id=cronForm>
<input name=schedule placeholder="0 3 * * *" required><input name=command placeholder="/opt/kirranas/backup.sh" required style="min-width:280px">
<button>Add cron job</button></form>
<h3>Run script/command now</h3><form class=inline id=runForm>
<input name=command placeholder="command to run" required style="min-width:320px"><button>Run</button></form>
<pre id=taskOut class=muted></pre></template>
<template id=tpl-logs><h2>Log Management <button class=ghost title='Help: how this works' onclick="openHelp('logs-audit')">❓</button></h2>
<form class=inline id=logForm><input name=unit placeholder="Service (optional, e.g. smbd)">
<input name=search placeholder="Search text"><input name=lines value=200 style="width:80px">
<button>View logs</button></form>
<pre id=logOut style="background:#0a0618;border:1px solid #4a3a7a;border-radius:12px;padding:12px;height:420px;overflow:auto;white-space:pre-wrap;font:12px monospace"></pre></template>
<template id=tpl-docker>__NASONLY_NOTE__<h2>Docker Manager <button class=ghost title='Help: how this works' onclick="openHelp('docker')">❓</button></h2><div id=dockerInfo>Loading…</div><pre id=dockerOut style="background:#0a0618;border:1px solid #4a3a7a;border-radius:12px;padding:12px;max-height:360px;overflow:auto;white-space:pre-wrap;font:12px monospace"></pre></template>
<template id=tpl-useredit><p class=muted>Loading…</p></template>
<template id=tpl-shares><h2>Shares <button class=ghost title='Help: how this works' onclick="openHelp('shares')">❓</button></h2>__SHARES__
<form class=inline id=shareForm><input name=name placeholder="Share name" required><input name=path id=sharePath placeholder="/srv/photos" required><button type=button class=ghost onclick="pickFolder(document.getElementById('sharePath').value||'/srv',p=>document.getElementById('sharePath').value=p)">📁 Browse</button>
<select name=protocol><option value=smb>SMB</option><option value=nfs>NFS</option></select>
<label><input type=checkbox name=readonly> read-only</label><button>Add share</button></form>
<p class=muted>Click <b>🔐 Edit permissions</b> on any share to set per-user/group read/write/deny, guest access and NFS clients. Saving writes Samba/NFS config, reloads both, and mirrors permissions into folder ACLs.</p></template>


<template id=tpl-directory>
<h2>🏢 Directory &amp; Domain — Active Directory <button class=ghost title='Help: how this works' onclick="openHelp('directory')">❓</button></h2>
<p class=muted>KirraNAS as your Active Directory domain controller (Samba AD DC — DNS, Kerberos, LDAP, Group Policy), managed here in the web portal. Windows PCs domain-join and log on with domain accounts; RSAT also works if you want it.</p>
<div id=dirStatus>Loading…</div>
<div id=dirSetup>
<h3>Set up Active Directory (one-time wizard)</h3>
<p class=muted>⚠️ Choose carefully: domain/realm and hostname <b>cannot be renamed later</b>. Use a subdomain you control (e.g. <code>ad.example.com</code>, not <code>.local</code>), a static/reserved IP, and point client DNS to this NAS. Provisioning replaces the standalone file-server role on this host (existing smb.conf is backed up; local SMB users/shares do not become AD objects automatically). Recommended for larger sites: run the DC on its own VM/host and join this NAS as a member file server.</p>
<form class=inline id=dirProvisionForm>
<input name=domain placeholder="Domain e.g. ad.example.com" required>
<input name=netbios placeholder="NetBIOS e.g. KIRRA" required maxlength=15>
<input name=forwarder placeholder="DNS forwarder" value="1.1.1.1">
<input name=password type=password placeholder="Administrator password (12+)" required>
<input name=confirm placeholder="Type domain to confirm" required>
<button>Provision domain</button></form>
</div>
<div id=dirManage>
<h3>Domain users</h3><div id=dirUsers class=muted></div>
<form class=inline id=dirUserForm><input name=name placeholder="Username" required>
<input name=given placeholder="First name"><input name=surname placeholder="Surname">
<input name=mail placeholder="Email"><input name=password type=password placeholder="Password" required>
<button>Create AD user</button></form>
<form class=inline id=dirUserActionForm><input name=name placeholder="Username" required>
<select name=action><option value=user-enable>Enable</option><option value=user-disable>Disable</option>
<option value=user-password>Reset password</option><option value=user-delete>Delete</option></select>
<input name=password type=password placeholder="New password (reset only)">
<input name=confirm placeholder="Type username (delete only)"><button>Apply</button></form>
<h3>Groups &amp; OUs</h3><div id=dirGroups class=muted></div><div id=dirOus class=muted></div>
<form class=inline id=dirGroupForm><input name=name placeholder="Group name" required><button>Create group</button></form>
<form class=inline id=dirMemberForm><input name=name placeholder="Group" required><input name=member placeholder="Username" required>
<select name=action><option value=group-add>Add member</option><option value=group-remove>Remove member</option></select><button>Apply</button></form>
<form class=inline id=dirOuForm><input name=name placeholder="OU name e.g. Family" required><button>Create OU</button></form>
<h3>Computers</h3><div id=dirComputers class=muted></div>
<h3>Password policy</h3><pre id=dirPolicy class=muted></pre>
<form class=inline id=dirPolicyForm><input name=min_length placeholder="Min length" size=10>
<input name=history placeholder="History" size=8><input name=max_age placeholder="Max age days" size=11>
<input name=lockout_threshold placeholder="Lockout after" size=12>
<select name=complexity><option value="">Complexity…</option><option>on</option><option>off</option></select>
<button>Set policy</button></form>
<h3>DNS records</h3><pre id=dirDns class=muted></pre>
<form class=inline id=dirDnsForm><input name=record placeholder="Name e.g. printer" required>
<select name=type><option>A</option><option>AAAA</option><option>CNAME</option><option>PTR</option><option>MX</option><option>TXT</option></select>
<input name=data placeholder="Data e.g. 192.168.1.60" required>
<select name=action><option value=dns-add>Add</option><option value=dns-delete>Delete</option></select><button>Apply</button></form>
<h3>Join a computer</h3>
<p class=muted id=dirJoin></p>
</div>
<div id=dirMsg></div>
</template>

<template id=tpl-users>
<h2>Users <button class=ghost title='Help: how this works' onclick="openHelp('users')">❓</button></h2>
<p class=muted>Host system users are picked up automatically — the same accounts log in to KirraNAS, SMB and SSH. Portal-only users are marked.</p>
<table><tr><th>Name</th><th>UID</th><th>Role</th><th>Groups</th><th>Shell</th><th>Source</th><th>Actions</th></tr>
<tbody id=userList></tbody></table>
<h3>Create user</h3>
<form class=inline id=userForm>
<input name=name placeholder="Username" required>
<input name=password type=password placeholder="Password, 8+ chars (also SMB)" required minlength=8>
<select name=role><option>user</option><option>admin</option></select>
<button>Create host user</button></form>
<h3>ACL setup</h3>
<p class=muted>Fine-grained folder permissions (POSIX ACLs) beyond owner/group/other.</p>
<form class=inline id=aclForm>
<input name=path id=sharePath placeholder="/srv/photos" required><button type=button class=ghost onclick="pickFolder(document.getElementById('sharePath').value||'/srv',p=>document.getElementById('sharePath').value=p)">📁 Browse</button>
<input name=who placeholder="u:rasel or g:family" required>
<select name=perms><option>rwx</option><option>r-x</option><option>rw-</option><option>---</option></select>
<label><input type=checkbox name=recursive value=1> recursive</label>
<label><input type=checkbox name=default value=1> default (new files)</label>
<button>Set ACL</button>
<button type=button class=ghost id=aclView>View ACL</button>
<button type=button class=ghost id=aclRemove>Remove entry</button></form>
<pre id=aclOut class=muted></pre>
<div id=userMsg></div>
</template>

<template id=tpl-store>__NASONLY_NOTE__<h2>Default — Kirra apps <button class=ghost title='Help: how this works' onclick="openHelp('app-store')">❓</button></h2>
<p class=muted>Only Kirra apps are in the Default section. <b>KirraCloud</b>, <b>KirraOffice</b> (document editing, included with KirraCloud — office documents open from File Manager) and <b>KirraPhotos</b> are installed by default on 64-bit systems, once, in the background with progress in the task bar. The other Kirra apps — KirraPlay Suite, KirraNVR, PikiStudio, KirraEncode, KirraBackup, KirraWatch — install from their cards when you choose; nothing else is installed for you.</p>
<p><button onclick="installDefaultApps()">Install default apps (KirraCloud, KirraOffice, KirraPhotos)</button></p>
<p class=muted>🔐 <b>Single sign-on:</b> your KirraNAS/OS login works across the Kirra apps (KirraCloud and other OIDC-capable bundles) — one account, no per-app passwords.</p>
<p class=muted>KirraCloud login: use <b>KirraNAS SSO</b> with your KirraNAS/OS account (HTTPS, accept the self-signed certificate once).
Fallback Nextcloud admin: username <b>admin</b>; its generated password is stored on the server in
<code>/opt/kirranas/config.json</code> under <code>nextcloud.admin_password</code> (root only), or reset it with
<code>docker exec -u www-data nextcloud-onlyoffice-nextcloud-1 php occ user:resetpassword admin</code>.</p>
<div class=appgrid>__DEFAULT_BUNDLES__</div>
<div class=appgrid id=kirraAppGrid>__KIRRA_APPS__</div>
<h2>Other apps</h2>
<p class=muted>Normal apps — upstream, credited, never forked/rebranded, prewired with KirraNAS sign-in where they support it. None of these is a default and none is installed unless you choose it. Alternatives to Kirra apps (PhotoPrism for photos, Jellyfin for media, Immich) live here.</p>
<p class=muted>Default logins — <b>PhotoPrism (alternative photos):</b> admin / kirraphotos (change in PhotoPrism Settings → Account).
<b>Jellyfin (alternative media):</b> first-run wizard creates your admin.</p>
<h3>Zero-config bundles</h3><div class=appgrid>__OTHER_BUNDLES__</div>
<h3>All other apps</h3><p><input id=appSearch placeholder="Search apps…" oninput=filterApps()>
<select id=appCat onchange=filterApps()><option value="">All categories</option>__CATS__</select></p>
<div class=appgrid id=appGrid>__APPS__</div>
<h2>Custom Docker App</h2>
<p class=muted>Install any Docker image the KirraNAS way, in its own window: form or YAML.</p>
<p><button onclick="openCustomDocker()">➕ Custom Docker App</button></p>
<form class=inline id=customAppForm>
<input name=name placeholder="App name e.g. My App" required>
<input name=image placeholder="Image e.g. nginx:latest" required>
<input name=port placeholder="Web port e.g. 8085" required>
<input name=container_port placeholder="Container port (default = web port)">
<input name=description placeholder="Description (optional)">
<textarea name=volumes placeholder="Volumes, one per line: /srv/tank/myapp:/data" rows=2></textarea>
<textarea name=env placeholder="Environment, one per line: KEY=value" rows=2></textarea>
<button>Create &amp; install custom app</button></form>
<p class=muted>Docker is the default install method; LXC is an advanced option; Kirra apps are built in. Open loads the app in a window; if an app blocks embedding, use ↗ in the window title bar.</p></template>

<template id=tpl-system><h2>System Tools <button class=ghost title='Help: how this works' onclick="openHelp('panels')">❓</button></h2>__NASONLY_NOTE____SYSTEM_PANELS__</template>

<template id=tpl-settings><h2>Settings <button class=ghost title='Help: how this works' onclick="openHelp('settings-updates')">❓</button></h2>
<form id=settingsForm>
<p><label>KirraNAS portal port (default 8768 — changing restarts the portal, reconnect at the new port)<br><input name=kirranas_port type=number min=1024 max=65535 value="8768"></label></p>
<p class=muted>{host} is replaced with this NAS address automatically.</p>
<button>Save settings</button></form>

<h3>🔐 SSH access</h3>
<p class=muted>SSH gives a full terminal on this NAS — <b>admin only</b>. Keep it off unless you need it, use it on LAN/Tailscale only, and never port-forward it. Turning it off does not affect the portal, shares or apps.</p>
<div id=sshBox><p class=muted>Loading SSH status…</p></div>
<p><button type=button onclick="sshAct('enable')">Turn SSH on</button>
<button type=button onclick="sshAct('disable')">Turn SSH off</button>
<button type=button onclick="sshLoad()">Refresh</button></p>
<p><label>Root login over SSH<br><select id=sshRoot>
<option value="prohibit-password">Key only for root (recommended)</option>
<option value="no">No root login at all</option>
<option value="yes">Allow root password login (not recommended)</option></select></label></p>
<p><label>Password login for users<br><select id=sshPw>
<option value="yes">Passwords allowed</option>
<option value="no">Key only — no passwords (test your key first!)</option></select></label></p>
<p><button type=button onclick="sshHarden()">Apply SSH hardening</button></p>
<div id=sshMsg></div>

<h3>🖨️ Printers</h3>
<p class=muted>Discover network printers on your LAN and add them driverless (IPP Everywhere / AirPrint — no vendor drivers). Then print from <b>File Browser</b> (⋯ menu or select files → 🖨️ Print), or in <b>KirraCloud/Nextcloud</b> copy a file into the <b>🖨️ KirraPrint</b> folder — it prints to the default printer and moves to Printed. Adding/removing printers is <b>admin only</b>; everyone can print. Printer on another subnet/VLAN? Discovery cannot see it — add it by IP address.</p>
<div id=printerBox><p class=muted>Loading printers…</p></div>
<p><button type=button onclick="printerDiscover()">🔍 Discover printers</button>
<button type=button onclick="printerLoad()">Refresh</button></p>
<div id=printerFound></div>
<p><label>Add by address <input id=printerHost size=28 placeholder="Printer IP or hostname e.g. 192.168.11.50"></label>
<label>Name <input id=printerName size=20 placeholder="e.g. Office"></label>
<button type=button onclick="printerAddManual()">Add printer</button></p>
<div id=printerMsg></div>

<h3>🌐 Remote Access wizard</h3>
<p class=muted>Reach this NAS safely from anywhere — for every user once an admin sets it up. Recommended order: <b>1 Tailscale</b> (private, no open ports) → <b>2 Cloudflare Tunnel</b> (your own hostname) → <b>3 Real SSL</b>. Port forwarding is last resort.</p>
<p class=muted>📖 <a href="https://github.com/KirraSyncAU/KirraNAS/blob/main/docs/REMOTE-ACCESS.md" target=_blank style="color:#e8b64c">Remote Access user guide ↗</a> — step-by-step for Tailscale, Cloudflare Tunnel, real SSL, DDNS warning and troubleshooting. Status below is visible to all signed-in users; install/connect/certificate changes are <b>admin only</b>.</p>
<div id=raBox><p class=muted>Loading status…</p></div>
<h4>Step 1 — Tailscale (recommended)</h4>
<p class=muted>Install, then Connect and approve this NAS in your Tailscale account. Then open the portal via its MagicDNS name or 100.x address from anywhere — no router changes.</p>
<p><button type=button class=ra-admin onclick="raAct('tailscale-install')">Install Tailscale</button>
<button type=button class=ra-admin onclick="raAct('tailscale-up')">Connect / sign in</button>
<button type=button onclick="raLoad()">Refresh status</button></p>
<h4>Step 2 — Cloudflare Tunnel (your domain, no port forwarding)</h4>
<p class=muted>In Cloudflare Zero Trust → Networks → Tunnels: create tunnel, copy token, paste here. Then map hostname → <code>https://localhost:8768</code> (No-TLS-Verify while self-signed). Add Cloudflare Access policy for extra protection.</p>
<p><label>Hostname<br><input class=ra-admin id=raCfHost size=36 placeholder="nas.example.com"></label></p>
<p><label>Tunnel token (stored securely, never shown)<br><input class=ra-admin id=raCfToken type=password size=44 autocomplete=off></label></p>
<p><button type=button class=ra-admin onclick="raCloudflare()">Save token</button>
<button type=button class=ra-admin onclick="raAct('cloudflare-install')">Install connector service</button></p>
<h4>Step 3 — SSL certificate</h4>
<p class=muted><b>Self-signed (KirraNAS CA):</b> one click issues or renews it for the current IP, hostname and saved domain — same CA, so devices that trusted it stay trusted. Portal restarts; accept the browser warning once if shown. A real certificate below is never overwritten by this button.</p>
<p><button type=button class=ra-admin onclick="raRenew()">🔐 Issue / renew self-signed SSL (one click)</button></p>
<h4>FreeSSL certificate (optional)</h4>
<p class=muted>Want a real certificate without the browser warning, free? Use <b>FreeSSL</b> (optional — e.g. Spaceship FreeSSL or another free provider): <b>1</b> enter your domain above, <b>2</b> generate a CSR here (private key stays on this NAS, never shown), <b>3</b> paste the CSR into FreeSSL and complete their domain check, <b>4</b> paste the issued certificate below and install. Free certs usually last ~90 days — repeat to renew. Self-signed above keeps working if you skip this.</p>
<p><button type=button class=ra-admin onclick="raCsr()">📜 Generate CSR for FreeSSL</button></p>
<p><label>CSR (copy into FreeSSL)<br><textarea id=raCsrOut rows=4 cols=52 readonly placeholder="Generated CSR appears here"></textarea></label></p>
<p><label>Issued FreeSSL certificate (PEM)<br><textarea class=ra-admin id=raFreeCert rows=4 cols=52></textarea></label></p>
<p><button type=button class=ra-admin onclick="raFreeSsl()">✅ Install FreeSSL certificate</button></p>
<h4>Real SSL certificate (optional, paste your own)</h4>
<p class=muted><b>Let's Encrypt DNS-01</b> (works without open ports): install certbot + your DNS plugin, run <code>certbot certonly --dns-&lt;provider&gt; -d nas.example.com</code>, then paste fullchain + privkey below. Or paste a certificate from your domain provider. Pair is validated before install; portal restarts.</p>
<p><label>Domain<br><input class=ra-admin id=raDomain size=36 placeholder="nas.example.com"></label>
<button type=button class=ra-admin onclick="raDomain()">Save domain / update SSO issuer</button></p>
<p><label>Certificate (fullchain PEM)<br><textarea class=ra-admin id=raCert rows=4 cols=52></textarea></label></p>
<p><label>Private key (PEM)<br><textarea class=ra-admin id=raKey rows=4 cols=52></textarea></label></p>
<p><button type=button class=ra-admin onclick="raByo()">Validate + install certificate</button></p>
<h4>Step 4 — DDNS + port forwarding (last resort ⚠️)</h4>
<p class=muted>Forwarding exposes the portal to the whole internet. If you must: DDNS hostname → router forward <b>only</b> the portal port, real SSL above, 2FA/passkeys on for every admin, strong unique passwords, automatic updates on, and check the Audit Log weekly. Tailscale/Cloudflare above avoid all of this.</p>
<p><button type=button class=ra-admin onclick="raAct('refresh-hosts')">Refresh hosts / LAN address</button></p>
<pre id=raOut></pre>
<h3>About KirraNAS OS</h3>
<p class=muted>Open source · No limitations · No subscription · Essential Eight aligned security</p>
<p>Version <b>0.3.0</b> · Docker __DOCKER__ · LAN-only, do not port-forward</p>
<p>🌐 GitHub: <a href="https://github.com/KirraSyncAU/KirraNAS" target=_blank style="color:#e8b64c">github.com/KirraSyncAU/KirraNAS</a><br>
📦 Releases: <a href="https://github.com/KirraSyncAU/KirraNAS/releases" target=_blank style="color:#e8b64c">github.com/KirraSyncAU/KirraNAS/releases</a><br>
🏢 KirraSyncAU: <a href="https://github.com/KirraSyncAU" target=_blank style="color:#e8b64c">github.com/KirraSyncAU</a></p>
<p class=muted>KirraNAS OS is a KirraSyncAU product, conceived and led by Rasel Mahmud (Founder — concept, vision, project direction) and developed by the KirraSyncAU engineering team (Ashi and Arizrah, AI development assistants). Upstream apps credited in the App Store; Kirra bundles prewire, never fork.</p></template>

<template id=tpl-profile><h2>My Profile <button class=ghost title='Help: how this works' onclick="openHelp('security')">❓</button></h2>
<p class=muted>Signed in as <b>__USER__</b> · session via secure cookie · __HOST__</p>
<form id=profileForm>
<p><label>Display name<br><input name=display_name size=36 value="__DISPLAY__" placeholder="Your name"></label></p>
<p><label>Email<br><input name=email type=email size=36 value="__EMAIL__" placeholder="you@example.com"></label></p>
<p><label>Theme accent<br><select name=accent>__ACCENT_OPTS__</select></label></p>
<button>Save profile</button></form>
<h3>Change password</h3>
<form id=passwordForm>
<p><label>Current password<br><input name=current type=password required></label></p>
<p><label>New password (min 8)<br><input name=new type=password required></label></p>
<button>Change password</button></form>
<h3>Two-factor authentication (2FA)</h3>
<p class=muted>Authenticator-app codes (TOTP) for KirraNAS login — Essential Eight MFA. SSO apps inherit this protection.</p>
<div id=totpBox><button type=button onclick="totpSetup()">Set up 2FA</button>
<p><input id=totpCode inputmode=numeric placeholder="6-digit code">
<button type=button onclick="totpEnable()">Enable with code</button>
<button type=button onclick="totpDisable()">Disable</button></p>
<pre id=totpOut></pre></div>
<h3>Passkey</h3>
<p class=muted>Sign in with fingerprint, face or device PIN — no password typing. Works over HTTPS on this NAS address.</p>
<button type=button onclick="passkeyRegister()">Register passkey</button></template>

<template id=tpl-audit><h2>Audit Log</h2><pre>__AUDIT__</pre></template>
<template id=tpl-help>__HELP__</template>

<script>
let zTop=300, winSeq=0; const wins={};
const q=s=>document.querySelector(s);

function pwEyes(root){(root||document).querySelectorAll('input[type=password]:not([data-eye])').forEach(i=>{
 i.dataset.eye=1;const w=document.createElement('span');
 w.style.cssText='position:relative;display:inline-flex;flex:'+(i.style.flex||'0 1 auto');
 i.parentNode.insertBefore(w,i);w.appendChild(i);i.style.paddingRight='38px';i.style.width='100%';
 const b=document.createElement('button');b.type='button';b.textContent='👁';b.title='Show/hide password';
 b.setAttribute('aria-label','Show/hide password');
 b.style.cssText='position:absolute;right:4px;top:50%;transform:translateY(-50%);margin:0;padding:2px 6px;background:transparent;border:0;cursor:pointer;font-size:15px';
 b.onclick=()=>{i.type=i.type=='password'?'text':'password';b.textContent=i.type=='password'?'👁':'🙈';i.focus();};
 w.appendChild(b);});}
new MutationObserver(()=>pwEyes()).observe(document.body,{childList:true,subtree:true});
document.addEventListener('DOMContentLoaded',()=>pwEyes());pwEyes();

function b64uToBuf(s){s=s.replace(/-/g,'+').replace(/_/g,'/');while(s.length%4)s+='=';const b=atob(s);const u=new Uint8Array(b.length);for(let i=0;i<b.length;i++)u[i]=b.charCodeAt(i);return u.buffer;}
function bufToB64u(buf){const u=new Uint8Array(buf);let b='';u.forEach(c=>b+=String.fromCharCode(c));return btoa(b).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');}

async function raLoad(){const b=document.getElementById('raBox');if(!b)return;
 const s=await(await fetch('/api/remote-access')).json();
 const t=s.tailscale,c=s.cloudflare,cert=s.cert;
 b.innerHTML='<p>Portal: <b>'+escHtml(s.portal_url)+'</b> · SSO issuer: <code>'+escHtml(s.sso_issuer)+'</code></p>'
 +'<p>Tailscale: '+(t.installed?(t.connected?'🟢 connected '+(t.magicdns||t.ip):'🟡 installed, not connected'):'🔴 not installed')
 +(t.auth_url?' · <a href="'+escHtml(t.auth_url)+'" target=_blank>Approve sign-in ↗</a>':'')+'</p>'
 +'<p>Cloudflare Tunnel: '+(c.service_active?'🟢 running':c.installed?'🟡 installed':'🔴 not installed')
 +(c.token_saved?' · token saved':'')+(c.hostname?' · '+escHtml(c.hostname):'')+'</p>'
 +'<p>Certificate: '+(cert.present?(cert.self_signed?'🟡 self-signed (KirraNAS CA)':'🟢 real certificate')+' · expires '+escHtml(cert.expires||'?')+(cert.days_left!=null?' ('+cert.days_left+' days left)':'')+(cert.days_left!=null&&cert.days_left<30?' ⚠️ renew soon — one click below':'')+(cert.covers_ip===false?' ⚠️ does not cover current IP — renew below':''):'🔴 none — issue one below')+'</p>'
 +'<p class=muted>'+s.guidance.map(escHtml).join('<br>')+'</p>'
 +(s.can_manage?'':'<p>🔒 You are signed in as a normal user: status and guide are yours to read; an admin makes Remote Access changes.</p>');
 if(!s.can_manage)document.querySelectorAll('.ra-admin').forEach(el=>{el.disabled=true;el.title='Admin only';});}
async function raAct(action){const o=document.getElementById('raOut');o.textContent='Working…';
 const r=await post('/api/remote-access',{action});o.textContent=r.message||r.error||'Done';
 if(r.auth_url)o.innerHTML+=' <a href="'+escHtml(r.auth_url)+'" target=_blank>Approve sign-in ↗</a>';raLoad();}
async function raCloudflare(){const o=document.getElementById('raOut');
 const r=await post('/api/remote-access',{action:'cloudflare-token',token:document.getElementById('raCfToken').value,hostname:document.getElementById('raCfHost').value});
 document.getElementById('raCfToken').value='';o.textContent=r.message||r.error||'Done';raLoad();}
async function raDomain(){const o=document.getElementById('raOut');
 const r=await post('/api/remote-access',{action:'domain',domain:document.getElementById('raDomain').value});
 o.textContent=r.message||r.error||'Done';raLoad();}
async function raRenew(){if(!await kirraConfirm('Issue / renew self-signed SSL?','A new self-signed certificate (same KirraNAS CA) is issued for the current IP, hostname and saved domain. Portal restarts — reconnect in a few seconds and accept the browser warning once if shown.','Issue / renew',false,'🔐'))return;raAct('renew-selfsigned');}
async function raCsr(){const o=document.getElementById('raOut');o.textContent='Generating CSR…';
 const r=await post('/api/remote-access',{action:'csr-generate',domain:document.getElementById('raDomain').value});
 if(r.csr)document.getElementById('raCsrOut').value=r.csr;
 o.textContent=r.message||r.error||'Done';}
async function raFreeSsl(){const o=document.getElementById('raOut');o.textContent='Validating…';
 const r=await post('/api/remote-access',{action:'freessl-install',cert:document.getElementById('raFreeCert').value,domain:document.getElementById('raDomain').value});
 o.textContent=r.message||r.error||'Done';raLoad();}
async function raByo(){const o=document.getElementById('raOut');o.textContent='Validating…';
 const r=await post('/api/remote-access',{action:'byo-cert',cert:document.getElementById('raCert').value,key:document.getElementById('raKey').value,domain:document.getElementById('raDomain').value});
 o.textContent=r.message||r.error||'Done';raLoad();}
async function passkeyRegister(){try{
 const o=await post('/api/passkey/register-options',{});
 o.challenge=b64uToBuf(o.challenge);o.user.id=b64uToBuf(o.user.id);
 const cred=await navigator.credentials.create({publicKey:o});
 const payload={id:cred.id,clientDataJSON:bufToB64u(cred.response.clientDataJSON),
  attestationObject:bufToB64u(cred.response.attestationObject)};
 const r=await post('/api/passkey/register-verify',{payload:JSON.stringify(payload)});
 toast(r.message||r.error,!r.ok);}catch(e){toast('Passkey: '+e.message,true);}}
function shareWizard(type){
 const box=document.getElementById('shareWiz');
 const fields={smb:'<input id=swHost placeholder="Server IP e.g. 192.168.11.3"><input id=swUser placeholder="Username"><input id=swPass type=password placeholder="Password">',
  nfs:'<input id=swHost placeholder="Server IP"><input id=swPath placeholder="Export path e.g. /volume1/data">',
  sftp:'<input id=swHost placeholder="Server IP/host"><input id=swUser placeholder="Username"><input id=swPass type=password placeholder="Password">',
  webdav:'<input id=swHost placeholder="URL https://…"><input id=swUser placeholder="Username"><input id=swPass type=password placeholder="Password">'}[type];
 box.innerHTML='<div class=appcard><h3>'+type.toUpperCase()+' connection</h3>'
  +'<div class=btnrow>'+fields+'</div>'
  +'<div class=btnrow><button onclick="shareTest(\''+type+'\')">1️⃣ Test connection</button></div>'
  +'<div id=swShares></div></div>';}
async function shareTest(type){
 const box=document.getElementById('swShares');
 const host=(q('#swHost')||{}).value||'';
 if(!host.trim()){box.innerHTML='<p>⚠️ Enter the server IP/hostname first.</p>';return;}
 box.innerHTML='<p>⏳ Testing connection to '+host+' … listing shares, please wait.</p>';
 try{
  const data={action:'test',type:type,host:host,
   username:(q('#swUser')||{}).value||'',password:(q('#swPass')||{}).value||'',
   path:(q('#swPath')||{}).value||''};
  const r=await post('/api/shares/connect',data);
  if(!r.ok){box.innerHTML='<p>❌ '+(r.error||'Connection failed')+'</p><p class=muted>Check IP, username and password, and that SMB/NFS is enabled on that server.</p>';return;}
  const shares=r.shares||[];
  if(!shares.length){box.innerHTML='<p>⚠️ Connected, but no shares were listed for this user.</p>';return;}
  box.innerHTML='<div class=appcard><h3>✅ Connected to '+host+' — '+shares.length+' share(s) available</h3>'
   +'<p class=muted>Pick a share to mount under /mnt (survives reboot, visible in File Manager and backup jobs):</p>'
   +shares.map(sh=>'<div class=btnrow><span style=flex:1>📁 '+sh+'</span><button onclick="shareMount(\''+type+'\',\''+sh.replace(/'/g,"")+'\')">2️⃣ Connect / Mount</button></div>').join('')
   +'</div>';
 }catch(e){box.innerHTML='<p>❌ Test failed: '+e.message+'</p>';}}
async function shareMount(type,share){
 const box=document.getElementById('swShares');
 box.innerHTML='<p>⏳ Mounting '+share+' …</p>';
 try{
  const r=await post('/api/shares/connect',{action:'mount',type:type,share:share,
   host:q('#swHost').value,username:(q('#swUser')||{}).value||'',
   password:(q('#swPass')||{}).value||''});
  box.innerHTML='<p>'+(r.ok?'✅ ':'❌ ')+(r.message||r.error||'Done')+'</p>'
   +(r.ok?'<p class=muted>Open File Manager → /mnt to browse it, or use it as a KirraBackup source/destination.</p>':'');
 }catch(e){box.innerHTML='<p>❌ Mount failed: '+e.message+'</p>';}}
function bkCron(){const f=q('#bkFreq').value,t=(q('#bkTime').value||'02:00').split(':');
 const days=[...document.querySelectorAll('.bkDay:checked')].map(x=>x.value).join(',')||'*';
 let c='0 2 * * *';
 if(f=='daily')c=`${+t[1]} ${+t[0]} * * *`;
 if(f=='weekly')c=`${+t[1]} ${+t[0]} * * ${days}`;
 if(f=='monthly')c=`${+t[1]} ${+t[0]} 1 * *`;
 if(f=='hourly')c=`${+t[1]} * * * *`;
 if(f!='custom')q('#bkSched').value=c;}
async function vaultAct(action){const r=await post('/api/vault',{action:action,password:q('#vaultPw').value});
 document.getElementById('vaultOut').textContent=r.entries?r.entries.join('\n'):(r.message||r.error||'');}
async function vaultAdd(){const r=await post('/api/vault',{action:'add',password:q('#vaultPw').value,
 title:q('#vTitle').value,entry_user:q('#vUser').value,entry_password:q('#vPass').value,url:q('#vUrl').value});
 document.getElementById('vaultOut').textContent=r.message||r.error||'';}
async function totpSetup(){const r=await post('/api/2fa',{action:'setup'});
 document.getElementById('totpOut').textContent=r.ok?('Secret: '+r.secret+'\n'+r.otpauth+'\n'+r.message):r.error;}
async function totpEnable(){const r=await post('/api/2fa',{action:'enable',code:document.getElementById('totpCode').value});
 document.getElementById('totpOut').textContent=r.message||r.error;}
async function totpDisable(){const r=await post('/api/2fa',{action:'disable',code:document.getElementById('totpCode').value});
 document.getElementById('totpOut').textContent=r.message||r.error;}
function setMenu(mode){document.body.classList.remove('menu-min','menu-max','menu-hidden');
document.body.classList.add('menu-'+mode);try{localStorage.setItem('kirraMenu',mode);}catch(e){}}
function toggleDockGroup(h){const g=h.parentNode;g.classList.toggle('collapsed');h.querySelector('.chev').textContent=g.classList.contains('collapsed')?'▸':'▾';try{const c=[...document.querySelectorAll('.dockgroup.collapsed')].map(x=>x.dataset.group);localStorage.setItem('kirraDockCollapsed',JSON.stringify(c));}catch(e){}}
try{(JSON.parse(localStorage.getItem('kirraDockCollapsed')||'[]')).forEach(n=>{const g=document.querySelector('.dockgroup[data-group="'+n+'"]');if(g){g.classList.add('collapsed');const ch=g.querySelector('.chev');if(ch)ch.textContent='▸';}});}catch(e){}
function toggleMenu(){setMenu(document.body.classList.contains('menu-hidden')?'max':'hidden');}
try{setMenu(localStorage.getItem('kirraMenu')||'min');}catch(e){setMenu('min');}
function tick(){const d=new Date();document.getElementById('clock').textContent=d.toLocaleDateString(undefined,{weekday:'short',day:'numeric',month:'short'})+' · '+d.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});}
tick();setInterval(tick,10000);
function esc(t){const d=document.createElement('div');d.textContent=t??'';return d.innerHTML.replace(/"/g,'&quot;').replace(/'/g,'&#39;');}
function jobShell(title,logText){const win=makeWin('app-action','⏳ '+title,580,540);focusWin('app-action');
 win.querySelector('.titlebar b').textContent='⏳ '+title;win.dataset.title=title;
 const body=win.querySelector('.winbody');body.classList.remove('iframewrap');body.style.padding='';
 body.innerHTML='<h3>'+esc(title)+'…</h3><div class=bar style="height:18px"><div id=aaBar style="width:5%;height:100%"></div></div>'
 +'<p class=muted id=aaStage>Contacting KirraNAS… 5%</p><div id=aaContainers></div>'
 +'<pre id=aaLog style="max-height:220px;overflow:auto;white-space:pre-wrap;font-size:12px">'+esc(logText)+'</pre><div id=aaMsg></div>';
 body.scrollTop=0;return {win,body};}
function toast(msg,sticky){const t=document.getElementById('toast');
 t.innerHTML='';const span=document.createElement('span');span.textContent=msg;t.appendChild(span);
 const x=document.createElement('button');x.textContent='✕';x.style.cssText='float:right;background:none;border:none;color:#fff;cursor:pointer;font-size:16px';
 x.onclick=()=>t.style.display='none';t.appendChild(x);
 t.style.display='block';clearTimeout(t._h);
 if(!sticky)t._h=setTimeout(()=>t.style.display='none',9000);}
async function post(url,data){const r=await fetch(url,{method:'POST',headers:{'X-KirraNAS':'1','Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams(data)});
const j=await r.json();toast(j.message||j.error||JSON.stringify(j),!j.ok);return j;}
function focusWin(id){const w=wins[id];if(!w)return;w.style.zIndex=++zTop;w.style.display='flex';
document.querySelectorAll('.task').forEach(t=>t.classList.toggle('active',t.dataset.win===id));
document.querySelectorAll('.dockbtn').forEach(t=>t.classList.toggle('active',t.dataset.win===id));}
function renderTasks(){const box=document.getElementById('tasks');box.innerHTML='';
Object.entries(wins).forEach(([id,w])=>{const b=document.createElement('button');b.className='task';b.dataset.win=id;
b.textContent=w.dataset.title;b.onclick=()=>{if(w.style.display==='none')focusWin(id);else w.style.display='none';};box.appendChild(b);});}
function makeWin(id,title,w=860,h=600){if(wins[id]){focusWin(id);return wins[id];}
const win=document.createElement('section');win.className='win';win.dataset.title=title;
const off=(winSeq++%6)*34,mob=innerWidth<760;win.style.cssText=`left:${mob?6:120+off}px;top:${mob?52:66+off}px;width:${Math.min(w,innerWidth-(mob?12:110))}px;height:${Math.min(h,innerHeight-(mob?112:120))}px;z-index:${++zTop}`;
win.innerHTML=`<div class=titlebar><b></b><button class=winbtn title=Minimize>—</button><button class=winbtn title=Maximize>▢</button><button class="winbtn close" title=Close>✕</button></div><div class=winbody></div><div class=resize></div>`;
win.querySelector('b').textContent=title;document.body.appendChild(win);wins[id]=win;
const [minB,maxB,closeB]=win.querySelectorAll('.winbtn');
minB.onclick=()=>win.style.display='none';maxB.onclick=()=>win.classList.toggle('max');
closeB.onclick=()=>{win.remove();delete wins[id];renderTasks();};
win.addEventListener('mousedown',()=>focusWin(id));
const bar=win.querySelector('.titlebar');bar.addEventListener('mousedown',ev=>{if(ev.target.tagName==='BUTTON'||win.classList.contains('max'))return;
const sx=ev.clientX-win.offsetLeft,sy=ev.clientY-win.offsetTop;
const mv=e=>{win.style.left=Math.max(innerWidth<760?4:84,e.clientX-sx)+'px';win.style.top=Math.max(48,e.clientY-sy)+'px';};
const up=()=>{removeEventListener('mousemove',mv);removeEventListener('mouseup',up);};
addEventListener('mousemove',mv);addEventListener('mouseup',up);});
const rz=win.querySelector('.resize');rz.addEventListener('mousedown',ev=>{ev.preventDefault();const sw=win.offsetWidth,sh=win.offsetHeight,sx=ev.clientX,sy=ev.clientY;
const mv=e=>{win.style.width=Math.max(340,sw+e.clientX-sx)+'px';win.style.height=Math.max(240,sh+e.clientY-sy)+'px';};
const up=()=>{removeEventListener('mousemove',mv);removeEventListener('mouseup',up);};
addEventListener('mousemove',mv);addEventListener('mouseup',up);});
renderTasks();focusWin(id);return win;}

let dlgSeq=0;
function kirraDialog(o){return new Promise(resolve=>{
 const id='dlg-'+(++dlgSeq);
 const win=makeWin(id,(o.icon?o.icon+' ':'')+o.title,540,420);
 win.classList.add('dlgwin');
 win.style.height='auto';win.style.maxHeight='calc(100vh - 120px)';
 win.style.left='max(92px,calc(50vw - 270px))';win.style.top='max(56px,12vh)';
 const body=win.querySelector('.winbody');body.innerHTML='';
 if(o.explain){const ex=document.createElement('p');ex.className='dlgexplain';ex.textContent=o.explain;body.appendChild(ex);}
 const inputs={};
 (o.fields||[]).forEach(f=>{
  const wrap=document.createElement('div');wrap.className='dlgfield';
  const lab=document.createElement('label');lab.textContent=f.label;wrap.appendChild(lab);
  let inp;
  if(f.type==='select'){inp=document.createElement('select');
   (f.options||[]).forEach(op=>{const v=Array.isArray(op)?op[0]:op;
    const el=document.createElement('option');el.value=v;
    el.textContent=Array.isArray(op)?op[1]:op;
    if(Array.isArray(op)&&op[2])el.dataset.help=op[2];
    inp.appendChild(el);});
   if(f.value!=null)inp.value=f.value;
  }else{inp=document.createElement('input');inp.type=f.type||'text';
   if(f.value!=null)inp.value=f.value;
   if(f.placeholder)inp.placeholder=f.placeholder;
   if(f.type==='number'){inp.min=f.min??'';inp.max=f.max??'';}}
  inp.name=f.name;wrap.appendChild(inp);inputs[f.name]={f,inp};
  const help=document.createElement('p');help.className='dlghelp';wrap.appendChild(help);
  const showHelp=()=>{const sel=inp.selectedOptions&&inp.selectedOptions[0];
   help.textContent=(sel&&sel.dataset.help)||f.help||'';
   help.style.display=help.textContent?'block':'none';};
  inp.addEventListener('change',showHelp);showHelp();
  body.appendChild(wrap);});
 const err=document.createElement('div');err.className='dlgerr';body.appendChild(err);
 const btns=document.createElement('div');btns.className='dlgbtns';body.appendChild(btns);
 let done=false;
 const finish=v=>{if(done)return;done=true;
  document.removeEventListener('keydown',keys,true);
  win.remove();delete wins[id];renderTasks();resolve(v);};
 if(o.cancelLabel!==null){const c=document.createElement('button');
  c.className='ghost';c.textContent=o.cancelLabel||'Cancel';
  c.onclick=()=>finish(null);btns.appendChild(c);}
 const ok=document.createElement('button');
 ok.textContent=o.okLabel||'OK';if(o.danger)ok.className='danger';
 ok.onclick=()=>{const vals={};
  for(const name in inputs){const {f,inp}=inputs[name];const v=inp.value.trim();vals[name]=v;
   if(f.required&&!v){err.textContent='⚠️ '+f.label+' is required.';err.style.display='block';inp.focus();return;}
   if(f.match!=null&&v!==f.match){err.textContent='⚠️ That does not match — type exactly: '+f.match;
    err.style.display='block';inp.focus();inp.select();return;}}
  finish(vals);};
 btns.appendChild(ok);
 win.querySelector('.winbtn.close').onclick=()=>finish(null);
 const keys=e=>{if(win.style.display==='none')return;
  if(e.key==='Escape'){e.preventDefault();finish(null);}
  else if(e.key==='Enter'&&e.target.tagName!=='SELECT'&&e.target.tagName!=='BUTTON'){
   e.preventDefault();ok.onclick();}};
 document.addEventListener('keydown',keys,true);
 focusWin(id);
 const first=body.querySelector('input,select');(first||ok).focus();
 if(first&&first.select)first.select();
});}
async function kirraConfirm(title,explain,okLabel,danger,icon){
 const r=await kirraDialog({title,explain,icon:icon||(danger?'⚠️':'❓'),
  okLabel:okLabel||'Yes, continue',danger:!!danger});
 return r!==null;}
async function kirraAlert(title,explain,icon){
 await kirraDialog({title,explain,icon:icon||'ℹ️',okLabel:'OK',cancelLabel:null});}
async function installDefaultApps(){
 if(await kirraConfirm('Install default apps',
  'Installs KirraCloud, KirraOffice (included with KirraCloud) and KirraPhotos, the KirraNAS defaults. Downloads can take a few minutes; progress shows in the task bar. Other apps install only if you choose them.',
  'Install','', '📦'))post('/api/apps/default',{});}
function openModule(id,title,w,h,max){if(innerWidth<760&&document.body.classList.contains('menu-max'))setMenu('min');const win=makeWin(id,title,w,h);if(max)win.classList.add('max');const body=win.querySelector('.winbody');
if(!body.dataset.loaded){body.innerHTML=document.getElementById('tpl-'+id).innerHTML;body.dataset.loaded=1;wireForms(body);}focusWin(id);}
function showHelp(tid){document.querySelectorAll('.helpart').forEach(a=>a.style.display='none');
const el=document.getElementById('help-'+tid);if(el){el.style.display='block';el.scrollIntoView({block:'start'});}}
function filterHelp(){const q=(document.getElementById('helpSearch').value||'').toLowerCase().trim();let any=false;
document.querySelectorAll('.helpnav').forEach(p=>{const hit=!q||p.dataset.search.includes(q);p.style.display=hit?'':'none';if(hit)any=true;});
document.getElementById('helpNone').style.display=any?'none':'block';}
function openHelp(tid){openModule('help','Help — How-to Guide',1100,760,true);setTimeout(()=>showHelp(tid),60);}

function openLink(title,url){url=url.replaceAll('{host}',location.hostname);const id='ext-'+title.toLowerCase().replace(/[^a-z0-9]+/g,'-');
const win=makeWin(id,title,1020,700);const body=win.querySelector('.winbody');body.classList.add('iframewrap');
if(!body.dataset.loaded){body.innerHTML='';const f=document.createElement('iframe');f.src=url;f.title=title;body.appendChild(f);body.dataset.loaded=1;
const bar=win.querySelector('.titlebar');const ext=document.createElement('button');ext.className='winbtn';ext.textContent='↗';ext.title='Open in new tab';
ext.onclick=()=>window.open(url,'_blank');bar.insertBefore(ext,bar.children[1]);}focusWin(id);}
function installBundle(id){bundle(id);}
function openApp(name,port,id){if(id){window.open('/gate/'+id,'_blank');return;}openLink(name,'https://{host}:'+port+'/');}
function showDesktop(){Object.values(wins).forEach(w=>w.style.display='none');
document.querySelectorAll('.dockbtn').forEach(t=>t.classList.toggle('active',t.dataset.win==='desktop'));}
function wireForms(root){const q=s=>root.querySelector(s);
if(q('#poolForm'))initStorage(root);
if(q('#bkRemotes')){const loadRemotes=async()=>{q('#bkRemotes').textContent='Loading remotes…';
   try{const j=await(await fetch('/api/rclone/remotes?ts='+Date.now(),{cache:'no-store'})).json();
    const ds=j.details&&j.details.length?j.details:(j.remotes||[]).map(r=>({name:String(r).replace(/:$/,''),type:'',owner:''}));
    q('#bkRemotes').innerHTML=ds.length?ds.map(d=>'<span class=badge title="'+escHtml(d.config||'')+'">☁️ '+escHtml(d.name)+':'+(d.type?' <span class=muted>'+escHtml(d.type)+'</span>':'')+(d.owner?' <span class=muted>('+escHtml(d.owner)+')</span>':'')+'</span>').join(' '):
     'No cloud remotes yet — add one below, then press ↻ Refresh remotes.';}
   catch(e){q('#bkRemotes').textContent='Could not load remotes — press ↻ Refresh remotes.';}};
  loadRemotes();
  if(q('#bkRefreshRemotes'))q('#bkRefreshRemotes').onclick=loadRemotes;
  q('#bkAddRemote').onclick=()=>{openModule('shell','Shell',980,640);
   toast('In Shell run: rclone config create '+q('#bkRemoteName').value+' '+
         q('#bkRemoteType').value+' — then come back and press Refresh remotes');}; }
if(q('#bkRun')){q('#bkRun').onclick=async()=>{
  const r=await post('/api/backup',{source:q('#bkSrc').value,dest:q('#bkDst').value,
   mode:q('#bkMode').value,delete:q('#bkDelete').checked?'1':'0'});
  q('#bkOut').textContent=r.message||r.error||'';};
 q('#bkAddSched').onclick=async()=>{
  const sched=q('#bkSched').value.trim()||'0 2 * * *';
  const cmd='rclone '+q('#bkMode').value+' '+q('#bkSrc').value+' '+q('#bkDst').value;
  const r=await post('/api/cron',{action:'add',schedule:sched,command:cmd});
  q('#bkOut').textContent=r.message||r.error||'Scheduled';};}
if(q('#nvrDiscover')){let nvrDevs=[];
 const loadNvr=async()=>{const s=await(await fetch('/api/nvr')).json();
  q('#nvrStorage').value=s.storage_path;q('#nvrRetention').value=s.retention_days;
  q('#nvrWebhook').value=(s.alerts||{}).webhook||'';q('#nvrEmail').value=(s.alerts||{}).email||'';
  q('#nvrCams').innerHTML=s.cameras.length?s.cameras.map(c=>'<div class=card><b>📷 '+escHtml(c.name)+'</b> <span class=muted>'+escHtml(c.brand)+' · '+escHtml(c.main_rtsp)+'</span>'+
   '<div class=btnrow><label>Record</label><select id=nvrMode-'+c.id+'>'+['always','schedule','motion','off'].map(m=>'<option '+(c.record_mode==m?'selected':'')+'>'+m+'</option>').join('')+'</select>'+
   '<label>Quality</label><select id=nvrQual-'+c.id+' onchange="nvrQualHelp(\''+c.id+'\')">'+[['original','Original copy (best quality) — ~15–25 GB/day'],['h265','H.265 compressed (save space) — ~6–14 GB/day'],['web720','Web 720p (smallest, plays everywhere) — ~3–7 GB/day']].map(o=>'<option value='+o[0]+' '+((c.record_quality||'original')==o[0]?'selected':'')+'>'+o[1]+'</option>').join('')+'</select>'+
   '<label>Keep days</label><input id=nvrRet-'+c.id+' type=number value='+c.retention_days+' style=width:70px>'+
   '<label><input type=checkbox id=nvrMot-'+c.id+' '+(c.detect.motion?'checked':'')+'> motion</label>'+
   '<label><input type=checkbox id=nvrPer-'+c.id+' '+(c.detect.person?'checked':'')+'> person AI</label>'+
   '<label><input type=checkbox id=nvrVeh-'+c.id+' '+(c.detect.vehicle?'checked':'')+'> vehicle AI</label>'+
   '<button onclick="nvrSaveCam(\''+c.id+'\')">Save</button>'+
   '<button class=ghost onclick="nvrDelCam(\''+c.id+'\')">Remove</button><span class=muted>PTZ: ◀ ▲ ▼ ▶ ⌂ (ONVIF PTZ phase 2, full controls in bundle)</span></div>'+
   '<div class=btnrow>'+[...Array(24).keys()].map(h=>'<button class=ghost style="padding:4px 7px;'+(c.schedule_hours.includes(h)?'background:#e8b64c;color:#17102b;font-weight:700':'')+'" onclick="this.dataset.on=this.dataset.on?\'\':1;this.style.background=this.dataset.on?\'#e8b64c\':\'\'" data-h='+h+' data-on='+(c.schedule_hours.includes(h)?1:'')+'>'+h+'</button>').join('')+'</div>'+
   '<div class=muted id=nvrQualHelp-'+c.id+'></div>'+
   '<div class=muted>Schedule hours (schedule mode only) · quality syncs to the KirraNVR bundle recording engine and restarts recording for that camera within a minute. Estimates per camera, always recording, vary with motion.</div></div>').join(''):'No cameras yet — press Discover above.';
  s.cameras.forEach(c=>nvrQualHelp(c.id));};
 let nvrRecs=[],nvrPbIdx=-1;
 const nvrPlay=(i,offset)=>{if(i<0||i>=nvrRecs.length)return;nvrPbIdx=i;const r=nvrRecs[i],v=q('#nvrPlayer');
  v.src=r.url;q('#nvrNowPlaying').textContent='▶ '+r.camera+' — '+r.date+' '+r.time+' ('+r.size_mb+' MB)';
  v.onloadedmetadata=()=>{if(offset&&offset<v.duration)v.currentTime=offset;v.play().catch(()=>{});};
  v.onerror=()=>{q('#nvrNowPlaying').textContent='⚠️ Could not play '+r.file+' — may still be recording; Refresh.';};
  document.querySelectorAll('#nvrRecs .nvr-rec').forEach((e,j)=>e.style.background=j==i?'#2e7d4f':'');};
 window.nvrPlay=nvrPlay;
 const loadNvrPlayback=async()=>{const cam=q('#nvrPbCam').value,date=q('#nvrPbDate').value;
  const rr=await(await fetch('/api/nvr/recordings?camera='+encodeURIComponent(cam)+'&date='+encodeURIComponent(date))).json();
  nvrRecs=(rr.recordings||[]).slice().reverse();
  const sel=q('#nvrPbCam'),cur=sel.value;
  sel.innerHTML='<option value="">All cameras</option>'+(rr.cameras||[]).map(c=>'<option>'+escHtml(c)+'</option>').join('');
  sel.value=[...sel.options].some(o=>o.value==cur)?cur:'';
  q('#nvrTimeline').innerHTML=[0,6,12,18,24].map(h=>'<span style="position:absolute;top:2px;font-size:10px;color:#cbbcff;left:'+(h/24*100)+'%">'+String(h).padStart(2,'0')+':00</span>').join('')
   +nvrRecs.map((r,i)=>{const h=+r.time.slice(0,2)+ +r.time.slice(3,5)/60;
    return '<div title="'+escHtml(r.camera)+' '+escHtml(r.file)+' — click to play" onclick="nvrPlay('+i+')" style="position:absolute;left:'+(h/24*100)+'%;top:20px;width:0.7%;min-width:7px;height:12px;background:#e8b64c;border-radius:5px;cursor:pointer"></div>';}).join('');
  q('#nvrRecs').innerHTML=nvrRecs.length?nvrRecs.map((r,i)=>'<button class="ghost nvr-rec" style="display:block;width:100%;text-align:left;margin:4px 0" onclick="nvrPlay('+i+')">🎞️ '+escHtml(r.camera)+' — '+escHtml(r.date)+' '+escHtml(r.time)+' ('+r.size_mb+' MB)</button>').join('')
   :'No recordings for this camera/date yet. Recordings appear once the KirraNVR bundle has recorded (10-minute segments).';
  q('#nvrPbMsg').textContent=nvrRecs.length?nvrRecs.length+' recording(s)':'';
  const cov=rr.coverage||{};
  q('#nvrCoverage').textContent=nvrRecs.length?('📅 '+date+': '+cov.segments+' segments · about '+
   Math.floor(cov.recorded_minutes/60)+'h '+String(cov.recorded_minutes%60).padStart(2,'0')+
   'm recorded ('+cov.first+'–'+cov.last+')'+(cov.gaps&&cov.gaps.length?
   ' · gaps skipped in full-day play: '+cov.gaps.map(g=>g.from+'–'+g.to).join(', '):' · no gaps')):'';};
 if(!q('#nvrPbDate').value)q('#nvrPbDate').value=new Date().toISOString().slice(0,10);
 q('#nvrPbCam').onchange=loadNvrPlayback;q('#nvrPbDate').onchange=loadNvrPlayback;
 q('#nvrPbRefresh').onclick=loadNvrPlayback;
 q('#nvrPbPrev').onclick=()=>nvrPlay(nvrPbIdx-1);q('#nvrPbNext').onclick=()=>nvrPlay(nvrPbIdx+1);
 q('#nvrPbToggle').onclick=()=>{const v=q('#nvrPlayer');if(!v.src&&nvrRecs.length){nvrPlay(nvrRecs.length-1);return;}v.paused?v.play():v.pause();};
 q('#nvrFullDay').onclick=()=>{if(!nvrRecs.length){q('#nvrNowPlaying').textContent='No recordings for this camera/date yet.';return;}
  nvrPlay(0);q('#nvrNowPlaying').textContent='▶ Full day — playing continuously from '+nvrRecs[0].time.slice(0,5)+' (gaps skipped)';};
 q('#nvrMakeSummary').onclick=async()=>{const cam=q('#nvrPbCam').value,date=q('#nvrPbDate').value,speed=q('#nvrSumSpeed').value;
  if(!cam){q('#nvrSumMsg').textContent='Pick one camera above first (not All cameras).';return;}
  q('#nvrSumMsg').textContent='Making '+speed+'× summary…';
  q('#nvrSumBar').style.display='block';q('#nvrSumBarFill').style.width='2%';q('#nvrSumDl').style.display='none';
  const r=await post('/api/nvr',{action:'summary',camera:cam,date,speed});
  if(!r.ok||!r.job){q('#nvrSumMsg').textContent='⚠️ '+(r.error||'Could not start summary');q('#nvrSumBar').style.display='none';return;}
  const poll=async()=>{const j=await post('/api/nvr',{action:'summary_status',job:r.job});
   if(!j.ok){q('#nvrSumMsg').textContent='⚠️ '+(j.error||'Summary job lost');q('#nvrSumBar').style.display='none';return;}
   q('#nvrSumBarFill').style.width=(j.pct||0)+'%';
   q('#nvrSumMsg').textContent=j.message+(j.state=='running'?' '+(j.pct||0)+'%':'');
   if(j.state=='running'){setTimeout(poll,800);return;}
   q('#nvrSumBar').style.display='none';
   if(j.state=='done'&&j.url){const v=q('#nvrPlayer');nvrPbIdx=-1;v.src=j.url;
    q('#nvrNowPlaying').textContent='⚡ '+j.message+(j.size_mb?' ('+j.size_mb+' MB)':'');
    q('#nvrClock').textContent='';
    q('#nvrSumDl').href=j.download||j.url;q('#nvrSumDl').style.display='';
    v.play().catch(()=>{});}};
  poll();};
 q('#nvrPlayer').onended=()=>{if(nvrPbIdx+1<nvrRecs.length){const cur=nvrRecs[nvrPbIdx],nxt=nvrRecs[nvrPbIdx+1];
   const cs=+cur.time.slice(0,2)*3600+ +cur.time.slice(3,5)*60+ +cur.time.slice(6,8);
   const ns=+nxt.time.slice(0,2)*3600+ +nxt.time.slice(3,5)*60+ +nxt.time.slice(6,8);
   nvrPlay(nvrPbIdx+1);
   if(ns-(cs+600)>120)q('#nvrNowPlaying').textContent='⏭ Skipped gap — now '+nxt.camera+' '+nxt.time.slice(0,5);
  }else q('#nvrNowPlaying').textContent='⏹ End of recordings for this date.';};
 q('#nvrPlayer').ontimeupdate=()=>{const r=nvrRecs[nvrPbIdx];if(!r)return;const v=q('#nvrPlayer');
  const start=+r.time.slice(0,2)*3600+ +r.time.slice(3,5)*60+ +r.time.slice(6,8);
  const t=start+(v.currentTime||0);
  q('#nvrClock').textContent='🕐 '+String(Math.floor(t/3600)%24).padStart(2,'0')+':'+
   String(Math.floor(t/60)%60).padStart(2,'0')+':'+String(Math.floor(t)%60).padStart(2,'0');
  let ph=q('#nvrTimeline .nvr-playhead');
  if(!ph){ph=document.createElement('div');ph.className='nvr-playhead';
   ph.style.cssText='position:absolute;top:0;bottom:0;width:3px;background:#7ee787;box-shadow:0 0 6px #7ee787';
   q('#nvrTimeline').appendChild(ph);}
  ph.style.left=(t/86400*100)+'%';};
 loadNvrPlayback();
 window.nvrQualHelp=id=>{const el=q('#nvrQualHelp-'+id),sel=q('#nvrQual-'+id);if(!el||!sel)return;
  el.textContent={'original':'🎞️ Original copy: camera stream copied as-is, no recompression, almost no CPU, best evidence quality. Storage estimate ~15–25 GB/day per 1080p camera (default).','h265':'🎞️ H.265 compressed: full resolution, much smaller, near-original detail. Uses NAS CPU; some older browsers/players cannot play H.265. Storage estimate ~6–14 GB/day per camera.','web720':'🎞️ Web 720p: 720p H.264 web-embed quality, smallest files, plays in every browser, less detail for faces/plates. Storage estimate ~3–7 GB/day per camera.'}[sel.value]||'';};
 window.nvrSaveCam=async id=>{const hours=[...document.querySelectorAll('#nvrCams [data-h]')].filter(e=>e.dataset.on).map(e=>e.dataset.h).join(',');
  const r=await post('/api/nvr',{action:'update',id,record_mode:q('#nvrMode-'+id).value,record_quality:q('#nvrQual-'+id).value,retention_days:q('#nvrRet-'+id).value,
   schedule_hours:hours,detect_motion:q('#nvrMot-'+id).checked?'1':'0',detect_person:q('#nvrPer-'+id).checked?'1':'0',
   detect_vehicle:q('#nvrVeh-'+id).checked?'1':'0'});toast(r.message||r.error||'');loadNvr();};
 window.nvrDelCam=async id=>{if(await kirraConfirm('Remove camera?','The camera stops recording and leaves the live view. Existing recordings are kept on disk.','Remove camera',true,'📷')){await post('/api/nvr',{action:'delete',id});loadNvr();}};
 q('#nvrDiscover').onclick=async()=>{q('#nvrMsg').textContent='Searching ONVIF + mDNS + network…';
  const r=await post('/api/nvr',{action:'discover',cidr:q('#nvrCidr').value});nvrDevs=r.devices||[];
  q('#nvrMsg').textContent=r.message||r.error||'';
  q('#nvrFound').innerHTML=nvrDevs.map((d,di)=>'<div class=card><b>📷 '+escHtml(d.name||d.hostname||d.ip)+'</b> <span class=muted>'+escHtml(d.ip)+' · '+escHtml(d.source)+' · ports '+d.ports.join(', ')+'</span>'+
   d.suggestions.map((sg,si)=>({sg,si})).filter(x=>{const q=(q('#nvrBrandSearch').value||'').toLowerCase();return !q||x.sg.brand.toLowerCase().includes(q);}).map(({sg,si})=>'<div class=btnrow><b style="color:#7ee787">'+sg.confidence+'%</b><b>'+escHtml(sg.brand)+'</b><span class=muted>'+escHtml(sg.why)+'</span>'+
    '<input id=nvrNm-'+di+'-'+si+' value="'+escHtml(sg.name_suggestion)+'"><input id=nvrUn-'+di+'-'+si+' placeholder="Camera username">'+
    '<input id=nvrPw-'+di+'-'+si+' type=password placeholder="Camera password">'+
    '<button onclick="nvrAddSugg('+di+','+si+')">➕ Add this camera</button>'+
    '<button class=ghost onclick="nvrTestSugg('+di+','+si+')">Test</button></div>'+
    '<div class=muted>'+escHtml(sg.main_rtsp)+(sg.note?' · '+escHtml(sg.note):'')+'</div>').join('')+
   '<div id=nvrMsg-'+di+' class=muted></div></div>').join('')||'<p class=muted>No cameras found — same network? Or manual add.</p>';};
 window.nvrShowPreview=(el,r)=>{if(el._pvTimer)clearInterval(el._pvTimer);el.innerHTML='';const d=document.createElement('div');d.textContent=r.message||r.error||'';el.appendChild(d);
  if(r.ok&&(r.preview_snapshot_url||r.preview_url)){const snap=r.preview_snapshot_url||r.preview_url.replace(/\/live$/,'/snapshot');
   const img=document.createElement('img');img.alt='Live camera preview';
   img.style.cssText='width:100%;max-width:640px;aspect-ratio:16/9;object-fit:cover;border-radius:10px;background:#241a45;margin-top:8px';
   const note=document.createElement('div');note.textContent='Loading live preview…';el.appendChild(img);el.appendChild(note);
   let fails=0;const load=()=>{img.src=snap+'?t='+Date.now();};
   img.onload=()=>{fails=0;note.textContent='Live preview (refreshes every 2s)';};
   img.onerror=()=>{fails++;note.textContent='⚠️ Preview unavailable — camera did not return a frame. Check camera-account username/password, then Test again.'+(fails<3?' Retrying…':'');
    if(fails>=3&&el._pvTimer){clearInterval(el._pvTimer);el._pvTimer=null;}};
   load();el._pvTimer=setInterval(load,2000);}};
 window.nvrTestSugg=async(di,si)=>{const sg=nvrDevs[di].suggestions[si];
  q('#nvrMsg-'+di).textContent='Testing stream…';
  const r=await post('/api/nvr',{action:'test',url:sg.main_rtsp,sub_rtsp:sg.sub_rtsp,name:sg.name_suggestion,username:q('#nvrUn-'+di+'-'+si).value,password:q('#nvrPw-'+di+'-'+si).value});
  nvrShowPreview(q('#nvrMsg-'+di),r);};
 window.nvrAddSugg=async(di,si)=>{const sg=nvrDevs[di].suggestions[si];
  const r=await post('/api/nvr',{action:'add',name:q('#nvrNm-'+di+'-'+si).value,brand:sg.brand,ip:sg.ip,
   main_rtsp:sg.main_rtsp,sub_rtsp:sg.sub_rtsp,username:q('#nvrUn-'+di+'-'+si).value,password:q('#nvrPw-'+di+'-'+si).value});
  q('#nvrMsg-'+di).textContent=r.message||r.error||'';if(r.ok)loadNvr();};
 q('#nvrMAdd').onclick=async()=>{const r=await post('/api/nvr',{action:'add',name:q('#nvrMName').value,main_rtsp:q('#nvrMUrl').value,
  username:q('#nvrMUser').value,password:q('#nvrMPass').value});q('#nvrMMsg').textContent=r.message||r.error||'';if(r.ok)loadNvr();};
 q('#nvrMTest').onclick=async()=>{q('#nvrMMsg').textContent='Testing stream…';
  const r=await post('/api/nvr',{action:'test',url:q('#nvrMUrl').value,name:q('#nvrMName').value||'Camera',
  username:q('#nvrMUser').value,password:q('#nvrMPass').value});nvrShowPreview(q('#nvrMMsg'),r);};
 q('#nvrBrowseStorage').onclick=()=>pickFolder(q('#nvrStorage').value||'/srv',p=>{q('#nvrStorage').value=(p.replace(/\/+$/,'')||'')+'/kirranvr';toast('Recordings will go to '+q('#nvrStorage').value+' — press Save');});
 const nvrSaveSettings=async applyAll=>{const r=await post('/api/nvr',{action:'settings',storage_path:q('#nvrStorage').value,
  retention_days:q('#nvrRetention').value,apply_retention_all:applyAll?'1':'0',
  webhook:q('#nvrWebhook').value,email:q('#nvrEmail').value});
  toast(r.message||r.error||'');if(applyAll)loadNvr();};
 q('#nvrSaveSettings').onclick=()=>nvrSaveSettings(false);
 q('#nvrApplyRetention').onclick=()=>nvrSaveSettings(true);
 loadNvr();}
if(q('#bkJobs')){const ENG={'rclone-versioned':['☁️','rclone versioned','Cloud sync with dated versions kept'],'rclone-sync':['🔁','rclone sync','Mirror to cloud / NAS share'],'duplicati':['🔐','Duplicati','Encrypted deduplicated backup'],'urbackup':['💻','UrBackup','PC file + image backup']};
 const capSide=(label,path,cap)=>`<div style="flex:1;min-width:200px"><b style="font-size:13px">${label}</b> <span class=muted>${escHtml(path)}</span>${cap&&cap.total?capBar(cap.used,cap.total):`<div class=muted style="margin:8px 0">${cap&&cap.kind==='remote'?'☁️ Cloud remote — capacity managed by provider':'Capacity unavailable'}</div>`}</div>`;
 const retLine=x=>{const d=+x.retention_days||30;const end=new Date(Date.now()+d*864e5).toISOString().slice(0,10);
  return `<div style="margin-top:8px"><b style="font-size:13px">🕰️ Retention timeline</b> <span class=muted>keep ${d} days · versions until ${end}</span><div class=capbar title="Retention ${d} days"><div class="seg used" style="width:${Math.min(100,Math.max(8,d/365*100))}%">today → +${d}d</div><div class="seg free" style="flex:1">older versions removed</div></div></div>`;};
 const loadJobs=async()=>{const j=await (await fetch('/api/backup/jobs')).json();const jobs=j.jobs||[];
 const totRuns=jobs.reduce((a,x)=>a+(+x.runs||0),0),totOk=jobs.reduce((a,x)=>a+(+x.successes||0),0);
 const engCards=Object.entries(ENG).map(([id,v])=>{const n=jobs.filter(x=>x.engine===id).length;
  return `<div class=vcard style="flex:1;min-width:160px;margin:0"><div class=vhead><b>${v[0]} ${v[1]}</b>${badge(n+' job'+(n==1?'':'s'),n?'ok':'info')}</div><div class=muted>${v[2]}</div></div>`;}).join('');
 q('#bkJobs').innerHTML=`<div class=btnrow style="align-items:stretch;margin-bottom:10px">${engCards}</div>`+
  (jobs.length?`<div class=vcard><div class=donutwrap>${donutSvg(totRuns?Math.round(totOk/totRuns*100):0,'success',1)}<div style="flex:1"><b>📊 Backup health</b>${kv([['Jobs',jobs.length],['Runs',totRuns],['Succeeded',totOk],['Failed',totRuns-totOk],['Restore tested',jobs.filter(x=>x.last_verify_ok).length+' / '+jobs.length]])}</div></div></div>`:'')+
  (jobs.length?jobs.map(x=>`<div class=vcard><div class=donutwrap>${donutSvg(x.success_pct||0,'success',1)}<div style="flex:1;min-width:240px"><div class=vhead><b>${(ENG[x.engine]||['🔄'])[0]} ${escHtml(x.name)}</b>${badge(escHtml((ENG[x.engine]||[])[1]||x.engine),'info')}${x.encryption?badge('🔐 encrypted','ok'):''}${x.schedule?badge('⏰ '+escHtml(x.schedule),'info'):badge('manual','warn')}${x.last_run_ok===true?badge('🟢 last run ok','ok'):x.last_run_ok===false?badge('🔴 last run failed','bad'):badge('⚪ not run yet','warn')}${x.last_verify_ok?badge('✅ restore tested','ok'):''}</div>
  <div class=btnrow style="align-items:flex-start">${capSide('📤 Source',x.source,x.src_cap)}<div style="align-self:center;font-size:20px">➡️</div>${capSide('📥 Destination',x.dest,x.dst_cap)}</div>
  ${kv([['Runs',(x.runs||0)+' ('+(x.successes||0)+' ok / '+(x.failures||0)+' failed)'],['Last run',escHtml(x.last_run_at||'—')],['Last verify',escHtml(x.last_verify_at||'—')],['Retention',(x.retention_days||30)+' days']])}
  ${retLine(x)}
  <div class=btnrow><button class=ghost onclick="bkJobAct('run','${escHtml(x.name)}')">▶ Run</button><button class=ghost onclick="bkJobAct('verify','${escHtml(x.name)}')">✅ Verify/restore test</button><button class=ghost style="color:#ff8fa3" onclick="bkJobAct('delete','${escHtml(x.name)}')">Delete</button></div></div></div></div>`).join(''):'<p class=muted>No unified jobs yet — add one below.</p>');
 const e=j.e8||{};const items=[['Regular backups',e.regular_backups],['Scheduled',e.scheduled],['Versioned / encrypted',e.versioned_or_encrypted],['Off-site copy',e.offsite_cloud],['Restore tested',e.restore_tested]];
 const done=items.filter(x=>x[1]).length;
 q('#bkE8').innerHTML=`<div class=vcard><div class=donutwrap>${donutSvg(Math.round(done/items.length*100),'E8 ready',1)}<div style="flex:1"><b>🛡️ Essential Eight backup</b><div class=legend>${items.map(x=>`${x[1]?'🟢':'🔴'} ${x[0]}`).join('<br>')}</div><div class=capbar><div class="seg used" style="width:${done/items.length*100}%">${done}/${items.length}</div><div class="seg free" style="flex:1"></div></div><div class=muted>3-2-1: 3 copies · 2 media · 1 off-site. Keep an offline/immutable copy ransomware cannot reach.</div></div></div></div>`;};
 window.bkJobAct=async(a,n)=>{const r=await post('/api/backup/jobs',{action:a,name:n});toast(r.message||r.error||'');loadJobs();};
 q('#bkJobAdd').onclick=async()=>{const r=await post('/api/backup/jobs',{action:'add',name:q('#bkJobName').value,source:q('#bkJobSrc').value,dest:q('#bkJobDst').value,engine:q('#bkJobEngine').value,encryption:q('#bkJobEnc').checked?'1':'0',retention_days:q('#bkJobRet').value,schedule:q('#bkJobSched').value});toast(r.message||r.error||'');loadJobs();};
 const updDl=()=>{q('#bkWinDl').href='/api/backup/windows-agent.ps1?share='+encodeURIComponent(q('#bkWinShare').value)+'&time='+encodeURIComponent(q('#bkWinTime').value);};
 q('#bkWinShare').oninput=updDl;q('#bkWinTime').oninput=updDl;updDl();loadJobs();}
if(q('#customAppForm'))q('#customAppForm').onsubmit=e=>{e.preventDefault();post('/api/apps/custom',Object.fromEntries(new FormData(e.target)));};
if(q('#fmList'))initFiles(root);
if(q('#shellOut'))initShell(root);
if(q('#shareForm'))q('#shareForm').onsubmit=async e=>{e.preventDefault();const r=await post('/api/shares',Object.fromEntries(new FormData(e.target)));if(r.ok)setTimeout(()=>location.reload(),900);};
if(q('#userList'))initUsers(root);
if(q('#dirStatus'))initDirectory(root);
if(q('#netInfo'))initNetwork(root);
if(q('#svcList'))initServices(root);
if(q('#cronList'))initTasks(root);
if(q('#logForm'))initLogs(root);
if(q('#dockerInfo'))initDocker(root);
if(q('#profileForm'))q('#profileForm').onsubmit=e=>{e.preventDefault();post('/api/profile',Object.fromEntries(new FormData(e.target)));};
if(q('#passwordForm'))q('#passwordForm').onsubmit=e=>{e.preventDefault();post('/api/profile/password',Object.fromEntries(new FormData(e.target)));};
if(q('#raBox'))raLoad();
if(q('#settingsForm')){q('#settingsForm').onsubmit=e=>{e.preventDefault();post('/api/settings',Object.fromEntries(new FormData(e.target)));};sshLoad();printerLoad();}}

const escHtml=t=>{const d=document.createElement('div');d.textContent=t??'';return d.innerHTML;};

async function editShare(name,protocol){
 const win=makeWin('share-edit','🔐 Share permissions — '+name,760,680);focusWin('share-edit');
 const body=win.querySelector('.winbody');body.classList.remove('iframewrap');
 body.innerHTML='<p class=muted>Loading users, groups and current permissions…</p>';
 let data;
 try{data=await(await fetch('/api/shares')).json();}
 catch(e){body.innerHTML='<p>❌ Could not load share permissions: '+esc(e.message)+'</p>';return;}
 if(data.error){body.innerHTML='<p>❌ '+esc(data.error)+'</p>';return;}
 const sh=(data.shares||[]).find(x=>x.name===name&&x.protocol===protocol);
 if(!sh){body.innerHTML='<p>❌ Share not found — refresh the portal.</p>';return;}
 const permRows=(kind,items)=>items.map(it=>{
  const cur=((sh.permissions||{})[kind]||{})[it.name]||'';
  const sel=v=>cur===v?' selected':'';
  return `<tr><td>${kind==='users'?'👤':'👥'} ${esc(it.name)} <span class=muted>${esc(it.role||('gid '+it.gid))}</span></td>
   <td><select data-perm-kind="${kind}" data-perm-name="${esc(it.name)}">
   <option value=""${sel('')}>Inherit / not listed</option>
   <option value="rw"${sel('rw')}>Read/write</option>
   <option value="ro"${sel('ro')}>Read only</option>
   <option value="deny"${sel('deny')}>Deny</option></select></td></tr>`;}).join('');
 const nfsText=(sh.nfs_clients||[]).map(c=>c.client+' '+c.mode).join('\n');
 body.innerHTML=`
 <p class=muted>Who can use <b>${esc(sh.name)}</b>? Deny wins over group access in Samba.
 Folder ACLs are mirrored on save so File Manager/apps follow the same rules.</p>
 <div class=dlgfield><label>Share name</label><input id=seName value="${esc(sh.name)}"></div>
 <div class=dlgfield><label>Folder path</label><div class=btnrow>
  <input id=sePath value="${esc(sh.path)}" style="flex:1">
  <button type=button class=ghost id=seBrowse>📁 Browse</button></div></div>
 <div class=btnrow>
  <label>Protocol <select id=seProtocol>
   <option value=smb${sh.protocol==='smb'?' selected':''}>SMB (Windows/Mac)</option>
   <option value=nfs${sh.protocol==='nfs'?' selected':''}>NFS (Linux)</option></select></label>
  <label><input type=checkbox id=seReadonly${sh.readonly?' checked':''}> Read-only for everyone</label>
  <label><input type=checkbox id=seGuest${sh.guest?' checked':''}> Guest access (no login)</label>
 </div>
 <h3>Users</h3><table>${permRows('users',data.users||[])||'<tr><td class=muted>No users</td></tr>'}</table>
 <h3>Groups</h3><table>${permRows('groups',data.groups||[])||'<tr><td class=muted>No groups</td></tr>'}</table>
 <div class=dlgfield><label>NFS clients (one per line: address rw/ro)</label>
  <textarea id=seNfs rows=4 style="width:100%" placeholder="192.168.22.0/24 rw&#10;192.168.11.50 ro">${esc(nfsText)}</textarea>
  <p class=muted>Used for NFS shares. Empty = private LAN 192.168.0.0/16. Read-only share forces ro.</p></div>
 <div class=btnrow>
  <label><input type=checkbox id=seAcl checked> Apply folder ACLs</label>
  <label><input type=checkbox id=seAclRec> Recursive (existing contents)</label>
 </div>
 ${sh.acl?`<details><summary>Current folder ACL</summary><pre class=muted style="white-space:pre-wrap">${esc(sh.acl)}</pre></details>`:''}
 <div id=seMsg></div>
 <div class=dlgbtns>
  <button class="ghost danger" id=seDelete>Delete share</button>
  <button class=ghost id=seCancel>Cancel</button>
  <button id=seSave>Save &amp; apply</button>
 </div>`;
 body.querySelector('#seBrowse').onclick=()=>pickFolder(body.querySelector('#sePath').value||'/srv',
  p=>body.querySelector('#sePath').value=p);
 body.querySelector('#seCancel').onclick=()=>{win.remove();delete wins['share-edit'];renderTasks();};
 body.querySelector('#seDelete').onclick=async()=>{
  if(!await kirraConfirm('Delete share '+name+'?',
   'The share stops being available over the network. The folder and its files are kept.',
   'Delete share',true,'📁'))return;
  const r=await post('/api/shares',{action:'delete',original_name:name,original_protocol:protocol});
  if(r.ok)setTimeout(()=>location.reload(),900);};
 body.querySelector('#seSave').onclick=async()=>{
  const permissions={users:{},groups:{}};
  body.querySelectorAll('[data-perm-kind]').forEach(sel=>{
   if(sel.value)permissions[sel.dataset.permKind][sel.dataset.permName]=sel.value;});
  const nfs_clients=body.querySelector('#seNfs').value.split('\n').map(l=>l.trim()).filter(Boolean)
   .map(l=>{const p=l.split(/\s+/);return {client:p[0],mode:(p[1]||'rw').toLowerCase()};});
  const msg=body.querySelector('#seMsg');msg.innerHTML='<p class=muted>⏳ Saving, reloading Samba/NFS and applying ACLs…</p>';
  const r=await post('/api/shares',{action:'edit',original_name:name,original_protocol:protocol,
   name:body.querySelector('#seName').value,path:body.querySelector('#sePath').value,
   protocol:body.querySelector('#seProtocol').value,
   readonly:body.querySelector('#seReadonly').checked?'1':'0',
   guest:body.querySelector('#seGuest').checked?'1':'0',
   permissions:JSON.stringify(permissions),nfs_clients:JSON.stringify(nfs_clients),
   apply_acl:body.querySelector('#seAcl').checked?'1':'0',
   acl_recursive:body.querySelector('#seAclRec').checked?'1':'0'});
  msg.innerHTML='<p style="white-space:pre-wrap">'+esc(r.message||r.error||'')+'</p>';
  if(r.ok)setTimeout(()=>location.reload(),1400);};
}

async function initNetwork(root){const q=s=>root.querySelector(s);
 const n=await(await fetch('/api/network')).json();
 q('#netInfo').innerHTML='<p>Hostname: <b>'+escHtml(n.hostname)+'</b> · Gateway: '+escHtml(n.gateway||'—')+' · DNS: '+escHtml((n.dns||[]).join(', '))+'</p>'+
 '<table><tr><th>Interface</th><th>State</th><th>IPv4</th><th>MAC</th></tr>'+
 n.interfaces.map(i=>`<tr><td>${escHtml(i.name)}</td><td>${escHtml(i.state)}</td><td>${escHtml(i.ipv4)}</td><td>${escHtml(i.mac)}</td></tr>`).join('')+'</table>';
 q('#hostForm').onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));d.action='hostname';
  const r=await post('/api/network',d);q('#netMsg').textContent=r.message||r.error||'Done';};
 q('#staticForm').onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));d.action='static';
  if(await kirraConfirm('Apply static IP?','Set '+d.interface+' to '+d.address+'. This session will disconnect — reconnect at the new address on port 8768. Make sure no other device uses this address.','Apply static IP',false,'🌐')){const r=await post('/api/network',d);q('#netMsg').textContent=r.message||r.error||'Applied';}};
 q('#dhcpBtn').onclick=async()=>{const iface=q('#staticForm').interface.value;
  const r=await post('/api/network',{action:'dhcp',interface:iface});q('#netMsg').textContent=r.message||r.error||'DHCP applied';};}

async function sshLoad(){const b=document.querySelector('#sshBox');if(!b)return;
 try{const s=await(await fetch('/api/ssh')).json();
  b.innerHTML='<p>SSH: <b>'+(s.active?'🟢 ON':'🔴 OFF')+'</b>'+(s.installed?'':' (not installed — Turn on installs it)')+
   ' · at boot: '+(s.enabled?'yes':'no')+' · port '+s.port+
   '<br><span class=muted>Root login: '+s.permit_root_login+' · Password login: '+s.password_authentication+'</span></p>';
  const r=document.querySelector('#sshRoot'),p=document.querySelector('#sshPw');
  if(r&&['no','prohibit-password','yes'].includes(s.permit_root_login))r.value=s.permit_root_login;
  if(p&&['yes','no'].includes(s.password_authentication))p.value=s.password_authentication;
 }catch(e){b.innerHTML='<p class=muted>Could not load SSH status.</p>';}}
async function sshAct(action){const m=document.querySelector('#sshMsg');
 if(action==='disable'&&!await kirraConfirm('Turn SSH off?','SSH stops now and stays off at boot. Portal, shares and apps keep working.','Turn SSH off',true,'🔐'))return;
 if(m)m.textContent='Working…';const r=await post('/api/ssh',{action});
 if(m)m.textContent=r.message||r.error||'';sshLoad();}
async function sshHarden(){const m=document.querySelector('#sshMsg');
 const pw=document.querySelector('#sshPw').value,root=document.querySelector('#sshRoot').value;
 if(pw==='no'&&!await kirraConfirm('Key-only SSH login?','Passwords will stop working over SSH. Only continue if your SSH key already works — otherwise you can lock yourself out of SSH (portal still works).','Apply key-only',true,'🔑'))return;
 if(m)m.textContent='Applying…';
 const r=await post('/api/ssh',{action:'harden',permit_root_login:root,password_authentication:pw});
 if(m)m.textContent=r.message||r.error||'';sshLoad();}

async function printerLoad(){const b=document.querySelector('#printerBox');if(!b)return;
 try{const s=await(await fetch('/api/printers')).json();
  if(!s.installed){b.innerHTML='<p>Printing support (CUPS) is not installed yet. <button type=button onclick="printerAct(\'install\')">Install printing support</button></p>';return;}
  b.innerHTML='<p>CUPS: <b>'+(s.running?'🟢 running':'🔴 stopped')+'</b> · Nextcloud print folder: <code>'+escHtml(s.queue_dir||'')+'</code></p>'
   +(s.printers.length?s.printers.map(p=>'<p>🖨️ <b>'+escHtml(p.name)+'</b>'+(p.default?' ⭐ default':'')+' <span class=muted>'+escHtml(p.uri||'')+' · '+escHtml(p.state||'')+'</span> '
     +'<button type=button class=ghost onclick="printerAct(\'test\',\''+escHtml(p.name)+'\')">Test page</button> '
     +(p.default?'':'<button type=button class=ghost onclick="printerAct(\'default\',\''+escHtml(p.name)+'\')">Make default</button> ')
     +'<button type=button class=ghost onclick="printerRemove(\''+escHtml(p.name)+'\')">Remove</button></p>').join('')
    :'<p class=muted>No printers added yet — Discover, then Add.</p>');
 }catch(e){b.innerHTML='<p class=muted>Could not load printers.</p>';}}
async function printerAct(action,name){const m=document.querySelector('#printerMsg');
 if(m)m.textContent='Working…';
 const r=await post('/api/printers',{action,name:name||''});
 if(m)m.textContent=r.message||r.error||'';printerLoad();}
async function printerRemove(name){if(!await kirraConfirm('Remove printer '+name+'?','Documents will no longer print to it from KirraNAS or the Nextcloud KirraPrint folder. The printer itself is untouched.','Remove printer',true,'🖨️'))return;
 printerAct('remove',name);}
async function printerDiscover(){const f=document.querySelector('#printerFound'),m=document.querySelector('#printerMsg');
 if(f)f.innerHTML='<p class=muted>Scanning the LAN for printers (mDNS)…</p>';
 const r=await post('/api/printers',{action:'discover'});
 if(!r.ok){if(f)f.innerHTML='';if(m)m.textContent=r.error||'Discovery failed';return;}
 if(!r.found.length){if(f)f.innerHTML='<p class=muted>No printers found on this network. Check the printer is on and on the same LAN, or add it by IP address below.</p>';return;}
 window._printerFound=r.found;
 if(f)f.innerHTML=r.found.map((p,i)=>'<p>🖨️ <b>'+escHtml(p.name)+'</b> <span class=muted>'+escHtml(p.host)+'</span> <button type=button onclick="printerAddFound('+i+')">Add</button></p>').join('');}
async function printerAddFound(i){const p=(window._printerFound||[])[i];if(!p)return;
 const m=document.querySelector('#printerMsg');if(m)m.textContent='Adding '+p.name+'…';
 const r=await post('/api/printers',{action:'add',uri:p.uri,name:p.name,host:p.host});
 if(m)m.textContent=r.message||r.error||'';printerLoad();}
async function printerAddManual(){const h=document.querySelector('#printerHost').value.trim(),
 n=document.querySelector('#printerName').value.trim(),m=document.querySelector('#printerMsg');
 if(!h){if(m)m.textContent='Enter the printer IP address or hostname first.';return;}
 if(m)m.textContent='Adding printer…';
 const r=await post('/api/printers',{action:'add',host:h,name:n});
 if(m)m.textContent=r.message||r.error||'';printerLoad();}
async function printFiles(paths){paths=paths.filter(Boolean);if(!paths.length)return;
 let printers=[];
 try{const s=await(await fetch('/api/printers')).json();printers=s.printers||[];}catch(e){}
 if(!printers.length){await kirraConfirm('No printer added yet','Add one first: Settings → 🖨️ Printers → Discover → Add. Then print from here, or copy files into the KirraPrint folder in Nextcloud.','OK',false,'🖨️');return;}
 const win=makeWin('print-'+Date.now(),'🖨️ Print',480,380);focusWin(win.id);
 const body=win.querySelector('.winbody');
 body.innerHTML='<p><b>'+paths.length+' file(s)</b></p><p class=muted>'+paths.map(x=>escHtml(x.split('/').pop())).join('<br>')+'</p>'
  +'<p><label>Printer<br><select id=prSel>'+printers.map(p=>'<option value="'+escHtml(p.name)+'"'+(p.default?' selected':'')+'>'+escHtml(p.name)+(p.default?' ⭐':'')+'</option>').join('')+'</select></label></p>'
  +'<p><label>Copies <input id=prCopies type=number min=1 max=99 value=1 style="width:70px"></label></p>'
  +'<p><button id=prGo>🖨️ Print</button></p><div id=prMsg></div>';
 body.querySelector('#prGo').onclick=async()=>{
  const msg=body.querySelector('#prMsg');msg.textContent='Sending to printer…';
  const printer=body.querySelector('#prSel').value,copies=body.querySelector('#prCopies').value||1;
  const out=[];
  for(const path of paths){const r=await post('/api/printers',{action:'print',path,printer,copies});
   out.push((r.ok?'✅ ':'❌ ')+(r.message||r.error||path));}
  msg.innerHTML=out.map(escHtml).join('<br>');};}
window.printFiles=printFiles;
async function initServices(root){const q=s=>root.querySelector(s);let all=[];
 async function load(){q('#svcMsg').textContent='Loading services…';
  all=await(await fetch('/api/services')).json();render();
  const g=all.filter(x=>x.health==='green').length,a=all.filter(x=>x.health==='amber').length,r=all.filter(x=>x.health==='red').length;
  q('#svcMsg').textContent='🟢 '+g+' running · 🟠 '+a+' starting/degraded · 🔴 '+r+' stopped/failed';}
 function icon(x){return x.health==='green'?'🟢':x.health==='amber'?'🟠':'🔴';}
 function render(){const f=(q('#svcSearch').value||'').toLowerCase();
  q('#svcList').innerHTML=all.filter(x=>x.name.includes(f)).slice(0,250).map(x=>
   `<tr><td title="${escHtml(x.health||'')}">${icon(x)}</td><td><b>${escHtml(x.name)}</b></td>`+
   `<td>${escHtml(x.state)}/${escHtml(x.sub||'')}</td><td>${x.pid||'—'}</td><td>${escHtml(x.enabled||'—')}</td>`+
   `<td class=muted>${escHtml(x.desc||'')}</td><td>`+
   ['start','stop','restart','enable','disable'].map(a=>`<button class=ghost data-svc="${escHtml(x.name)}" data-act="${a}">${a}</button>`).join(' ')+'</td></tr>').join('');
  root.querySelectorAll('[data-svc]').forEach(b=>b.onclick=async()=>{
   if(b.dataset.act==='stop'&&!await kirraConfirm('Stop service?','Stop '+b.dataset.svc+' now. Anything using it stops working until you start it again. If it is enabled, it still starts at boot.','Stop service',true,'⚙️'))return;
   const r=await post('/api/services',{name:b.dataset.svc,action:b.dataset.act});
   if(r.job){showJobPopup(r.job,b.dataset.act+' service '+b.dataset.svc);pollJobDone(r.job,load);}
   else q('#svcMsg').textContent='❌ '+(r.error||r.message||'Failed');});}
 q('#svcSearch').oninput=render;q('#svcRefresh').onclick=load;load();}
async function initTasks(root){const q=s=>root.querySelector(s);
 async function load(){const jobs=await(await fetch('/api/cron')).json();
  q('#cronList').innerHTML=jobs.length?jobs.map(j=>
   `<tr><td>${escHtml(j.schedule)}</td><td>${escHtml(j.command)}</td><td><button class=ghost data-del="${escHtml(j.schedule)}|${escHtml(j.command)}">Delete</button></td></tr>`).join('')
   :'<tr><td colspan=3 class=muted>No cron jobs yet</td></tr>';
  root.querySelectorAll('[data-del]').forEach(b=>b.onclick=async()=>{
   const [schedule,command]=b.dataset.del.split('|');
   await post('/api/cron',{action:'delete',schedule,command});load();});}
 q('#cronForm').onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));d.action='add';
  const r=await post('/api/cron',d);q('#taskOut').textContent=r.message||r.error||'';load();};
 q('#runForm').onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));d.action='run';
  q('#taskOut').textContent='Running…';const r=await post('/api/cron',d);q('#taskOut').textContent=r.message||r.error||'';};
 load();}
async function initLogs(root){const q=s=>root.querySelector(s);
 q('#logForm').onsubmit=async e=>{e.preventDefault();
  const r=await post('/api/logs',Object.fromEntries(new FormData(e.target)));
  q('#logOut').textContent=r.message||r.error||'';};}
async function initDocker(root){const q=s=>root.querySelector(s);
 const d=await(await fetch('/api/docker')).json();
 if(!d.available){q('#dockerInfo').innerHTML='<p class=muted>Docker is not installed yet. Re-run the KirraNAS installer (Docker is default) or install Docker, then reopen.</p>';return;}
 q('#dockerInfo').innerHTML='<h3>Containers</h3><table><tr><th>Name</th><th>Image</th><th>Status</th><th>Ports</th><th>Actions</th></tr>'+
  d.containers.map(c=>`<tr><td><b>${escHtml(c.name)}</b></td><td>${escHtml(c.image)}</td><td>${escHtml(c.status)}</td><td>${escHtml(c.ports||'')}</td><td>`+
   ['start','stop','restart','logs','rm'].map(a=>`<button class=ghost data-c="${escHtml(c.name)}" data-a="${a}">${a}</button>`).join(' ')+'</td></tr>').join('')+
  '</table><h3>Images</h3><table><tr><th>Repository</th><th>Tag</th><th>Size</th></tr>'+
  d.images.map(i=>`<tr><td>${escHtml(i.repo)}</td><td>${escHtml(i.tag)}</td><td>${escHtml(i.size)}</td></tr>`).join('')+'</table>';
 root.querySelectorAll('[data-c]').forEach(b=>b.onclick=async()=>{
  if(b.dataset.a==='rm'&&!await kirraConfirm('Remove container?','Remove container '+b.dataset.c+'. The app stops; its data volumes are kept, so reinstalling brings data back.','Remove container',true,'🐳'))return;
  if(b.dataset.a==='logs'){openLogWindow(b.dataset.c);return;}
  const r=await post('/api/docker',{name:b.dataset.c,action:b.dataset.a});
  q('#dockerOut').textContent=r.message||r.error||'(no output)';
  if(b.dataset.a!=='logs')setTimeout(()=>initDocker(root),1200);});}
async function openLogWindow(name){
 const win=makeWin('log-'+name,'📄 Logs — '+name,980,680);win.classList.add('max');win.style.left='88px';win.style.right='8px';win.style.top='52px';win.style.bottom='58px';win.style.width='auto';win.style.height='auto';
 const body=win.querySelector('.winbody');
 body.innerHTML='<div class=btnrow><input id=logSearch placeholder="Search logs…" style=flex:1>'
  +'<button id=logRefresh>↻ Refresh</button><button class=ghost id=logCopy>Copy</button></div>'
  +'<pre id=logText style="background:#0a0618;border:1px solid #4a3a7a;border-radius:12px;padding:14px;'
  +'height:calc(100% - 70px);overflow:auto;white-space:pre-wrap;word-break:break-all;font:13px/1.5 monospace">Loading…</pre>';
 let full='';
 async function load(){
  const r=await post('/api/docker',{name:name,action:'logs'});
  full=r.message||r.error||'(no output)';render();}
 function render(){
  const term=body.querySelector('#logSearch').value.toLowerCase();
  const lines=full.split('\n').filter(l=>!term||l.toLowerCase().includes(term));
  body.querySelector('#logText').textContent=lines.join('\n')||'(no matching lines)';}
 body.querySelector('#logSearch').oninput=render;
 body.querySelector('#logRefresh').onclick=load;
 body.querySelector('#logCopy').onclick=()=>navigator.clipboard.writeText(full);
 focusWin('log-'+name);load();}

async function initDirectory(root){
 const q=s=>root.querySelector(s);
 const list=(el,items,empty)=>{q(el).innerHTML=items&&items.length?items.map(x=>'<span class=pill>'+escHtml(x)+'</span>').join(' '):empty;};
 async function load(){
  const d=await(await fetch('/api/directory')).json();
  if(d.error){q('#dirStatus').innerHTML='<p>🔒 '+escHtml(d.error)+'</p>';return;}
  const ports=Object.entries(d.ports||{}).map(([p,up])=>p+(up?' 🟢':' 🔴')).join(' · ');
  q('#dirStatus').innerHTML='<p>'+(d.provisioned?'🟢 <b>Active Directory running</b>':'🟠 <b>Not provisioned yet</b>')+
   ' · Realm <b>'+escHtml(d.realm||'—')+'</b> · Domain <b>'+escHtml(d.domain||'—')+'</b> · Host '+escHtml(d.hostname)+' ('+escHtml(d.ip)+')'+
   ' · Service '+escHtml(d.service)+'<br><span class=muted>Ports DNS/Kerberos/LDAP/SMB/LDAPS/GC: '+ports+'</span></p>'+
   (d.warnings||[]).map(w=>'<p>⚠️ '+escHtml(w)+'</p>').join('');
  q('#dirSetup').style.display=d.provisioned?'none':'';
  q('#dirManage').style.display=d.provisioned?'':'none';
  list('#dirUsers',d.users,'No domain users yet.'); list('#dirGroups',d.groups,'No groups.');
  list('#dirOus',d.ous,'No OUs.'); list('#dirComputers',d.computers,'No joined computers yet.');
  q('#dirPolicy').textContent=d.password_policy||''; q('#dirDns').textContent=(d.dns||[]).join('\n');
  const dom=(d.realm||'ad.example.com').toLowerCase();
  q('#dirJoin').innerHTML='<b>Windows (Pro/Enterprise):</b> set DNS server to <code>'+escHtml(d.ip)+'</code> (or DHCP option 6), then Settings → System → About → Domain or workgroup → Domain: <code>'+escHtml(dom)+'</code>, sign in as Administrator. <b>Linux:</b> <code>sudo apt install realmd sssd</code> then <code>sudo realm join '+escHtml(dom)+'</code> (workstations) — for a Samba file server use Winbind instead of SSSD. <b>Group Policy:</b> author GPOs in RSAT GPMC on a joined Windows PC; Samba stores/delivers them via SYSVOL.';
 }
 const wire=(id,action)=>{const f=q(id);if(f)f.onsubmit=async e=>{e.preventDefault();
   const data=Object.fromEntries(new FormData(e.target));if(action)data.action=action;
   const r=await post('/api/directory',data);
   q('#dirMsg').innerHTML='<p>'+escHtml(r.message||r.error||'')+'</p>';
   if(r.job)showJobPopup(r.job,'Provision Active Directory'); load();};};
 wire('#dirProvisionForm','provision'); wire('#dirUserForm','user-create');
 wire('#dirUserActionForm'); wire('#dirGroupForm','group-create');
 wire('#dirMemberForm'); wire('#dirOuForm','ou-create');
 wire('#dirPolicyForm','policy-set'); wire('#dirDnsForm');
 load();
}

async function initUsers(root){
 const q=s=>root.querySelector(s);
 const esc=t=>{const d=document.createElement('div');d.textContent=t??'';return d.innerHTML.replace(/"/g,'&quot;').replace(/'/g,'&#39;');};
 async function load(){
  const users=await(await fetch('/api/users')).json();
  if(!Array.isArray(users)){q('#userMsg').innerHTML='<p>'+esc(users.error||'Could not load users')+'</p>';return;}
  q('#userList').innerHTML=users.map(u=>
   `<tr><td><b>${esc(u.name)}</b>${u.locked?' 🔒':''}</td><td>${esc(u.uid)}</td><td>${esc(u.role)}</td>`+
   `<td>${esc((u.groups||[]).join(', '))}</td><td>${esc(u.shell)}</td><td>${esc(u.source)}</td><td>`+
   `<button class=ghost data-edit="${esc(u.name)}">Edit</button> `+
   (u.name!=='root'?`<button class=ghost style="color:#ff8fa3" data-del="${esc(u.name)}">Delete</button>`:'')+
   `</td></tr>`).join('');
  root.querySelectorAll('[data-edit]').forEach(b=>b.onclick=()=>{
   const u=users.find(x=>x.name===b.dataset.edit)||{name:b.dataset.edit,groups:[],shell:'/bin/bash'};
   openModule('useredit','Edit user — '+u.name,720,620);
   const body=document.querySelector('#win-useredit .winbody');
   body.innerHTML=`<h2>Edit user: ${esc(u.name)}</h2>
   <form id=userEditForm>
   <p><label>Username<br><input value="${esc(u.name)}" disabled></label></p>
   <p><label>UID / source<br><input value="${esc(u.uid)} · ${esc(u.source)}" disabled></label></p>
   <p><label>Home folder<br><input value="${esc(u.home||'')}" disabled></label></p>
   <p><label>Groups (comma-separated)<br><input name=groups value="${esc((u.groups||[]).join(','))}" style="width:100%"></label></p>
   <p><label>Shell<br><select name=shell>
     ${['/bin/bash','/bin/sh','/usr/sbin/nologin','/bin/false'].map(sh=>
       `<option ${u.shell===sh?'selected':''}>${sh}</option>`).join('')}</select></label></p>
   <p><label>New password (blank = unchanged; also sets SMB password)<br>
     <input name=password type=password style="width:100%"></label></p>
   <p><label><input type=checkbox name=lock value=1 ${u.locked?'checked':''}> Account locked</label></p>
   <div class=btnrow><button>Save changes</button>
   <button type=button class=ghost onclick="openModule('users','Users')">Back to Users</button></div>
   </form><div id=userEditMsg></div>`;
   body.querySelector('#userEditForm').onsubmit=async e=>{
    e.preventDefault();const d=Object.fromEntries(new FormData(e.target));
    const r=await post('/api/users',{action:'edit',name:u.name,groups:d.groups,shell:d.shell,
     password:d.password||'',lock:d.lock?'1':'',unlock:d.lock?'':'1'});
    body.querySelector('#userEditMsg').innerHTML='<p>'+esc(r.message||r.error||'')+'</p>';load();};
  });
  root.querySelectorAll('[data-del]').forEach(b=>b.onclick=async()=>{
   const name=b.dataset.del;
   const v=await kirraDialog({title:'Delete user '+name,icon:'👤',danger:true,okLabel:'Delete user',
    explain:'Deletes the account '+name+' (portal, SMB and SSH login). The home folder is kept on disk. This cannot be undone — type the username to confirm.',
    fields:[{name:'confirm',label:'Type the username to confirm',match:name,placeholder:name}]});
   if(!v)return;const c=v.confirm;
   const r=await post('/api/users',{action:'delete',name,confirm:c,keep_home:'1'});
   q('#userMsg').innerHTML='<p>'+esc(r.message||r.error||'')+'</p>';load();});
 }
 q('#userForm').onsubmit=async e=>{e.preventDefault();
  const data=Object.fromEntries(new FormData(e.target));data.action='create';
  const r=await post('/api/users',data);
  q('#userMsg').innerHTML='<p>'+esc(r.message||r.error||'')+'</p>';load();};
 const aclData=action=>{const d=Object.fromEntries(new FormData(q('#aclForm')));d.action=action;return d;};
 q('#aclForm').onsubmit=async e=>{e.preventDefault();
  const r=await post('/api/acl',aclData('set'));
  q('#aclOut').textContent=r.message||r.error||'';};
 q('#aclView').onclick=async()=>{const r=await post('/api/acl',aclData('get'));
  q('#aclOut').textContent=r.message||r.error||'';};
 q('#aclRemove').onclick=async()=>{const r=await post('/api/acl',aclData('remove'));
  q('#aclOut').textContent=r.message||r.error||'';};
 load();
}
async function initShell(root){
 const q=s=>root.querySelector(s); const out=q('#shellOut');
 let sid=null, timer=null;
 const stripAnsi=t=>t.replace(/\x1b\[[0-9;?]*[A-Za-z]/g,'').replace(/\x1b\][^\x07\x1b]*(\x07|\x1b\\)/g,'').replace(/\r/g,'');
 async function io(data){
  const body=new URLSearchParams({session:sid||'',data:data||''});
  const r=await fetch('/api/shell/io',{method:'POST',headers:{'X-KirraNAS':'1'},body});
  const j=await r.json();
  if(j.output){out.textContent+=stripAnsi(j.output);out.scrollTop=out.scrollHeight;}
  if(!j.ok){out.textContent+='\n['+(j.error||'shell error')+']\n';clearInterval(timer);}
 }
 async function start(){
  const r=await fetch('/api/shell/start',{method:'POST',headers:{'X-KirraNAS':'1'},body:new URLSearchParams({})});
  const j=await r.json(); sid=j.session;
  out.textContent=j.ok?'':'Shell failed: '+(j.error||'');
  clearInterval(timer); timer=setInterval(()=>io(''),700); io('');
 }
 q('#shellForm').onsubmit=e=>{e.preventDefault();const v=q('#shellIn').value;q('#shellIn').value='';io(v+'\n');};
 q('#shellCtrlC').onclick=()=>io('\x03');
 q('#shellRestart').onclick=start;
 start(); q('#shellIn').focus();
}
async function initStorage(root){
 const q=s=>root.querySelector(s); const selected=new Set(); let disks=[];
 function esc(t){const d=document.createElement('div');d.textContent=t??'';return d.innerHTML;}
 function card(d,inPool){
  const el=document.createElement('div');
  el.className='diskcard'+(d.in_use?' inuse':'')+(selected.has(d.name)?' selected':'');
  el.draggable=!d.in_use; el.dataset.name=d.name;
  el.innerHTML=`<div class=vhead><b>${d.rota?'💽':'⚡'} /dev/${esc(d.name)}</b>${badge(esc(d.size),'info')}${healthBadge(d.health)}${d.temp_c?badge(d.temp_c+'°C','info'):''}</div>
   <div>${esc(d.model||d.brand||'Disk')}</div>
   <div class=muted style="font-size:12px">${[d.brand&&d.model&&!d.model.startsWith(d.brand)?d.brand:'',d.serial?'S/N '+d.serial:'',d.firmware?'FW '+d.firmware:'',d.tran?d.tran.toUpperCase():'',d.rota?'HDD':'SSD',d.power_on_hours?d.power_on_hours+'h powered':''].filter(Boolean).map(esc).join(' · ')}</div>`+
   (d.in_use?`<div>${badge('⚠ In use','warn')} <span class=muted>${esc(d.in_use)}</span></div>`:`<div class=muted>${inPool?'✅ In new pool — tap to remove':'🟢 Free — drag or tap to add'}</div>`);
  el.onclick=()=>{if(d.in_use)return; selected.has(d.name)?selected.delete(d.name):selected.add(d.name); render();};
  el.ondragstart=e=>e.dataTransfer.setData('text/plain',d.name);
  return el;
 }
 function summary(){
  const chosen=disks.filter(d=>selected.has(d.name));
  const raid=q('#raidSel').value, fs=q('#fsSel').value;
  const min={single:1,mirror:2,raidz1:3,raid10:4}[raid];
  let usable=0; const sizes=chosen.map(d=>d.size_bytes||0);
  if(sizes.length){const mn=Math.min(...sizes);
   usable=raid==='single'?sizes.reduce((a,b)=>a+b,0):raid==='mirror'?mn:raid==='raidz1'?mn*(sizes.length-1):mn*sizes.length/2;}
  const ok=chosen.length>=min && !(fs==='ext4'&&chosen.length>1);
  q('#poolSummary').innerHTML=chosen.length?
   `Selected: <b>${chosen.map(d=>'/dev/'+d.name).join(', ')}</b><br>Protection: ${raid} · Filesystem: ${fs}<br>Usable ≈ <b>${fmt(usable)}</b>`+
   (chosen.length<min?`<br>⚠ ${raid} needs at least ${min} disks`:'')+
   (fs==='ext4'&&chosen.length>1?'<br>⚠ ext4 uses one disk — choose btrfs/ZFS for multiple':'')
   :'No disks selected yet.';
  q('#poolForm').querySelector('button').disabled=!ok;
 }
 function render(){
  const avail=q('#diskCards'), drop=q('#poolDrop');
  avail.innerHTML=''; drop.innerHTML='';
  disks.filter(d=>!selected.has(d.name)).forEach(d=>avail.appendChild(card(d,false)));
  const chosen=disks.filter(d=>selected.has(d.name));
  if(!chosen.length)drop.innerHTML='<p class=muted>Drag disks here</p>';
  chosen.forEach(d=>drop.appendChild(card(d,true)));
  summary();
 }
 const drop=q('#poolDrop');
 drop.ondragover=e=>{e.preventDefault();drop.classList.add('dragover');};
 drop.ondragleave=()=>drop.classList.remove('dragover');
 drop.ondrop=e=>{e.preventDefault();drop.classList.remove('dragover');
  const n=e.dataTransfer.getData('text/plain');const d=disks.find(x=>x.name===n);
  if(d&&!d.in_use){selected.add(n);render();}};
 q('#diskCards').ondragover=e=>e.preventDefault();
 q('#diskCards').ondrop=e=>{e.preventDefault();selected.delete(e.dataTransfer.getData('text/plain'));render();};
 q('#raidSel').onchange=summary; q('#fsSel').onchange=summary;
 async function loadStorageOverview(){
  const el=q('#fsMgr'); if(!el)return;
  const z=await(await fetch('/api/storage')).json();
  q('#storageWarn').innerHTML=(z.warnings||[]).map(w=>`<div class=vcard style="border-color:${w.level==='critical'?'#ff8fa3':'#e8b64c'}"><b>${w.level==='critical'?'🔴':'🟠'} ${esc(w.text)}</b></div>`).join('');
  const actBtn=(f,a,label)=>f.capabilities.includes(a)?`<button class=ghost onclick="fsAct('${esc(f.name)}','${a}')">${label}</button> `:'';
  el.innerHTML='<table><tr><th>Device</th><th>Type</th><th>Filesystem</th><th>Label</th><th>Size</th><th>Used</th><th>Mount</th><th>Safe actions</th></tr>'+
   (z.filesystems||[]).map(f=>`<tr><td>/dev/${esc(f.name)}${f.removable?' 🔌':''}</td><td>${esc(f.type)}</td><td>${esc(f.fstype||'—')}</td><td>${esc(f.label||'')}</td><td>${esc(f.size)}</td><td>${f.pct!=null?f.pct+'%'+(f.inode_pct!=null?' · inodes '+f.inode_pct+'%':''):'—'}</td><td>${esc(f.mountpoint||'—')}</td><td>`+
    actBtn(f,'label','Label')+actBtn(f,'check','Check')+actBtn(f,'trim','TRIM')+actBtn(f,'resize-grow','Grow')+actBtn(f,'defrag','Defrag')+
    (f.capabilities.includes('discovery')?'<span class=muted>discovery only</span>':'')+'</td></tr>').join('')+'</table>';
  const missing=Object.entries(z.tools||{}).filter(([t,ok])=>!ok);
  q('#blockLayers').innerHTML=
   `<div class=vcard><b>🧩 RAID / LVM / LUKS / Swap</b>${kv([
     ['md RAID arrays',esc((z.raid.arrays||[]).map(a=>a.name+' '+a.level).join(', ')||'none detected')],
     ['LVM',esc(((z.lvm.vgs||[]).length)+' volume group(s), '+((z.lvm.lvs||[]).length)+' logical volume(s)')],
     ['LUKS encrypted',esc((z.luks||[]).map(x=>'/dev/'+x.name).join(', ')||'none detected')],
     ['Swap',esc((z.swap||[]).map(x=>x.name+' '+x.size).join(', ')||'none active')],
     ['Missing tools',esc(missing.length?missing.map(([t])=>t+' ('+z.tool_packages[t]+')').join(', '):'none — all storage tools installed')]])}
    <p class=muted>RAID/LVM/LUKS are discovered and protected from formatting here. Creating or unlocking them is not a portal button yet — see Help → Storage for the safe roadmap.</p></div>`;
 }
 window.fsAct=async(name,a)=>{
  let data={action:a,partition:name};
  if(a==='label'){
   const v=await kirraDialog({title:'Label /dev/'+name,icon:'🏷️',okLabel:'Set label',
    explain:'Sets the filesystem label shown in Disk Manager and used by fstab LABEL= mounts. Some filesystems must be unmounted first — KirraNAS will tell you.',
    fields:[{name:'label',label:'New label',required:true,help:'Short name, e.g. backup. Length limits depend on the filesystem.'}]});
   if(!v)return; data.label=v.label;
  }else if(a==='resize-grow'){
   const v=await kirraDialog({title:'Grow filesystem /dev/'+name,icon:'📈',danger:true,okLabel:'Grow filesystem',
    explain:'Grows the filesystem to fill its partition (after enlarging the partition or replacing with a bigger disk). Grow-only — KirraNAS never shrinks. Type the device name to confirm.',
    fields:[{name:'confirm',label:'Type the device name to confirm',match:name,placeholder:name}]});
   if(!v)return; data.confirm=v.confirm;
  }else if(a==='check'){
   if(!await kirraConfirm('Read-only check /dev/'+name+'?','The filesystem must be unmounted. This checks only — it never repairs or changes anything.','Check (read-only)',false,'🩺'))return;
  }
  const r=await post('/api/disks/action',data);
  q('#poolMsg').innerHTML='<p>'+esc(r.message||r.error||'').replaceAll('\n','<br>')+'</p>';
  loadStorageOverview(); loadPools();
 };
 q('#storageRefresh').onclick=loadStorageOverview;
 q('#diskRescan').onclick=async()=>{const r=await post('/api/disks/action',{action:'rescan'});
  q('#poolMsg').innerHTML='<p>'+esc(r.message||r.error||'')+'</p>';
  disks=await(await fetch('/api/disks')).json();render();dmLoad();loadStorageOverview();};
 loadStorageOverview();
 async function loadPools(){
  const pools=await(await fetch('/api/pools')).json();
  q('#poolList').innerHTML=pools.length?pools.map(p=>
   `<div class=vcard><div class=donutwrap>${p.total_bytes?donutSvg(p.pct):''}<div style="flex:1;min-width:220px"><div class=vhead><b>🗄️ ${esc(p.name)}</b>${badge(esc((p.fs||'').toUpperCase()),'info')}${p.raid?badge(esc(p.raid),'info'):''}${p.mounted?badge('🟢 mounted','ok'):badge('⏸ not mounted','warn')}</div>`+
   `<div class=muted>${esc(p.mountpoint)} · disks ${(p.disks||[]).map(d=>'/dev/'+esc(d)).join(', ')||'—'}</div>`+
   (p.total_bytes?capBar(p.used_bytes,p.total_bytes):'')+`</div></div>`+
   (p.mounted?`<button class=ghost onclick="poolAction('${esc(p.name)}','unmount')">Unmount</button>`
             :`<button class=ghost onclick="poolAction('${esc(p.name)}','mount')">Mount</button>`)+
   ` <button class=ghost onclick="poolMaint('${esc(p.name)}','status')">Status</button>`+
   ` <button class=ghost onclick="poolMaint('${esc(p.name)}','scrub')">Scrub</button>`+
   (p.fs==='btrfs'?` <button class=ghost onclick="poolMaint('${esc(p.name)}','balance')">Balance</button>`:'')+
   (['ext4','xfs','ntfs','exfat','vfat','f2fs'].includes(p.fs)?` <button class=ghost onclick="poolMaint('${esc(p.name)}','trim')">TRIM</button>`:'')+
   ((p.fs==='zfs'||p.fs==='btrfs')?` <button class=ghost onclick="poolExport('${esc(p.name)}','${esc(p.fs)}')">📤 Export pool</button>`:'')+
   ` <button class=ghost style="color:#ff8fa3" onclick="poolDestroy('${esc(p.name)}')">Destroy pool</button></div>`).join('')
   :'<p class=muted>No pools created yet.</p>';
 }

 async function loadZfs(){
  const z=await(await fetch('/api/zfs')).json(); const el=q('#zfsMgr'); if(!el)return;
  if(!z.pools.length){el.innerHTML='';return;}
  el.innerHTML='<h3>🗄️ ZFS Manager — health, datasets & snapshots</h3>'+
   z.pools.map(p=>`<div class=vcard><div class=donutwrap>${donutSvg(parseFloat(p.cap)||0)}<div style="flex:1;min-width:220px"><div class=vhead><b>🗄️ ${esc(p.name)}</b>${healthBadge(p.health)}${badge('frag '+esc(p.frag),'info')}</div>${capBar(parseFloat(p.alloc)*({K:1e3,M:1e6,G:1e9,T:1e12}[p.alloc.slice(-1)]||1),parseFloat(p.size)*({K:1e3,M:1e6,G:1e9,T:1e12}[p.size.slice(-1)]||1))}<div class=muted>${esc(p.scan)}<br>${esc(p.errors)}</div></div></div><button class=ghost onclick="zfsAct({action:'pool-props',pool:'${esc(p.name)}',autotrim:'on',autoexpand:'on'})">Enable autotrim + autoexpand</button> <button class=ghost onclick="zfsClear('${esc(p.name)}')">Clear error counts</button><br>Scrub schedule: <button class=ghost onclick="zfsAct({action:'scrub-schedule',pool:'${esc(p.name)}',schedule:'weekly'})">Weekly</button> <button class=ghost onclick="zfsAct({action:'scrub-schedule',pool:'${esc(p.name)}',schedule:'monthly'})">Monthly</button> <button class=ghost onclick="zfsAct({action:'scrub-schedule',pool:'${esc(p.name)}',schedule:'off'})">Off</button></div>`).join('')+
   '<h4>Datasets</h4>'+z.datasets.map(d=>`<div class=vcard><div class=vhead><b>📂 ${esc(d.name)}</b>${badge(esc(d.compression),'info')}</div>${kv([['Used',esc(d.used)],['Available',esc(d.avail)],['Mount',esc(d.mountpoint)],['Quota',esc(d.quota)],['Recordsize',esc(d.recordsize)],['atime',esc(d.atime)]])}<button class=ghost onclick="zfsSnap('${esc(d.name)}')">📸 Snapshot now</button> <button class=ghost onclick="zfsProps('${esc(d.name)}')">Properties</button> <button class=ghost onclick="zfsSnapSched('${esc(d.name)}')">Snapshot schedule</button> <button class=ghost onclick="zfsRename('${esc(d.name)}')">Rename</button> <button class=ghost style="color:#ff8fa3" onclick="zfsDestroyDs('${esc(d.name)}')">Destroy dataset</button></div>`).join('')+
   `<p><input id=newDs placeholder="tank/photos" size=24> <button class=ghost onclick="zfsAct({action:'dataset-create',dataset:document.getElementById('newDs').value})">Create dataset</button> <button class=ghost onclick="zfsZvol()">Create zvol (block device)</button></p>`+
   '<h4>Snapshots</h4>'+(z.snapshots.length?z.snapshots.map(sn=>`<div class=poolcard><b>${esc(sn.name)}</b> · used ${esc(sn.used)} · ${esc(sn.creation)}<br><button class=ghost onclick="zfsClone('${esc(sn.name)}')">Clone</button> <button class=ghost onclick="zfsConfirm('snapshot-rollback','${esc(sn.name)}')">Rollback</button> <button class=ghost style="color:#ff8fa3" onclick="zfsConfirm('snapshot-destroy','${esc(sn.name)}')">Destroy</button></div>`).join(''):'<p class=muted>No snapshots yet.</p>');
 }
 window.zfsAct=async data=>{const r=await post('/api/zfs/action',data);q('#poolMsg').innerHTML='<p>'+esc(r.message||r.error||'').replaceAll('\n','<br>')+'</p>';loadZfs();};
 window.zfsSnap=async ds=>{const v=await kirraDialog({title:'Snapshot '+ds,icon:'📸',okLabel:'Create snapshot',explain:'A snapshot is an instant, space-efficient copy of this dataset as it is right now. It lives on the same pool — keep KirraBackup off-site too.',fields:[{name:'label',label:'Snapshot label',value:'manual-'+new Date().toISOString().slice(0,10),required:true,help:'Short name, e.g. before-upgrade. Letters, numbers and dashes.'}]});if(v)zfsAct({action:'snapshot-create',dataset:ds,label:v.label});};
 window.zfsProps=async ds=>{const v=await kirraDialog({title:'Dataset properties — '+ds,icon:'🗄️',okLabel:'Apply properties',
 explain:'Compression saves space transparently and usually speeds up reads. Changes apply to new data; existing data is rewritten gradually as it changes.',
 fields:[{name:'compression',label:'Compression',type:'select',value:'lz4',options:[
   ['lz4','lz4 — recommended','Fastest, very low CPU. Best all-round choice for a NAS.'],
   ['zstd','zstd — smaller files','Better compression ratio than lz4, a bit more CPU. Good for documents/backups.'],
   ['gzip','gzip — maximum ratio','Slowest, highest CPU. Only for cold/archive data.'],
   ['off','off — no compression','For already-compressed media (video/photos) where compression gains nothing.']]},
  {name:'quota',label:'Quota',value:'none',help:'Maximum space for this dataset, e.g. 500G or 2T. none = no limit.'},
  {name:'recordsize',label:'Record size',type:'select',value:'128K',options:[
   ['128K','128K — general files','Default. Good for documents and mixed files.'],
   ['1M','1M — media / large files','Better for movies, ISOs and backups.'],
   ['16K','16K — databases / VMs','Small random writes (databases, virtual disks).'],
   ['64K','64K','Middle ground for mixed workloads.'],
   ['512K','512K','Large sequential files.']]}]});
 if(v)zfsAct({action:'dataset-props',dataset:ds,compression:v.compression,quota:v.quota||'',recordsize:v.recordsize||''});};
 window.zfsSnapSched=async ds=>{const v=await kirraDialog({title:'Snapshot schedule — '+ds,icon:'📸',okLabel:'Save schedule',
 explain:'Automatic snapshots protect against accidental deletes and ransomware. Old auto snapshots beyond the keep count are deleted automatically.',
 fields:[{name:'schedule',label:'Take a snapshot',type:'select',value:'daily',options:[
   ['hourly','Hourly','Best protection for busy folders; snapshots are space-efficient.'],
   ['daily','Daily — recommended','Good balance for home/family data.'],
   ['weekly','Weekly','Light protection, minimal space.'],
   ['off','Off','No automatic snapshots. Manual snapshots still work.']]},
  {name:'keep',label:'Keep how many auto snapshots',type:'number',value:'14',min:1,help:'Older auto snapshots are pruned. Ignored when schedule is Off.'}]});
 if(v)zfsAct({action:'snapshot-schedule',dataset:ds,schedule:v.schedule,keep:v.schedule==='off'?'':v.keep});};
 window.zfsClone=async sn=>{const v=await kirraDialog({title:'Clone snapshot',icon:'📂',okLabel:'Clone',explain:'Creates a writable copy of '+sn+' as a new dataset. It starts sharing the snapshot data, so it uses almost no extra space until files change.',fields:[{name:'target',label:'New dataset name',required:true,placeholder:'tank/photos-copy',help:'Full dataset path: pool/name.'}]});if(v)zfsAct({action:'snapshot-clone',snapshot:sn,target:v.target});};
 window.zfsConfirm=async(a,sn)=>{const rb=a==='snapshot-rollback';
 const v=await kirraDialog({title:(rb?'Rollback to snapshot':'Destroy snapshot'),icon:'📸',danger:true,
  okLabel:rb?'Rollback':'Destroy snapshot',
  explain:rb?('Returns the dataset to exactly how it was in '+sn+'. Everything changed since — including newer snapshots — is lost. Type the full snapshot name to confirm.')
            :('Permanently deletes snapshot '+sn+'. The live dataset is not touched, but you lose this restore point. Type the full snapshot name to confirm.'),
  fields:[{name:'confirm',label:'Type the full snapshot name to confirm',match:sn,placeholder:sn}]});
 if(v)zfsAct({action:a,snapshot:sn,confirm:v.confirm});};
 window.zfsClear=async pool=>{const v=await kirraDialog({title:'Clear error counts — '+pool,icon:'🗄️',danger:true,okLabel:'Clear errors',explain:'Resets ZFS error counters after you have fixed the cause (replaced disk, cable). It does not repair data — run a scrub after. Type the pool name to confirm.',fields:[{name:'confirm',label:'Type the pool name to confirm',match:pool,placeholder:pool}]});if(v)zfsAct({action:'clear-errors',pool:pool,confirm:v.confirm});};
 window.zfsRename=async ds=>{const v=await kirraDialog({title:'Rename dataset '+ds,icon:'📂',okLabel:'Rename',explain:'Renames the dataset (mountpoint follows). Shares/apps using the old path need updating.',fields:[{name:'target',label:'New dataset name',required:true,placeholder:'tank/photos-2026'}]});if(v)zfsAct({action:'dataset-rename',dataset:ds,target:v.target});};
 window.zfsDestroyDs=async ds=>{const v=await kirraDialog({title:'Destroy dataset '+ds,icon:'📂',danger:true,okLabel:'Destroy dataset',explain:'Permanently destroys this dataset and all its snapshots. Type the full dataset name to confirm.',fields:[{name:'confirm',label:'Type the dataset name to confirm',match:ds,placeholder:ds}]});if(v)zfsAct({action:'dataset-destroy',dataset:ds,confirm:v.confirm});};
 window.zfsZvol=async()=>{const v=await kirraDialog({title:'Create zvol',icon:'💽',okLabel:'Create zvol',explain:'A zvol is a block device inside the pool (for VMs/iSCSI). It reserves space as it fills.',fields:[{name:'dataset',label:'Zvol name',required:true,placeholder:'tank/vm-disk1'},{name:'size',label:'Size',required:true,placeholder:'100G',help:'e.g. 100G or 2T.'}]});if(v)zfsAct({action:'zvol-create',dataset:v.dataset,size:v.size});};
 loadZfs();

 async function loadImportable(){
  const el=q('#importPools'); if(!el)return;
  const found=await(await fetch('/api/pools/importable')).json();
  el.innerHTML='<h3>📥 Import an existing pool</h3>'+(found.length?
   '<p class=muted>These ZFS/btrfs pools were found on attached disks and are not managed by KirraNAS yet. Importing never formats — data stays exactly as it is.</p>'+
   found.map(p=>`<div class=vcard><div class=vhead><b>🗄️ ${esc(p.name)}</b>${badge(esc((p.fs||'').toUpperCase()),'info')}${p.state?badge(esc(p.state),'warn'):''}${p.name_taken?badge('⚠ name already registered','warn'):''}</div><div class=muted>Devices: ${(p.devices||[]).map(esc).join(', ')||'—'}${p.action?'<br>'+esc(p.action):''}</div><button class=ghost ${p.name_taken?'disabled':''} onclick="poolImport('${esc(p.fs)}','${esc(p.id)}','${esc(p.name)}')">📥 Import pool</button></div>`).join('')
   :'<p class=muted>No unmanaged ZFS/btrfs pools detected on attached disks. Attach disks from another NAS/system and re-open Storage to import them here.</p>');
 }
 window.poolImport=async(fs,id,name)=>{
  const v=await kirraDialog({title:'Import '+fs.toUpperCase()+' pool '+name,icon:'📥',okLabel:'Import pool',
   explain:'Imports the existing pool and mounts it at /srv/'+name+'. Nothing is formatted and no data is changed. Only force-import a ZFS pool if the other system that used it is switched off for good — forcing while it is still running can corrupt the pool.',
   fields:[{name:'confirm',label:'Type the pool name to confirm',match:name,placeholder:name},
           {name:'force',label:'Force (ZFS only, last resort) — type FORCE or leave blank',placeholder:'leave blank normally'}]});
  if(!v)return;
  const r=await post('/api/pools/import',{fs:fs,id:id,confirm:v.confirm,force:v.force||''});
  q('#poolMsg').innerHTML='<p>'+esc(r.message||r.error||'').replaceAll('\n','<br>')+'</p>';
  loadPools();loadImportable();loadZfs();loadBtrfs();};
 window.poolExport=async(name,fs)=>{
  const v=await kirraDialog({title:'Export '+fs.toUpperCase()+' pool '+name,icon:'📤',okLabel:'Export pool',
   explain:'Safely unmounts and unregisters the pool so the disks can move to another system. Data is NOT deleted — import it there (or back here) to use it again. Stop apps/shares using the pool first; export refuses while busy.',
   fields:[{name:'confirm',label:'Type the pool name to confirm',match:name,placeholder:name},
           {name:'force',label:'Force (ZFS only) — type FORCE or leave blank',placeholder:'leave blank normally'}]});
  if(!v)return;
  const r=await post('/api/pools/export',{pool:name,confirm:v.confirm,force:v.force||''});
  q('#poolMsg').innerHTML='<p>'+esc(r.message||r.error||'').replaceAll('\n','<br>')+'</p>';
  loadPools();loadImportable();loadZfs();loadBtrfs();};
 loadImportable();
 async function loadBtrfs(){
  const z=await(await fetch('/api/btrfs')).json(); const el=q('#btrfsMgr'); if(!el)return;
  if(!z.pools.length){el.innerHTML='';return;}
  el.innerHTML='<h3>🌿 Btrfs Manager — subvolumes, snapshots & compression</h3>'+
   z.pools.map(p=>`<div class=vcard><div class=donutwrap>${p.total_bytes?donutSvg(p.pct):''}<div style="flex:1;min-width:240px"><div class=vhead><b>🌿 ${esc(p.name)}</b>${badge('btrfs','ok')}${badge(esc(p.compression),'info')}${(p.scrub_state||'').includes('no errors')?badge('🟢 scrub clean','ok'):badge('🟠 scrub','warn')}</div><div class=muted>${esc(p.mountpoint)}${p.device_list&&p.device_list.length?' · '+p.device_list.map(esc).join(', '):''}</div>${p.total_bytes?capBar(p.used_bytes,p.total_bytes):''}</div></div>${kv([['Scrub',esc(p.scrub_state||'—')],['Balance',esc(p.balance_state||'—')],['Compression',esc(p.compression)],['Devices',esc((p.device_list||[]).join(', ')||'—')]])}<details class=raw><summary>Technical details</summary><pre>${esc(p.usage)}\nScrub: ${esc(p.scrub)}\nBalance: ${esc(p.balance)}\nQuota: ${esc(p.quota)}\n${esc(p.dedup)}</pre></details>Scrub schedule: <button class=ghost onclick="btrfsAct({action:'scrub-schedule',pool:'${esc(p.name)}',schedule:'weekly'})">Weekly</button> <button class=ghost onclick="btrfsAct({action:'scrub-schedule',pool:'${esc(p.name)}',schedule:'off'})">Off</button> Balance schedule: <button class=ghost onclick="btrfsAct({action:'balance-schedule',pool:'${esc(p.name)}',schedule:'monthly'})">Monthly</button> <button class=ghost onclick="btrfsAct({action:'balance-schedule',pool:'${esc(p.name)}',schedule:'off'})">Off</button><br><button class=ghost onclick="btrfsDevice('${esc(p.name)}','device-add')">Add disk</button> <button class=ghost onclick="btrfsDevice('${esc(p.name)}','device-remove')">Remove disk</button> <button class=ghost onclick="btrfsReplace('${esc(p.name)}')">Replace disk</button> <button class=ghost onclick="btrfsConvert('${esc(p.name)}')">Convert RAID profile</button> <button class=ghost onclick="btrfsAct({action:'resize-max',pool:'${esc(p.name)}'})">Grow to fill disks</button> <button class=ghost onclick="btrfsAct({action:'scrub-cancel',pool:'${esc(p.name)}'})">Cancel scrub</button></div>`).join('')+
   '<h4>Subvolumes & snapshots</h4>'+(z.subvolumes.length?z.subvolumes.map(s=>`<div class=poolcard><b>${esc(s.path)}</b> ${s.readonly?'📸 snapshot (readonly)':'subvolume'}<br>`+(s.readonly?`<button class=ghost onclick="btrfsRollback('${esc(s.path)}')">Rollback</button> <button class=ghost onclick="btrfsSend('${esc(s.path)}')">Replicate (send/receive)</button>`:`<button class=ghost onclick="btrfsSnap('${esc(s.path)}')">📸 Snapshot now</button> <button class=ghost onclick="btrfsProps('${esc(s.path)}')">Compression</button> <button class=ghost onclick="btrfsQuota('${esc(s.path)}')">Quota</button> <button class=ghost onclick="btrfsSnapSched('${esc(s.path)}')">Snapshot schedule</button>`)+` <button class=ghost style="color:#ff8fa3" onclick="btrfsDelete('${esc(s.path)}')">Delete</button></div>`).join(''):'<p class=muted>No subvolumes yet — create one below (e.g. photos, documents) to snapshot them separately.</p>')+
   `<p><input id=newSub placeholder="/srv/tank/photos" size=28> <button class=ghost onclick="btrfsAct({action:'subvolume-create',path:document.getElementById('newSub').value})">Create subvolume</button></p>`;
 }
 window.btrfsAct=async data=>{const r=await post('/api/btrfs/action',data);q('#poolMsg').innerHTML='<p>'+esc(r.message||r.error||'').replaceAll('\\n','<br>')+'</p>';loadBtrfs();};
 window.btrfsSnap=async p=>{const v=await kirraDialog({title:'Snapshot '+p,icon:'📸',okLabel:'Create snapshot',explain:'A readonly snapshot of this subvolume as it is right now, stored in .kirra-snapshots. Instant and space-efficient — but on the same pool, so keep KirraBackup off-site too.',fields:[{name:'label',label:'Snapshot label',value:'manual-'+new Date().toISOString().slice(0,10),required:true,help:'Short name, e.g. before-upgrade.'}]});if(v)btrfsAct({action:'snapshot-create',path:p,label:v.label});};
 window.btrfsProps=async p=>{const v=await kirraDialog({title:'Compression — '+p,icon:'🌿',okLabel:'Apply compression',
 explain:'Compression saves space transparently. It applies to new/changed data; run a defrag to recompress existing files.',
 fields:[{name:'compression',label:'Compression',type:'select',value:'zstd:3',options:[
  ['zstd:3','zstd:3 — recommended','KirraNAS default. Good ratio, low CPU.'],
  ['zstd:1','zstd:1 — fastest zstd','Light compression, minimal CPU.'],
  ['zstd:15','zstd:15 — maximum','Smallest files, much more CPU. For archives/backups.'],
  ['lzo','lzo — very fast','Older, faster, lower ratio.'],
  ['zlib:6','zlib:6','Slow, for cold data only.'],
  ['none','none — no compression','For already-compressed media (video/photos).']]}]});
 if(v)btrfsAct({action:'props',path:p,compression:v.compression});};
 window.btrfsQuota=async p=>{const v=await kirraDialog({title:'Quota — '+p,icon:'🌿',okLabel:'Apply quota',explain:'Caps how much space this subvolume may use, so one folder cannot fill the whole pool.',fields:[{name:'limit',label:'Quota limit',value:'none',help:'e.g. 500G or 2T. none removes the limit.'}]});if(v)btrfsAct({action:'quota',path:p,limit:v.limit});};
 window.btrfsSnapSched=async p=>{const v=await kirraDialog({title:'Snapshot schedule — '+p,icon:'📸',okLabel:'Save schedule',
 explain:'Automatic snapshots protect against accidental deletes and ransomware. Old auto snapshots beyond the keep count are deleted automatically.',
 fields:[{name:'schedule',label:'Take a snapshot',type:'select',value:'daily',options:[
   ['hourly','Hourly','Best protection for busy folders.'],
   ['daily','Daily — recommended','Good balance for home/family data.'],
   ['weekly','Weekly','Light protection, minimal space.'],
   ['off','Off','No automatic snapshots. Manual snapshots still work.']]},
  {name:'keep',label:'Keep how many auto snapshots',type:'number',value:'14',min:1,help:'Older auto snapshots are pruned. Ignored when schedule is Off.'}]});
 if(v)btrfsAct({action:'snapshot-schedule',path:p,schedule:v.schedule,keep:v.schedule==='off'?'':v.keep});};
 window.btrfsDelete=async p=>{const v=await kirraDialog({title:'Delete subvolume/snapshot',icon:'🌿',danger:true,okLabel:'Delete',explain:'Permanently deletes '+p+' and everything in it. This cannot be undone. Type the full path to confirm.',fields:[{name:'confirm',label:'Type the full path to confirm',match:p,placeholder:p}]});if(v)btrfsAct({action:'subvolume-delete',path:p,confirm:v.confirm});};
 window.btrfsRollback=async p=>{const v=await kirraDialog({title:'Rollback snapshot',icon:'📸',danger:true,okLabel:'Rollback',
 explain:'Restores '+p+' over the target subvolume. The current version is kept as .pre-rollback, so you can undo. Type the snapshot path to confirm.',
 fields:[{name:'target',label:'Restore to subvolume path',required:true,placeholder:'/srv/tank/photos'},
         {name:'confirm',label:'Type the snapshot path to confirm',match:p,placeholder:p}]});
 if(v)btrfsAct({action:'snapshot-rollback',snapshot:p,target:v.target,confirm:v.confirm});};
 window.btrfsSend=async p=>{const v=await kirraDialog({title:'Replicate snapshot',icon:'🌿',okLabel:'Replicate',explain:'Copies snapshot '+p+' to a folder on another pool or a mounted NAS share (send/receive) — a second copy if this pool dies.',fields:[{name:'dest',label:'Destination folder',value:'/mnt/backup',required:true,help:'Under /srv (another pool) or /mnt (mounted share).'}]});if(v)btrfsAct({action:'send-receive',snapshot:p,dest:v.dest});};
 window.btrfsDevice=async(pool,a)=>{const add=a==='device-add';
 const v=await kirraDialog({title:(add?'Add disk to pool ':'Remove disk from pool ')+pool,icon:'💽',danger:true,
  okLabel:add?'Add disk':'Remove disk',
  explain:add?'The disk is formatted into the pool — everything on it is lost. Run Balance afterwards so data spreads onto it. Type the disk name twice to confirm.'
             :'Data is moved off the disk, then it leaves the pool. The pool must have enough free space on the remaining disks. Type the disk name twice to confirm.',
  fields:[{name:'disk',label:'Disk name',required:true,placeholder:'sdd',help:'As shown in Disk Manager, e.g. sdd (not /dev/sdd).'},
          {name:'confirm',label:'Type the disk name again to confirm',required:true,placeholder:'sdd'}]});
 if(!v)return;
 if(v.confirm!==v.disk){await kirraAlert('Disk name does not match','The two disk names differ, so nothing was changed. Try again and type the same disk name in both fields.','⚠️');return;}
 btrfsAct({action:a,pool:pool,disk:v.disk,confirm:v.confirm});};
 window.btrfsReplace=async pool=>{const v=await kirraDialog({title:'Replace disk in pool '+pool,icon:'💽',danger:true,okLabel:'Replace disk',
 explain:'Copies everything from the old disk to the new disk, then removes the old one. The new disk is formatted — everything on it is lost. Type the new disk name again to confirm.',
 fields:[{name:'old',label:'Old disk (being replaced)',required:true,placeholder:'sdc'},
         {name:'disk',label:'New disk',required:true,placeholder:'sdd'},
         {name:'confirm',label:'Type the new disk name again to confirm',required:true,placeholder:'sdd'}]});
 if(!v)return;
 if(v.confirm!==v.disk){await kirraAlert('Disk name does not match','The confirmation does not match the new disk name, so nothing was changed.','⚠️');return;}
 btrfsAct({action:'device-replace',pool:pool,old:v.old,disk:v.disk,confirm:v.confirm});};
 window.btrfsConvert=async pool=>{const v=await kirraDialog({title:'Convert RAID profile — '+pool,icon:'🌿',danger:true,okLabel:'Convert (balance)',explain:'Rewrites data/metadata to the new profile with a balance. The pool stays online but slower during conversion. Type the pool name to confirm.',fields:[{name:'profile',label:'New profile',type:'select',value:'raid1',options:[['raid1','RAID1 mirror','Survives 1 disk failure.'],['raid10','RAID10','Speed + mirror, 4+ disks.'],['single','Single','No protection, full space.'],['raid5','RAID5','Parity, survives 1 failure (btrfs RAID5/6 write-hole caution).'],['raid6','RAID6','Parity, survives 2 failures (same caution).']]},{name:'confirm',label:'Type the pool name to confirm',match:pool,placeholder:pool}]});if(v)btrfsAct({action:'balance-convert',pool:pool,profile:v.profile,confirm:v.confirm});};
 loadBtrfs();
 window.poolAction=async(name,action)=>{const un=action==='unmount';if(await kirraConfirm((un?'Unmount':'Mount')+' pool '+name+'?',un?'Files on this pool become unavailable to shares and apps until you mount it again. Data is not touched.':'Makes the pool available again under /srv/'+name+'.',un?'Unmount':'Mount',un,'🗄️')){await post('/api/pools/'+name+'/'+action,{});loadPools();}};
 window.poolMaint=async(name,action)=>{const r=await post('/api/pools/maintenance',{pool:name,action});
  q('#poolMsg').innerHTML='<p>'+esc(r.message||r.error||'').replaceAll('\n','<br>')+'</p>';};
 window.poolDestroy=async(name)=>{
  const v=await kirraDialog({title:'Destroy pool '+name,icon:'🗄️',danger:true,okLabel:'Destroy pool',
   explain:'Unmounts the pool and wipes its disks. ALL data on the pool is lost. Back up first. Type the pool name to confirm.',
   fields:[{name:'confirm',label:'Type the pool name to confirm',match:name,placeholder:name}]});
  if(!v)return;const c=v.confirm;
  const r=await post('/api/pools/destroy',{pool:name,confirm:c});
  q('#poolMsg').innerHTML='<p>'+esc(r.message||r.error||'').replaceAll('\n','<br>')+'</p>';
  disks=await(await fetch('/api/disks')).json();render();loadPools();};
 q('#poolForm').onsubmit=async e=>{e.preventDefault();
  const data=Object.fromEntries(new FormData(e.target));
  data.disks=[...selected].join(',');
  if(!await kirraConfirm('Create pool — disks will be formatted','This FORMATS '+data.disks+'. All data on them will be lost. Double-check these are the right disks (brand/serial in Disk Manager).','Format and create pool',true,'🗄️'))return;
  const r=await post('/api/pool',data);
  if(!r.ok||!r.job){q('#poolMsg').innerHTML='<p>'+esc(r.error||r.message||'').replaceAll('\n','<br>')+'</p>';return;}
  const box=q('#poolProgress');box.style.display='block';box.scrollIntoView({behavior:'smooth',block:'center'});
  q('#poolMsg').innerHTML='';
  const timer=setInterval(async()=>{
   const j=await(await fetch('/api/jobs/'+r.job)).json();
   q('#poolBar').style.width=(j.pct||0)+'%';
   q('#poolStage').textContent=(j.stage||'')+' '+(j.pct||0)+'%';
   if(j.done){clearInterval(timer);
    q('#poolMsg').innerHTML='<div style="border:1px solid '+(j.ok?'#3ddc97':'#ff8fa3')+';border-radius:12px;padding:12px;margin:10px 0"><b>'+(j.ok?'✅ Pool created':'❌ Pool creation failed')+'</b><p>'+esc(j.message||'').replaceAll('\n','<br>')+'</p></div>';
    q('#poolMsg').scrollIntoView({behavior:'smooth',block:'center'});
    if(j.ok){selected.clear();disks=await(await fetch('/api/disks')).json();render();loadPools();}}
  },600);};
 async function dmLoad(){
  const sel=q('#dmDisk'); const cur=sel.value;
  sel.innerHTML=disks.map(d=>`<option value="${esc(d.name)}">/dev/${esc(d.name)} · ${esc(d.size)} · ${esc(d.model||'')}${d.in_use?' · '+esc(d.in_use):''}</option>`).join('');
  if(cur)sel.value=cur;
  const name=sel.value; if(!name)return;
  const det=await(await fetch('/api/disks/'+name)).json();
  const diskMeta=disks.find(d=>d.name===name)||{};
  q('#dmHead').innerHTML=`<div class=vcard><div class=vhead><b>${(det.rota??diskMeta.rota)?'💽':'⚡'} ${esc(det.model||diskMeta.model||'/dev/'+name)}</b>${badge(esc(det.size||diskMeta.size||''),'info')}${healthBadge(det.smart&&det.smart.health)}${det.smart&&det.smart.temp_c?badge(det.smart.temp_c+'°C','info'):''}</div>${kv([['Brand',esc(det.brand||diskMeta.brand||'—')],['Serial',esc(det.serial||diskMeta.serial||'—')],['Firmware',esc(det.firmware||diskMeta.firmware||'—')],['Interface',esc(((det.tran||diskMeta.tran||'')+'').toUpperCase()||'—')],['Type',(det.rota??diskMeta.rota)?'HDD':'SSD'],['Powered on',det.smart&&det.smart.power_on_hours?det.smart.power_on_hours+' hours':'—'],['SMART test',esc((det.smart&&det.smart.selftest)||'—')],['NVMe wear',det.smart&&det.smart.wear_pct!=null?det.smart.wear_pct+'% used':'—']])}${det.smart&&det.smart.attributes&&det.smart.attributes.length?`<details class=raw><summary>SMART attributes</summary><pre>${det.smart.attributes.map(a=>esc(a.name)+'  value='+esc(a.value)+'  raw='+esc(a.raw)).join('\n')}</pre></details>`:''}</div>`;
  const cols=['#7c5cff','#e8b64c','#2ec4b6','#ef476f','#4cc9f0','#90be6d','#f9844a'];
  const total=det.size_bytes||diskMeta.size_bytes||(det.partitions||[]).reduce((a,x)=>a+(x.size_bytes||0),0);
  const usedParts=(det.partitions||[]).reduce((a,x)=>a+(x.size_bytes||0),0);
  q('#dmBar').innerHTML=total?`<div class=partbar>`+(det.partitions||[]).map((pt,i)=>`<div class=seg style="width:${Math.max(3,pt.size_bytes/total*100)}%;background:${cols[i%7]}" title="/dev/${esc(pt.name)} ${esc(pt.fstype||'')} ${esc(pt.size)} ${esc(pt.mountpoint||'')}">${esc(pt.name)}<small>${esc(pt.size)} ${esc(pt.fstype||'')}</small></div>`).join('')+(total>usedParts?`<div class="seg unalloc" style="width:${Math.max(3,(total-usedParts)/total*100)}%">unallocated<small>${fmt(total-usedParts)}</small></div>`:'')+`</div><div class=legend>${(det.partitions||[]).map((pt,i)=>`<span style="color:${cols[i%7]}">■</span> /dev/${esc(pt.name)} ${esc(pt.label||pt.fstype||'')} ${esc(pt.size)}${pt.used_bytes!=null?' · '+fmt(pt.used_bytes)+' used':''}${pt.mountpoint?' · '+esc(pt.mountpoint):''}`).join(' &nbsp; ')}</div>`:'';
  q('#dmParts').innerHTML=(det.partitions&&det.partitions.length)?det.partitions.map(pt=>
   `<tr><td>/dev/${esc(pt.name)}</td><td>${esc(pt.size)}</td><td>${esc(pt.fstype||'—')}</td><td>${esc(pt.label||'')}</td><td>${esc(pt.mountpoint||'—')}</td><td>`+
   `<button class=ghost data-fmt="${esc(pt.name)}">Format</button> `+
   (pt.mountpoint?`<button class=ghost data-um="${esc(pt.name)}">Unmount</button>`
                 :`<button class=ghost data-m="${esc(pt.name)}">Mount</button>`)+
   ` <button class=ghost data-lbl="${esc(pt.name)}">Label</button>`+
   ` <button class=ghost data-chk="${esc(pt.name)}">Check</button>`+
   ` <button class=ghost style="color:#ff8fa3" data-del="${esc(pt.name)}">Delete</button></td></tr>`).join('')
   :'<tr><td colspan=6 class=muted>No partitions — whole-disk filesystem or empty. Create a partition or use it in a pool above.</td></tr>';
  const act=async(data)=>{const r=await post('/api/disks/action',data);
   q('#dmMsg').innerHTML='<p>'+esc(r.message||r.error||'').replaceAll('\n','<br>')+'</p>';
   disks=await(await fetch('/api/disks')).json();render();dmLoad();loadPools();loadStorageOverview();};
  root.querySelectorAll('[data-fmt]').forEach(b=>b.onclick=async()=>{
   const v=await kirraDialog({title:'Format /dev/'+b.dataset.fmt,icon:'💽',danger:true,okLabel:'Format partition',
    explain:'Formatting erases everything on this partition. ext4/btrfs/xfs for Linux/NAS use, ntfs/exfat/vfat for sharing with Windows. Type the partition name to confirm.',
    fields:[{name:'fs',label:'Filesystem',type:'select',value:'ext4',options:[
      ['ext4','ext4 — simple, reliable','Best for a single data partition.'],
      ['btrfs','btrfs — snapshots + compression','Use if you want snapshots/compression on this partition.'],
      ['xfs','xfs — large files','Fast with very large files.'],
      ['ntfs','ntfs — Windows compatible','For disks moved between NAS and Windows PCs.'],
      ['exfat','exfat — Windows + large files','Best for removable disks shared with Windows/Mac.'],
      ['vfat','vfat — universal (USB)','Works everywhere, but 4 GB max file size.'],
      ['f2fs','f2fs — flash/SD','For SD cards and flash media.'],
      ['swap','swap — Linux swap','Virtual memory partition.']]},
     {name:'label',label:'Label (optional)',placeholder:'e.g. backup'},
     {name:'confirm',label:'Type the partition name to confirm',match:b.dataset.fmt,placeholder:b.dataset.fmt}]});
   if(v)act({action:'format',partition:b.dataset.fmt,fs:v.fs,label:v.label,confirm:v.confirm});});
  root.querySelectorAll('[data-del]').forEach(b=>b.onclick=async()=>{
   const v=await kirraDialog({title:'Delete partition /dev/'+b.dataset.del,icon:'💽',danger:true,okLabel:'Delete partition',
    explain:'The partition and everything on it is removed. The space becomes unallocated. This cannot be undone. Type the partition name to confirm.',
    fields:[{name:'confirm',label:'Type the partition name to confirm',match:b.dataset.del,placeholder:b.dataset.del}]});
   if(v)act({action:'partition-delete',disk:name,partition:b.dataset.del,confirm:v.confirm});});
  root.querySelectorAll('[data-lbl]').forEach(b=>b.onclick=async()=>{
   const v=await kirraDialog({title:'Label /dev/'+b.dataset.lbl,icon:'🏷️',okLabel:'Set label',
    explain:'Sets the filesystem label. Some filesystems must be unmounted first.',
    fields:[{name:'label',label:'New label',required:true,placeholder:'e.g. backup'}]});
   if(v)act({action:'label',partition:b.dataset.lbl,label:v.label});});
  root.querySelectorAll('[data-m]').forEach(b=>b.onclick=async()=>{
   const v=await kirraDialog({title:'Mount /dev/'+b.dataset.m,icon:'💽',okLabel:'Mount',
    explain:'Makes this partition available at a folder. Saved in /etc/fstab by UUID and returns after reboot (nofail, so a missing USB disk never blocks boot).',
    fields:[{name:'mountpoint',label:'Mount point',value:'/mnt/'+b.dataset.m,required:true,help:'Folder path, e.g. /mnt/backup.'},
            {name:'ro',label:'Read-only mount',type:'select',value:'0',options:[['0','Read/write','Normal use.'],['1','Read-only','Protects the filesystem from changes.']]}]});
   if(v)act({action:'mount',partition:b.dataset.m,mountpoint:v.mountpoint,ro:v.ro});});
  root.querySelectorAll('[data-um]').forEach(b=>b.onclick=()=>act({action:'unmount',partition:b.dataset.um}));
  root.querySelectorAll('[data-chk]').forEach(b=>b.onclick=()=>act({action:'check',partition:b.dataset.chk}));
  q('#dmPartCreate').onclick=async()=>{
   const v=await kirraDialog({title:'Create partition on /dev/'+name,icon:'💽',okLabel:'Create partition',
    explain:'Carves a new partition from the unallocated space. Format it afterwards to use it.',
    fields:[{name:'size_gb',label:'Size in GB',type:'number',value:'0',min:0,help:'0 = use all remaining space.'}]});
   if(v)act({action:'partition-create',disk:name,size_gb:v.size_gb||'0'});};
  q('#dmPartTable').onclick=async()=>{
   const v=await kirraDialog({title:'New partition table on /dev/'+name,icon:'🗂️',danger:true,okLabel:'Create partition table',
    explain:'Erases ALL partitions on this disk and starts fresh. GPT is recommended (disks over 2 TB, modern systems); MBR only for very old BIOS machines. Type the disk name to confirm.',
    fields:[{name:'table',label:'Partition table',type:'select',value:'gpt',options:[['gpt','GPT — recommended','Modern, supports large disks.'],['mbr','MBR — legacy','Old BIOS only, 2 TB limit.']]},
            {name:'confirm',label:'Type the disk name to confirm',match:name,placeholder:name}]});
   if(v)act({action:'partition-table',disk:name,table:v.table,confirm:v.confirm});};
  q('#dmSmartShort').onclick=()=>act({action:'smart-test',disk:name,kind:'short'});
  q('#dmSmartLong').onclick=async()=>{if(await kirraConfirm('SMART long test /dev/'+name+'?','Reads the whole disk surface in the background (hours on large disks). The disk stays usable, a bit slower.','Start long test',false,'🩺'))act({action:'smart-test',disk:name,kind:'long'});};
  q('#dmSmartSched').onclick=async()=>{
   const v=await kirraDialog({title:'SMART test schedule — /dev/'+name,icon:'⏰',okLabel:'Save schedule',
    explain:'Weekly runs a short test; monthly runs a long surface test. Results show in Disk Manager SMART test line.',
    fields:[{name:'schedule',label:'Schedule',type:'select',value:'weekly',options:[['weekly','Weekly short test','Recommended.'],['monthly','Monthly long test','Thorough surface scan.'],['off','Off','No scheduled tests.']]}]});
   if(v)act({action:'smart-schedule',disk:name,schedule:v.schedule});};
  q('#dmStandby').onclick=async()=>{if(await kirraConfirm('Spin down /dev/'+name+'?','Only for idle, unmounted disks. It spins up again on next access.','Spin down',false,'💤'))act({action:'standby',disk:name});};
  q('#dmWipe').onclick=async()=>{
   const v=await kirraDialog({title:'Wipe whole disk /dev/'+name,icon:'💽',danger:true,okLabel:'Wipe disk',
    explain:'Erases ALL partitions and data on this disk. Check the brand/model/serial above is the disk you mean. Type the disk name to confirm.',
    fields:[{name:'confirm',label:'Type the disk name to confirm',match:name,placeholder:name}]});
   if(v)act({action:'wipe',disk:name,confirm:v.confirm});};
 }
 q('#dmDisk').onchange=dmLoad; q('#dmRefresh').onclick=async()=>{
  disks=await(await fetch('/api/disks')).json();render();dmLoad();};
 disks=await(await fetch('/api/disks')).json(); render(); loadPools(); dmLoad();
}


function pickFolder(start,cb){
 const ov=document.createElement('div');ov.className='picker';
 ov.innerHTML=`<div class=pickercard><h3>📁 Choose folder</h3>
 <p class=crumbs id=pkCrumbs></p><div id=pkList></div>
 <div class=btnrow style="margin-top:12px"><button id=pkSelect>Select this folder</button>
 <button class=ghost id=pkCancel>Cancel</button></div></div>`;
 document.body.appendChild(ov);
 let cur=start||'/srv';
 async function go(path){
  const r=await(await fetch('/api/files?path='+encodeURIComponent(path))).json();
  if(r.error){toast(r.error,true);return;}
  cur=r.path;
  const parts=cur.split('/').filter(Boolean);let acc='';
  ov.querySelector('#pkCrumbs').innerHTML='<a data-p="/">/</a> '+parts.map(x=>{acc+='/'+x;
   return `<a data-p="${acc}">${escHtml(x)}</a>`;}).join(' / ');
  ov.querySelectorAll('#pkCrumbs a').forEach(a=>a.onclick=()=>go(a.dataset.p));
  const dirs=r.entries.filter(e=>e.dir);
  ov.querySelector('#pkList').innerHTML=
   (r.parent?`<div class=pickrow data-go="${escHtml(r.parent)}"><span>⬆ ..</span></div>`:'')+
   (dirs.map(d=>`<div class=pickrow data-go="${escHtml((cur==='/'?'':cur)+'/'+d.name)}"><span>📁 ${escHtml(d.name)}</span><span class=muted>open ›</span></div>`).join('')
    ||'<p class=muted>No sub-folders here</p>');
  ov.querySelectorAll('[data-go]').forEach(el=>el.onclick=()=>go(el.dataset.go));
 }
 ov.querySelector('#pkSelect').onclick=()=>{ov.remove();cb(cur);};
 ov.querySelector('#pkCancel').onclick=()=>ov.remove();
 go(cur);
}
window.pickFolder=pickFolder;
function pickBackup(inputId,title){
 const input=document.getElementById(inputId);
 const id='bkpick-'+inputId; if(wins[id]){wins[id].remove();delete wins[id];}
 const win=makeWin(id,'📁 '+title,720,560);
 const body=win.querySelector('.winbody');
 body.innerHTML=`<p class=muted>Click a place, then click folders to go inside. <b>Select this folder</b> fills the field — no typing paths.</p>
 <div class=btnrow id=bpPlaces></div><p><b id=bpPath>Choose a place…</b></p>
 <div id=bpList><p class=muted>Loading…</p></div>
 <div class=btnrow style="margin-top:10px"><input id=bpNew placeholder="Optional new sub-folder name e.g. Backups" style=flex:1>
 <button id=bpSelect>✅ Select this folder</button><button class=ghost id=bpCancel>Cancel</button></div>
 <p class=muted id=bpMsg></p>`;
 const q=s=>body.querySelector(s); let cur='';
 async function go(path){
  q('#bpList').innerHTML='<p class=muted>⏳ Loading folders…</p>';
  let r; try{r=await(await fetch('/api/backup/browse?path='+encodeURIComponent(path||''),{cache:'no-store'})).json();}
  catch(e){q('#bpMsg').textContent='Could not load folders.';return;}
  const places=[...(r.shortcuts||[]),...(r.remotes||[])];
  q('#bpPlaces').innerHTML=places.map(x=>`<button class=ghost data-go="${escHtml(x.path)}">${escHtml(x.name)}${x.type?' <span class=muted>'+escHtml(x.type)+'</span>':''}</button>`).join('')
   ||'<span class=muted>No cloud remotes yet — add one in Cloud remotes above.</span>';
  q('#bpPlaces').querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>go(b.dataset.go));
  if(r.error){q('#bpMsg').textContent='⚠️ '+r.error;q('#bpList').innerHTML='';return;}
  cur=r.path||''; q('#bpPath').textContent=cur||'Choose a place above';
  q('#bpMsg').textContent='';
  q('#bpList').innerHTML=((r.parent!==null&&r.parent!==undefined&&cur)?`<div class=pickrow data-go="${escHtml(r.parent)}"><span>⬆ .. (up)</span></div>`:'')
   +((r.entries||[]).map(e=>`<div class=pickrow data-go="${escHtml(e.path)}"><span>📁 ${escHtml(e.name)}</span><span class=muted>open ›</span></div>`).join('')
   ||(cur?'<p class=muted>No sub-folders here — select this folder, or name a new sub-folder below.</p>':'<p class=muted>Pools, shares, home folders and cloud remotes are above.</p>'));
  q('#bpList').querySelectorAll('[data-go]').forEach(el=>el.onclick=()=>go(el.dataset.go));
 }
 q('#bpSelect').onclick=()=>{
  if(!cur){q('#bpMsg').textContent='Choose a place/folder first.';return;}
  const sub=q('#bpNew').value.trim().replace(/^\/+|\/+$/g,'');
  if(sub&&sub.includes('..')){q('#bpMsg').textContent='Invalid sub-folder name.';return;}
  input.value=sub?(cur.endsWith(':')?cur+sub:cur.replace(/\/$/,'')+'/'+sub):cur;
  input.dispatchEvent(new Event('change')); toast('Selected: '+input.value);
  win.remove();delete wins[id];renderTasks();};
 q('#bpCancel').onclick=()=>{win.remove();delete wins[id];renderTasks();};
 go(input.value.trim());
}
window.pickBackup=pickBackup;
async function initFiles(root){
 const q=s=>root.querySelector(s); let cur='/srv', parent=null, mediaList=[];
 let fmView='thumb', fmSize='m';
 try{fmView=localStorage.getItem('kirraFmView')||'thumb';fmSize=localStorage.getItem('kirraFmSize')||'m';}catch(e){}
 function fmViewUI(){const map={fmViewThumb:fmView==='thumb',fmViewList:fmView==='list',fmSizeS:fmSize==='s',fmSizeM:fmSize==='m',fmSizeL:fmSize==='l'};
  Object.entries(map).forEach(([id,on])=>{const b=q('#'+id);if(b)b.classList.toggle('active',!!on);});
  ['fmSizeS','fmSizeM','fmSizeL'].forEach(id=>{const b=q('#'+id);if(b)b.style.display=fmView==='list'?'none':'';});}
 function setFmView(v){fmView=v;try{localStorage.setItem('kirraFmView',v);}catch(e){}fmViewUI();go(cur);}
 function setFmSize(z){fmSize=z;try{localStorage.setItem('kirraFmSize',z);}catch(e){}fmViewUI();go(cur);}
 q('#fmViewThumb').onclick=()=>setFmView('thumb');
 q('#fmViewList').onclick=()=>setFmView('list');
 q('#fmSizeS').onclick=()=>setFmSize('s');
 q('#fmSizeM').onclick=()=>setFmSize('m');
 q('#fmSizeL').onclick=()=>setFmSize('l');
 fmViewUI();
 function esc(t){const d=document.createElement('div');d.textContent=t??'';return d.innerHTML;}
 async function go(path){
  const r=await(await fetch('/api/files?path='+encodeURIComponent(path))).json();
  if(r.error){toast(r.error);return;}
  cur=r.path; parent=r.parent;
  const parts=cur.split('/').filter(Boolean);let acc='';
  q('#fmPath').innerHTML='<span class=crumbs><a data-crumb="/">🏠 /</a> '+
   parts.map(x=>{acc+='/'+x;return `<a data-crumb="${esc(acc)}">${esc(x)}</a>`;}).join(' / ')+'</span>';
  root.querySelectorAll('[data-crumb]').forEach(a=>a.onclick=()=>go(a.dataset.crumb));
  const icon=n=>{const e=n.split('.').pop().toLowerCase();
   return {jpg:'🖼️',jpeg:'🖼️',png:'🖼️',gif:'🖼️',webp:'🖼️',mp4:'🎬',mkv:'🎬',mov:'🎬',
    mp3:'🎵',flac:'🎵',wav:'🎵',pdf:'📕',doc:'📘',docx:'📘',xls:'📗',xlsx:'📗',
    zip:'🗜️',tar:'🗜️',gz:'🗜️',tgz:'🗜️','7z':'📦',rar:'📦',iso:'💿',txt:'📝',md:'📝'}[e]||'📄';};
  mediaList=r.entries.filter(en=>!en.dir&&['jpg','jpeg','png','gif','webp','bmp','svg','avif','mp4','webm','mov','mkv'].includes(en.name.split('.').pop().toLowerCase())).map(en=>(cur==='/'?'':cur)+'/'+en.name);
  const sel=new Set();
  const OFFICE=['doc','docx','odt','rtf','xls','xlsx','ods','csv','ppt','pptx','odp','pdf'];
  const MEDIA=['jpg','jpeg','png','gif','webp','bmp','svg','avif','mp4','webm','mov','mkv'];
  const extOf=n=>n.split('.').pop().toLowerCase();
  function openInKirraNAS(full,isDir){if(isDir)go(full);
   else if(OFFICE.includes(extOf(full))&&extOf(full)!=='pdf')openOffice(full,'window');
   else openFile(full,mediaList);}
  function openNewTab(full,isDir){
   if(isDir){toast('Folders open in KirraNAS — select a file for a new tab.');return;}
   if(OFFICE.includes(extOf(full))&&extOf(full)!=='pdf')openOffice(full,'tab');
   else window.open('/api/files/view?path='+encodeURIComponent(full),'_blank');}
  function renameItem(full){
   const tile=[...root.querySelectorAll('.fmitem')].find(t=>(t.dataset.go||t.dataset.open)===full);
   if(!tile)return;const old=full.split('/').pop();
   tile.innerHTML='<input value="'+esc(old)+'" style="width:90%"><div class=btnrow style="justify-content:center;margin-top:6px"><button>Save</button><button class=ghost>Cancel</button></div>';
   const inp=tile.querySelector('input');inp.focus();inp.select();
   tile.querySelectorAll('button')[0].onclick=async()=>{
    if(inp.value.trim()&&inp.value.trim()!==old)
     await post('/api/files',{action:'rename',path:full,name:inp.value.trim()});
    go(cur);};
   tile.querySelectorAll('button')[1].onclick=()=>go(cur);}
  async function deleteItems(paths){
   if(await kirraConfirm('Delete '+paths.length+' item(s)?',
     paths.join('\n')+'\nwill be permanently deleted. This cannot be undone.','Delete',true,'🗑️')){
    for(const path of paths)await post('/api/files',{action:'delete',path});
    go(cur);}}
  const ARCHIVE_RE=/\.(zip|tar|tar\.gz|tgz|7z|rar|tar\.bz2|tar\.xz|tbz2|txz|bz2|xz|zst|gz)$/i;
  const isArchive=full=>ARCHIVE_RE.test(full);
  async function compressItems(items){
   if(!items.length)return;
   let def;
   if(items.length===1){const n=items[0].full.split('/').pop();
    def=items[0].dir?n:(n.replace(/\.[^.]+$/,'')||n);}
   else def=cur.split('/').filter(Boolean).pop()||'Archive';
   const r=await kirraDialog({title:'Compress '+items.length+' item(s)',
    icon:'🗜️',okLabel:'Compress',
    explain:'Creates the archive in '+cur+' beside the selected item(s). '
     +'Originals are untouched and an existing archive is never '
     +'overwritten — a free name like “'+def+' (2).zip” is used instead.',
    fields:[{name:'name',label:'Archive name',value:def,required:true},
     {name:'format',label:'Format',type:'select',value:'zip',
      options:[['zip','ZIP (.zip) — opens everywhere'],
       ['targz','TAR.GZ (.tar.gz)']]}]});
   if(!r)return;
   toast('🗜️ Compressing '+items.length+' item(s)… large folders can take a while.',true);
   const j=await post('/api/files',{action:'compress',path:cur,
    paths:JSON.stringify(items.map(i=>i.full)),name:r.name,format:r.format});
   if(j.ok)go(cur);}
  async function extractItem(full,mode){
   toast('📦 Extracting '+full.split('/').pop()+'… large archives can take a while.',true);
   const j=await post('/api/files',{action:'extract',path:full,mode});
   if(j.ok)go(cur);}
  function bottomBar(){
   const bar=q('#fmBottom');if(!bar)return;
   if(!sel.size){bar.innerHTML='';return;}
   const items=[...sel].map(full=>{const en=r.entries.find(e=>((cur==='/'?'':cur)+'/'+e.name)===full);
     return {full,dir:!!(en&&en.dir)};});
   const one=items.length===1?items[0]:null;
   bar.innerHTML='<div class=fmbottom><b>☑ '+items.length+' selected</b>'
    +'<button id=fmBBOpen>🪟 Open in KirraNAS</button>'
    +'<button class=ghost id=fmBBTab>↗ Open in new tab</button>'
    +(one&&!one.dir?'<a class=ghost href="/api/files/download?path='+encodeURIComponent(one.full)+'">⬇ Download</a>':'')
    +(items.some(i=>!i.dir)?'<button class=ghost id=fmBBPrint>🖨️ Print</button>':'')
    +'<button class=ghost id=fmBBZip>🗜️ Compress to ZIP</button>'
    +(one&&!one.dir&&isArchive(one.full)
      ?'<button class=ghost id=fmBBExtractHere>📦 Extract here</button>'
       +'<button class=ghost id=fmBBExtractFolder>📦 Extract to folder</button>':'')
    +(one?'<button class=ghost id=fmBBRen>✏️ Rename</button>':'')
    +'<button class=ghost id=fmBBDel>🗑️ Delete</button>'
    +'<button class=ghost id=fmBBClear>Clear</button></div>';
   bar.querySelector('#fmBBOpen').onclick=()=>items.forEach(i=>openInKirraNAS(i.full,i.dir));
   bar.querySelector('#fmBBTab').onclick=()=>items.forEach(i=>openNewTab(i.full,i.dir));
   if(bar.querySelector('#fmBBPrint'))bar.querySelector('#fmBBPrint').onclick=()=>printFiles(items.filter(i=>!i.dir).map(i=>i.full));
   bar.querySelector('#fmBBZip').onclick=()=>compressItems(items);
   if(bar.querySelector('#fmBBExtractHere'))bar.querySelector('#fmBBExtractHere').onclick=()=>extractItem(one.full,'here');
   if(bar.querySelector('#fmBBExtractFolder'))bar.querySelector('#fmBBExtractFolder').onclick=()=>extractItem(one.full,'folder');
   if(one)bar.querySelector('#fmBBRen').onclick=()=>renameItem(one.full);
   bar.querySelector('#fmBBDel').onclick=()=>deleteItems(items.map(i=>i.full));
   bar.querySelector('#fmBBClear').onclick=()=>go(cur);}
  function menu(x,y,full,isDir){
   document.querySelectorAll('.fmmenu').forEach(m=>m.remove());
   const m=document.createElement('div');m.className='fmmenu';
   m.style.left=Math.min(x,innerWidth-230)+'px';m.style.top=Math.min(y,innerHeight-400)+'px';
   m.innerHTML='<button data-a=open>🪟 Open in KirraNAS</button>'
    +(isDir?'':'<button data-a=tab>↗ Open in new tab</button>'
      +'<button data-a=dl>⬇ Download</button>')
    +(MEDIA.includes(extOf(full))?'<button data-a=photo>📷 KirraPhotos viewer</button>':'')
    +(OFFICE.includes(extOf(full))?'<button data-a=office>📘 KirraOffice</button>':'')
    +(isDir?'':'<button data-a=print>🖨️ Print…</button>')
    +'<button data-a=compress>🗜️ Compress to ZIP</button>'
    +(!isDir&&isArchive(full)
      ?'<button data-a=extract-here>📦 Extract here</button>'
       +'<button data-a=extract-folder>📦 Extract to folder</button>':'')
    +'<button data-a=ren>✏️ Rename</button><button data-a=sel>☑ Select</button>'
    +'<button data-a=del>🗑️ Delete</button>';
   document.body.appendChild(m);
   const close=ev=>{if(!m.contains(ev.target)){m.remove();document.removeEventListener('click',close);}};
   setTimeout(()=>document.addEventListener('click',close),0);
   m.querySelectorAll('button').forEach(b=>b.onclick=()=>{
    m.remove();const a=b.dataset.a;
    if(a==='open')openInKirraNAS(full,isDir);
    else if(a==='tab')openNewTab(full,isDir);
    else if(a==='dl')location.href='/api/files/download?path='+encodeURIComponent(full);
    else if(a==='photo')openPhotoViewer(full,mediaList);
    else if(a==='office')openOffice(full);
    else if(a==='print')printFiles([full]);
    else if(a==='compress')compressItems([{full,dir:isDir}]);
    else if(a==='extract-here')extractItem(full,'here');
    else if(a==='extract-folder')extractItem(full,'folder');
    else if(a==='ren')renameItem(full);
    else if(a==='del')deleteItems([full]);
    else if(a==='sel'){sel.add(full);syncSel();}});}
  function syncSel(){
   root.querySelectorAll('.fmitem').forEach(t=>{
    const full=t.dataset.go||t.dataset.open,on=sel.has(full);
    t.classList.toggle('sel',on);
    const tick=t.querySelector('.tick');if(tick)tick.checked=on;});
   bottomBar();}
  q('#fmList').innerHTML='<div class="fmgrid '+(fmView==='list'?'list':fmSize)+'">'+(r.entries.map(en=>{
   const full=(cur==='/'?'':cur)+'/'+en.name;
   const ext=extOf(en.name);
   const THUMB=['jpg','jpeg','png','gif','webp','bmp','avif','heic','heif','tif','tiff','mp4','webm','mov','mkv','avi','m4v'];
   const thumb=(!en.dir&&THUMB.includes(ext))
    ?`<span class=fmthumbwrap><img class=fmthumb loading=lazy alt="" src="/api/files/thumb?path=${encodeURIComponent(full)}" onerror="this.parentNode.innerHTML='<span class=ic>${icon(en.name)}</span>'">${['mp4','webm','mov','mkv','avi','m4v'].includes(ext)?'<span class=play>▶</span>':''}</span>`
    :`<span class=ic>${en.dir?'📁':icon(en.name)}</span>`;
   return `<div class=fmitem ${en.dir?`data-go="${esc(full)}"`:`data-open="${esc(full)}"`} title="${esc(en.name)}">`
   +`<input type=checkbox class=tick data-tick="${esc(full)}" title="Select">`
   +`<button class="ghost dots" data-dots="${esc(full)}" data-dir="${en.dir?1:0}" title="More actions">⋯</button>`
   +thumb+`<div class=nm>${esc(en.name)}</div>`
   +`<div class=mt>${en.dir?'Folder':fmt(en.size)} · ${esc(en.mtime)}</div></div>`;}).join('')
   ||'<p class=muted>Empty folder</p>')+'</div>';
  bottomBar();
  root.querySelectorAll('[data-go]').forEach(a=>a.onclick=e=>{
   if(e.target.closest('button,a,input'))return;go(a.dataset.go);});
  root.querySelectorAll('[data-open]').forEach(a=>a.onclick=e=>{
   if(e.target.closest('button,a,input'))return;openFile(a.dataset.open,mediaList);});
  root.querySelectorAll('.fmitem').forEach(t=>t.oncontextmenu=e=>{
   e.preventDefault();menu(e.clientX,e.clientY,t.dataset.go||t.dataset.open,!!t.dataset.go);});
  root.querySelectorAll('[data-dots]').forEach(b=>b.onclick=e=>{
   e.stopPropagation();const rct=b.getBoundingClientRect();
   menu(rct.left,rct.bottom+4,b.dataset.dots,b.dataset.dir==='1');});
  root.querySelectorAll('[data-tick]').forEach(c=>c.onchange=()=>{
   if(c.checked)sel.add(c.dataset.tick);else sel.delete(c.dataset.tick);syncSel();});
 }
 window.fmGo=go;
 q('#fmUp').onclick=()=>{if(parent)go(parent);};
 q('#fmMkdir').onclick=()=>{
  const bar=document.createElement('div');bar.className='btnrow';bar.style.margin='10px 0';
  bar.innerHTML='<input placeholder="New folder name" id=fmNewName><button>Create folder</button><button class=ghost>Cancel</button>';
  q('#fmList').prepend(bar);const inp=bar.querySelector('#fmNewName');inp.focus();
  bar.children[1].onclick=async()=>{if(inp.value.trim()){
   await post('/api/files',{action:'mkdir',path:cur,name:inp.value.trim()});go(cur);}};
  bar.children[2].onclick=()=>bar.remove();
  inp.onkeydown=e=>{if(e.key==='Enter')bar.children[1].click();};};
 function uploadOne(item,onProg){
  return new Promise(resolve=>{
   const fd=new FormData();fd.append('path',cur);fd.append('relpath',item.rel);
   if(item.dir)fd.append('mkdir','1');else fd.append('file',item.file,item.file.name);
   const x=new XMLHttpRequest();x.open('POST','/api/files/upload');
   x.setRequestHeader('X-KirraNAS','1');
   x.upload.onprogress=e=>{if(e.lengthComputable)onProg(e.loaded);};
   x.onload=()=>{let j={};try{j=JSON.parse(x.responseText);}catch(e){}
    resolve(j.ok?null:(j.error||('HTTP '+x.status)));};
   x.onerror=()=>resolve('network error');x.send(fd);});}
 async function uploadItems(items){
  if(!items.length)return;
  const files=items.filter(i=>!i.dir),total=files.reduce((a,i)=>a+i.file.size,0);
  const win=makeWin('fm-upload','⬆ Uploading to '+cur,560,480);focusWin('fm-upload');
  const body=win.querySelector('.winbody');
  body.innerHTML='<h3>Uploading '+files.length+' file(s)'+
   (items.length>files.length?' in '+(items.length-files.length)+' folder(s)':'')+
   ' ('+fmt(total)+') to '+esc(cur)+'</h3>'
   +'<div class=bar style="height:18px"><div id=upBar style="width:0%;height:100%"></div></div>'
   +'<p class=muted id=upStage>Starting…</p>'
   +'<pre id=upLog style="max-height:240px;overflow:auto;white-space:pre-wrap;font-size:12px"></pre>'
   +'<div id=upMsg></div>';
  const bar=body.querySelector('#upBar'),stage=body.querySelector('#upStage'),
        log=body.querySelector('#upLog');
  let doneBytes=0,done=0;const errors=[];
  for(const item of items){
   stage.textContent=(item.dir?'Creating folder ':'Uploading ')+item.rel+
    ' — '+done+'/'+items.length;
   const err=await uploadOne(item,loaded=>{
    const pct=total?Math.round((doneBytes+loaded)/total*100):100;
    bar.style.width=pct+'%';
    stage.textContent='Uploading '+item.rel+' — '+pct+'% ('+
     fmt(doneBytes+loaded)+' / '+fmt(total)+')';});
   if(!item.dir)doneBytes+=item.file.size;
   done++;
   if(err){errors.push(item.rel+': '+err);log.textContent+='❌ '+item.rel+' — '+err+'\n';}
   else log.textContent+=(item.dir?'📁 ':'✅ ')+item.rel+'\n';
   log.scrollTop=1e9;
   bar.style.width=(total?Math.round(doneBytes/total*100):Math.round(done/items.length*100))+'%';}
  bar.style.width='100%';
  stage.textContent=errors.length?('Finished with '+errors.length+' error(s)')
   :('✅ Uploaded '+files.length+' file(s) to '+cur);
  win.querySelector('.titlebar b').textContent=(errors.length?'⚠️ ':'✅ ')+'Upload to '+cur;
  body.querySelector('#upMsg').innerHTML='<button id=upRefresh>↻ Refresh folder</button>';
  body.querySelector('#upRefresh').onclick=()=>go(cur);
  toast(errors.length?('Upload finished with '+errors.length+' error(s)')
   :('Uploaded '+files.length+' file(s)'),!!errors.length);
  go(cur);}
 function itemsFromFileList(list){
  const items=[],seen=new Set();
  for(const f of list){const rel=f.webkitRelativePath||f.name;
   const parts=rel.split('/');let acc='';
   for(let i=0;i<parts.length-1;i++){acc=acc?acc+'/'+parts[i]:parts[i];
    if(!seen.has(acc)){seen.add(acc);items.push({dir:true,rel:acc});}}
   items.push({file:f,rel});}
  return items;}
 function entryItems(entry){
  return new Promise(resolve=>{
   if(entry.isFile){entry.file(f=>resolve([{file:f,
     rel:entry.fullPath.replace(/^\//,'')}]),()=>resolve([]));}
   else if(entry.isDirectory){
    const reader=entry.createReader(),all=[];
    const read=()=>reader.readEntries(async batch=>{
     if(!batch.length){
      const nested=await Promise.all(all.map(entryItems));
      resolve([{dir:true,rel:entry.fullPath.replace(/^\//,'')},
       ...nested.flat()]);return;}
     all.push(...batch);read();},()=>resolve([]));
    read();}
   else resolve([]);});}
 q('#fmUpload').onchange=e=>{uploadItems(itemsFromFileList(e.target.files));e.target.value='';};
 q('#fmUploadDir').onchange=e=>{uploadItems(itemsFromFileList(e.target.files));e.target.value='';};
 root.addEventListener('dragover',e=>{e.preventDefault();
  root.style.outline='3px dashed #e8b64c';root.style.outlineOffset='-8px';});
 root.addEventListener('dragleave',e=>{if(!root.contains(e.relatedTarget))root.style.outline='';});
 root.addEventListener('drop',async e=>{e.preventDefault();root.style.outline='';
  const entries=[...(e.dataTransfer.items||[])]
   .map(i=>i.webkitGetAsEntry&&i.webkitGetAsEntry()).filter(Boolean);
  if(entries.length){
   const nested=await Promise.all(entries.map(entryItems));
   uploadItems(nested.flat());}
  else if(e.dataTransfer.files.length)
   uploadItems(itemsFromFileList(e.dataTransfer.files));});
 go('/srv');
}

function filterApps(){const q=document.getElementById('appSearch').value.toLowerCase();const cat=document.getElementById('appCat').value;
document.querySelectorAll('#appGrid .appcard,#kirraAppGrid .appcard').forEach(c=>{c.style.display=(!cat||c.dataset.cat===cat)&&c.dataset.search.includes(q)?'':'none';});}
function openCustomDocker(){
 const win=makeWin('custom-docker','🐳 Custom Docker App',980,720);win.classList.add('max');
 const body=win.querySelector('.winbody');
 body.innerHTML=`<div class=btnrow><button id=cdFormBtn>Form</button>
 <button class=ghost id=cdYamlBtn>YAML</button>
 <label class=ghost style="cursor:pointer">⬆ Import .yml<input type=file id=cdFile accept=".yml,.yaml" style=display:none></label></div>
 <div id=cdForm>
  <p><input id=cdName placeholder="App name" style=width:48%> <input id=cdImage placeholder="Image e.g. nginx:latest" style=width:48%></p>
  <p><input id=cdPort placeholder="Web port" style=width:48%> <input id=cdCPort placeholder="Container port" style=width:48%></p>
  <h3>Volumes</h3><div id=cdVols></div><button class=ghost id=cdAddVol>➕ Add volume</button>
  <h3>Environment</h3><div id=cdEnvs></div><button class=ghost id=cdAddEnv>➕ Add variable</button>
  <h3>Ports</h3><div id=cdPorts></div><button class=ghost id=cdAddPort>➕ Add port</button>
  <p style="margin-top:14px"><button id=cdInstall>Install</button></p></div>
 <div id=cdYaml style=display:none>
  <p><input id=cdYName placeholder="App name" style=width:60%></p>
  <textarea id=cdYText rows=18 style="width:100%;font:13px monospace" placeholder="services:\n  app:\n    image: nginx:latest\n    ports: [\"8085:80\"]"></textarea>
  <p><button id=cdYInstall>Install from YAML</button></p></div>`;
 const q=sel=>body.querySelector(sel);
 function row(box,ph1,ph2){const d=document.createElement('div');d.className='btnrow';
  d.innerHTML='<input placeholder="'+ph1+'" style=flex:1><input placeholder="'+ph2+'" style=flex:1><button class=ghost>✕</button>';
  d.children[2].onclick=()=>d.remove();q(box).appendChild(d);}
 row('#cdVols','Host path /srv/...','Container path /data');
 row('#cdEnvs','KEY','value');row('#cdPorts','Host port','Container port');
 q('#cdAddVol').onclick=()=>row('#cdVols','Host path /srv/...','Container path /data');
 q('#cdAddEnv').onclick=()=>row('#cdEnvs','KEY','value');
 q('#cdAddPort').onclick=()=>row('#cdPorts','Host port','Container port');
 q('#cdFormBtn').onclick=()=>{q('#cdForm').style.display='';q('#cdYaml').style.display='none';};
 q('#cdYamlBtn').onclick=()=>{q('#cdForm').style.display='none';q('#cdYaml').style.display='';};
 q('#cdFile').onchange=e=>{const f=e.target.files[0];if(!f)return;
  f.text().then(t=>{q('#cdYText').value=t;q('#cdYamlBtn').click();});};
 function pairs(box,sep){return [...q(box).children].map(d=>
  d.children[0].value.trim()&&d.children[1].value.trim()?
  d.children[0].value.trim()+sep+d.children[1].value.trim():'').filter(Boolean).join('\n');}
 q('#cdInstall').onclick=()=>post('/api/apps/custom',{name:q('#cdName').value,
  image:q('#cdImage').value,port:q('#cdPort').value,
  container_port:q('#cdCPort').value,volumes:pairs('#cdVols',':'),
  env:pairs('#cdEnvs','=')});
 q('#cdYInstall').onclick=()=>post('/api/apps/custom-yaml',
  {name:q('#cdYName').value,yaml:q('#cdYText').value});
 focusWin('custom-docker');}
async function openOffice(path,mode){
 // No floating choice (Rasel): plain click goes straight to the
 // remembered mode (default browser tab); an explicit tab/window
 // choice from the ⋯ menu or bottom bar becomes the remembered one.
 if(mode)localStorage.kirraOfficeOpenMode=mode;
 mode=mode||localStorage.kirraOfficeOpenMode||'tab';
 let r; try{r=await(await fetch('/api/office/open?path='+encodeURIComponent(path))).json();}
 catch(e){toast('KirraOffice: '+e.message,true);return;}
 if(!r.ok){toast(r.error,true);return;}
 if(mode==='window'){
  // Embed DocsAPI directly in the KirraNAS window (Rasel: doc works in
  // new tab, broken in KirraNAS window — nested iframe sizing broke
  // the editor). No iframe of /office/edit; flex column, editor fills.
  const win=makeWin('office-'+path,'📘 '+r.name+' — KirraOffice',1100,760);win.classList.add('max');
  const body=win.querySelector('.winbody');
  body.style.padding='0';body.style.display='flex';body.style.flexDirection='column';body.style.overflow='hidden';
  body.innerHTML='<div class=btnrow style="padding:8px 10px;flex:0 0 auto"><button id=ofTab>↗ Open in browser tab</button>'
   +'<a class=ghost href="/api/files/download?path='+encodeURIComponent(path)+'">⬇ Download</a>'
   +'<span class=muted>Signed in with KirraNAS SSO · edits save to the NAS file.</span></div>'
   +'<div id=ofMsg style="padding:18px">Opening KirraOffice…</div>'
   +'<div id=ofEd style="flex:1;min-height:0"></div>';
  body.querySelector('#ofTab').onclick=()=>{localStorage.kirraOfficeOpenMode='tab';window.open(r.url,'_blank');};
  focusWin('office-'+path);
  const start=()=>{
   const msg=body.querySelector('#ofMsg');if(msg)msg.remove();
   try{new DocsAPI.DocEditor(body.querySelector('#ofEd'),r.config);}
   catch(e){body.querySelector('#ofEd').innerHTML='<p style="padding:18px">KirraOffice editor failed to start in this window ('+esc(e.message)+'). Use ↗ Open in browser tab above.</p>';}};
  if(window.DocsAPI)start();
  else{
   const sc=document.createElement('script');sc.src=r.api_js;
   sc.onload=()=>window.DocsAPI?start()
     :(body.querySelector('#ofMsg').textContent='KirraOffice document server is not answering — App Store → KirraOffice → reinstall/start, wait a minute, try again. Or use ↗ Open in browser tab.');
   sc.onerror=()=>{const m=body.querySelector('#ofMsg');
     if(m)m.textContent='KirraOffice document server is not answering — App Store → KirraOffice → reinstall/start, wait a minute, try again. Or use ↗ Open in browser tab.';};
   document.head.appendChild(sc);}
 } else {
  window.open(r.url,'_blank');
  toast(r.editor?'Opening in KirraOffice (OnlyOffice) — KirraNAS SSO, edits save to the NAS file.'
                :'Opening in KirraOffice.');
 }
}
window.openOffice=openOffice;
// --- KirraPhotos viewer from File Manager (Rasel 25 Dec 2026) ---
// Clicking a photo/video opens this viewer (not a plain iframe): big
// ‹ › arrows, keyboard Left/Right/Home/End/Esc, touch swipe, counter,
// download, browser-tab and Open KirraPhotos app (gate) buttons. The
// sibling list is every photo/video in the same folder, in folder order.
const PHOTO_EXTS=['jpg','jpeg','png','gif','webp','bmp','svg','avif'];
const VIDEO_EXTS=['mp4','webm','mov','mkv'];
async function openPhotoViewer(path,siblings){
 let list=(siblings&&siblings.length)?siblings.slice():[path];
 if(list.length<2){ // opened without folder context: fetch siblings
  try{const parent=path.split('/').slice(0,-1).join('/')||'/';
   const r=await(await fetch('/api/files?path='+encodeURIComponent(parent))).json();
   const found=(r.entries||[]).filter(en=>!en.dir&&[...PHOTO_EXTS,...VIDEO_EXTS].includes(en.name.split('.').pop().toLowerCase()))
     .map(en=>(parent==='/'?'':parent)+'/'+en.name);
   if(found.includes(path))list=found;}catch(e){}}
 let idx=Math.max(0,list.indexOf(path));
 const win=makeWin('kirraphotos-viewer','📷 KirraPhotos viewer',1100,780);win.classList.add('max');
 const body=win.querySelector('.winbody');body.style.padding='0';body.style.background='#0b0714';
 body.innerHTML='<div class=btnrow style="padding:8px 10px;color:#fff">'
  +'<b id=pvName></b><span class=muted id=pvCount></span>'
  +'<button class=ghost id=pvPrev title="Previous (Left arrow)">‹ Prev</button>'
  +'<button class=ghost id=pvNext title="Next (Right arrow)">Next ›</button>'
  +'<a class=ghost id=pvDl>⬇ Download</a>'
  +'<button class=ghost id=pvTab title="Open this file in a browser tab">↗ Tab</button>'
  +'<button class=ghost id=pvApp title="Open the KirraPhotos app through the KirraNAS gatekeeper">📷 KirraPhotos app ↗</button>'
  +'<span class=muted>‹ › arrows · ← → keys · swipe on phone</span></div>'
  +'<div id=pvStage style="position:relative;height:calc(100% - 54px);display:grid;place-items:center;overflow:hidden;touch-action:pan-y">'
  +'<button id=pvArrowL aria-label="Previous photo" title="Previous (Left arrow)" style="position:absolute;left:10px;top:50%;transform:translateY(-50%);z-index:2;font-size:44px;line-height:1;padding:10px 18px;border-radius:50%;background:rgba(20,12,40,.75);color:#fff;border:1px solid #7c5cff;cursor:pointer">‹</button>'
  +'<div id=pvMedia style="max-width:100%;max-height:100%;display:grid;place-items:center"></div>'
  +'<button id=pvArrowR aria-label="Next photo" title="Next (Right arrow)" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);z-index:2;font-size:44px;line-height:1;padding:10px 18px;border-radius:50%;background:rgba(20,12,40,.75);color:#fff;border:1px solid #7c5cff;cursor:pointer">›</button>'
  +'</div>';
 const q=sel=>body.querySelector(sel);
 function show(){
  const cur=list[idx],name=cur.split('/').pop(),ext=name.split('.').pop().toLowerCase();
  const url='/api/files/view?path='+encodeURIComponent(cur);
  q('#pvName').textContent=name;
  q('#pvCount').textContent=(idx+1)+' / '+list.length;
  q('#pvDl').href='/api/files/download?path='+encodeURIComponent(cur);
  win.querySelector('.titlebar b').textContent='📷 KirraPhotos — '+name;
  q('#pvMedia').innerHTML=VIDEO_EXTS.includes(ext)
   ?'<video src="'+url+'" controls autoplay style="max-width:100%;max-height:calc(100vh - 190px)"></video>'
   :'<img src="'+url+'" alt="'+esc(name)+'" style="max-width:100%;max-height:calc(100vh - 190px);object-fit:contain">';
  const multi=list.length>1;
  q('#pvArrowL').style.display=multi?'':'none';q('#pvArrowR').style.display=multi?'':'none';
  q('#pvPrev').disabled=q('#pvNext').disabled=!multi;
  // preload neighbours so arrows feel instant
  [idx-1,idx+1].forEach(i=>{const n=list[(i+list.length)%list.length];
   if(n&&PHOTO_EXTS.includes(n.split('.').pop().toLowerCase()))
    new Image().src='/api/files/view?path='+encodeURIComponent(n);});
 }
 function step(d){idx=(idx+d+list.length)%list.length;show();}
 q('#pvPrev').onclick=q('#pvArrowL').onclick=()=>step(-1);
 q('#pvNext').onclick=q('#pvArrowR').onclick=()=>step(1);
 q('#pvTab').onclick=()=>window.open('/api/files/view?path='+encodeURIComponent(list[idx]),'_blank');
 q('#pvApp').onclick=()=>window.open('/gate/kirraphotos-app','_blank');
 function onKey(e){
  if(!document.body.contains(win)){document.removeEventListener('keydown',onKey);return;}
  if(e.key==='ArrowLeft'){e.preventDefault();step(-1);}
  else if(e.key==='ArrowRight'){e.preventDefault();step(1);}
  else if(e.key==='Home'){idx=0;show();}
  else if(e.key==='End'){idx=list.length-1;show();}
  else if(e.key==='Escape'){win.remove();delete wins['kirraphotos-viewer'];renderTasks();
   document.removeEventListener('keydown',onKey);}}
 document.addEventListener('keydown',onKey);
 let tx=null,ty=null;
 const stage=q('#pvStage');
 stage.addEventListener('touchstart',e=>{tx=e.touches[0].clientX;ty=e.touches[0].clientY;},{passive:true});
 stage.addEventListener('touchend',e=>{
  if(tx===null)return;const dx=e.changedTouches[0].clientX-tx,dy=e.changedTouches[0].clientY-ty;
  tx=ty=null;if(Math.abs(dx)>40&&Math.abs(dx)>Math.abs(dy))step(dx<0?1:-1);},{passive:true});
 show();focusWin('kirraphotos-viewer');
}
window.openPhotoViewer=openPhotoViewer;
async function openFile(path,siblings){
 const name=path.split('/').pop(), ext=name.split('.').pop().toLowerCase();
 if([...PHOTO_EXTS,...VIDEO_EXTS].includes(ext)){openPhotoViewer(path,siblings);return;}
 if(['doc','docx','odt','rtf','xls','xlsx','ods','csv','ppt','pptx','odp'].includes(ext)){
  // Straight to KirraOffice in the remembered mode — no floating
  // choice window (Rasel). ⋯ menu / bottom bar tab-vs-window picks
  // update the remembered mode via openOffice(path, mode).
  openOffice(path);return;
 }
 const win=makeWin('file-'+path,'📄 '+name,980,720);win.classList.add('max');
 const body=win.querySelector('.winbody');body.style.padding='0';
 const url='/api/files/view?path='+encodeURIComponent(path);
 if(['txt','md','log','json','yml','yaml','conf','ini','sh','py','js','css','html','csv'].includes(ext)){
  body.style.padding='14px';
  body.innerHTML='<div class=btnrow><button id=feSave>💾 Save</button>'
   +'<button class=ghost onclick="window.open(\''+url+'\',\'_blank\')">↗ Tab</button></div>'
   +'<textarea id=feText style="width:100%;height:calc(100% - 60px);font:14px/1.5 monospace"></textarea>';
  body.querySelector('#feText').value=await(await fetch(url)).text();
  body.querySelector('#feSave').onclick=()=>post('/api/files/save',
   {path:path,content:body.querySelector('#feText').value});
 } else if(['pdf','mp3'].includes(ext)){
  body.innerHTML='<iframe src="'+url+'" style="width:100%;height:100%;border:0;background:#fff"></iframe>';
 } else {
  body.style.padding='18px';
  body.innerHTML='<p>No embedded viewer for .'+ext+' yet.</p>'
   +'<p><a href="/api/files/download?path='+encodeURIComponent(path)+'">⬇ Download '+esc(name)+'</a></p>';
 }
 focusWin('file-'+path);}
const WIDGETS={cpu:'CPU',memory:'Memory',storage:'Storage',network:'Network',
 apps:'Apps',system:'System',history:'CPU & Memory history',nethistory:'Network history',
 donut:'Storage use',gpu:'GPU',services:'Services',docker:'Docker containers',
 sysinfo:'System info'};
function widgetPrefs(){try{return JSON.parse(localStorage.kirraWidgets||'null')}catch(e){return null}}
function applyWidgets(){
 const prefs=widgetPrefs()||Object.keys(WIDGETS).filter(k=>
  !['gpu','services','docker','sysinfo'].includes(k));
 document.querySelectorAll('[data-widget]').forEach(w=>
  w.style.display=prefs.includes(w.dataset.widget)?'':'none');
 if(prefs.includes('gpu'))fetch('/api/system').then(r=>r.json()).then(j=>{
  document.getElementById('wGpu').textContent=j.gpu||'None detected';
  document.getElementById('wGpuTxt').textContent=j.gpu?'':'No discrete GPU found';});
 if(prefs.includes('services'))fetch('/api/services').then(r=>r.json()).then(j=>{
  const run=(j.services||j||[]).filter(x=>x.active==='active'||x.state==='running').length;
  document.getElementById('wSvc').textContent=run+' running';
  document.getElementById('wSvcTxt').textContent='systemd services';});
 if(prefs.includes('docker'))fetch('/api/docker').then(r=>r.json()).then(j=>{
  const cs=j.containers||[];
  document.getElementById('wDocker').textContent=
   cs.filter(c=>c.status.startsWith('Up')).length+' / '+cs.length+' up';
  document.getElementById('wDockerTxt').textContent=cs.map(c=>c.name).join(', ');});
 if(prefs.includes('sysinfo'))fetch('/api/system').then(r=>r.json()).then(j=>{
  document.getElementById('wSys').innerHTML=
   'Hostname: '+esc(j.hostname||'')+'<br>OS: '+esc(j.os||'')+
   '<br>Kernel: '+esc(j.kernel||'')+'<br>Uptime: '+esc(String(j.uptime||''));});
}
function openWidgetWizard(){
 const win=makeWin('widget-wizard','➕ Dashboard widgets',520,560);
 const prefs=widgetPrefs()||Object.keys(WIDGETS).filter(k=>
  !['gpu','services','docker','sysinfo'].includes(k));
 win.querySelector('.winbody').innerHTML='<p class=muted>Choose what the dashboard shows:</p>'+
  Object.entries(WIDGETS).map(([k,v])=>'<p><label><input type=checkbox data-w="'+k+'" '+
   (prefs.includes(k)?'checked':'')+'> '+v+'</label></p>').join('')+
  '<p><button id=wwSave>Save dashboard</button></p>';
 win.querySelector('#wwSave').onclick=()=>{
  const chosen=[...win.querySelectorAll('[data-w]:checked')].map(c=>c.dataset.w);
  localStorage.kirraWidgets=JSON.stringify(chosen);applyWidgets();
  toast('Dashboard updated');};
 focusWin('widget-wizard');}
const THEMES={kirra:'Kirra Purple',midnight:'Midnight',ocean:'Ocean',sunset:'Sunset',light:'Light'};
function applyTheme(name){
 document.documentElement.dataset.theme=name||localStorage.kirraTheme||'kirra';
 localStorage.kirraTheme=document.documentElement.dataset.theme;}
function openThemePicker(){
 const win=makeWin('themes','🎨 Theme',420,420);
 win.querySelector('.winbody').innerHTML='<p class=muted>Choose your KirraNAS look:</p>'+
  Object.entries(THEMES).map(([k,v])=>'<p><button class=ghost style=width:100% onclick="applyTheme(\''+k+'\')">'+v+'</button></p>').join('');
 focusWin('themes');}
document.addEventListener('DOMContentLoaded',()=>{applyWidgets();applyTheme();});
async function scanPhotos(){
 if(!await kirraConfirm('Scan / Index photos?','KirraPhotos already watches your pools (/srv) and home folders (~/Photos and ~/Pictures) — there is no add-folder step inside PhotoPrism. This scan indexes new photos so they appear in the library. Originals stay in place.','🔍 Scan photos',false,'🖼️'))return;
 const {win,body}=jobShell('Scanning photos','Sending scan request…');
 let r;
 try{const resp=await fetch('/api/photos/index',{method:'POST',headers:{'X-KirraNAS':'1','Content-Type':'application/x-www-form-urlencoded'},body:mode?('mode='+encodeURIComponent(mode)):''});r=await resp.json();}
 catch(e){body.querySelector('#aaMsg').innerHTML='<p>❌ Could not contact KirraNAS: '+esc(e.message)+'</p>';return;}
 if(!r.job){body.querySelector('#aaBar').style.width='100%';
  body.querySelector('#aaMsg').innerHTML='<p>❌ '+esc(r.error||r.message||'Unknown error')+'</p>';return;}
 pollTaskLog();showJobPopup(r.job,'Scanning photos',()=>scanPhotos());}
async function bundle(id,mode){mode=mode||'docker';const modeTxt=mode==='builtin'?'Built into KirraNAS: zero setup, no Docker, no download, no separate account. Opens behind your KirraNAS login.':mode==='native'?'Native OS install: systemd service directly on this machine, no Docker (works on 32-bit).':'Docker install: isolated container, easy update/remove.';if(!await kirraConfirm('Install '+id+' ('+mode+')?',modeTxt+' Downloads and auto-configures '+id+' with KirraNAS single sign-on, then health-checks it. Progress shows in a window and the bottom task bar.','Install '+mode,false,'📦'))return;
 const {win,body}=jobShell('Installing '+id,'Sending install request for '+id+'…');
 let r;
 try{const resp=await fetch('/api/bundles/'+id+'/install',{method:'POST',headers:{'X-KirraNAS':'1','Content-Type':'application/x-www-form-urlencoded'},body:'mode='+encodeURIComponent(mode)});r=await resp.json();}
 catch(e){body.querySelector('#aaBar').style.width='100%';body.querySelector('#aaStage').textContent='Failed — see reason below';
  body.querySelector('#aaMsg').innerHTML='<p>❌ Could not contact KirraNAS: '+esc(e.message)+'</p><button onclick="bundle(\''+id+'\',\''+mode+'\')">↻ Retry</button>';return;}
 if(!r.job){body.querySelector('#aaBar').style.width='100%';body.querySelector('#aaStage').textContent='Failed — see reason below';
  body.querySelector('#aaMsg').innerHTML='<p>❌ '+esc(r.error||r.message||'Unknown error')+'</p><button onclick="bundle(\''+id+'\')">↻ Retry</button>';return;}
 pollTaskLog();showJobPopup(r.job,'Installing '+id,()=>bundle(id));}

function jobStatusIcon(j){return j.status==='running'?'⏳':j.status==='done'?'✅':'❌';}
function jobTime(ts){return ts?new Date(ts*1000).toLocaleTimeString():'—';}
async function pollJobDone(jobId,cb){const t=setInterval(async()=>{
 try{const j=await(await fetch('/api/jobs/'+jobId)).json();
  if(j.done){clearInterval(t);if(cb)cb(j);}}catch(e){clearInterval(t);}},900);}

// --- graphical live installer wizard (Rasel 25 Dec) ---
let LI={step:1,disks:[],disk:'',mode:'whole',root_gb:60,data_mode:'rest',data_gb:100,swap_gb:0,bootloader:'both',hostname:'kirranas',admin_user:'admin',job:null};
function liGB(b){return b>=1e12?(b/1e12).toFixed(2)+' TB':b>=1e9?(b/1e9).toFixed(1)+' GB':Math.round(b/1e6)+' MB';}
function liBar(segs,total,label){
 const cols={'vfat':'#4cc9f0','ext4':'#7c5cff','btrfs':'#2ec4b6','zfs':'#2ec4b6','swap':'#f9844a','ntfs':'#ef476f','':'#5a4a8a'};
 let used=0;const parts=(segs||[]).map(s=>{const b=s.size_bytes||0;used+=b;
  const pct=total?Math.max(b/total*100,0):0;
  const col=s.color||cols[s.fstype||s.fs||'']||'#5a4a8a';
  const un=(s.key==='free')?' unalloc':'';
  return '<div class="seg'+un+'" style="width:'+pct+'%;background:'+col+'" title="'+esc((s.label||s.name||'')+' '+liGB(b)+' '+(s.fstype||s.fs||'')+' '+(s.mountpoint||s.mount||''))+'"><span>'+esc(s.label||s.name||'')+'</span><span>'+liGB(b)+'</span></div>';}).join('');
 const free=total-used;
 const tail=free>total*0.005?'<div class="seg unalloc" style="width:'+(free/total*100)+'%"><span>Unallocated</span><span>'+liGB(free)+'</span></div>':'';
 return (label?'<p class=muted style="margin:8px 0 0">'+esc(label)+'</p>':'')+'<div class=partbar>'+parts+tail+'</div>';}
function liPlanSegs(d){
 if(!d)return[];const ESP=512*1024*1024,BIOS=4*1024*1024,OVERHEAD=8*1024*1024,swap=LI.swap_gb*1e9;const segs=[{key:'esp',label:'EFI System',size_bytes:ESP,fs:'vfat',mount:'/boot/efi',color:'#4cc9f0'},{key:'bios',label:'BIOS boot',size_bytes:BIOS,fs:'',mount:'',color:'#90be6d'}];
 if(LI.mode==='whole'){segs.push({key:'root',label:'KirraNAS system',size_bytes:d.size_bytes-ESP-BIOS-OVERHEAD-swap,fs:'ext4',mount:'/',color:'#7c5cff'});}
 else{segs.push({key:'root',label:'KirraNAS system',size_bytes:LI.root_gb*1e9,fs:'ext4',mount:'/',color:'#7c5cff'});
  const left=d.size_bytes-ESP-BIOS-OVERHEAD-swap-LI.root_gb*1e9;
  if(LI.data_mode==='rest'&&left>0)segs.push({key:'data',label:'Data (pool-ready)',size_bytes:left,fs:'ext4',mount:'/srv/data',color:'#2ec4b6'});
  if(LI.data_mode==='size')segs.push({key:'data',label:'Data (pool-ready)',size_bytes:LI.data_gb*1e9,fs:'ext4',mount:'/srv/data',color:'#2ec4b6'});}
 if(swap)segs.push({key:'swap',label:'Swap',size_bytes:swap,fs:'swap',mount:'',color:'#f9844a'});
 return segs;}
function liDisk(){return LI.disks.find(d=>d.name===LI.disk);}
function liSteps(){
 const names=['Choose disk','Partitioning','Hostname & admin','Summary','Install'];
 return '<div class=li-steps>'+names.map((n,i)=>'<span class="'+(LI.step===i+1?'on':LI.step>i+1?'done':'')+'">'+(LI.step>i+1?'✓':i+1)+'. '+n+'</span>').join('<span class=li-arrow>→</span>')+'</div>';}
async function openLiveInstall(){
 const win=makeWin('live-install','💾 Install KirraNAS to disk',980,760);win.classList.add('max');focusWin('live-install');
 const body=win.querySelector('.winbody');
 body.innerHTML='<h2>Install KirraNAS</h2><p class=muted>Loading disks…</p>';
 try{const r=await(await fetch('/api/live-install?ts='+Date.now(),{cache:'no-store'})).json();
  if(!r.live&&!r.demo){body.innerHTML='<h2>Install KirraNAS</h2><p>✅ This KirraNAS is already installed — the installer only runs from the live ISO.</p>';return;}
  LI.disks=r.disks||[];LI.step=1;
  const first=LI.disks.find(d=>d.selectable);LI.disk=first?first.name:'';
  if(r.job&&!r.job.done){LI.job=r.job.id;LI.step=5;}
  liRender(body);
 }catch(e){body.innerHTML='<h2>Install KirraNAS</h2><p>❌ Could not load disks: '+esc(e.message)+'</p><button onclick="openLiveInstall()">↻ Retry</button>';}}
function liRender(body){
 body=body||document.querySelector('#live-install .winbody')||wins['live-install'].querySelector('.winbody');
 const d=liDisk();let h='<h2>💾 Install KirraNAS to disk</h2>'+liSteps();
 if(LI.step===1){
  h+='<p class=muted>Step 1 of 5 — choose the disk KirraNAS will be installed on. <b>Everything on the chosen disk will be erased.</b> Other disks (your data pools) are not touched. The live install media cannot be chosen.</p>';
  h+=LI.disks.map(x=>{
   const cur=(x.partitions&&x.partitions.length)?liBar(x.partitions.map(p=>({label:p.name+(p.label?' '+p.label:''),size_bytes:p.size_bytes,fstype:p.fstype,mountpoint:p.mountpoint})),x.size_bytes,'Current layout on /dev/'+x.name+' — will be erased if chosen:')
     :'<p class=muted>No partitions found (blank disk).</p>';
   const dis=x.selectable?'':'disabled';
   const note=x.block_reason?'<span class="badge warn">'+esc(x.block_reason)+'</span>':(x.in_use?'<span class="badge warn">'+esc(x.in_use)+'</span>':'');
   return '<div class="li-disk'+(LI.disk===x.name?' sel':'')+'"><label><input type=radio name=liDisk value="'+esc(x.name)+'" '+(LI.disk===x.name?'checked':'')+' '+dis+' onchange="LI.disk=this.value;liRender()"> <b>/dev/'+esc(x.name)+'</b> — '+esc(x.model||x.brand||'Disk')+' · '+esc(x.size||liGB(x.size_bytes))+(x.tran?' · '+esc(x.tran):'')+(x.serial?' · serial '+esc(x.serial):'')+' '+note+'</label>'+cur+'</div>';}).join('')
   ||'<p>❌ No disks found.</p>';
  h+='<div class=btnrow><button '+(d?'':'disabled')+' onclick="LI.step=2;liRender()">Next: Partitioning →</button></div>';
 }
 if(LI.step===2){
  h+='<p class=muted>Step 2 of 5 — guided partitioning for <b>/dev/'+esc(LI.disk)+'</b> ('+esc(d.size||liGB(d.size_bytes))+'). The bar shows exactly what will be created.</p>';
  h+='<div class=li-opt><label><input type=radio name=liMode value=whole '+(LI.mode==='whole'?'checked':'')+' onchange="LI.mode=this.value;liRender()"> <b>Guided — use whole disk (recommended)</b><br><span class=muted>EFI boot + KirraNAS system fills the disk. Simplest; add data pool disks later in Storage.</span></label></div>';
  h+='<div class=li-opt><label><input type=radio name=liMode value=manual '+(LI.mode==='manual'?'checked':'')+' onchange="LI.mode=this.value;liRender()"> <b>Manual sizes</b><br><span class=muted>Choose system size and an optional data partition on the same disk.</span></label>';
  if(LI.mode==='manual'){
   const maxRoot=Math.max(12,Math.floor(d.size_bytes/1e9)-2);
   h+='<div class=li-grid><label>System partition (GB, min 12)<input type=number id=liRoot min=12 max='+maxRoot+' value='+LI.root_gb+' oninput="LI.root_gb=+this.value||0;liPreview()"></label>'
    +'<label>Data partition<select id=liDataMode onchange="LI.data_mode=this.value;liRender()"><option value=rest '+(LI.data_mode==='rest'?'selected':'')+'>Rest of disk → /srv/data</option><option value=size '+(LI.data_mode==='size'?'selected':'')+'>Fixed size (GB)</option><option value=none '+(LI.data_mode==='none'?'selected':'')+'>None — leave unallocated</option></select></label>'
    +(LI.data_mode==='size'?'<label>Data size (GB)<input type=number id=liData min=1 value='+LI.data_gb+' oninput="LI.data_gb=+this.value||0;liPreview()"></label>':'')
    +'</div>';}
  h+='<div class=li-opt><b>Bootloader</b><br><label><input type=radio name=liBoot value=both '+(LI.bootloader==='both'?'checked':'')+' onchange="LI.bootloader=this.value"> Both UEFI + BIOS (recommended)</label><br><label><input type=radio name=liBoot value=bios '+(LI.bootloader==='bios'?'checked':'')+' onchange="LI.bootloader=this.value"> BIOS / legacy only — ignore UEFI (old 32-bit NAS)</label><br><label><input type=radio name=liBoot value=uefi '+(LI.bootloader==='uefi'?'checked':'')+' onchange="LI.bootloader=this.value"> UEFI only</label></div>';
  h+='</div><div class=li-opt><label>Swap (GB, 0 = none — NAS usually needs none)<input type=number id=liSwap min=0 max=64 value='+LI.swap_gb+' oninput="LI.swap_gb=+this.value||0;liPreview()" style="width:120px"></label></div>';
  h+='<div id=liPreview></div><div id=liErr class=dlgerr></div>';
  h+='<div class=btnrow><button class=ghost onclick="LI.step=1;liRender()">← Back</button><button onclick="liCheckPlan(3)">Next: Hostname & admin →</button></div>';
 }
 if(LI.step===3){
  h+='<p class=muted>Step 3 of 5 — name this NAS and create its admin account (portal, SMB and sudo login after reboot).</p>';
  h+='<div class=li-grid><label>Hostname<input id=liHost value="'+esc(LI.hostname)+'" placeholder="kirranas"></label>'
   +'<label>Admin username<input id=liAdmin value="'+esc(LI.admin_user)+'" placeholder="admin"></label>'
   +'<label>Admin password (min 8)<span class=li-pw><input type=password id=liPw autocomplete=new-password oninput="liStrength()"><button type=button class=ghost onclick="liEye(\'liPw\',this)">👁</button></span><span class=muted id=liStrength></span></label>'
   +'<label>Repeat password<span class=li-pw><input type=password id=liPw2 autocomplete=new-password><button type=button class=ghost onclick="liEye(\'liPw2\',this)">👁</button></span></label></div>';
  h+='<div id=liErr class=dlgerr></div><div class=btnrow><button class=ghost onclick="LI.step=2;liRender()">← Back</button><button onclick="liSaveAccount()">Next: Summary →</button></div>';
 }
 if(LI.step===4){
  const segs=liPlanSegs(d);
  h+='<p class=muted>Step 4 of 5 — check everything. Nothing has been erased yet.</p>';
  h+='<div class=kv><div><small>Install disk</small><b>/dev/'+esc(d.name)+'</b></div><div><small>Model</small><b>'+esc(d.model||'—')+'</b></div><div><small>Serial</small><b>'+esc(d.serial||'—')+'</b></div><div><small>Size</small><b>'+esc(d.size||liGB(d.size_bytes))+'</b></div><div><small>Hostname</small><b>'+esc(LI.hostname)+'</b></div><div><small>Admin user</small><b>'+esc(LI.admin_user)+'</b></div><div><small>Bootloader</small><b>'+esc(LI.bootloader)+'</b></div><div><small>Partitioning</small><b>'+(LI.mode==='whole'?'Guided — whole disk':'Manual sizes')+'</b></div></div>';
  h+=liBar(segs,d.size_bytes,'New layout that will be created on /dev/'+d.name+':');
  h+='<table><tr><th>Partition</th><th>Size</th><th>Filesystem</th><th>Mount</th></tr>'+segs.map(s=>'<tr><td>'+esc(s.label)+'</td><td>'+liGB(s.size_bytes)+'</td><td>'+esc(s.fs||'—')+'</td><td>'+esc(s.mount||'—')+'</td></tr>').join('')+'</table>';
  h+='<div class=li-warn>⚠️ <b>Everything on /dev/'+esc(d.name)+' ('+esc(d.model||'')+' '+esc(d.serial||'')+') will be permanently erased.</b> Make sure your backup is current. Other disks are not touched.</div>';
  h+='<label>Type exactly <b>ERASE /dev/'+esc(d.name)+'</b> to enable Install<input id=liConfirm placeholder="ERASE /dev/'+esc(d.name)+'" oninput="document.getElementById(\'liGo\').disabled=this.value.trim()!==\'ERASE /dev/'+esc(d.name)+'\'" style="width:100%"></label>';
  h+='<div id=liErr class=dlgerr></div><div class=btnrow><button class=ghost onclick="LI.step=3;liRender()">← Back</button><button id=liGo class=danger disabled onclick="liStart()">💾 Install KirraNAS now</button></div>';
 }
 if(LI.step===5){
  h+='<p class=muted>Step 5 of 5 — installing. Do not power off or remove the install media.</p>'
   +'<div class=bar style="height:22px"><div id=liBarFill style="width:2%;height:100%"></div></div>'
   +'<p id=liStage>Starting…</p><pre id=liLog style="max-height:260px;overflow:auto;white-space:pre-wrap;font-size:12px"></pre><div id=liDone></div>';
 }
 body.innerHTML=h;body.scrollTop=0;
 if(LI.step===2)liPreview();
 if(LI.step===5&&LI.job)liPoll();
}
function liPreview(){const d=liDisk();const el=document.getElementById('liPreview');if(!d||!el)return;
 const segs=liPlanSegs(d);const total=segs.reduce((a,s)=>a+s.size_bytes,0);
 el.innerHTML=liBar(segs,d.size_bytes,'Proposed layout on /dev/'+d.name+':')
  +'<p class=muted>'+segs.map(s=>esc(s.label)+' '+liGB(s.size_bytes)+(s.mount?' → '+esc(s.mount):'')).join(' · ')
  +(total>d.size_bytes?' · <b style="color:#ff8fa3">⚠️ sizes exceed the disk</b>':'')+'</p>';}
async function liCheckPlan(next){
 const r=await post('/api/live-install',{action:'plan',disk:LI.disk,mode:LI.mode,root_gb:LI.root_gb,data_mode:LI.data_mode,data_gb:LI.data_gb,swap_gb:LI.swap_gb,bootloader:LI.bootloader,hostname:LI.hostname,admin_user:LI.admin_user});
 if(!r.ok){const e=document.getElementById('liErr');if(e){e.textContent='⚠️ '+(r.error||'Invalid plan');e.style.display='block';}return;}
 LI.step=next;liRender();}
function liEye(id,btn){const i=document.getElementById(id);i.type=i.type==='password'?'text':'password';btn.textContent=i.type==='password'?'👁':'🙈';}
function liStrength(){const v=document.getElementById('liPw').value;const el=document.getElementById('liStrength');
 const score=(v.length>=8)+(v.length>=12)+(/[a-z]/.test(v)&&/[A-Z]/.test(v))+(/\d/.test(v))+(/[^A-Za-z0-9]/.test(v));
 el.textContent=v?('Strength: '+['too short','weak','okay','good','strong','excellent'][score]):'';}
function liSaveAccount(){
 LI.hostname=document.getElementById('liHost').value.trim().toLowerCase()||'kirranas';
 LI.admin_user=document.getElementById('liAdmin').value.trim()||'admin';
 LI._pw=document.getElementById('liPw').value;LI._pw2=document.getElementById('liPw2').value;
 const err=m=>{const e=document.getElementById('liErr');e.textContent='⚠️ '+m;e.style.display='block';};
 if(LI._pw.length<8)return err('Admin password must be at least 8 characters.');
 if(LI._pw!==LI._pw2)return err('Admin passwords do not match.');
 liCheckPlan(4);}
async function liStart(){
 const r=await post('/api/live-install',{action:'start',disk:LI.disk,mode:LI.mode,root_gb:LI.root_gb,data_mode:LI.data_mode,data_gb:LI.data_gb,swap_gb:LI.swap_gb,bootloader:LI.bootloader,hostname:LI.hostname,admin_user:LI.admin_user,password:LI._pw||'',password2:LI._pw2||'',confirm:document.getElementById('liConfirm').value.trim()});
 if(!r.ok||!r.job){const e=document.getElementById('liErr');if(e){e.textContent='⚠️ '+(r.error||'Installer did not start');e.style.display='block';}return;}
 LI.job=r.job;LI._pw=LI._pw2='';LI.step=5;liRender();pollTaskLog();}
function liPoll(){
 clearInterval(LI._timer);
 const tick=async()=>{try{const j=await(await fetch('/api/jobs/'+encodeURIComponent(LI.job))).json();
   const bar=document.getElementById('liBarFill');if(!bar){clearInterval(LI._timer);return;}
   bar.style.width=(j.pct||0)+'%';
   document.getElementById('liStage').textContent=(j.stage||'Installing…')+' '+(j.pct||0)+'%';
   const log=document.getElementById('liLog');log.textContent=(j.log||[]).join('\n');log.scrollTop=1e9;
   if(j.done){clearInterval(LI._timer);pollTaskLog();
    document.getElementById('liDone').innerHTML='<div class=li-warn style="border-color:'+(j.ok?'#3ddc97':'#ff8fa3')+'">'
     +(j.ok?'✅ ':'❌ ')+esc(j.message||'')+'</div>'
     +(j.ok?'<div class=btnrow><button onclick="liReboot()">↻ Remove media & reboot now</button><button class=ghost onclick="showDesktop()">Reboot later</button></div>'
           :'<div class=btnrow><button onclick="LI.step=4;liRender()">↻ Back to summary & retry</button></div>');}
  }catch(e){const s=document.getElementById('liStage');if(s)s.textContent='⚠️ Cannot reach KirraNAS — retrying…';}};
 tick();LI._timer=setInterval(tick,900);}
async function liReboot(){
 if(!await kirraConfirm('Reboot now?','Remove the USB/install media first, otherwise the machine may boot the live installer again. After reboot, open https://<this-machine-ip>:8768 and sign in with your new admin account.','Reboot now',false,'↻'))return;
 await post('/api/live-install',{action:'reboot',confirm:'reboot'});}

function showJobPopup(jobId,title,retry){
 const {win,body}=jobShell(title,'Waiting for status…');
 const fail=msg=>{if(win._jobTimer){clearInterval(win._jobTimer);win._jobTimer=null;}
  win.querySelector('.titlebar b').textContent='❌ '+title;
  const bar=body.querySelector('#aaBar');if(bar)bar.style.width='100%';
  const st=body.querySelector('#aaStage');if(st)st.textContent='Failed — see reason below';
  const lg=body.querySelector('#aaLog');if(lg)lg.textContent+='\n❌ '+msg;
  body.querySelector('#aaMsg').innerHTML='<div style="border:1px solid #ff8fa3;border-radius:12px;padding:12px;margin:10px 0"><p style="white-space:pre-wrap">❌ '+esc(msg)+'</p>'
   +(retry?'<button id=aaRetry>↻ Retry</button> ':'')+'<button class=ghost onclick="location.reload()">Refresh dashboard</button></div>';
  const rb=body.querySelector('#aaRetry');if(rb&&retry)rb.onclick=retry;};
 if(!jobId){fail('KirraNAS did not return a job id, so there is no install progress to show. Nothing may have started — Retry, or check the bottom task bar.');return;}
 if(win._jobTimer)clearInterval(win._jobTimer);
 const t0=Date.now();let fails=0;
 const tickJob=async()=>{
  let resp,j;
  try{resp=await fetch('/api/jobs/'+encodeURIComponent(jobId));j=await resp.json();}
  catch(e){fails++;
   const st=body.querySelector('#aaStage');
   if(st)st.textContent='⚠️ Cannot reach KirraNAS — retrying… ('+fails+')';
   const lg=body.querySelector('#aaLog');
   if(lg&&fails===1)lg.textContent+='\n⚠️ Status check failed ('+e.message+') — retrying every second…';
   return;}
  const bar=body.querySelector('#aaBar');
  if(!bar){clearInterval(win._jobTimer);win._jobTimer=null;return;}
  if(!resp.ok||!j||j.error||!j.id){
   fail('Install job not found on KirraNAS ('+((j&&j.error)||('HTTP '+resp.status))+'). '
    +'The portal may have restarted, which clears job history — check Installed Apps / the task bar, then Retry if the app is not installed.');
   return;}
  fails=0;
  bar.style.width=(j.pct||0)+'%';
  const secs=Math.round((Date.now()-t0)/1000);
  body.querySelector('#aaStage').textContent=(j.stage||'Working…')+' '+(j.pct||0)+'%'
   +(j.done?'':' · '+secs+'s elapsed — first install downloads/builds images and can take minutes');
  body.querySelector('#aaLog').textContent=(j.log||[]).join('\n')||'Working…';
  body.querySelector('#aaLog').scrollTop=1e9;
  if(j.containers&&j.containers.length)body.querySelector('#aaContainers').innerHTML='<p>'+j.containers.map(c=>{
   const ic=c.health==='green'||c.state==='running'?'🟢':c.health==='amber'?'🟠':'🔴';
   return ic+' '+esc(c.name)+' — '+esc(c.status||c.state||'')+(c.pid?' · PID '+c.pid:'')+(c.memory?' · '+esc(c.memory):'');}).join('<br>')+'</p>';
  if(j.done){clearInterval(win._jobTimer);win._jobTimer=null;pollTaskLog();
   win.querySelector('.titlebar b').textContent=(j.ok?'✅ ':'❌ ')+title;
   body.querySelector('#aaMsg').innerHTML='<div style="border:1px solid '+(j.ok?'#3ddc97':'#ff8fa3')+';border-radius:12px;padding:12px;margin:10px 0"><p style="white-space:pre-wrap">'+esc(j.message||'')+'</p>'
   +(j.ok?'<button onclick="location.reload()">↻ Refresh dashboard (status dot)</button>'
         :(retry?'<button id=aaRetry>↻ Retry</button> ':'')+'<button class=ghost onclick="location.reload()">Refresh dashboard</button>')+'</div>';
   const rb=body.querySelector('#aaRetry');if(rb&&retry)rb.onclick=retry;
   body.querySelector('#aaMsg').scrollIntoView({behavior:'smooth',block:'center'});}
 };
 tickJob();win._jobTimer=setInterval(tickJob,700);}
let jobPanelOpen=false;
function toggleJobPanel(){jobPanelOpen=!jobPanelOpen;
 document.getElementById('jobPanel').style.display=jobPanelOpen?'block':'none';
 document.getElementById('tasklogArrow').textContent=jobPanelOpen?'▼':'▲';
 if(jobPanelOpen)pollTaskLog();}
async function expandJob(id,row){
 const next=row.nextElementSibling;
 if(next&&next.classList.contains('jobdetail')){next.remove();return;}
 const j=await(await fetch('/api/jobs/'+id)).json();
 const tr=document.createElement('tr');tr.className='jobdetail';
 tr.innerHTML='<td colspan=4><div class=jobout>'+esc((j.message||'')+'\n'+(j.log||[]).join('\n'))+'</div>'
  +'<button class=ghost onclick="showJobPopup(\''+id+'\',\''+esc(j.label||j.kind||'Task')+'\')">Open progress window</button></td>';
 row.after(tr);}
async function pollTaskLog(){
 try{const jobs=await(await fetch('/api/jobs')).json();
  const txt=document.getElementById('tasklogTxt');if(!txt)return;
  if(!jobs.length){txt.textContent='No tasks yet';}
  else{const j=jobs[0];txt.textContent=jobTime(j.started)+' · '+j.label+' · '+jobStatusIcon(j)+' '+j.status+(j.status==='running'?' '+(j.pct||0)+'%':'');}
  const rows=document.getElementById('jobRows');
  if(rows&&jobPanelOpen){const open=[...rows.querySelectorAll('.jobdetail')].length;
   if(!open)rows.innerHTML=jobs.length?jobs.map(j=>'<tr class=jobrow onclick="expandJob(\''+j.id+'\',this)"><td>'+jobTime(j.started)+'</td><td>'+esc(j.label)+'</td><td>'+jobStatusIcon(j)+' '+j.status+'</td><td class=muted>'+esc(j.stage||'')+'</td></tr>').join('')
    :'<tr><td colspan=4 class=muted>No tasks yet — start an app, service, pool or backup.</td></tr>';}
 }catch(e){}}
setInterval(pollTaskLog,2500);document.addEventListener('DOMContentLoaded',pollTaskLog);
async function uninstallApp(id){
 const vals=await kirraDialog({title:'Uninstall '+id,icon:'🗑️',danger:true,
  explain:'Admin only. Choose what happens to '+id+' data. Keep data removes the containers/service only — reinstall later and it picks up where it left off. Completely remove data also deletes the app folder, its config/database and Docker volumes. Pools, shares, home folders and media the app only mounted are never deleted either way.',
  okLabel:'Uninstall',
  fields:[{name:'mode',label:'Data',type:'select',value:'keep',options:[
   ['keep','Keep data (recommended)','Containers/service removed; app folder, config and data kept for reinstall.'],
   ['remove','Completely remove data','App folder, config/database, Docker volumes and SSO client permanently deleted. Cannot be undone.']]}]});
 if(!vals)return;
 let confirm='';
 if(vals.mode==='remove'){
  const typed=await kirraDialog({title:'Completely remove '+id+' data?',icon:'⚠️',danger:true,
   explain:'This permanently deletes the '+id+' app folder and all its data/config. Backup first if unsure. Pools, shares, home folders and mounted media are not touched.',
   okLabel:'🗑️ Remove everything',
   fields:[{name:'confirm',label:'Type REMOVE '+id+' to confirm',required:true,match:'REMOVE '+id}]});
  if(!typed)return;
  confirm=typed.confirm;
 }
 const {win,body}=jobShell('Uninstalling '+id,'Sending uninstall request for '+id+'…');
 let r;
 try{const resp=await fetch('/api/apps/'+id+'/uninstall',{method:'POST',headers:{'X-KirraNAS':'1','Content-Type':'application/x-www-form-urlencoded'},body:'remove_data='+(vals.mode==='remove'?'1':'0')+'&confirm='+encodeURIComponent(confirm)});r=await resp.json();}
 catch(e){body.querySelector('#aaBar').style.width='100%';body.querySelector('#aaStage').textContent='Failed — see reason below';
  body.querySelector('#aaMsg').innerHTML='<p>❌ Could not contact KirraNAS: '+esc(e.message)+'</p><button onclick="uninstallApp(\''+id+'\')">↻ Retry</button>';return;}
 if(!r.job){body.querySelector('#aaBar').style.width='100%';body.querySelector('#aaStage').textContent='Failed — see reason below';
  body.querySelector('#aaMsg').innerHTML='<p>❌ '+esc(r.error||r.message||'Unknown error')+'</p>';return;}
 pollTaskLog();showJobPopup(r.job,'Uninstalling '+id,()=>uninstallApp(id));}

async function act(id,action,mode){
 const verb={start:'Starting',stop:'Stopping',restart:'Restarting'}[action]||action;
 const {win,body}=jobShell(verb+' '+id,'Sending '+action+' request for '+id+'…');
 let r;
 try{const resp=await fetch('/api/apps/'+id+'/'+action,{method:'POST',headers:{'X-KirraNAS':'1','Content-Type':'application/x-www-form-urlencoded'},body:''});r=await resp.json();}
 catch(e){body.querySelector('#aaBar').style.width='100%';body.querySelector('#aaStage').textContent='Failed — see reason below';
  body.querySelector('#aaMsg').innerHTML='<p>❌ Could not contact KirraNAS: '+esc(e.message)+'</p><button onclick="act(\''+id+'\',\''+action+'\')">↻ Retry</button>';return;}
 if(!r.job){body.querySelector('#aaBar').style.width='100%';body.querySelector('#aaStage').textContent='Failed — see reason below';
  body.querySelector('#aaMsg').innerHTML='<p>❌ '+esc(r.error||r.message||'Unknown error')+'</p><button onclick="act(\''+id+'\',\''+action+'\')">↻ Retry</button>';return;}
 pollTaskLog();
 showJobPopup(r.job,verb+' '+id,()=>act(id,action));}
function fmt(n){if(n==null)return'—';const u=['B','KB','MB','GB','TB'];let i=0;while(n>=1024&&i<4){n/=1024;i++;}return n.toFixed(1)+' '+u[i];}
function capBar(used,total){if(!total)return'';const pct=Math.min(100,Math.round(used/total*1000)/10);
 return `<div class=capbar title="${fmt(used)} used of ${fmt(total)}"><div class="seg used" style="width:${pct}%">${pct>=12?pct+'% used':''}</div><div class="seg free" style="width:${100-pct}%">${pct<=88?fmt(total-used)+' free':''}</div></div><div class=muted style="font-size:12px">${fmt(used)} used · ${fmt(total-used)} free · ${fmt(total)} total</div>`;}
function badge(txt,kind){return `<span class="badge ${kind||'info'}">${txt}</span>`;}
function healthBadge(h){h=(h||'').toUpperCase();return h.includes('PASS')||h==='OK'||h==='ONLINE'?badge('🟢 '+h,'ok'):h.includes('FAIL')||h.includes('DEGRADED')||h.includes('FAULT')?badge('🔴 '+h,'bad'):badge('🟠 '+(h||'unknown'),'warn');}
function donutSvg(pct,label,good){pct=Math.max(0,Math.min(100,pct||0));const c=2*Math.PI*34;
 return `<svg width="92" height="92" viewBox="0 0 92 92"><circle cx="46" cy="46" r="34" fill="none" stroke="rgba(255,255,255,.14)" stroke-width="13"/><circle cx="46" cy="46" r="34" fill="none" stroke="${good?(pct>=90?'#2ee66b':pct>=60?'#e8b64c':'#ef476f'):(pct>90?'#ef476f':pct>75?'#e8b64c':'#2ee66b')}" stroke-width="13" stroke-linecap="round" stroke-dasharray="${c*pct/100} ${c}" transform="rotate(-90 46 46)"/><text x="46" y="45" text-anchor="middle" fill="#f6f2ff" font-size="17" font-weight="750">${pct}%</text><text x="46" y="61" text-anchor="middle" fill="#b9aede" font-size="10">${label||'used'}</text></svg>`;}
function kv(items){return '<div class=kv>'+items.filter(x=>x[1]!==''&&x[1]!=null).map(x=>`<div><small>${x[0]}</small><b>${x[1]}</b></div>`).join('')+'</div>';}
async function refresh(){try{const ov=await(await fetch('/api/overview')).json();const apps=await(await fetch('/api/apps')).json();
document.getElementById('wCpu').textContent=(ov.cpu_pct??'—')+'%';document.getElementById('wCpuBar').style.width=Math.min(ov.cpu_pct||0,100)+'%';
const mp=ov.mem_total?Math.round(ov.mem_used/ov.mem_total*100):0;
document.getElementById('wMem').textContent=fmt(ov.mem_used);document.getElementById('wMemBar').style.width=Math.min(mp,100)+'%';
const sv=document.getElementById('wStoreVols');if(sv)sv.innerHTML=(ov.volumes||[]).filter(x=>x.total).map(x=>`<div style="margin-top:8px"><b style="font-size:13px">💾 ${esc(x.name)}</b> ${badge(x.pct+'%',x.pct>90?'bad':x.pct>75?'warn':'ok')}${capBar(x.used,x.total)}</div>`).join('');
const v=(ov.volumes||[])[0];if(v&&v.total){document.getElementById('wStore').textContent=v.pct+'%';
document.getElementById('wStoreBar').style.width=Math.min(v.pct,100)+'%';document.getElementById('wStoreTxt').textContent=fmt(v.used)+' / '+fmt(v.total);}
if(ov.net_rx!=null){document.getElementById('wNet').textContent='↓ '+fmt(ov.net_rx);
document.getElementById('wNetTxt').textContent='↑ '+fmt(ov.net_tx)+' · since boot';}
document.getElementById('wApps').textContent=apps.filter(a=>a.running).length+' running';
const hist=ov.history||[];drawGraph('gCpu',[hist.map(h=>h.cpu),hist.map(h=>h.mem)],['#e8b64c','#4cc9f0'],100);
drawGraph('gNet',[hist.map(h=>h.rx),hist.map(h=>h.tx)],['#2ee66b','#ef476f']);
if(ov.net_rx_rate!=null)document.getElementById('gNetTxt').innerHTML='<span style="color:#2ee66b">— Download '+fmt(ov.net_rx_rate)+'/s</span> · <span style="color:#ef476f">— Upload '+fmt(ov.net_tx_rate)+'/s</span>';
const vv=(ov.volumes||[])[0];if(vv&&vv.total)drawDonut(vv.pct);
}catch(e){}}
function drawGraph(id,series,colors,maxV){const c=document.getElementById(id);if(!c)return;const x=c.getContext('2d');
const W=c.width,H=c.height;x.clearRect(0,0,W,H);x.strokeStyle='rgba(255,255,255,.14)';x.lineWidth=1;
for(let i=1;i<4;i++){x.beginPath();x.moveTo(0,H*i/4);x.lineTo(W,H*i/4);x.stroke();}
series.forEach((data,si)=>{if(data.length<2)return;const max=maxV||Math.max(...data.filter(v=>v!=null),1);
x.strokeStyle=colors[si];x.lineWidth=2.4;x.beginPath();let started=false;
data.forEach((v,i)=>{if(v==null)return;const px=i/(Math.max(data.length-1,1))*(W-8)+4,py=H-6-(v/max)*(H-16);
started?x.lineTo(px,py):x.moveTo(px,py);started=true;});x.stroke();
x.lineTo(W-4,H-4);x.lineTo(4,H-4);x.closePath();x.fillStyle=colors[si]+'2e';x.fill();});}
function drawDonut(pct){const c=document.getElementById('gStore');if(!c)return;const x=c.getContext('2d');
x.clearRect(0,0,220,220);x.lineWidth=30;x.strokeStyle='rgba(255,255,255,.14)';
x.beginPath();x.arc(110,110,82,0,7);x.stroke();x.strokeStyle='#e8b64c';x.lineCap='round';
x.beginPath();x.arc(110,110,82,-Math.PI/2,-Math.PI/2+Math.PI*2*Math.min(pct,100)/100);x.stroke();
x.fillStyle='#f6f2ff';x.font='bold 40px system-ui';x.textAlign='center';x.fillText(pct+'%',110,124);}
try{const _h=__HISTORY__;drawGraph('gCpu',[_h.map(h=>h.cpu),_h.map(h=>h.mem)],['#e8b64c','#4cc9f0'],100);drawGraph('gNet',[_h.map(h=>h.rx),_h.map(h=>h.tx)],['#2ee66b','#ef476f']);drawDonut(parseFloat('__STOREPCT__')||0);}catch(e){}
refresh();setInterval(refresh,10000);
</script></body></html>"""
    mem_pct = round(ov["mem_used"] / ov["mem_total"] * 100) if ov.get("mem_total") and ov.get("mem_used") else 0
    repl = {"__HOST__": e(ov["hostname"]), "__USER__": e(username),
            "__DEMO__": "<span class=pill>DEMO</span>" if DEMO else "",
            "__PRIV__": ("" if DEMO or ov["privilege"]["is_root"] else
                         "<span class=pill style='background:#7a1f2b' title='Storage pools and share apply need the service running as root. Reinstall/update with install.sh.'>⚠ not running as root — storage/share changes will fail</span>"),
            "__CPU__": str(ov["cpu_pct"] if ov["cpu_pct"] is not None else "—"),
            "__CORES__": str(ov["cores"]), "__MEMUSED__": fmt_bytes(ov["mem_used"]),
            "__MEMTOTAL__": fmt_bytes(ov["mem_total"]), "__MEMPCT__": str(mem_pct),
            "__STOREPCT__": str(first_vol.get("pct", "—")),
            "__STORETXT__": f"{fmt_bytes(first_vol.get('used'))} / {fmt_bytes(first_vol.get('total'))}",
            "__RUNNING__": str(running_count), "__INSTALLED__": str(installed_count),
            "__UPTIME__": str(int(ov["uptime_s"] // 3600) if ov["uptime_s"] else "—"),
            "__DOCKER__": "available" if ov["docker"] else "not found",
            "__NETRX__": fmt_bytes(ov.get("net_rx")), "__NETTX__": fmt_bytes(ov.get("net_tx")),
            "__VOLS__": vols, "__DISKS__": disks_html, "__SHARES__": shares, "__USERS__": users,
            "__INSTALLED_APPS__": installed_html, "__BUNDLES__": bundles_html, "__DEFAULT_BUNDLES__": default_bundles_html, "__OTHER_BUNDLES__": other_bundles_html, "__KIRRA_APPS__": kirra_apps, "__APPS__": apps, "__CATS__": cat_opts, "__AUDIT__": audit_html,
            "__HELP__": help_html(),
            "__HISTORY__": json.dumps(list(HISTORY)), "__ACCENT__": profile()["accent"], "__DISPLAY__": e(profile()["display_name"]), "__EMAIL__": e(profile()["email"]),
            "__ACCENT_OPTS__": "".join(f'<option value="{c}"{" selected" if profile()["accent"]==c else ""}>{n}</option>' for c,n in
                [("#e8b64c","Gold"),("#7c5cff","Purple"),("#2ec4b6","Teal"),("#ef476f","Pink"),("#4cc9f0","Blue"),("#90be6d","Green")]),
            "__LIVE_BANNER__": (("<div style='border:2px solid #e8b64c;background:rgba(232,182,76,.14);"
                                 "border-radius:16px;padding:16px 18px;margin:0 0 18px'>"
                                 "<h2 style='margin:0 0 6px'>⚠️ LIVE MODE — KirraNAS is not installed yet</h2>"
                                 "<p style='margin:0 0 10px'>You are running from the install media; "
                                 "changes are lost on reboot. Install KirraNAS to a disk with the "
                                 "graphical step-by-step installer — visual disk/partition layout, "
                                 "guided partitioning, summary and progress.</p>"
                                 "<button onclick=\"openLiveInstall()\" style='font-size:16px;padding:10px 18px'>"
                                 "💾 Install KirraNAS to disk</button></div>")
                                if is_live_mode() else ""),
            "__NASONLY__": ("<span class=pill style='background:#7a4a1f' title='" + NAS_ONLY_MSG + "'>32-bit NAS-only</span>" if NAS_ONLY else ""),
            "__NASONLY_NOTE__": (f"<p class=muted>⚠ {NAS_ONLY_MSG}</p>" if NAS_ONLY else ""),
            "__STORE_DOCK__": ("" if NAS_ONLY else "<button class=dockbtn data-win=store onclick=\"openModule('store','App Store',980,680,true)\"><span class=ic>🛍️</span>App Store</button>"),
            "__DOCKER_DOCK__": ("" if NAS_ONLY else "<button class=dockbtn data-win=docker onclick=\"openModule('docker','Docker Manager',980,680)\"><span class=ic>🐳</span>Docker</button>"),
            "__STORE_BTN__": ("" if NAS_ONLY else "<button onclick=\"openModule('store','App Store',980,680,true)\">🛍️ App Store</button>"),
                        "__SYSTEM_PANELS__": '<p class=muted>KirraNAS own system tools — everything built in, one login, no alternative panels.</p><div class=appgrid><div class=appcard><div class=apphead><div class=appicon>🌐</div><div><h3>Network</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>Interfaces, static IP / DHCP, hostname, DNS</p><div class=btnrow><button onclick="openModule(\'network\',\'Network\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>🗄️</div><div><h3>Storage & Disks</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>Pools, disks, SMART health, import/export</p><div class=btnrow><button onclick="openModule(\'storage\',\'Storage & Disks\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>⚙️</div><div><h3>Services</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>Start, stop and restart system services</p><div class=btnrow><button onclick="openModule(\'services\',\'Services\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>🗓️</div><div><h3>Scheduler — Tasks & Cron</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>Scheduled jobs and cron</p><div class=btnrow><button onclick="openModule(\'tasks\',\'Scheduler — Tasks & Cron\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>📜</div><div><h3>Logs</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>System and service logs</p><div class=btnrow><button onclick="openModule(\'logs\',\'Logs\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>🧾</div><div><h3>Audit Log</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>Who changed what, and when</p><div class=btnrow><button onclick="openModule(\'audit\',\'Audit Log\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>💻</div><div><h3>Shell</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>Host shell in the portal</p><div class=btnrow><button onclick="openModule(\'shell\',\'Shell\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>👥</div><div><h3>Users</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>Users, groups and permissions</p><div class=btnrow><button onclick="openModule(\'users\',\'Users\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>📁</div><div><h3>Shares</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>SMB/NFS shares and access</p><div class=btnrow><button onclick="openModule(\'shares\',\'Shares\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>🐳</div><div><h3>Docker</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>Containers and images</p><div class=btnrow><button onclick="openModule(\'docker\',\'Docker\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>🛡️</div><div><h3>KirraBackup</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>Backup jobs, sync and restore</p><div class=btnrow><button onclick="openModule(\'backup\',\'KirraBackup\')">Open</button></div></div><div class=appcard><div class=apphead><div class=appicon>🔧</div><div><h3>Settings</h3><p class=muted>KirraNAS built-in</p></div></div><p class=desc>SSH, printers, SSL, remote access</p><div class=btnrow><button onclick="openModule(\'settings\',\'Settings\')">Open</button></div></div></div>',
            "__WEBMIN__": "", "__COSMOS__": "", "__CASAOS__": ""}
    for k, v in repl.items():
        tpl = tpl.replace(k, v)
    return tpl

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def session(self):
        c=SimpleCookie(self.headers.get("Cookie",""))
        tok=c["kirranas_session"].value if "kirranas_session" in c else ""
        sess=SESSIONS.get(tok)
        if sess and sess.get("exp",0)<time.time():
            SESSIONS.pop(tok,None); return None
        return sess
    def authed(self):
        if DEMO: return True
        return self.session() is not None
    def login_page(self,setup=False,err=""):
        title="Create admin account" if setup else "KirraNAS login"
        hint=("Create a portal admin account. You can also sign in with your "
              "Debian/Ubuntu user (root or a sudo user) once the service runs as root."
              if setup else
              "Sign in with your Debian/Ubuntu user (root or a sudo user), "
              "or your portal admin account. Username is not "
              "case-sensitive; password is.")
        body=f"""<!doctype html><html><head><meta charset=utf-8><title>{title}</title><link rel=icon href=/icon.webp><style>body{{font-family:system-ui;background:#17102b;color:#f3efff;display:grid;place-items:center;height:100vh}}form{{background:#241a45;padding:28px;border-radius:16px;max-width:340px;text-align:center}}.logo{{width:96px;height:96px;border-radius:22px;margin:0 auto 6px;display:block}}.brand{{font-size:26px;font-weight:800;letter-spacing:.5px}}.tag{{color:#e8b64c;font-size:13px;margin:2px 0 10px}}input,button{{display:block;margin:10px 0;padding:10px;border-radius:8px;width:100%;box-sizing:border-box}}button{{background:#e8b64c;border:0;font-weight:700}}p{{color:#cbbcff;font-size:14px}}</style></head><body><form method=POST action={'/setup' if setup else '/login'+('?next='+__import__('urllib.parse',fromlist=['quote']).quote(__import__('urllib.parse',fromlist=['parse_qs']).parse_qs(__import__('urllib.parse',fromlist=['urlparse']).urlparse(self.path).query).get('next',[''])[0],safe='') if 'next=' in self.path else '')}><img class=logo src=/icon.webp alt='KirraNAS OS logo'><div class=brand>KirraNAS OS</div><div class=tag>Open source · No limitations · No subscription</div><h1 style='font-size:18px'>{title}</h1><p>{err}</p><p>{hint}</p><input name=username placeholder=Username required><input name=password type=password placeholder=Password required><input name=code inputmode=numeric placeholder='2FA code (if enabled)'><button>{'Create admin' if setup else 'Login'}</button><script>document.querySelectorAll('input[type=password]').forEach(i=>{{
 const b=document.createElement('button');b.type='button';b.textContent='👁';
 b.title='Show/hide password';b.style.cssText='width:auto;position:absolute;right:8px;top:50%;transform:translateY(-50%);margin:0;padding:4px 8px;background:transparent';
 const w=document.createElement('div');w.style.cssText='position:relative;margin:10px 0';
 i.parentNode.insertBefore(w,i);w.appendChild(i);i.style.margin='0';
 b.onclick=()=>{{i.type=i.type=='password'?'text':'password';b.textContent=i.type=='password'?'👁':'🙈';}};
 w.appendChild(b);}});</script>
<button type=button onclick=passkeyLogin()>🔑 Sign in with passkey</button></form>
<script>
function kirraLoginDialog(title,msg){{document.querySelectorAll('.kirra-dlg').forEach(e=>e.remove());
 const w=document.createElement('div');w.className='kirra-dlg';
 w.style.cssText='position:fixed;left:50%;top:14vh;transform:translateX(-50%);width:min(440px,92vw);background:#241a45;border:1px solid rgba(255,255,255,.25);border-radius:16px;box-shadow:0 24px 60px rgba(0,0,0,.55);overflow:hidden;text-align:left;z-index:99';
 const bar=document.createElement('div');
 bar.style.cssText='height:42px;display:flex;align-items:center;gap:8px;padding:0 10px;background:linear-gradient(90deg,rgba(124,92,255,.5),rgba(232,182,76,.28));cursor:move;user-select:none';
 const t=document.createElement('b');t.textContent=title;t.style.flex='1';bar.appendChild(t);
 const body=document.createElement('div');body.style.cssText='padding:16px';
 const p=document.createElement('p');p.textContent=msg;p.style.cssText='color:#d9d0ff;line-height:1.5;margin:0 0 14px';body.appendChild(p);
 const ok=document.createElement('button');ok.type='button';ok.textContent='OK';
 ok.style.cssText='width:auto;margin:0;float:right;padding:8px 22px';ok.onclick=()=>w.remove();
 body.appendChild(ok);
 [['—','Minimise',()=>{{body.style.display=body.style.display==='none'?'block':'none';}}],
  ['▢','Maximise',()=>{{w.style.width=w.style.width==='92vw'?'min(440px,92vw)':'92vw';}}],
  ['✕','Close',()=>w.remove()]].forEach(([g,tip,fn])=>{{
  const b=document.createElement('button');b.type='button';b.textContent=g;b.title=tip;
  b.style.cssText='width:30px;height:28px;margin:0;padding:0;border-radius:8px;background:rgba(255,255,255,.14);color:#fff';
  b.onclick=fn;bar.appendChild(b);}});
 w.appendChild(bar);w.appendChild(body);document.body.appendChild(w);
 bar.addEventListener('mousedown',ev=>{{if(ev.target.tagName==='BUTTON')return;
  const sx=ev.clientX-w.offsetLeft,sy=ev.clientY-w.offsetTop;w.style.transform='none';
  const mv=e=>{{w.style.left=(e.clientX-sx)+'px';w.style.top=(e.clientY-sy)+'px';}};
  const up=()=>{{removeEventListener('mousemove',mv);removeEventListener('mouseup',up);}};
  addEventListener('mousemove',mv);addEventListener('mouseup',up);}});
 ok.focus();}}
function b64uToBuf(s){{s=s.replace(/-/g,'+').replace(/_/g,'/');while(s.length%4)s+='=';const b=atob(s);const u=new Uint8Array(b.length);for(let i=0;i<b.length;i++)u[i]=b.charCodeAt(i);return u.buffer;}}
function bufToB64u(buf){{const u=new Uint8Array(buf);let b='';u.forEach(c=>b+=String.fromCharCode(c));return btoa(b).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');}}
async function passkeyLogin(){{const user=document.querySelector('[name=username]').value;
 if(!user){{kirraLoginDialog('🔑 Sign in with passkey','Enter your username first, then choose Sign in with passkey.');return;}}
 try{{const r=await fetch('/api/passkey/auth-options',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{username:user}})}});
 const o=await r.json();if(!o.ok){{kirraLoginDialog('🔑 Passkey sign-in',o.error);return;}}
 o.challenge=b64uToBuf(o.challenge);
 o.allowCredentials=o.allowCredentials.map(c=>({{type:c.type,id:b64uToBuf(c.id)}}));
 const cred=await navigator.credentials.get({{publicKey:o}});
 const payload={{username:user,id:cred.id,
  clientDataJSON:bufToB64u(cred.response.clientDataJSON),
  authenticatorData:bufToB64u(cred.response.authenticatorData),
  signature:bufToB64u(cred.response.signature)}};
 const v=await fetch('/api/passkey/auth-verify',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(payload)}});
 if(v.ok)location.href='/';else kirraLoginDialog('🔑 Passkey sign-in','Passkey verification failed. Try again, or sign in with your password.');
 }}catch(e){{kirraLoginDialog('🔑 Passkey sign-in','Passkey: '+e.message);}}}}
</script></body></html>""".encode()
        self.send_response(200);self.send_header("Content-Type","text/html");self.send_header("Cache-Control","no-store, no-cache, must-revalidate");self.send_header("Pragma","no-cache");self.send_header("Clear-Site-Data",'"cache"');self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    def gate_page(self, app_id):
        from urllib.parse import parse_qs as _pq, quote as _q
        app = gate_app(app_id)
        if not app:
            return self.send_json({"error":"unknown app"},404)
        if optional_bundle_not_installed(app_id):
            e = html.escape
            body = f"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>{e(app['name'])} — optional app, not installed yet</title><link rel=icon href=/icon.webp>
<style>body{{font-family:system-ui;background:#17102b;color:#f3efff;display:grid;place-items:center;min-height:100vh;margin:0}}
.card{{background:#241a45;padding:32px 28px;border-radius:18px;max-width:440px;width:92%;text-align:center;box-shadow:0 18px 50px #0008}}
h1{{font-size:24px;margin:6px 0 2px}} p{{color:#cbbcff;font-size:14px;line-height:1.5}}
.btn{{display:block;margin:14px 0 4px;padding:14px;border-radius:10px;font-weight:800;font-size:16px;text-decoration:none;background:#e8b64c;color:#241a45}}
.small{{font-size:12.5px;color:#9d8fd0}}</style></head><body>
<div class=card><h1>{e(app['name'])}</h1>
<p>🟡 <b>Optional app — not installed by default.</b><br>
{e(app['name'])} is not installed on this KirraNAS yet, so there is nothing to open here (this page replaces the old 404).</p>
<p class=small>Install it only if you choose: App Store → {e(app['name'])} card → Install (Docker or Native). Nothing is installed automatically.</p>
<a class="btn" href="/#appstore">Open App Store to install {e(app['name'])}</a>
<p class=small><a href="/" style="color:#cbbcff">Back to KirraNAS desktop</a></p>
</div></body></html>""".encode()
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
            self.send_header("Content-Length",str(len(body))); self.end_headers()
            self.wfile.write(body); return
        host = self.headers.get("Host","localhost").split(":")[0]
        # NAS IP changed since install: rewrite the old address baked
        # into this app's compose/native config (OIDC issuer etc.) and
        # recreate it BEFORE redirecting, or login bounces to the old
        # IP (Rasel Mint VM, 25 Dec 2026). No-op when nothing changed.
        # Synchronous, before any redirect: if startup repair is still
        # running we WAIT for it, then repair + verify this app's
        # running container/native service actually carries the new
        # address. The old non-blocking skip redirected to KirraNVR
        # while its container still had the old-IP OIDC issuer, so
        # login bounced to the dead old address (Rasel Mint VM
        # 192.168.11.174 -> .12, 25 Dec 2026). File rewriting is fast
        # and container recreates are per-app locked, so waiting here
        # is bounded by this app's own recreate, not every app's.
        try:
            repair_host_change(host, app_id=app_id)
            ensure_app_host_current(app_id, host)
        except Exception: pass
        # Self-heal SSO registration for the host in use before the user
        # reaches the app (missing client / changed NAS address used to
        # dead-end at {"error":"invalid_client"}).
        gate_oidc_heal(app, host)
        go = _pq(urlparse(self.path).query).get("go",[""])[0]
        sess = self.session()
        if go == "app":
            self.send_response(302)
            self.send_header("Location", gate_url(app,host,"app"))
            self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
            self.send_header("Content-Length","0");self.send_header("Connection","close")
            self.end_headers(); return
        if go == "sso":
            if not DEMO and not sess:
                self.send_response(302)
                self.send_header("Location","/login?next="+_q(f"/gate/{app_id}?go=sso",safe=""))
                self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
                self.send_header("Content-Length","0");self.send_header("Connection","close")
                self.end_headers(); return
            audit("gate.sso", app_id)
            self.send_response(302)
            self.send_header("Location", gate_url(app,host,"sso",(sess or {}).get("username","")))
            self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
            self.send_header("Content-Length","0");self.send_header("Connection","close")
            self.end_headers(); return
        e = html.escape
        tile = f"<div class=appicontile>{app['icon_svg']}</div>"
        logo = (f"<div class=appiconwrap>{tile}"
                f"<img class=applogo src='{e(app['logo'])}' alt='' "
                f"onerror=\"this.remove()\"></div>"
                if app["logo"] else tile)
        if app.get("builtin"):
            sso_note = ("PikiStudio is built into KirraNAS — sign in with your KirraNAS "
                        "account and the editor opens as you, with your home folder, pools "
                        "and shares available for import and saving. There is no separate "
                        "PikiStudio account. Concept and creation: Arib Mahmud.")
            body = f"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>{e(app['name'])} — KirraNAS</title><link rel=icon href=/icon.webp>
<style>body{{font-family:system-ui;background:#17102b;color:#f3efff;display:grid;place-items:center;min-height:100vh;margin:0}}
.card{{background:#241a45;padding:32px 28px;border-radius:18px;max-width:400px;width:92%;text-align:center;box-shadow:0 18px 50px #0008}}
.logo{{width:64px;height:64px;border-radius:16px;margin:0 auto 4px;display:block}}
.appicontile{{width:72px;height:72px;border-radius:18px;background:#7c5cff;color:#fff;display:grid;place-items:center;margin:10px auto}}
.brand{{font-size:15px;font-weight:700;letter-spacing:.4px;color:#cbbcff}}
h1{{font-size:24px;margin:6px 0 2px}} p{{color:#cbbcff;font-size:14px;line-height:1.5}}
.btn{{display:block;margin:14px 0 4px;padding:14px;border-radius:10px;font-weight:800;font-size:16px;text-decoration:none}}
.kirra{{background:#e8b64c;color:#241a45}} .small{{font-size:12.5px;color:#9d8fd0;margin:2px 0 10px}}</style></head><body>
<div class=card><img class=logo src=/icon.webp alt='KirraNAS OS'>
<div class=brand>KirraNAS OS</div>{tile}<h1>{e(app['name'])}</h1>
<p>Built-in video editor — free, no watermark, no subscription.</p>
<a class="btn kirra" href="/gate/{app_id}?go=sso">Continue with KirraNAS</a>
<p class=small>{sso_note}</p>
</div></body></html>""".encode()
            self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
            self.send_header("Pragma","no-cache")
            self.send_header("Content-Length",str(len(body))); self.end_headers()
            self.wfile.write(body); return
        sso_note = ("Sign in once with your KirraNAS account (SSO). Your NAS home folder, "
                    "pools and shares are visible in this app."
                    if app["sso_path"] else
                    "Verify your KirraNAS session first, then use this app's own login. "
                    "This app does not support KirraNAS SSO yet.")
        body = f"""<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>{e(app['name'])} — KirraNAS</title><link rel=icon href=/icon.webp>
<style>body{{font-family:system-ui;background:#17102b;color:#f3efff;display:grid;place-items:center;min-height:100vh;margin:0}}
.card{{background:#241a45;padding:32px 28px;border-radius:18px;max-width:400px;width:92%;text-align:center;box-shadow:0 18px 50px #0008}}
.logo{{width:64px;height:64px;border-radius:16px;margin:0 auto 4px;display:block}}
.applogo{{width:72px;height:72px;object-fit:contain;margin:10px auto;display:block}}
.appicontile{{width:72px;height:72px;border-radius:18px;background:#7c5cff;color:#fff;display:grid;place-items:center;margin:10px auto}}.appiconwrap{{position:relative;width:72px;margin:10px auto}}.appiconwrap .appicontile{{margin:0}}.appiconwrap .applogo{{position:absolute;inset:6px;width:60px;height:60px;margin:0;background:rgba(255,255,255,.94);border-radius:14px;padding:5px;box-sizing:border-box}}
.brand{{font-size:15px;font-weight:700;letter-spacing:.4px;color:#cbbcff}}
h1{{font-size:24px;margin:6px 0 2px}} p{{color:#cbbcff;font-size:14px;line-height:1.5}}
.btn{{display:block;margin:14px 0 4px;padding:14px;border-radius:10px;font-weight:800;font-size:16px;text-decoration:none}}
.kirra{{background:#e8b64c;color:#241a45}} .appbtn{{background:#3a2a6b;color:#f3efff;border:1px solid #7c5cff}}
.small{{font-size:12.5px;color:#9d8fd0;margin:2px 0 10px}}</style></head><body>
<div class=card><img class=logo src=/icon.webp alt='KirraNAS OS'>
<div class=brand>KirraNAS OS</div>{logo}<h1>{e(app['name'])}</h1>
<p>How do you want to sign in?</p>
<a class="btn kirra" href="/gate/{app_id}?go=sso">Continue with KirraNAS</a>
<p class=small>{sso_note}</p>
<a class="btn appbtn" href="/gate/{app_id}?go=app">Continue with {e(app['name'])} login</a>
<p class=small>Use the app's original login. App-only account — no NAS user
management, and NAS mounts are not visible to those users.</p>
</div></body></html>""".encode()
        self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8")
        self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
        self.send_header("Pragma","no-cache")
        self.send_header("Content-Length",str(len(body))); self.end_headers()
        self.wfile.write(body)
    def pikistudio_static(self, rel):
        """Serve the built-in PikiStudio editor (auth already checked)."""
        import mimetypes as _mt
        from urllib.parse import unquote as _uq
        rel=_uq(rel or "index.html").strip("/")
        if not rel: rel="index.html"
        if rel == "data" or rel.startswith("data/"):
            return self.send_json({"error":"not found"},404)
        target=(PIKISTUDIO_DIR/rel).resolve()
        if PIKISTUDIO_DIR.resolve() not in target.parents and target!=PIKISTUDIO_DIR.resolve():
            return self.send_json({"error":"not found"},404)
        if target.is_dir(): target=target/"index.html"
        if not target.is_file():
            return self.send_json({"error":"PikiStudio file not found — update/reinstall KirraNAS."},404)
        body=target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type",_mt.guess_type(target.name)[0] or "application/octet-stream")
        # Editor shell must never go stale after an update; vendored
        # assets are version-pinned by filename and may cache briefly.
        self.send_header("Cache-Control","no-store, no-cache, must-revalidate"
                         if target.name in ("index.html","sw.js","manifest.json")
                         else "private, max-age=3600")
        self.send_header("Content-Length",str(len(body))); self.end_headers()
        self.wfile.write(body)
    def pikistudio_download(self):
        from urllib.parse import parse_qs as _pq
        import mimetypes as _mt
        sess=self.session() or {}
        raw=_pq(urlparse(self.path).query).get("path",[""])[0]
        target,err=pikistudio_allowed(raw,sess.get("username","demo" if DEMO else ""),
                                       sess.get("role","admin" if DEMO else "user"))
        if err: return self.send_json({"ok":False,"error":err},403)
        if not target.is_file(): return self.send_json({"ok":False,"error":"file not found"},404)
        size=target.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type",_mt.guess_type(target.name)[0] or "application/octet-stream")
        self.send_header("Content-Disposition",f'attachment; filename="{target.name}"')
        self.send_header("Content-Length",str(size)); self.end_headers()
        try:
            with open(target,"rb") as fh:
                while True:
                    chunk=fh.read(262144)
                    if not chunk: break
                    self.wfile.write(chunk)
        except (BrokenPipeError,ConnectionResetError): pass
    def pikistudio_upload(self):
        """Raw-body upload (project JSON / exported video) with atomic
        rename; folder permission checked for the signed-in user."""
        from urllib.parse import parse_qs as _pq
        q=_pq(urlparse(self.path).query)
        sess=self.session() or {}
        username=sess.get("username","demo" if DEMO else "")
        role=sess.get("role","admin" if DEMO else "user")
        folder,err=pikistudio_allowed(q.get("path",[""])[0],username,role,write=True)
        if err: return self.send_json({"ok":False,"error":err},403)
        name=Path(q.get("name",[""])[0]).name.strip()
        if not name or name in (".",".."):
            return self.send_json({"ok":False,"error":"missing file name"},400)
        length=int(self.headers.get("Content-Length",0))
        if length<=0: return self.send_json({"ok":False,"error":"empty upload"},400)
        if length>8_000_000_000:
            return self.send_json({"ok":False,"error":"file too large (8 GB max)"},413)
        if DEMO:
            self.rfile.read(length)
            return self.send_json({"ok":True,"path":str(folder/name),"size":length,
                                   "message":"DEMO simulated save"})
        if not folder.is_dir():
            return self.send_json({"ok":False,"error":f"Not a folder: {folder}"},400)
        target=folder/name
        tmp=folder/(".pikistudio-upload-"+secrets.token_hex(6)+".tmp")
        written=0
        try:
            with open(tmp,"wb") as fh:
                left=length
                while left>0:
                    chunk=self.rfile.read(min(262144,left))
                    if not chunk: break
                    fh.write(chunk); written+=len(chunk); left-=len(chunk)
            if written!=length:
                tmp.unlink(missing_ok=True)
                return self.send_json({"ok":False,"error":"upload incomplete — try again"},400)
            os.replace(tmp,target)
            try:
                pw=pwd.getpwnam(username); os.chown(target,pw.pw_uid,pw.pw_gid)
            except Exception: pass
        except OSError as ex:
            try: tmp.unlink(missing_ok=True)
            except Exception: pass
            return self.send_json({"ok":False,"error":f"Could not save to {folder}: {ex}"},500)
        audit("pikistudio.save",f"{username} -> {target} ({written} bytes)")
        return self.send_json({"ok":True,"path":str(target),"size":written,
                               "message":f"Saved to {target}"})
    def _render_who(self):
        sess = self.session() or {}
        return (sess.get("username", "demo" if DEMO else ""),
                sess.get("role", "admin" if DEMO else "user"))
    def pikistudio_render_get(self, path):
        username, role = self._render_who()
        cfg = pikistudio_render_config()
        if path == "/api/pikistudio/render/health":
            health = pikistudio_render_health()
            return self.send_json(health, 200 if health.get("ok") else 503)
        m = re.match(r"^/api/pikistudio/render/jobs/([a-f0-9]+)$", path)
        if not m:
            return self.send_json({"ok": False, "error": "not found"}, 404)
        if cfg["mode"] in ("native", "docker"):
            try:
                status, payload = _render_proxy("GET", path, username, role)
            except Exception as ex:
                return self.send_json({"ok": False, "error": f"render service unreachable: {ex}"}, 502)
            return self.send_json(payload, status)
        if cfg["mode"] == "off":
            return self.send_json({"ok": False, "error": "render engine is off"}, 503)
        job = pikistudio_render_manager().get(m.group(1), username, role)
        if not job:
            return self.send_json({"ok": False, "error": "job not found"}, 404)
        return self.send_json({"ok": True, "job": job})
    def pikistudio_render_post(self, path):
        """Render API POSTs (session + X-KirraNAS already checked)."""
        username, role = self._render_who()
        cfg = pikistudio_render_config()
        length = int(self.headers.get("Content-Length", 0))
        media_m = re.match(r"^/api/pikistudio/render/jobs/([a-f0-9]+)/media/(.+)$", path)
        if cfg["mode"] == "off":
            if length:
                self.rfile.read(length)
            return self.send_json({"ok": False, "error": "render engine is off in KirraNAS config"}, 503)
        if cfg["mode"] in ("native", "docker"):
            body = self.rfile.read(length) if length else b""
            try:
                status, payload = _render_proxy(
                    "POST", path, username, role, body=body,
                    content_type=self.headers.get("Content-Type"))
            except Exception as ex:
                return self.send_json({"ok": False, "error": f"render service unreachable: {ex}"}, 502)
            return self.send_json(payload, status)
        mgr = pikistudio_render_manager()
        RenderError = _pikirender().RenderError
        try:
            if media_m:
                from urllib.parse import unquote as _uq
                job = mgr.upload_media(media_m.group(1), username, role,
                                       _uq(media_m.group(2)), self.rfile, length)
                return self.send_json({"ok": True, "job": job})
            if length > 16_000_000:
                self.rfile.read(length)
                return self.send_json({"ok": False, "error": "project JSON too large"}, 413)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                body = json.loads(raw or b"{}")
            except Exception:
                return self.send_json({"ok": False, "error": "invalid JSON"}, 400)
            if path == "/api/pikistudio/render/preflight":
                pf = _pikirender().preflight(
                    body.get("project") or {}, body.get("options") or {},
                    validate_path=_render_validate,
                    data_dir=mgr.data_dir, owner=username, role=role)
                return self.send_json({"ok": pf["ok"], **pf},
                                      200 if pf["ok"] else 400)
            if path == "/api/pikistudio/render/jobs":
                job = mgr.create(username, role, body.get("project") or {},
                                 body.get("options") or {},
                                 body.get("outputFolder") or "",
                                 body.get("outputName"))
                return self.send_json({"ok": True, "job": job})
            m = re.match(r"^/api/pikistudio/render/jobs/([a-f0-9]+)/(start|cancel)$", path)
            if m:
                fn = mgr.start if m.group(2) == "start" else mgr.cancel
                return self.send_json({"ok": True, "job": fn(m.group(1), username, role)})
            return self.send_json({"ok": False, "error": "not found"}, 404)
        except RenderError as ex:
            return self.send_json({"ok": False, "error": str(ex)}, ex.code)
        except Exception as ex:
            return self.send_json({"ok": False, "error": f"render engine error: {ex}"}, 500)
    def do_GET(self):
        path = urlparse(self.path).path
        if path=="/logout":
            c=SimpleCookie(self.headers.get("Cookie","")); tok=c["kirranas_session"].value if "kirranas_session" in c else ""; SESSIONS.pop(tok,None)
            self.send_response(302);self.send_header("Location","/login")
            self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
            self.send_header("Set-Cookie","kirranas_session=; HttpOnly; Path=/; SameSite=Lax; Max-Age=0")
            self.send_header("Content-Length","0");self.send_header("Connection","close")
            self.end_headers();return
        scheme = "https" if (ROOT / "cert.pem").exists() and not DEMO else "http"
        base = f"{scheme}://{self.headers.get('Host','localhost')}"
        if path == "/.well-known/openid-configuration":
            return self.send_json(oidc_discovery(base))
        if path == "/oidc/jwks":
            return self.send_json(oidc_jwks())
        if path == "/oidc/userinfo":
            token = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            rec = OIDC_TOKENS.get(token)
            if not rec:
                return self.send_json({"error": "invalid_token"}, 401)
            username = canonical_username(
                rec["username"] if isinstance(rec, dict) else rec)
            role = rec.get("role", "user") if isinstance(rec, dict) else "user"
            return self.send_json({"sub": username, "preferred_username": username,
                                   "name": username,
                                   "email": username+"@kirranas.local",
                                   "email_verified": True,
                                   "groups": ["admin"] if role == "admin" else ["users"]})
        if path == "/oidc/authorize":
            from urllib.parse import parse_qs as _pq, urlencode as _ue
            q = _pq(urlparse(self.path).query)
            client_id = q.get("client_id", [""])[0]
            redirect = q.get("redirect_uri", [""])[0]
            _entry, _err = oidc_authorize_client(
                client_id, redirect,
                self.headers.get("Host","localhost").split(":")[0])
            if _err:
                # Browser-facing endpoint: friendly page, not raw JSON
                # (Rasel's screenshot was a bare {"error":"invalid_client"}).
                body = ("<!doctype html><html><head><meta charset=utf-8>"
                        "<title>KirraNAS sign-in</title></head>"
                        "<body style='font-family:system-ui;background:#17102b;"
                        "color:#f3efff;display:grid;place-items:center;min-height:100vh;margin:0'>"
                        "<div style='max-width:420px;padding:28px;text-align:center'>"
                        "<h1>App sign-in not registered</h1>"
                        "<p>This app's KirraNAS login could not be verified "
                        "(<code>invalid_client</code>). Open the app again from "
                        "KirraNAS Installed Apps and choose <b>Continue with "
                        "KirraNAS</b> — KirraNAS re-registers the app login "
                        "automatically. If it keeps happening, reinstall the "
                        "app bundle from the App Store (your data is kept).</p>"
                        "<p><a style='color:#e8b64c' href='/'>← Back to KirraNAS</a></p>"
                        "</div></body></html>").encode()
                self.send_response(400)
                self.send_header("Content-Type","text/html; charset=utf-8")
                self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
                self.send_header("Content-Length",str(len(body)))
                self.send_header("Connection","close")
                self.end_headers(); self.wfile.write(body); return
            sess = self.session()
            if not DEMO and not sess:
                from urllib.parse import quote as _q
                self.send_response(302)
                self.send_header("Location", "/login?next="+_q(self.path,safe=""))
                self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
                self.send_header("Content-Length","0");self.send_header("Connection","close")
                self.end_headers(); return
            username = canonical_username((sess or {}).get("username", "admin"))
            code = secrets.token_urlsafe(24)
            OIDC_CODES[code] = {"username": username,
                                "role": (sess or {}).get("role", "admin"),
                                "client_id": client_id,
                                "redirect_uri": redirect, "exp": time.time() + 300,
                                "nonce": q.get("nonce", [""])[0]}
            sep = "&" if "?" in redirect else "?"
            loc = redirect + sep + _ue({"code": code, "state": q.get("state", [""])[0]})
            self.send_response(302); self.send_header("Location", loc)
            self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
            self.send_header("Content-Length","0");self.send_header("Connection","close")
            self.end_headers(); return
        if path.startswith("/gate/"):
            return self.gate_page(path[len("/gate/"):].strip("/"))
        if not DEMO and path not in ("/login","/setup","/icon.webp","/manifest.json"):
            if not self.authed():
                if path.startswith("/api/"):
                    return self.send_json({"ok":False,"error":"login required"},401)
                from urllib.parse import quote as _q2
                self.send_response(302)
                self.send_header("Location","/login?next="+_q2(self.path,safe=""))
                self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
                self.send_header("Content-Length","0");self.send_header("Connection","close")
                self.end_headers(); return
        if path in ("/login","/setup"):
            if path=="/login" and not DEMO and self.authed():
                from urllib.parse import parse_qs as _pq3
                nxt=_pq3(urlparse(self.path).query).get("next",["/"])[0]
                if not nxt.startswith(("/oidc/","/gate/","/apps/pikistudio")): nxt="/"
                self.send_response(302); self.send_header("Location",nxt)
                self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
                self.send_header("Content-Length","0");self.send_header("Connection","close")
                self.end_headers(); return
            return self.login_page(setup=path=="/setup" and not admin_rec() and not DEMO)
        if path == "/apps/pikistudio":
            self.send_response(302); self.send_header("Location","/apps/pikistudio/")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length","0"); self.send_header("Connection","close")
            self.end_headers(); return
        if path.startswith("/apps/pikistudio/"):
            return self.pikistudio_static(path[len("/apps/pikistudio/"):])
        if path == "/api/pikistudio/me":
            sess=self.session() or {}
            return self.send_json(pikistudio_me(
                sess.get("username","demo" if DEMO else ""),
                sess.get("role","admin" if DEMO else "user")))
        if path == "/api/pikistudio/list":
            from urllib.parse import parse_qs as _pq
            sess=self.session() or {}
            return self.send_json(pikistudio_list(
                _pq(urlparse(self.path).query).get("path",[""])[0],
                sess.get("username","demo" if DEMO else ""),
                sess.get("role","admin" if DEMO else "user")))
        if path == "/api/pikistudio/download":
            return self.pikistudio_download()
        if path.startswith("/api/pikistudio/render/"):
            return self.pikistudio_render_get(path)
        if path == "/":
            sess = self.session() or {}
            body = page(sess.get("username", "admin")).encode()
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Cache-Control", "no-store, no-cache, must-revalidate"); self.send_header("Pragma", "no-cache")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        elif path == "/api/backup/jobs":
            return self.send_json(backup_jobs_action({"action":["list"]}))
        elif path == "/api/rclone/remotes":
            return self.send_json(rclone_remotes())
        elif path == "/api/backup/browse":
            from urllib.parse import parse_qs as _pq
            return self.send_json(backup_browse(_pq(urlparse(self.path).query).get("path",[""])[0]))
        elif path == "/api/backup/windows-agent.ps1":
            from urllib.parse import parse_qs as _pq
            q=_pq(urlparse(self.path).query)
            body=windows_agent_script(socket.gethostname(),q.get("share",["backups"])[0],time=q.get("time",["02:00"])[0]).encode()
            self.send_response(200); self.send_header("Content-Type","text/plain; charset=utf-8")
            self.send_header("Content-Disposition",'attachment; filename="kirrabackup-windows-agent.ps1"')
            self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body); return
        elif path == "/manifest.json":
            return self.send_json({"name":"KirraNAS OS","short_name":"KirraNAS",
                "start_url":"/","display":"standalone","background_color":"#17102b",
                "theme_color":"#17102b",
                "icons":[{"src":"/icon.webp","sizes":"512x512","type":"image/webp"}]})
        if path.startswith("/help-img/"):
            name = path[len("/help-img/"):].strip("/")
            if name.replace("-","").isalnum():
                for ext,ctype in (("png","image/png"),("svg","image/svg+xml")):
                    f = ROOT / "docs" / f"screenshot-{name}.{ext}"
                    if f.exists():
                        body = f.read_bytes()
                        self.send_response(200); self.send_header("Content-Type",ctype)
                        self.send_header("Cache-Control","public, max-age=86400")
                        self.send_header("Content-Length",str(len(body))); self.end_headers()
                        self.wfile.write(body); return
            return self.send_json({"error":"not found"},404)
        if path == "/icon.webp":
            icon = ROOT / "assets" / "icon.webp"
            if icon.exists():
                body = icon.read_bytes()
                self.send_response(200); self.send_header("Content-Type", "image/webp")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            else:
                self.send_json({"error": "no icon"}, 404)
        elif path == "/api/overview":
            self.send_json(overview())
        elif path == "/api/system":
            self.send_json({**system_info(), "privilege": privilege_status(),
                            "session": self.session() if not DEMO else
                            {"username": "demo", "role": "admin", "source": "demo"}})
        elif path == "/api/profile":
            self.send_json(profile())
        elif path == "/api/storage":
            if not DEMO and (self.session() or {}).get("role") != "admin":
                return self.send_json({"ok": False, "error": "admin only"}, 403)
            self.send_json(storage_overview())
        elif path == "/api/disks":
            if not DEMO and (self.session() or {}).get("role") != "admin":
                return self.send_json({"ok": False, "error": "admin only"}, 403)
            self.send_json(detect_disks())
        elif path == "/api/pools":
            self.send_json(list_pools())
        elif path == "/api/pools/importable":
            if not DEMO and (self.session() or {}).get("role") != "admin":
                return self.send_json({"ok": False, "error": "admin only"}, 403)
            self.send_json(discover_importable_pools())
        elif path == "/api/zfs":
            self.send_json(zfs_overview())
        elif path == "/api/btrfs":
            self.send_json(btrfs_overview())
        elif path == "/api/network":
            self.send_json(network_info())
        elif path == "/api/remote-access":
            self.send_json(remote_access_status((self.session() or {}).get("role","admin" if DEMO else "user")))
        elif path == "/api/services":
            self.send_json(services_list())
        elif path == "/api/ssh":
            self.send_json(ssh_status())
        elif path == "/api/printers":
            self.send_json(printers_status())
        elif path == "/api/cron":
            self.send_json(cron_list())
        elif path == "/api/docker":
            self.send_json(docker_info())
        elif re.match(r"/api/nvr/preview/[\w-]+/(live|snapshot)$",path):
            if not self.authed(): return self.send_json({"error":"login required"},401)
            cam=nvr_preview_cam(path.split("/")[4])
            if not cam: return self.send_json({"error":"preview expired — press Test again"},404)
            if path.endswith("/snapshot"):
                body,ctype=nvr_snapshot(cam)
                if not body: return self.send_json({"error":"preview unavailable (ffmpeg/camera account)"},502)
                self.send_response(200);self.send_header("Content-Type",ctype)
                self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(body)))
                self.end_headers();self.wfile.write(body);return
            # MJPEG live: repeated snapshots; first frame checked so failure is a
            # clear 502, never an empty 200 that renders as a black screen.
            body,ctype=nvr_snapshot(cam)
            if not body: return self.send_json({"error":"Preview unavailable — camera did not return a frame. Check camera-account username/password."},502)
            self.send_response(200);self.send_header("Content-Type","multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control","no-store");self.end_headers()
            try:
                for _ in range(120):
                    if not body: break
                    self.wfile.write(b"--frame\r\nContent-Type: "+ctype.encode()+b"\r\n\r\n"+body+b"\r\n")
                    time.sleep(1); body,ctype=nvr_snapshot(cam)
            except (BrokenPipeError,ConnectionResetError): pass
            return
        elif path == "/api/nvr":
            self.send_json(nvr_state())
        elif path == "/api/nvr/recordings":
            from urllib.parse import parse_qs as _pq
            _q=_pq(urlparse(self.path).query)
            self.send_json(nvr_recordings(_q.get("camera",[""])[0],_q.get("date",[""])[0]))
        elif re.match(r"/api/nvr/(recording|summary/file)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.mp4$",path):
            if not self.authed(): return self.send_json({"error":"login required"},401)
            _parts=path.split("/")
            _f=(nvr_summary_file(_parts[5],_parts[6]) if _parts[3]=="summary"
                else nvr_recording_file(_parts[4],_parts[5]))
            if not _f: return self.send_json({"error":"recording not found"},404)
            _size=_f.stat().st_size; _m=re.match(r"bytes=(\d*)-(\d*)$",self.headers.get("Range","") or "")
            _start,_end,_code=0,_size-1,200
            if _m and (_m.group(1) or _m.group(2)):
                if _m.group(1): _start=int(_m.group(1))
                if _m.group(2): _end=min(int(_m.group(2)),_size-1)
                if _start>_end or _start>=_size:
                    self.send_response(416);self.send_header("Content-Range",f"bytes */{_size}")
                    self.send_header("Content-Length","0");self.end_headers();return
                _code=206
            self.send_response(_code);self.send_header("Content-Type","video/mp4")
            self.send_header("Accept-Ranges","bytes")
            if "download" in (urlparse(self.path).query or ""):
                self.send_header("Content-Disposition",f'attachment; filename="{_parts[-1]}"')
            self.send_header("Content-Length",str(_end-_start+1))
            if _code==206: self.send_header("Content-Range",f"bytes {_start}-{_end}/{_size}")
            self.end_headers()
            try:
                with open(_f,"rb") as _fh:
                    _fh.seek(_start); _left=_end-_start+1
                    while _left>0:
                        _chunk=_fh.read(min(262144,_left))
                        if not _chunk: break
                        self.wfile.write(_chunk); _left-=len(_chunk)
            except (BrokenPipeError,ConnectionResetError): pass
            return
        elif path == "/api/photos/status":
            self.send_json(photos_status())
        elif path == "/api/shares":
            if not DEMO and (self.session() or {}).get("role")!="admin":
                return self.send_json({"ok":False,"error":"admin only"},403)
            self.send_json(shares_data())
        elif path == "/api/users":
            if not DEMO and (self.session() or {}).get("role")!="admin":
                return self.send_json({"ok":False,"error":"admin only"},403)
            self.send_json(list_users())
        elif path == "/api/directory":
            if not DEMO and (self.session() or {}).get("role")!="admin":
                return self.send_json({"ok":False,"error":"admin only"},403)
            self.send_json(directory_status())
        elif path.startswith("/api/disks/"):
            if not DEMO and (self.session() or {}).get("role") != "admin":
                return self.send_json({"ok": False, "error": "admin only"}, 403)
            self.send_json(disk_detail(path.rsplit("/", 1)[-1]))
        elif path == "/api/live-install":
            self.send_json(live_install_status(
                "admin" if DEMO else (self.session() or {}).get("role", "user")))
        elif path == "/api/jobs":
            self.send_json(jobs_list())
        elif path.startswith("/api/jobs/"):
            job = JOBS.get(path.rsplit("/", 1)[-1])
            self.send_json(job or {"error": "unknown job"}, 200 if job else 404)
        elif path == "/api/files":
            from urllib.parse import parse_qs as _pq
            self.send_json(list_files(_pq(urlparse(self.path).query).get("path", ["/srv"])[0]))
        elif path == "/api/files/view":
            from urllib.parse import parse_qs as _pq
            import mimetypes as _mt
            target = _safe_path(_pq(urlparse(self.path).query).get("path", [""])[0])
            if target is None or not target.is_file():
                self.send_json({"error": "file not found"}, 404)
            else:
                body = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", _mt.guess_type(target.name)[0] or "application/octet-stream")
                self.send_header("Content-Disposition", f'inline; filename="{target.name}"')
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body)
        elif path == "/api/files/thumb":
            from urllib.parse import parse_qs as _pq
            thumb = file_thumbnail(_pq(urlparse(self.path).query).get("path", [""])[0])
            if thumb is None:
                self.send_json({"error": "no thumbnail"}, 404)
            else:
                body, ctype = thumb
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "private, max-age=604800")
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body)
        elif path == "/api/office/open":
            from urllib.parse import parse_qs as _pq
            _sess = self.session() or {}
            _host = self.headers.get("Host", "localhost").split(":")[0]
            self.send_json(office_open(
                _pq(urlparse(self.path).query).get("path", [""])[0],
                _sess.get("username", ""), _host))
        elif path == "/office/edit":
            from urllib.parse import parse_qs as _pq
            _sess = self.session() or {}
            _host = self.headers.get("Host", "localhost").split(":")[0]
            body = office_editor_page(
                _pq(urlparse(self.path).query).get("path", [""])[0],
                _sess.get("username", ""), _host)
            if body is None:
                self.send_json({"error": "document not found"}, 404)
            else:
                self.send_response(200)
                self.send_header("Content-Type","text/html; charset=utf-8")
                self.send_header("Cache-Control","no-store")
                self.send_header("Content-Length",str(len(body)));self.end_headers()
                self.wfile.write(body)
        elif path == "/api/files/download":
            from urllib.parse import parse_qs as _pq
            target = _safe_path(_pq(urlparse(self.path).query).get("path", [""])[0])
            if target is None or not target.is_file():
                self.send_json({"error": "file not found"}, 404)
            else:
                body = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{target.name}"')
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body)
        elif path == "/api/apps":
            st = state().get("apps", {})
            self.send_json([{**{k: a.get(k) for k in ("id", "name", "port", "category", "description", "image", "builtin", "logo_url", "website")}, **st.get(a["id"], {"installed": False, "running": False})}
                            for a in all_apps()])
        else:
            self.send_json({"error": "not found"}, 404)
    def handle_upload(self):
        import email, email.policy
        length = int(self.headers.get("Content-Length", 0))
        if length > 2_000_000_000:
            return self.send_json({"ok": False, "error": "file too large (2 GB max)"}, 413)
        raw = self.rfile.read(length)
        msg = email.message_from_bytes(
            b"Content-Type: " + self.headers.get("Content-Type", "").encode() + b"\r\n\r\n" + raw,
            policy=email.policy.default)
        dest_dir = None; filename = None; data = None; rel = None; mkdir = False
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if name == "path":
                dest_dir = _safe_path(part.get_payload(decode=True).decode())
            elif name == "relpath":
                rel = safe_relpath(part.get_payload(decode=True).decode())
            elif name == "mkdir":
                mkdir = part.get_payload(decode=True).decode().strip() == "1"
            elif name == "file":
                filename = Path(part.get_filename() or "upload").name
                data = part.get_payload(decode=True)
        if dest_dir is None or (not mkdir and (not filename or data is None)):
            return self.send_json({"ok": False, "error": "missing file or destination"}, 400)
        target = dest_dir / rel if rel else dest_dir / filename
        if DEMO:
            return self.send_json({"ok": True, "message": f"DEMO simulated upload {rel or filename}"})
        if mkdir:
            if rel is None:
                return self.send_json({"ok": False, "error": "invalid folder path"}, 400)
            target.mkdir(parents=True, exist_ok=True)
            audit("file.upload.mkdir", str(target))
            return self.send_json({"ok": True, "message": f"Folder {rel} created"})
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        audit("file.upload", str(target))
        return self.send_json({"ok": True, "message": f"Uploaded {rel or filename} to {dest_dir}"})

    def do_POST(self):
        path0=urlparse(self.path).path
        if path0 in ("/login","/setup"):
            length=int(self.headers.get("Content-Length",0)); form=parse_qs(self.rfile.read(length).decode())
            typed=form.get("username",[""])[0].strip(); pw=form.get("password",[""])[0]
            # Canonical identity (Rasel 28 Dec): username case-insensitive,
            # password exactly as typed. Session, lockout, TOTP and audit
            # below all key on the canonical account, never the typed case.
            user=canonical_username(typed)
            cfg=config()
            if path0=="/setup" and not cfg.get("admin"):
                if len(pw)<8: return self.login_page(True,"Password at least 8 characters")
                cfg["admin"]={"username":user,"display_name":typed,**hash_pw(pw)}
                save_json(CONFIG_PATH,cfg); audit("admin.setup",user)
            ip=self.client_address[0]
            if not login_attempt_allowed(user,ip):
                return self.login_page(False,"Too many failed attempts. Try again in a few minutes.")
            role, source = authenticate(user, pw)
            record_login_result(user,ip,bool(role))
            if role:
                totp_rec=_casefold_lookup(config().get("totp",{}),user)[1]
                if totp_rec and totp_rec.get("enabled") and not totp_valid(
                        totp_rec["secret"], form.get("code",[""])[0]):
                    audit("login.2fa-failed", user)
                    return self.login_page(False,"Enter your 6-digit authenticator code")
                tok=secrets.token_urlsafe(32)
                SESSIONS[tok]={"username":user,"role":role,"source":source,"exp":time.time()+12*3600}
                audit("login",f"{user} ({source},{role})")
                from urllib.parse import parse_qs as _pq2
                nxt=_pq2(urlparse(self.path).query).get("next",["/"])[0]
                if not nxt.startswith(("/oidc/","/gate/","/apps/pikistudio")): nxt="/"
                self.send_response(302);self.send_header("Location",nxt)
                self.send_header("Cache-Control","no-store, no-cache, must-revalidate")
                _sec="; Secure" if (ROOT/"cert.pem").exists() else ""
                self.send_header("Set-Cookie",f"kirranas_session={tok}; HttpOnly; Path=/; SameSite=Lax; Max-Age=43200{_sec}")
                self.send_header("Content-Length","0");self.send_header("Connection","close")
                self.end_headers();return
            return self.login_page(False,"Invalid login")
        if path0 == "/oidc/token":
            length=int(self.headers.get("Content-Length",0))
            form=parse_qs(self.rfile.read(length).decode())
            code=form.get("code",[""])[0]; rec=OIDC_CODES.pop(code,None)
            client_id=form.get("client_id",[""])[0]
            secret=form.get("client_secret",[""])[0]
            auth=self.headers.get("Authorization","")
            if auth.startswith("Basic "):
                import base64 as _b64
                try:
                    dec=_b64.b64decode(auth[6:]).decode()
                    client_id, secret = dec.split(":",1)
                except Exception: pass
            expected=next((c["client_secret"] for c in oidc_clients().values()
                           if c.get("client_id")==client_id),None)
            if expected is None and client_id.startswith("kirranas-"):
                # Registration lost between authorize and token: heal it
                # from the app's compose secret if that is what the app
                # presented (never trust a presented secret alone).
                _app=client_id[len("kirranas-"):]
                if _app in _known_sso_app_ids() and secret and \
                        hmac.compare_digest(secret,_compose_oidc_secret(_app) or "\0"):
                    expected=ensure_oidc_client(_app)["client_secret"]
                    audit("oidc.client.heal",_app)
            audit("oidc.token", f"client={client_id} code={'ok' if rec else 'missing'}")
            if not rec or rec["exp"]<time.time() or rec["client_id"]!=client_id \
                    or not expected or not hmac.compare_digest(secret or "",expected):
                return self.send_json({"error":"invalid_grant"},400)
            token=secrets.token_urlsafe(32); OIDC_TOKENS[token]={"username":rec["username"],"role":rec.get("role","user")}
            scheme="https" if (ROOT / "cert.pem").exists() and not DEMO else "http"
            base=f"{scheme}://{self.headers.get('Host','localhost')}"
            return self.send_json({"access_token":token,"token_type":"Bearer",
                "expires_in":3600,"id_token":oidc_id_token(client_id,rec["username"],base,rec.get("nonce",""),rec.get("role","user"))})
        if path0 in ("/api/passkey/auth-options","/api/passkey/auth-verify"):
            length=int(self.headers.get("Content-Length",0))
            import json as _j
            payload=_j.loads(self.rfile.read(length) or b"{}")
            user=canonical_username(payload.get("username",""))
            if path0.endswith("auth-options"):
                return self.send_json(passkey_auth_options(
                    user,self.headers.get("Host","localhost")))
            role=passkey_auth_verify(user,payload)
            if not role:
                return self.send_json({"ok":False,"error":"Passkey verification failed"},401)
            tok=secrets.token_urlsafe(32)
            SESSIONS[tok]={"username":user,"role":role,"source":"passkey",
                           "exp":time.time()+12*3600}
            audit("login",f"{user} (passkey,{role})")
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Set-Cookie",
                f"kirranas_session={tok}; HttpOnly; Path=/; SameSite=Lax")
            body=b'{"ok":true}'
            self.send_header("Content-Length",str(len(body))); self.end_headers()
            self.wfile.write(body); return
        if not DEMO and not self.authed():
            return self.send_json({"ok":False,"error":"login required"},401)
        if path0 == "/api/files/upload":
            if self.headers.get("X-KirraNAS") != "1":
                return self.send_json({"ok": False, "error": "cross-site POST blocked"}, 403)
            return self.handle_upload()
        if self.headers.get("X-KirraNAS") != "1":
            return self.send_json({"ok": False, "error": "cross-site POST blocked"}, 403)
        if path0 == "/api/pikistudio/upload":
            return self.pikistudio_upload()
        if path0.startswith("/api/pikistudio/render/"):
            return self.pikistudio_render_post(path0)
        length = int(self.headers.get("Content-Length", 0))
        form = parse_qs(self.rfile.read(length).decode()) if length else {}
        path = urlparse(self.path).path
        parts = [p for p in path.split("/") if p]
        if parts[:2] == ["api", "apps"] and len(parts) == 4:
            app_id, action = parts[2], parts[3]
            if action == "install": return self.send_json(start_catalog_install(app_id,(form.get("mode") or ["docker"])[0]))
            if action in ("start", "stop", "restart"): return self.send_json(app_action(app_id, action))
            if action == "uninstall":
                sess=self.session() or {}
                return self.send_json(uninstall_app(app_id,
                    remove_data=(form.get("remove_data") or [""])[0] in ("1","true","on"),
                    confirm=(form.get("confirm") or [""])[0],
                    role="admin" if DEMO else sess.get("role","user")))
        if parts[:2]==["api","bundles"] and len(parts)==4 and parts[3]=="install": return self.send_json(start_bundle_install(parts[2], (form.get("mode") or ["docker"])[0]))
        if parts[:2]==["api","bundles"] and len(parts)==4 and parts[3]=="uninstall":
            sess=self.session() or {}
            return self.send_json(uninstall_app(parts[2],
                remove_data=(form.get("remove_data") or [""])[0] in ("1","true","on"),
                confirm=(form.get("confirm") or [""])[0],
                role="admin" if DEMO else sess.get("role","user")))
        if path == "/api/photos/index":
            sess=self.session() or {}
            return self.send_json(start_photos_index("admin" if DEMO else sess.get("role","user")))
        if path == "/api/shares/connect": return self.send_json(share_connect(form))
        if path == "/api/shares":
            sess=self.session() or {}
            return self.send_json(share_action(
                form, role="admin" if DEMO else sess.get("role","user")))
        if path == "/api/users":
            sess=self.session() or {}
            if not DEMO and sess.get("role")!="admin":
                return self.send_json({"ok":False,"error":"admin only"},403)
            return self.send_json(user_action(form,actor=sess.get("username","")))
        if path == "/api/directory":
            sess=self.session() or {}
            return self.send_json(directory_action(form,role="admin" if DEMO else sess.get("role","user")))
        if path == "/api/acl": return self.send_json(acl_action(form))
        if path == "/api/network": return self.send_json(network_action(form))
        if path == "/api/remote-access": return self.send_json(remote_access_action(form,(self.session() or {}).get("role","admin" if DEMO else "user")))
        if path == "/api/ssh":
            sess=self.session() or {}
            return self.send_json(ssh_action(form, role="admin" if DEMO else sess.get("role","user")))
        if path == "/api/printers":
            sess=self.session() or {}
            return self.send_json(printer_action(form, role="admin" if DEMO else sess.get("role","user"), user=sess.get("username","")))
        if path == "/api/services":
            sess=self.session() or {}
            if not DEMO and sess.get("role")!="admin":
                return self.send_json({"ok":False,"error":"Service changes are admin only"},403)
            return self.send_json(service_action(form))
        if path == "/api/cron": return self.send_json(cron_action(form))
        if path == "/api/logs": return self.send_json(logs_view(form))
        if path == "/api/docker": return self.send_json(docker_action(form))
        if path == "/api/nvr":
            sess=self.session() or {}
            return self.send_json(nvr_action(form, sess.get("role","admin") if not DEMO else "admin"))
        if path == "/api/system": return self.send_json(system_action(form))
        if path == "/api/profile": return self.send_json(update_profile(form))
        if path == "/api/profile/password": return self.send_json(change_password(form))
        if path in ("/api/passkey/register-options","/api/passkey/register-verify"):
            sess=self.session() or {}; user=sess.get("username","")
            if path.endswith("register-options"):
                return self.send_json(passkey_register_options(
                    user,self.headers.get("Host","localhost")))
            import json as _j
            return self.send_json(passkey_register_verify(
                user,_j.loads(form.get("payload",["{}"])[0])))
        if path == "/api/vault":
            sess=self.session() or {}
            return self.send_json(vault_action(form, sess.get("username","")))
        if path == "/api/2fa":
            sess=self.session() or {}
            return self.send_json(totp_action(form, sess.get("username","")))
        if path == "/api/live-install":
            sess=self.session() or {}
            return self.send_json(live_install_action(
                form, role="admin" if DEMO else sess.get("role", "user")))
        if path == "/api/pool":
            sess = self.session() or {}
            if not DEMO and sess.get("role") != "admin":
                return self.send_json({"ok": False, "error": "Storage changes are admin only"}, 403)
            return self.send_json(start_pool_job(form))
        if path == "/api/files": return self.send_json(file_action(form))
        if path == "/api/rclone/remotes":
            return self.send_json(rclone_remotes())
        if path == "/api/backup/jobs":
            sess=self.session() or {}
            return self.send_json(backup_jobs_action(form, sess.get("role","admin") if not DEMO else "admin"))
        if path == "/api/backup":
            src_raw = form.get("source", [""])[0].strip()
            dst_raw = form.get("dest", [""])[0].strip()
            def _endpoint(raw):
                if re.match(r"^[A-Za-z0-9_-]+:", raw):
                    return raw
                p = _safe_path(raw)
                return str(p) if p else None
            src = _endpoint(src_raw); dst = _endpoint(dst_raw)
            if not src or not dst:
                return self.send_json({"ok": False,
                    "error": "Source/destination must be a local folder or remote:path"})
            if "/" in dst and ":" not in dst:
                Path(dst).mkdir(parents=True, exist_ok=True)
            mode = form.get("mode", ["sync"])[0]
            if mode not in ("sync", "copy", "move", "check"):
                mode = "sync"
            cmd = rclone_cmd([mode, str(src), str(dst),
                   "--transfers", "4", "--checkers", "8"], dst, src)
            audit("backup.sync", f"{src} -> {dst}")
            def _run():
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=86400)
                audit("backup.done", f"rc={r.returncode} {src} -> {dst}")
            threading.Thread(target=_run, daemon=True).start()
            return self.send_json({"ok": True,
                "message": f"Sync started: {src} → {dst} (running in background)"})
        if path == "/api/files/save":
            target = _safe_path(form.get("path", [""])[0])
            if target is None or not target.is_file():
                return self.send_json({"ok": False, "error": "file not found"}, 404)
            target.write_text(form.get("content", [""])[0])
            audit("file.save", str(target))
            return self.send_json({"ok": True, "message": f"Saved {target.name}"})
        if path == "/api/apps/custom": return self.send_json(create_custom_app(form))
        if path == "/api/apps/custom-yaml": return self.send_json(create_custom_yaml(form))
        if path in ("/api/disks/action", "/api/pools/destroy",
                    "/api/pools/import", "/api/pools/export",
                    "/api/pools/maintenance", "/api/zfs/action", "/api/btrfs/action"):
            sess = self.session() or {}
            if not DEMO and sess.get("role") != "admin":
                return self.send_json({"ok": False, "error": "Storage changes are admin only"}, 403)
            handler = {"/api/disks/action": disk_action,
                       "/api/pools/destroy": destroy_pool,
                       "/api/pools/import": pool_import,
                       "/api/pools/export": pool_export,
                       "/api/pools/maintenance": pool_maintenance,
                       "/api/zfs/action": zfs_action,
                       "/api/btrfs/action": btrfs_action}[path]
            return self.send_json(handler(form))
        if path == "/api/apps/default": return self.send_json(install_default_apps())
        if path.startswith("/api/shell/"):
            sess = self.session() or {}
            if not DEMO and sess.get("role") != "admin":
                return self.send_json({"ok": False, "error": "Shell is admin only"}, 403)
            if path == "/api/shell/start":
                return self.send_json(shell_start(sess.get("username", "admin")))
            if path == "/api/shell/io":
                return self.send_json(shell_io(form.get("session", [""])[0],
                                               form.get("data", [""])[0]))
            if path == "/api/shell/close":
                return self.send_json(shell_close(form.get("session", [""])[0]))
        if parts[:2] == ["api", "pools"] and len(parts) == 4 and parts[3] in ("mount", "unmount"):
            sess = self.session() or {}
            if not DEMO and sess.get("role") != "admin":
                return self.send_json({"ok": False, "error": "Storage changes are admin only"}, 403)
            return self.send_json(pool_mount_action(parts[2], parts[3]))
        if path == "/api/settings":
            sess=self.session() or {}
            if not DEMO and sess.get("role")!="admin":
                return self.send_json({"ok":False,"error":"Settings are admin only"},403)
            cfg = config(); cfg["system_links"] = {k: form.get(k, [""])[0].strip() for k in ("webmin", "cosmos", "casaos")}
            new_port=form.get("kirranas_port",["8768"])[0].strip()
            msg="Settings saved."
            if new_port.isdigit() and 1024<=int(new_port)<=65535 and int(new_port)!=8768:
                cfg["portal_port"]=int(new_port)
                if not DEMO:
                    unit=Path("/etc/systemd/system/kirranas.service")
                    if unit.exists():
                        text=re.sub(r"--port \d+",f"--port {new_port}",unit.read_text())
                        unit.write_text(text)
                        subprocess.run(["systemctl","daemon-reload"],timeout=30)
                        threading.Timer(2,lambda: subprocess.run(
                            ["systemctl","restart","kirranas"],timeout=60)).start()
                msg=(f"Settings saved. Portal restarting on port {new_port} — "
                     f"reconnect at https://<this-nas>:{new_port}/ "
                     "Note: SSO issuer URLs in apps use the portal port; "
                     "re-run bundle setup if you change it permanently.")
                audit("settings.portal_port",new_port)
            if not DEMO: save_json(CONFIG_PATH, cfg)
            audit("settings.system_links", "")
            return self.send_json({"ok": True, "message": msg})
        return self.send_json({"ok": False, "error": "not found"}, 404)

def main():
    global DEMO
    ap = argparse.ArgumentParser(description="KirraNAS dashboard")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--port", type=int, default=8768)
    ap.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args()
    DEMO = args.demo
    update_hosts()
    ensure_tls()
    # IP/host changed while portal was down (DHCP/static change):
    # rewrite stored app URLs + recreate containers in background.
    if not DEMO:
        repair_host_change_async()
        # KirraCloud + KirraOffice + KirraPhotos default installed:
        # once, background with task-bar progress; never live/demo/32-bit.
        threading.Thread(target=migrate_app_folders_to_srv, daemon=True).start()
        threading.Thread(target=ensure_pools_automount, daemon=True).start()
        ensure_default_apps()
        # Curl update carried new embedded bundle code (KirraPlay/
        # KirraPhotos): refresh installed bundles once in the
        # background, data/OIDC preserved — no manual reinstall.
        ensure_embedded_bundles_current()
        ensure_kirracloud_configured()
        ensure_print_queue_watcher()
    def _sampler():
        while True:
            try: overview()
            except Exception: pass
            time.sleep(5)
    threading.Thread(target=_sampler, daemon=True).start()
    start_https_proxies(args.host)
    start_office_internal(args.host)
    ThreadingHTTPServer.daemon_threads=True
    ThreadingHTTPServer.allow_reuse_address=True
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    cert = ROOT / "cert.pem"; key = ROOT / "key.pem"
    scheme = "http"
    if cert.exists() and key.exists() and not DEMO:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        scheme = "https"
    print(f"KirraNAS on {scheme}://{args.host}:{args.port}/ {'(demo)' if DEMO else ''}")
    server.serve_forever()

if __name__ == "__main__":
    main()
