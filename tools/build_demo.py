#!/usr/bin/env python3
"""Build the KirraNAS live demo from the REAL portal page.

Rasel, 28 Dec 2026: every Kirra demo must reflect the real project
exactly (same portal layout/windows), with sample data only — same
standard as the KirraWatch demo.

How: run the portal in its built-in DEMO mode, capture the real page
(GET /) and the real API JSON responses, scrub anything host-specific
(hostname, LAN addresses, usernames) to invented demo values, and embed
the JSON behind a fetch() stub. Every window/menu behaves exactly like
the portal; POST actions return a plain-English "sample" result and
change nothing real. No real device, IP, hostname or token is included
(documentation IPs / demo-* names only).

Run after any portal change (Kirra update SOP):
    python3 tools/build_demo.py
Writes demo/index.html and docs/demo/index.html (identical, GitHub Pages).
"""
import json, os, re, socket, sys, threading, time, urllib.request, urllib.error
from http.server import ThreadingHTTPServer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
import app  # noqa: E402

GETS = [
    "/api/overview", "/api/system", "/api/profile", "/api/apps",
    "/api/backup/jobs", "/api/backup/browse?path=/srv",
    "/api/rclone/remotes", "/api/btrfs", "/api/zfs", "/api/cron",
    "/api/directory", "/api/disks", "/api/docker", "/api/jobs",
    "/api/live-install", "/api/network", "/api/nvr",
    "/api/nvr/recordings?camera=&date=", "/api/pools",
    "/api/pools/importable", "/api/printers", "/api/remote-access",
    "/api/services", "/api/shares", "/api/ssh", "/api/storage",
    "/api/users", "/api/photos/status",
    "/api/files?path=/srv", "/api/files?path=/srv/photos",
    "/api/files?path=/srv/tank", "/api/files?path=/",
]

HOST = socket.gethostname()


def scrub_text(s):
    """Host-specific values -> invented demo values (sample data only)."""
    if HOST and HOST != "kirranas-demo":
        s = s.replace(HOST, "kirranas-demo")
    s = s.replace("ashi-VM-mint", "kirranas-demo")
    s = s.replace("/home/hatch", "/home/demo-user")
    s = s.replace("/home/rasel", "/home/demo-user")
    s = s.replace("192.168.11.", "192.0.2.").replace("192.168.22.", "198.51.100.")
    s = s.replace("192.168.1.50", "192.0.2.50").replace("192.168.1.1", "192.0.2.1")
    s = s.replace("192.168.0.0/16", "192.0.2.0/24")
    s = s.replace("198.19.0.2", "192.0.2.50")
    return s


def scrub(v):
    if isinstance(v, str):
        s = scrub_text(v)
        if s == "rasel":
            s = "demo-user"
        return s
    if isinstance(v, list):
        return [scrub(x) for x in v]
    if isinstance(v, dict):
        return {(("demo-user" if k == "rasel" else scrub_text(k))): scrub(x)
                for k, x in v.items()}
    return v


def sample_overrides(data):
    """Values DEMO mode still reads from the build host -> fixed sample."""
    ov = data.get("/api/overview")
    if isinstance(ov, dict):
        ov.update(hostname="kirranas-demo", cpu_pct=24.5, cores=4,
                  mem_pct=38.0, mem_total=16 * 1024**3,
                  mem_used=int(6.1 * 1024**3), uptime_s=35 * 3600,
                  net_rx_rate=1250000.0, net_tx_rate=640000.0,
                  volumes=[
                      {"name": "System", "path": "/", "total": 120 * 1024**3,
                       "used": int(45.6 * 1024**3), "free": int(74.4 * 1024**3),
                       "pct": 38.0},
                      {"name": "Data (demo)", "path": "/srv/tank",
                       "total": 4 * 1024**4, "used": int(1.68 * 1024**4),
                       "free": int(2.32 * 1024**4), "pct": 42.0}])
    sy = data.get("/api/system")
    if isinstance(sy, dict):
        sy.update(hostname="kirranas-demo", os="Debian GNU/Linux 12 (bookworm)",
                  kernel="6.1.0-demo", uptime=35.0)
    ra = data.get("/api/remote-access")
    if isinstance(ra, dict):
        ra.update(lan_ip="192.0.2.50", hostname="kirranas-demo",
                  portal_url="https://192.0.2.50:8768/",
                  sso_issuer="https://192.0.2.50:8768")
        if isinstance(ra.get("tailscale"), dict):
            ra["tailscale"]["hostname"] = "kirranas-demo"
    rc = data.get("/api/rclone/remotes")
    if isinstance(rc, dict):
        rc["configs_checked"] = ["/home/demo-user/.config/rclone/rclone.conf",
                                 "/root/.config/rclone/rclone.conf",
                                 "/etc/rclone/rclone.conf"]
        rc["remotes"] = ["gdrive:"]
        rc["details"] = [{"name": "gdrive", "type": "drive",
                          "owner": "demo-user",
                          "config": "/home/demo-user/.config/rclone/rclone.conf"}]
    data["/api/docker"] = {
        "available": True,
        "containers": [
            {"name": "kirrawatch", "image": "kirrasyncau/kirrawatch:latest",
             "status": "Up 3 days (healthy)", "ports": "8767/tcp"},
            {"name": "kirrabackup", "image": "kirrasyncau/kirrabackup:latest",
             "status": "Up 3 days", "ports": "8766/tcp"},
            {"name": "kirraencode", "image": "kirrasyncau/kirraencode:latest",
             "status": "Up 3 days", "ports": "8765/tcp"},
            {"name": "kirraphotos-app", "image": "kirrasyncau/kirraphotos:latest",
             "status": "Up 3 days (healthy)", "ports": "8771/tcp"},
            {"name": "kirraplaysuite", "image": "kirrasyncau/kirraplaysuite:latest",
             "status": "Up 3 days", "ports": "8772/tcp"},
            {"name": "kirranvr", "image": "kirrasyncau/kirranvr:latest",
             "status": "Up 3 days", "ports": "8770/tcp"},
            {"name": "kirracloud", "image": "nextcloud:stable",
             "status": "Up 3 days (healthy)", "ports": "8080/tcp"},
            {"name": "kirraoffice", "image": "onlyoffice/documentserver:latest",
             "status": "Up 3 days", "ports": "8082/tcp"}],
        "images": [
            {"repo": "kirrasyncau/kirrawatch", "tag": "latest", "size": "0.4 GB"},
            {"repo": "kirrasyncau/kirrabackup", "tag": "latest", "size": "0.3 GB"},
            {"repo": "kirrasyncau/kirraencode", "tag": "latest", "size": "0.6 GB"},
            {"repo": "kirrasyncau/kirraphotos", "tag": "latest", "size": "0.5 GB"},
            {"repo": "kirrasyncau/kirraplaysuite", "tag": "latest", "size": "0.7 GB"},
            {"repo": "kirrasyncau/kirranvr", "tag": "latest", "size": "0.5 GB"},
            {"repo": "nextcloud", "tag": "stable", "size": "1.2 GB"},
            {"repo": "onlyoffice/documentserver", "tag": "latest", "size": "3.4 GB"}]}
    nvr = data.get("/api/nvr")
    if isinstance(nvr, dict) and not nvr.get("cameras"):
        nvr["cameras"] = [
            {"id": "demo-cam-1", "name": "Front door (demo)", "brand": "DemoCam",
             "main_rtsp": "rtsp://192.0.2.61/stream1", "record_mode": "always",
             "record_quality": "h265", "retention_days": 14,
             "detect": {"motion": True, "person": True, "vehicle": False},
             "schedule_hours": list(range(24))},
            {"id": "demo-cam-2", "name": "Driveway (demo)", "brand": "DemoCam",
             "main_rtsp": "rtsp://192.0.2.62/stream1", "record_mode": "motion",
             "record_quality": "original", "retention_days": 14,
             "detect": {"motion": True, "person": True, "vehicle": True},
             "schedule_hours": list(range(6, 23))}]
    def entries(rows):
        return [{"name": n, "dir": d, "size": z, "mtime": m} for n, d, z, m in rows]
    data["/api/files?path=/srv"] = {"path": "/srv", "entries": entries([
        ("tank", True, None, ""), ("photos", True, None, ""),
        ("media", True, None, ""), ("backups", True, None, ""),
        ("readme.txt", False, 1234, "2026-12-23 21:00")])}
    data["/api/files?path=/srv/photos"] = {"path": "/srv/photos", "entries": entries([
        ("2026", True, None, ""), ("Family", True, None, ""),
        ("IMG_2041.jpg", False, 3842112, "2026-12-20 18:42"),
        ("IMG_2042.jpg", False, 4105984, "2026-12-20 18:43")])}
    data["/api/files?path=/srv/tank"] = {"path": "/srv/tank", "entries": entries([
        ("photos", True, None, ""), ("media", True, None, ""),
        ("backups", True, None, ""), ("documents", True, None, "")])}
    # Bottom task bar standard (Rasel 30 Dec): demo shows the pill +
    # Tasks list with a running job (progress) and done ticks.
    now = int(time.time())
    demo_jobs = [
        {"id": "demo-job-encode", "kind": "bundle.install",
         "label": "Install KirraEncode (docker)", "started": now - 240,
         "finished": None, "pct": 72, "stage": "Downloading image",
         "done": False, "ok": None, "status": "running",
         "message": "", "log": ["Pulling kirrasyncau/kirraencode:latest",
                                "Downloading layers… 72%"]},
        {"id": "demo-job-nvr", "kind": "bundle.install",
         "label": "Install KirraNVR (cameras) (docker)",
         "started": now - 1800, "finished": now - 1500, "pct": 100,
         "stage": "Done", "done": True, "ok": True, "status": "done",
         "message": "KirraNVR installed (demo sample).",
         "log": ["Image pulled", "Container started", "Health check passed"]},
        {"id": "demo-job-photos", "kind": "bundle.install",
         "label": "Install KirraPhotos (native)", "started": now - 3600,
         "finished": now - 3300, "pct": 100, "stage": "Done",
         "done": True, "ok": True, "status": "done",
         "message": "KirraPhotos installed (demo sample).",
         "log": ["Native service installed", "Started on boot"]},
        {"id": "demo-job-backup", "kind": "bundle.install",
         "label": "Install KirraBackup (docker)", "started": now - 3600,
         "finished": now - 3400, "pct": 100, "stage": "Done",
         "done": True, "ok": True, "status": "done",
         "message": "KirraBackup installed (demo sample).",
         "log": ["Image pulled", "Container started"]},
    ]
    data["/api/jobs"] = [{k: v for k, v in j.items()
                          if k not in ("message", "log")} for j in demo_jobs]
    for j in demo_jobs:
        data["/api/jobs/" + j["id"]] = j
    data["/api/files?path=/"] = {"path": "/", "entries": entries([
        ("srv", True, None, ""), ("home", True, None, ""),
        ("etc", True, None, ""), ("opt", True, None, "")])}
    return data


def capture():
    app.DEMO = True
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(path):
        with urllib.request.urlopen(base + path, timeout=20) as r:
            return r.read().decode("utf-8", "replace")

    page = get("/")
    data = {}
    for path in GETS:
        try:
            data[path] = json.loads(get(path))
        except Exception as e:  # keep demo building if one endpoint shifts
            print(f"  warn: {path} -> {e}")
            data[path] = {"ok": True, "demo": True}
    srv.shutdown()

    def trim(v):
        if isinstance(v, list):
            return [trim(x) for x in v[:60]]
        if isinstance(v, dict):
            return {k: trim(x) for k, x in v.items()}
        return v

    data = sample_overrides(scrub({k: trim(v) for k, v in data.items()}))
    return page, data


STUB = """
<script>
/* KirraNAS DEMO data layer — sample data only. The page is the real
   portal; fetch() is answered from embedded sample JSON so every
   window/menu behaves exactly like the live portal. Actions change
   nothing real. */
(function(){
 var DATA = __DEMO_DATA__;
 var realFetch = window.fetch ? window.fetch.bind(window) : null;
 function reply(obj){
   return Promise.resolve(new Response(JSON.stringify(obj),{status:200,
     headers:{"Content-Type":"application/json"}}));
 }
 window.fetch = function(url, opts){
   var u = String(url && url.url ? url.url : url);
   var path = u.replace(/^https?:\\/\\/[^/]+/,"");
   if(path.indexOf("/api/") !== 0){
     return realFetch ? realFetch(url, opts)
       : Promise.reject(new Error("demo: offline"));
   }
   var method = ((opts && opts.method) || "GET").toUpperCase();
   if(method !== "GET"){
     if(path.indexOf("/api/shell/start") === 0)
       return reply({ok:true, demo:true, session:"demo"});
     if(path.indexOf("/api/shell/io") === 0)
       return reply({ok:true, demo:true, alive:true,
         output:"KirraNAS demo shell — commands are simulated.\\n$ "});
     return reply({ok:true, demo:true, sample:true,
       message:"DEMO sample — nothing was changed on any real NAS.",
       output:"DEMO sample — nothing was changed on any real NAS.",
       plain:"DEMO sample — nothing was changed on any real NAS."});
   }
   if(DATA[path]) return reply(DATA[path]);
   var bare = path.split("?")[0];
   for(var k in DATA){ if(k.split("?")[0] === bare) return reply(DATA[k]); }
   return reply({ok:true, demo:true});
 };
})();
</script>
"""

BANNER = ('<div id="knDemoBanner" style="position:sticky;top:0;z-index:9999;'
          'background:repeating-linear-gradient(45deg,#92400e,#92400e 16px,#78350f 16px,#78350f 32px);'
          'color:#fff;text-align:center;padding:9px 12px;font-weight:700;font-family:system-ui,sans-serif">'
          '🧪 DEMO — SAMPLE DATA ONLY · This is the real KirraNAS portal layout with invented demo data · '
          'Nothing here is real, no disk/share/user is changed · '
          '<a href="https://github.com/KirraSyncAU/KirraNAS" style="color:#fde68a">Get KirraNAS</a></div>')


def build():
    page, data = capture()
    page = scrub_text(page)
    page = page.replace("u:rasel", "u:demo-user")
    page = page.replace("<title>KirraNAS Desktop</title>",
                        "<title>KirraNAS — Live Demo (sample data)</title>", 1)
    page = page.replace("href=/manifest.json", "href=manifest.json")
    page = page.replace("href=/icon.webp", "href=icon.webp")
    page = page.replace("src=/icon.webp", "src=icon.webp")
    page = re.sub(r"src='/help-img/([a-z-]+)'", r"src='../screenshot-\1.svg'", page)
    page = re.sub(r'src="/help-img/([a-z-]+)"', r'src="../screenshot-\1.svg"', page)
    page = re.sub(r"src=/help-img/([a-z-]+)", r"src=../screenshot-\1.svg", page)
    # downloads/logout would 404 or leave the demo on Pages
    page = page.replace('href=/logout', 'href=https://github.com/KirraSyncAU/KirraNAS')
    page = re.sub(r'href="/api/[^"]*"',
                  'href="https://github.com/KirraSyncAU/KirraNAS" '
                  'title="Demo: downloads generate in the real portal"', page)
    page = re.sub(r"href='/api/[^']*'",
                  "href='https://github.com/KirraSyncAU/KirraNAS'", page)
    stub = STUB.replace("__DEMO_DATA__", json.dumps(data).replace("</", "<\\/"))
    page = page.replace("</head>", stub + "</head>", 1)
    page = re.sub(r"(<body[^>]*>)", r"\1" + BANNER, page, count=1)
    for out in ("demo/index.html", "docs/demo/index.html"):
        p = os.path.join(BASE, out)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(page)
        for asset in ("icon.webp",):
            src = os.path.join(BASE, "assets", asset)
            if os.path.exists(src):
                with open(src, "rb") as a, open(os.path.join(os.path.dirname(p), asset), "wb") as b:
                    b.write(a.read())
        with open(os.path.join(os.path.dirname(p), ".nojekyll"), "w") as f:
            f.write("")
        with open(os.path.join(os.path.dirname(p), "manifest.json"), "w") as f:
            json.dump({"name": "KirraNAS Demo", "short_name": "KirraNAS",
                       "start_url": ".", "display": "standalone",
                       "background_color": "#17102b", "theme_color": "#17102b",
                       "icons": [{"src": "icon.webp", "sizes": "512x512",
                                  "type": "image/webp"}]}, f)
    print(f"demo built: {len(page)} bytes, {len(data)} sample API responses, "
          "demo/index.html == docs/demo/index.html")
    return page


if __name__ == "__main__":
    build()
