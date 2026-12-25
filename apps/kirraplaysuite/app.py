#!/usr/bin/env python3
"""KirraPlay Suite — KirraPlay player, KirraMedia library, KirraCast speakers.

Three apps, one bundle. Your files, your network, no vendor app, no account
with anyone else, no subscription, no cloud. Online metadata is OFF by
default; tags come from your files and folders.

Concept, idea, product vision and project management — Rasel Mahmud
(founder, KirraSyncAU). Developers: Ashi and Arizrah, on his team.
Copyright contact: KirraSyncAU@gmail.com. MIT licence (see LICENSE).
Upstream: FFmpeg (optional, audio conversion) and mutagen (optional, tags)
remain their own projects, credited, never rebranded.

Single file, Python 3.9+ standard library only, SQLite database.
Run:  python3 app.py --port 8771     then open http://<server-ip>:8771/
"""
import argparse, base64, hashlib, hmac, json, mimetypes, os, re, secrets
import shutil, socket, sqlite3, struct, subprocess, sys, threading, time
import urllib.parse, urllib.request, xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "0.1.0"
APP_NAME = "KirraPlay Suite"
AUDIO_EXTS = {".mp3", ".flac", ".ogg", ".oga", ".wav", ".m4a", ".aac", ".opus"}
MIME = {".mp3": "audio/mpeg", ".flac": "audio/flac", ".ogg": "audio/ogg",
        ".oga": "audio/ogg", ".opus": "audio/ogg", ".wav": "audio/wav",
        ".m4a": "audio/mp4", ".aac": "audio/aac"}
HOME = os.environ.get("KIRRAPLAY_HOME") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data")
DB_PATH = os.path.join(HOME, "kirraplaysuite.db")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
SESSION_DAYS = 30
LOCKOUT_AFTER = 8          # failed sign-ins before a pause
LOCKOUT_SECONDS = 300
STREAM_TTL = 6 * 3600      # signed stream URLs live 6 hours
_db_lock = threading.Lock()

# ---------------------------------------------------------------- database
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL DEFAULT '', is_admin INTEGER NOT NULL DEFAULT 0,
  oidc_subject TEXT DEFAULT '', created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS login_attempts(
  username TEXT PRIMARY KEY, failures INTEGER NOT NULL DEFAULT 0,
  locked_until INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS libraries(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, path TEXT UNIQUE NOT NULL,
  last_scan INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS tracks(
  id INTEGER PRIMARY KEY, library_id INTEGER NOT NULL, path TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL, artist TEXT DEFAULT '', album TEXT DEFAULT '',
  genre TEXT DEFAULT '', year INTEGER DEFAULT 0, track_no INTEGER DEFAULT 0,
  duration REAL DEFAULT 0, format TEXT DEFAULT '', size INTEGER DEFAULT 0,
  mtime INTEGER DEFAULT 0, sample_rate INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist);
CREATE INDEX IF NOT EXISTS idx_tracks_album ON tracks(album);
CREATE TABLE IF NOT EXISTS playlists(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL,
  created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS playlist_tracks(
  playlist_id INTEGER NOT NULL, position INTEGER NOT NULL, track_id INTEGER NOT NULL,
  PRIMARY KEY(playlist_id, position));
CREATE TABLE IF NOT EXISTS progress(
  user_id INTEGER NOT NULL, track_id INTEGER NOT NULL, position REAL DEFAULT 0,
  duration REAL DEFAULT 0, played_at INTEGER NOT NULL,
  PRIMARY KEY(user_id, track_id));
CREATE TABLE IF NOT EXISTS devices(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, model TEXT DEFAULT '',
  description_url TEXT NOT NULL, avtransport_url TEXT DEFAULT '',
  rendering_url TEXT DEFAULT '', last_seen INTEGER DEFAULT 0,
  manual INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS kirra_rooms(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS kirra_room_members(
  room_id INTEGER NOT NULL, device_id TEXT NOT NULL,
  PRIMARY KEY(room_id, device_id));
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, at INTEGER NOT NULL, username TEXT DEFAULT '',
  action TEXT NOT NULL, detail TEXT DEFAULT '');
"""

def db():
    os.makedirs(HOME, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with _db_lock, db() as c:
        c.executescript(SCHEMA)
        row = c.execute("SELECT value FROM settings WHERE key='stream_secret'").fetchone()
        if not row:
            c.execute("INSERT INTO settings VALUES('stream_secret',?)",
                      (secrets.token_hex(32),))

def setting(key, default=""):
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default

def audit(username, action, detail=""):
    try:
        with _db_lock, db() as c:
            c.execute("INSERT INTO audit(at,username,action,detail) VALUES(?,?,?,?)",
                      (int(time.time()), username or "", action, detail[:300]))
    except Exception:
        pass

# ------------------------------------------------------------------- auth
def hash_password(password):
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 240_000)
    return "pbkdf2$240000$%s$%s" % (base64.b64encode(salt).decode(),
                                    base64.b64encode(dk).decode())

def check_password(password, stored):
    try:
        _, rounds, salt_b64, dk_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                 base64.b64decode(salt_b64), int(rounds))
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:
        return False

def create_user(username, password, is_admin=False, oidc_subject=""):
    with _db_lock, db() as c:
        cur = c.execute(
            "INSERT INTO users(username,password_hash,is_admin,oidc_subject,created_at)"
            " VALUES(?,?,?,?,?)",
            (username, hash_password(password) if password else "",
             1 if is_admin else 0, oidc_subject, int(time.time())))
        return cur.lastrowid

def user_count():
    with db() as c:
        return c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]

def new_session(user_id):
    token = secrets.token_urlsafe(32)
    th = hashlib.sha256(token.encode()).hexdigest()
    with _db_lock, db() as c:
        c.execute("INSERT INTO sessions VALUES(?,?,?)",
                  (th, user_id, int(time.time()) + SESSION_DAYS * 86400))
    return token

def session_user(token):
    if not token:
        return None
    th = hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        row = c.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id"
            " WHERE s.token_hash=? AND s.expires>?", (th, int(time.time()))).fetchone()
    return dict(row) if row else None

def drop_session(token):
    if token:
        th = hashlib.sha256(token.encode()).hexdigest()
        with _db_lock, db() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (th,))

def login_locked(username):
    with db() as c:
        row = c.execute("SELECT locked_until FROM login_attempts WHERE username=?",
                        (username,)).fetchone()
    return bool(row and row["locked_until"] > time.time())

def record_login(username, ok):
    now = int(time.time())
    with _db_lock, db() as c:
        if ok:
            c.execute("DELETE FROM login_attempts WHERE username=?", (username,))
        else:
            row = c.execute("SELECT failures FROM login_attempts WHERE username=?",
                            (username,)).fetchone()
            failures = (row["failures"] if row else 0) + 1
            locked = now + LOCKOUT_SECONDS if failures >= LOCKOUT_AFTER else 0
            c.execute("INSERT INTO login_attempts VALUES(?,?,?)"
                      " ON CONFLICT(username) DO UPDATE SET failures=?,locked_until=?",
                      (username, failures, locked, failures, locked))

# ------------------------------------------------------------ OIDC (SSO)
# KirraNAS Gatekeeper SSO hooks. Configure with environment variables:
#   KIRRAPLAY_OIDC_ISSUER, KIRRAPLAY_OIDC_CLIENT_ID,
#   KIRRAPLAY_OIDC_CLIENT_SECRET, KIRRAPLAY_OIDC_REDIRECT_URI
# When set, the sign-in screen offers "Continue with KirraNAS SSO" beside
# the app's own login. Flow: authorization code + userinfo lookup; the
# KirraNAS username becomes the Suite username, admin claim honoured.
OIDC = {k: os.environ.get("KIRRAPLAY_OIDC_" + k, "")
        for k in ("ISSUER", "CLIENT_ID", "CLIENT_SECRET", "REDIRECT_URI",
                  "CA_FILE")}

def _oidc_ssl_context():
    """TLS context for KirraNAS issuer calls. KirraNAS serves HTTPS with
    its own CA, so the bundle passes KIRRAPLAY_OIDC_CA_FILE pointing at
    that CA; without it, system trust applies."""
    import ssl
    if OIDC.get("CA_FILE") and os.path.isfile(OIDC["CA_FILE"]):
        return ssl.create_default_context(cafile=OIDC["CA_FILE"])
    return None

def _oidc_urlopen(req, timeout=10):
    return urllib.request.urlopen(req, timeout=timeout,
                                  context=_oidc_ssl_context())

def oidc_enabled():
    return bool(OIDC["ISSUER"] and OIDC["CLIENT_ID"])

_oidc_doc = {}
def oidc_discovery():
    if not _oidc_doc:
        url = OIDC["ISSUER"].rstrip("/") + "/.well-known/openid-configuration"
        with _oidc_urlopen(url) as r:
            _oidc_doc.update(json.loads(r.read().decode()))
    return _oidc_doc

# ------------------------------------------------------------------- tags
def _id3_text(raw, encoding):
    try:
        if encoding == 3:
            return raw.decode("utf-8", "replace").strip("\x00 ")
        if encoding in (1, 2):
            return raw.decode("utf-16", "replace").strip("\x00 ")
        return raw.decode("latin-1", "replace").strip("\x00 ")
    except Exception:
        return ""

def parse_id3(path):
    """Minimal ID3v2 reader (title/artist/album/genre/year/track)."""
    tags = {}
    try:
        with open(path, "rb") as f:
            head = f.read(10)
            if len(head) < 10 or head[:3] != b"ID3":
                return tags
            major = head[3]
            size = ((head[6] & 0x7f) << 21 | (head[7] & 0x7f) << 14
                    | (head[8] & 0x7f) << 7 | (head[9] & 0x7f))
            body = f.read(min(size, 2_000_000))
        frames = {b"TIT2": "title", b"TPE1": "artist", b"TPE2": "album_artist",
                  b"TALB": "album", b"TCON": "genre", b"TYER": "year",
                  b"TDRC": "year", b"TRCK": "track_no"}
        pos = 0
        while pos + 10 <= len(body):
            fid = body[pos:pos + 4]
            if fid.strip(b"\x00") == b"":
                break
            if major >= 4:
                fsize = ((body[pos+4] & 0x7f) << 21 | (body[pos+5] & 0x7f) << 14
                         | (body[pos+6] & 0x7f) << 7 | (body[pos+7] & 0x7f))
            else:
                fsize = struct.unpack(">I", body[pos+4:pos+8])[0]
            payload = body[pos+10:pos+10+fsize]
            if fid in frames and payload:
                tags[frames[fid]] = _id3_text(payload[1:], payload[0])
            pos += 10 + fsize
    except Exception:
        pass
    return tags

def parse_flac(path):
    """Minimal FLAC Vorbis-comment + streaminfo reader."""
    tags = {}
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"fLaC":
                return tags
            while True:
                hdr = f.read(4)
                if len(hdr) < 4:
                    break
                last = hdr[0] & 0x80
                btype = hdr[0] & 0x7f
                blen = int.from_bytes(hdr[1:4], "big")
                block = f.read(blen)
                if btype == 0 and len(block) >= 18:      # STREAMINFO
                    sr = int.from_bytes(block[10:13], "big") >> 4
                    total = int.from_bytes(block[13:18], "big") & ((1 << 36) - 1)
                    if sr:
                        tags["sample_rate"] = sr
                        if total:
                            tags["duration"] = total / sr
                elif btype == 4:                          # VORBIS_COMMENT
                    p = 4 + struct.unpack("<I", block[:4])[0]
                    count = struct.unpack("<I", block[p:p+4])[0]; p += 4
                    for _ in range(count):
                        ln = struct.unpack("<I", block[p:p+4])[0]; p += 4
                        item = block[p:p+ln].decode("utf-8", "replace"); p += ln
                        if "=" in item:
                            k, v = item.split("=", 1)
                            tags[k.strip().lower()] = v.strip()
                if last:
                    break
    except Exception:
        pass
    out = {}
    for src, dst in (("title", "title"), ("artist", "artist"),
                     ("albumartist", "album_artist"), ("album", "album"),
                     ("genre", "genre"), ("date", "year"),
                     ("tracknumber", "track_no")):
        if tags.get(src):
            out[dst] = tags[src]
    for k in ("sample_rate", "duration"):
        if tags.get(k):
            out[k] = tags[k]
    return out

def read_tags(path):
    """Embedded tags offline: mutagen if installed, else built-in parsers,
    else folder/filename. Never touches the network."""
    tags = {}
    try:
        import mutagen  # optional upstream library, credited in README
        mf = mutagen.File(path, easy=True)
        if mf is not None:
            for key in ("title", "artist", "album", "genre", "date", "tracknumber"):
                val = mf.get(key)
                if val:
                    tags[{"date": "year", "tracknumber": "track_no"}.get(key, key)] = str(val[0])
            if mf.info is not None:
                tags["duration"] = float(getattr(mf.info, "length", 0) or 0)
                tags["sample_rate"] = int(getattr(mf.info, "sample_rate", 0) or 0)
    except Exception:
        pass
    if not tags.get("title"):
        ext = os.path.splitext(path)[1].lower()
        builtin = parse_id3(path) if ext == ".mp3" else \
            parse_flac(path) if ext == ".flac" else {}
        for k, v in builtin.items():
            tags.setdefault(k, v)
    if not tags.get("duration"):
        tags["duration"] = probe_duration(path)
    # Folder / filename fallback: Artist/Album/01 - Title.ext, Artist - Title.ext
    folder = os.path.basename(os.path.dirname(path))
    parent = os.path.basename(os.path.dirname(os.path.dirname(path)))
    stem = os.path.splitext(os.path.basename(path))[0]
    m = re.match(r"^\s*(\d{1,3})\s*[-._ ]\s*(.+)$", stem)
    if m:
        tags.setdefault("track_no", m.group(1))
        stem = m.group(2)
    if " - " in stem and not tags.get("artist"):
        artist, title = stem.split(" - ", 1)
        tags.setdefault("artist", artist.strip())
        stem = title.strip()
    tags.setdefault("title", stem)
    if folder and folder not in (".", "/"):
        tags.setdefault("album", folder)
    if parent and parent not in (".", "/") and not tags.get("artist"):
        tags["artist"] = parent
    if tags.get("album_artist") and not tags.get("artist"):
        tags["artist"] = tags["album_artist"]
    year = re.search(r"(19|20)\d{2}", str(tags.get("year", "")))
    tags["year"] = int(year.group(0)) if year else 0
    tno = re.search(r"\d+", str(tags.get("track_no", "")))
    tags["track_no"] = int(tno.group(0)) if tno else 0
    tags["duration"] = float(tags.get("duration") or 0)
    tags["sample_rate"] = int(tags.get("sample_rate") or 0)
    for k in ("title", "artist", "album", "genre"):
        tags[k] = str(tags.get(k) or "").strip()
    return tags

def ffmpeg_path():
    return shutil.which("ffmpeg")

def probe_duration(path):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0.0
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path], capture_output=True, text=True, timeout=15)
        return float(out.stdout.strip() or 0)
    except Exception:
        return 0.0

def needs_transcode(track):
    """Speaker-friendly caps: hi-res above 48 kHz or lossless WAV gets
    converted on demand when FFmpeg is present."""
    return (track.get("sample_rate") or 0) > 48000 or \
        (track.get("format") or "") in (".wav", ".aac")

# --------------------------------------------------------------- libraries
_scans = {}
_scans_lock = threading.Lock()

def start_scan(library_id):
    scan_id = secrets.token_hex(6)
    state = {"id": scan_id, "library_id": library_id, "status": "running",
             "found": 0, "added": 0, "updated": 0, "removed": 0,
             "errors": [], "done": False}
    with _scans_lock:
        _scans[scan_id] = state
    threading.Thread(target=_run_scan, args=(library_id, state), daemon=True).start()
    return scan_id

def _run_scan(library_id, state):
    """Incremental scan: only new/changed files are re-read; vanished files
    are removed from the library (files themselves are never touched).
    Read-only always — tags/artwork are never written into source folders."""
    try:
        with db() as c:
            lib = c.execute("SELECT * FROM libraries WHERE id=?",
                            (library_id,)).fetchone()
            existing = {r["path"]: dict(r) for r in c.execute(
                "SELECT path,size,mtime FROM tracks WHERE library_id=?",
                (library_id,))}
        if not lib:
            state.update(status="error", done=True)
            state["errors"].append({"file": "", "reason": "Library not found"})
            return
        root = lib["path"]
        if not os.path.isdir(root):
            state.update(status="error", done=True)
            state["errors"].append(
                {"file": root, "reason": "Folder is not reachable — is the "
                 "drive or network share mounted?"})
            return
        seen = set()
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in sorted(filenames):
                ext = os.path.splitext(name)[1].lower()
                if ext not in AUDIO_EXTS:
                    continue
                path = os.path.join(dirpath, name)
                seen.add(path)
                state["found"] += 1
                try:
                    st = os.stat(path)
                    old = existing.get(path)
                    if old and old["size"] == st.st_size and \
                            old["mtime"] == int(st.st_mtime):
                        continue                      # unchanged: skip re-read
                    tags = read_tags(path)
                    with _db_lock, db() as c:
                        c.execute(
                            "INSERT INTO tracks(library_id,path,title,artist,album,"
                            "genre,year,track_no,duration,format,size,mtime,sample_rate)"
                            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)"
                            " ON CONFLICT(path) DO UPDATE SET library_id=?,title=?,"
                            "artist=?,album=?,genre=?,year=?,track_no=?,duration=?,"
                            "format=?,size=?,mtime=?,sample_rate=?",
                            (library_id, path, tags["title"], tags["artist"],
                             tags["album"], tags["genre"], tags["year"],
                             tags["track_no"], tags["duration"], ext,
                             st.st_size, int(st.st_mtime), tags["sample_rate"],
                             library_id, tags["title"], tags["artist"],
                             tags["album"], tags["genre"], tags["year"],
                             tags["track_no"], tags["duration"], ext,
                             st.st_size, int(st.st_mtime), tags["sample_rate"]))
                    state["updated" if old else "added"] += 1
                except Exception as exc:
                    state["errors"].append({"file": path, "reason": str(exc)})
        gone = [p for p in existing if p not in seen]
        if gone:
            with _db_lock, db() as c:
                c.executemany("DELETE FROM tracks WHERE path=?",
                              [(p,) for p in gone])
            state["removed"] = len(gone)
        with _db_lock, db() as c:
            c.execute("UPDATE libraries SET last_scan=? WHERE id=?",
                      (int(time.time()), library_id))
        state["status"] = "complete"
    except Exception as exc:
        state["status"] = "error"
        state["errors"].append({"file": "", "reason": str(exc)})
    state["done"] = True

def track_dict(row):
    d = dict(row)
    d.pop("path", None)
    return d

def get_track(track_id):
    with db() as c:
        row = c.execute("SELECT * FROM tracks WHERE id=?", (track_id,)).fetchone()
    return dict(row) if row else None

# --------------------------------------------------------- signed streams
def sign_stream(track_id, transcode=False, ttl=STREAM_TTL):
    exp = int(time.time()) + ttl
    msg = "%s.%s.%s" % (track_id, exp, 1 if transcode else 0)
    sig = hmac.new(setting("stream_secret").encode(), msg.encode(),
                   hashlib.sha256).hexdigest()
    return exp, sig

def stream_url(base, track_id, transcode=False):
    exp, sig = sign_stream(track_id, transcode)
    return "%s/stream/%s?exp=%s&sig=%s%s" % (
        base.rstrip("/"), track_id, exp, sig, "&t=1" if transcode else "")

def verify_stream(track_id, exp, sig, transcode):
    try:
        if int(exp) < time.time():
            return False
    except Exception:
        return False
    msg = "%s.%s.%s" % (track_id, exp, 1 if transcode else 0)
    want = hmac.new(setting("stream_secret").encode(), msg.encode(),
                    hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig or "")

def local_ip_toward(host):
    """Our LAN address as seen from a speaker — for stream URLs speakers
    fetch themselves. IP/host auto-repair: computed fresh every cast."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((host, 9))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

# --------------------------------------------------------------- playlists
def playlist_tracks(playlist_id):
    with db() as c:
        rows = c.execute(
            "SELECT t.* FROM playlist_tracks pt JOIN tracks t ON t.id=pt.track_id"
            " WHERE pt.playlist_id=? ORDER BY pt.position", (playlist_id,)).fetchall()
    return [track_dict(r) for r in rows]

def export_m3u(playlist_id):
    lines = ["#EXTM3U"]
    with db() as c:
        rows = c.execute(
            "SELECT t.* FROM playlist_tracks pt JOIN tracks t ON t.id=pt.track_id"
            " WHERE pt.playlist_id=? ORDER BY pt.position", (playlist_id,)).fetchall()
    for r in rows:
        label = ("%s - %s" % (r["artist"], r["title"])).strip(" -")
        lines.append("#EXTINF:%d,%s" % (int(r["duration"] or -1), label))
        lines.append(r["path"])
    return "\n".join(lines) + "\n"

def import_m3u(user_id, name, content):
    """Match m3u entries to library tracks by full path, then by filename."""
    with db() as c:
        by_path = {r["path"]: r["id"] for r in c.execute("SELECT id,path FROM tracks")}
        by_name = {}
        for r in c.execute("SELECT id,path FROM tracks"):
            by_name.setdefault(os.path.basename(r["path"]).lower(), r["id"])
    matched, unmatched = [], 0
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        tid = by_path.get(line) or by_name.get(
            os.path.basename(line.replace("\\", "/")).lower())
        if tid:
            matched.append(tid)
        else:
            unmatched += 1
    with _db_lock, db() as c:
        cur = c.execute("INSERT INTO playlists(user_id,name,created_at) VALUES(?,?,?)",
                        (user_id, name or "Imported playlist", int(time.time())))
        pid = cur.lastrowid
        c.executemany("INSERT INTO playlist_tracks VALUES(?,?,?)",
                      [(pid, i, t) for i, t in enumerate(matched)])
    return pid, len(matched), unmatched

# ---------------------------------------------------------------- KirraCast
# SSDP discovery + UPnP AVTransport/RenderingControl. Local network only,
# no vendor app, no account, no cloud.
NS = {"u": "urn:schemas-upnp-org:device-1-0"}
AVT = "urn:schemas-upnp-org:service:AVTransport:1"
RCS = "urn:schemas-upnp-org:service:RenderingControl:1"

def _xml_text(el, tag):
    child = el.find("u:" + tag, NS)
    return (child.text or "").strip() if child is not None and child.text else ""

def parse_device_description(xml_bytes, base_url):
    """Walk nested devices — the known trap that makes naive controllers
    miss speakers whose renderer is a sub-device."""
    root = ET.fromstring(xml_bytes)
    found = []
    for device in root.iter("{%s}device" % NS["u"]):
        services = {}
        svc_list = device.find("u:serviceList", NS)
        if svc_list is not None:
            for svc in svc_list.findall("u:service", NS):
                stype = _xml_text(svc, "serviceType")
                control = _xml_text(svc, "controlURL")
                if stype and control:
                    services[stype] = urllib.parse.urljoin(base_url, control)
        avt = next((u for t, u in services.items() if t.startswith(AVT)), "")
        rcs = next((u for t, u in services.items() if t.startswith(RCS)), "")
        if avt:
            found.append({
                "id": _xml_text(device, "UDN") or base_url,
                "name": _xml_text(device, "friendlyName") or "Speaker",
                "model": _xml_text(device, "modelName"),
                "description_url": base_url,
                "avtransport_url": avt,
                "rendering_url": rcs,
            })
    return found

def fetch_description(url, timeout=5):
    req = urllib.request.Request(url, headers={"User-Agent": "KirraCast/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse_device_description(r.read(), url)

def remember_device(dev, manual=False):
    with _db_lock, db() as c:
        c.execute(
            "INSERT INTO devices(id,name,model,description_url,avtransport_url,"
            "rendering_url,last_seen,manual) VALUES(?,?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET name=?,model=?,description_url=?,"
            "avtransport_url=?,rendering_url=?,last_seen=?,"
            "manual=MAX(manual,?)",
            (dev["id"], dev["name"], dev.get("model", ""), dev["description_url"],
             dev["avtransport_url"], dev.get("rendering_url", ""),
             int(time.time()), 1 if manual else 0,
             dev["name"], dev.get("model", ""), dev["description_url"],
             dev["avtransport_url"], dev.get("rendering_url", ""),
             int(time.time()), 1 if manual else 0))

def ssdp_discover(timeout=3.0):
    """M-SEARCH for media renderers; returns list of device dicts."""
    targets = ["urn:schemas-upnp-org:device:MediaRenderer:1", "ssdp:all"]
    locations = set()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.settimeout(0.5)
    try:
        for st in targets:
            msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
                   "MAN: \"ssdp:discover\"\r\nMX: 2\r\nST: %s\r\n\r\n" % st)
            try:
                sock.sendto(msg.encode(), ("239.255.255.250", 1900))
            except OSError:
                pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data, _ = sock.recvfrom(8192)
            except socket.timeout:
                continue
            except OSError:
                break
            for line in data.decode("utf-8", "replace").splitlines():
                if line.lower().startswith("location:"):
                    locations.add(line.split(":", 1)[1].strip())
    finally:
        sock.close()
    devices = []
    def _fetch(loc):
        try:
            return fetch_description(loc, timeout=2)
        except Exception:
            return []
    if locations:
        with ThreadPoolExecutor(max_workers=min(16, len(locations))) as ex:
            for found in ex.map(_fetch, sorted(locations)):
                devices.extend(found)
    return devices

def soap_call(control_url, service_type, action, args, timeout=6):
    inner = "".join("<%s>%s</%s>" % (k, _xml_escape(str(v)), k)
                    for k, v in args.items())
    body = ('<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"'
            ' s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">'
            '<s:Body><u:%s xmlns:u="%s">%s</u:%s></s:Body></s:Envelope>'
            % (action, service_type, inner, action))
    req = urllib.request.Request(control_url, data=body.encode(), headers={
        "Content-Type": 'text/xml; charset="utf-8"',
        "SOAPACTION": '"%s#%s"' % (service_type, action),
        "User-Agent": "KirraCast/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def _xml_escape(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))

def _soap_values(xml_bytes):
    values = {}
    try:
        root = ET.fromstring(xml_bytes)
        for el in root.iter():
            tag = el.tag.rsplit("}", 1)[-1]
            if el.text and el.text.strip() and len(list(el)) == 0:
                values[tag] = el.text.strip()
    except Exception:
        pass
    return values

def _hms_to_seconds(text):
    try:
        parts = [float(p) for p in str(text).split(":")]
        while len(parts) < 3:
            parts.insert(0, 0)
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    except Exception:
        return 0.0

def _seconds_to_hms(seconds):
    seconds = max(0, int(seconds))
    return "%d:%02d:%02d" % (seconds // 3600, (seconds % 3600) // 60, seconds % 60)

def didl_metadata(track, uri, mime):
    title = _xml_escape(track.get("title") or "Track")
    artist = _xml_escape(track.get("artist") or "")
    album = _xml_escape(track.get("album") or "")
    dur = _seconds_to_hms(track.get("duration") or 0)
    return ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/"'
            ' xmlns:dc="http://purl.org/dc/elements/1.1/"'
            ' xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
            '<item id="kirra-%s" parentID="0" restricted="1">'
            '<dc:title>%s</dc:title><dc:creator>%s</dc:creator>'
            '<upnp:artist>%s</upnp:artist><upnp:album>%s</upnp:album>'
            '<upnp:class>object.item.audioItem.musicTrack</upnp:class>'
            '<res protocolInfo="http-get:*:%s:*" duration="%s">%s</res>'
            '</item></DIDL-Lite>'
            % (track.get("id", 0), title, artist, artist, album, mime, dur,
               _xml_escape(uri)))

# Room runtime state: queues + ownership. Ownership rule (Ashi's check):
# if the track changes externally we mark "controlled elsewhere" and stop
# fighting — never re-assert our queue unprompted; offer Take over.
_rooms = {}
_rooms_lock = threading.Lock()

def room_state(device_id):
    with _rooms_lock:
        return _rooms.setdefault(device_id, {
            "queue": [], "index": -1, "expected_uri": "", "owner": None,
            "controlled_elsewhere": False, "last_poll": 0, "cache": None})

def known_devices():
    with db() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM devices ORDER BY name")]

def get_device(device_id):
    with db() as c:
        row = c.execute("SELECT * FROM devices WHERE id=?", (device_id,)).fetchone()
    return dict(row) if row else None

def is_sonos(dev):
    return ("RINCON" in (dev.get("id") or "") or
            "sonos" in (dev.get("model") or "").lower() or
            ":1400" in (dev.get("description_url") or ""))

def sonos_uuid(dev):
    return (dev.get("id") or "").replace("uuid:", "")

def kirra_rooms():
    with db() as c:
        rooms = [dict(r) for r in c.execute(
            "SELECT * FROM kirra_rooms ORDER BY name")]
        for room in rooms:
            room["members"] = [r[0] for r in c.execute(
                "SELECT device_id FROM kirra_room_members WHERE room_id=?",
                (room["id"],))]
    return rooms

def group_join(coordinator, member):
    """Join a Sonos speaker to the coordinator's group (x-rincon)."""
    soap_call(member["avtransport_url"], AVT, "SetAVTransportURI", {
        "InstanceID": 0,
        "CurrentURI": "x-rincon:" + sonos_uuid(coordinator),
        "CurrentURIMetaData": ""})
    room_state(member["id"])["cache"] = None

def group_leave(member):
    soap_call(member["avtransport_url"], AVT, "BecomeStandaloneGroup",
              {"InstanceID": 0})
    room_state(member["id"])["cache"] = None

def rename_speaker(dev, name):
    """Rename on the speaker itself when it supports it (Sonos
    DeviceProperties/SetZoneAttributes); always rename locally.
    Returns True if the speaker accepted the new name."""
    accepted = False
    if is_sonos(dev):
        base = urllib.parse.urljoin(dev["description_url"], "/")
        try:
            soap_call(base + "DeviceProperties/Control",
                      "urn:schemas-upnp-org:service:DeviceProperties:1",
                      "SetZoneAttributes",
                      {"DesiredZoneName": name, "DesiredIcon": "",
                       "DesiredConfiguration": ""})
            accepted = True
        except Exception:
            pass
    with _db_lock, db() as c:
        c.execute("UPDATE devices SET name=? WHERE id=?", (name, dev["id"]))
    room_state(dev["id"])["cache"] = None
    return accepted

def poll_room(dev, timeout=2):
    """Live state from the speaker; detects external control.
    Cached 2s online / 15s offline. Short SOAP timeout: one stale or
    unreachable speaker must never hang the rooms page (hub12 stuck
    "loading rooms" — sequential 6s polls x several devices exceeded
    the browser timeout)."""
    st = room_state(dev["id"])
    now = time.time()
    ttl = 2 if (st["cache"] or {}).get("online") else 15
    if st["cache"] and now - st["last_poll"] < ttl:
        return st["cache"]
    info = {"id": dev["id"], "name": dev["name"], "model": dev.get("model", ""),
            "online": False, "last_seen": dev.get("last_seen", 0),
            "state": "offline", "volume": None, "muted": False,
            "now_playing": None, "position": 0, "duration": 0,
            "controlled_elsewhere": st["controlled_elsewhere"],
            "is_sonos": is_sonos(dev)}
    try:
        transport = _soap_values(soap_call(
            dev["avtransport_url"], AVT, "GetTransportInfo", {"InstanceID": 0}, timeout=timeout))
        position = _soap_values(soap_call(
            dev["avtransport_url"], AVT, "GetPositionInfo", {"InstanceID": 0}, timeout=timeout))
        info["online"] = True
        info["last_seen"] = int(now)
        info["state"] = {"PLAYING": "playing", "PAUSED_PLAYBACK": "paused",
                         "STOPPED": "stopped", "TRANSITIONING": "loading"
                         }.get(transport.get("CurrentTransportState", ""), "stopped")
        uri = position.get("TrackURI", "")
        info["position"] = _hms_to_seconds(position.get("RelTime", "0:00:00"))
        info["duration"] = _hms_to_seconds(position.get("TrackDuration", "0:00:00"))
        meta_title = ""
        meta = position.get("TrackMetaData", "")
        m = re.search(r"<dc:title>([^<]+)</dc:title>", meta or "")
        if m:
            meta_title = m.group(1)
        if uri:
            info["now_playing"] = {"title": meta_title, "artist": "", "uri": uri}
        # Queue ownership: someone else changed what is playing.
        if st["owner"] and st["expected_uri"] and uri and \
                uri != st["expected_uri"] and info["state"] in ("playing", "paused"):
            st["controlled_elsewhere"] = True
        info["controlled_elsewhere"] = st["controlled_elsewhere"]
        if dev.get("rendering_url"):
            try:
                vol = _soap_values(soap_call(
                    dev["rendering_url"], RCS, "GetVolume",
                    {"InstanceID": 0, "Channel": "Master"}, timeout=timeout))
                info["volume"] = int(float(vol.get("CurrentVolume", 0)))
                mute = _soap_values(soap_call(
                    dev["rendering_url"], RCS, "GetMute",
                    {"InstanceID": 0, "Channel": "Master"}, timeout=timeout))
                info["muted"] = mute.get("CurrentMute", "0") in ("1", "true")
            except Exception:
                pass
        with _db_lock, db() as c:
            c.execute("UPDATE devices SET last_seen=? WHERE id=?",
                      (int(now), dev["id"]))
    except Exception:
        pass
    st["cache"] = info
    st["last_poll"] = now
    return info

def poll_rooms(devices):
    """Poll every known speaker in parallel (order preserved), so the
    rooms list answers in ~one short timeout, not one per device."""
    devices = list(devices)
    if not devices:
        return []
    with ThreadPoolExecutor(max_workers=min(16, len(devices))) as ex:
        return list(ex.map(poll_room, devices))

def cast_play(dev, track, base_url, user_id):
    """Point the speaker at a signed stream URL and press play."""
    transcode = needs_transcode(track) and bool(ffmpeg_path())
    uri = stream_url(base_url, track["id"], transcode)
    mime = "audio/mpeg" if transcode else MIME.get(track.get("format"), "audio/mpeg")
    soap_call(dev["avtransport_url"], AVT, "SetAVTransportURI", {
        "InstanceID": 0, "CurrentURI": uri,
        "CurrentURIMetaData": didl_metadata(track, uri, mime)})
    soap_call(dev["avtransport_url"], AVT, "Play",
              {"InstanceID": 0, "Speed": 1})
    st = room_state(dev["id"])
    st["expected_uri"] = uri
    st["owner"] = user_id
    st["controlled_elsewhere"] = False
    st["cache"] = None
    # Progress recorded against the user who sent it.
    with _db_lock, db() as c:
        c.execute("INSERT INTO progress VALUES(?,?,?,?,?)"
                  " ON CONFLICT(user_id,track_id) DO UPDATE SET played_at=?",
                  (user_id, track["id"], 0, track.get("duration") or 0,
                   int(time.time()), int(time.time())))
    return uri

NO_SPEAKERS_DIAGNOSTICS = [
    "Speakers and this server must be on the same home network. "
    "Guest Wi-Fi usually blocks speakers on purpose.",
    "If your network is split into sections (VLANs), speakers in another "
    "section cannot be found automatically — add the speaker by its "
    "address below, or ask whoever set up the network about a discovery "
    "repeater (mDNS/SSDP reflector).",
    "Running in Docker? The container needs host networking so it can hear "
    "speakers announcing themselves. The included docker-compose file "
    "already sets this up.",
    "Check the speaker is powered on and finished starting up, then tap "
    "Discover again.",
    "Some routers have 'AP isolation' or 'client isolation' switched on — "
    "that stops devices seeing each other and needs turning off for the "
    "network your speakers use.",
]

# -------------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "KirraPlaySuite/" + VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if os.environ.get("KIRRAPLAY_DEBUG"):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    # helpers -------------------------------------------------------------
    def send_json(self, obj, status=200, extra_headers=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, status, message):
        self.send_json({"error": message}, status)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 5_000_000:
            return {}
        raw = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw.decode() or "{}")
        except Exception:
            return {}

    def cookie_token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            part = part.strip()
            if part.startswith("kirra_session="):
                return part.split("=", 1)[1]
        return ""

    def current_user(self):
        return session_user(self.cookie_token())

    def require_user(self):
        user = self.current_user()
        if not user:
            self.send_error_json(401, "Please sign in")
        return user

    def require_admin(self):
        user = self.require_user()
        if user and not user["is_admin"]:
            self.send_error_json(403, "Only an admin can do that")
            return None
        return user

    def login_cookie(self, user_id):
        token = new_session(user_id)
        return {"Set-Cookie": "kirra_session=%s; Path=/; HttpOnly; "
                "SameSite=Lax; Max-Age=%d" % (token, SESSION_DAYS * 86400)}

    def public_base(self, toward_host=None):
        configured = os.environ.get("KIRRAPLAY_PUBLIC_URL", "")
        if configured:
            return configured.rstrip("/")
        port = self.server.server_address[1]
        if toward_host:
            return "http://%s:%s" % (local_ip_toward(toward_host), port)
        host = self.headers.get("Host") or ("127.0.0.1:%s" % port)
        return "http://" + host

    # routing -------------------------------------------------------------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path, qs = parsed.path, urllib.parse.parse_qs(parsed.query)
        try:
            if path.startswith("/stream/"):
                return self.handle_stream(path, qs)
            if path == "/auth/oidc/login":
                return self.oidc_login()
            if path == "/auth/oidc/callback":
                return self.oidc_callback(qs)
            if path.startswith("/api/"):
                return self.api_get(path, qs)
            return self.serve_static(path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self._safe_error(exc)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        try:
            if parsed.path.startswith("/api/"):
                return self.api_post(parsed.path, self.read_json())
            self.send_error_json(404, "Not found")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            self._safe_error(exc)

    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        try:
            if parsed.path.startswith("/api/"):
                return self.api_put(parsed.path, self.read_json())
            self.send_error_json(404, "Not found")
        except Exception as exc:
            self._safe_error(exc)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        try:
            if parsed.path.startswith("/api/"):
                return self.api_delete(parsed.path)
            self.send_error_json(404, "Not found")
        except Exception as exc:
            self._safe_error(exc)

    def _safe_error(self, exc):
        try:
            self.send_error_json(500, "Something went wrong: %s" % exc)
        except Exception:
            pass

    # static / PWA --------------------------------------------------------
    def serve_static(self, path):
        if path in ("/", ""):
            path = "/index.html"
        rel = urllib.parse.unquote(path).lstrip("/")
        full = os.path.normpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(os.path.normpath(STATIC_DIR)) or \
                not os.path.isfile(full):
            # SPA fallback for app routes
            full = os.path.join(STATIC_DIR, "index.html")
            if not os.path.isfile(full):
                return self.send_error_json(404, "Not found")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if full.endswith(".webmanifest"):
            ctype = "application/manifest+json"
        elif full.endswith(".js"):
            ctype = "text/javascript"
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    # streaming -----------------------------------------------------------
    def handle_stream(self, path, qs):
        try:
            track_id = int(path.rsplit("/", 1)[1])
        except ValueError:
            return self.send_error_json(404, "Not found")
        transcode = qs.get("t", ["0"])[0] == "1"
        if not verify_stream(track_id, qs.get("exp", [""])[0],
                             qs.get("sig", [""])[0], transcode):
            return self.send_error_json(403, "This play link has expired — "
                                        "press play again to get a fresh one")
        track = get_track(track_id)
        if not track or not os.path.isfile(track["path"]):
            return self.send_error_json(404, "That file is no longer there")
        if transcode and ffmpeg_path():
            return self.stream_transcoded(track)
        return self.stream_file(track)

    def stream_file(self, track):
        size = os.path.getsize(track["path"])
        start, end = 0, size - 1
        range_header = self.headers.get("Range") or ""
        m = re.match(r"bytes=(\d*)-(\d*)", range_header)
        partial = False
        if m and (m.group(1) or m.group(2)):
            partial = True
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type",
                         MIME.get(track["format"], "application/octet-stream"))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if partial:
            self.send_header("Content-Range",
                             "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        with open(track["path"], "rb") as f:
            f.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def stream_transcoded(self, track):
        """Convert on the fly to a speaker-friendly MP3 (FFmpeg, upstream
        credited). No range support on converted streams — stated in Help."""
        cmd = [ffmpeg_path(), "-v", "error", "-i", track["path"],
               "-vn", "-ac", "2", "-ar", "48000", "-codec:a", "libmp3lame",
               "-b:a", "320k", "-f", "mp3", "pipe:1"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            while True:
                chunk = proc.stdout.read(65536)
                if not chunk:
                    break
                self.wfile.write(b"%X\r\n%s\r\n" % (len(chunk), chunk))
            self.wfile.write(b"0\r\n\r\n")
        finally:
            try:
                proc.kill()
            except Exception:
                pass

    # OIDC ----------------------------------------------------------------
    def oidc_login(self):
        if not oidc_enabled():
            return self.send_error_json(404, "KirraNAS SSO is not configured")
        try:
            doc = oidc_discovery()
        except Exception as exc:
            return self.send_error_json(502, "Could not reach the KirraNAS "
                                        "sign-in service: %s" % exc)
        state = secrets.token_urlsafe(16)
        redirect = OIDC["REDIRECT_URI"] or (self.public_base() +
                                            "/auth/oidc/callback")
        params = urllib.parse.urlencode({
            "response_type": "code", "client_id": OIDC["CLIENT_ID"],
            "redirect_uri": redirect, "scope": "openid profile",
            "state": state})
        self.send_response(302)
        self.send_header("Location", doc["authorization_endpoint"] + "?" + params)
        self.send_header("Set-Cookie", "kirra_oidc_state=%s; Path=/; HttpOnly; "
                         "SameSite=Lax; Max-Age=600" % state)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def oidc_callback(self, qs):
        if not oidc_enabled():
            return self.send_error_json(404, "KirraNAS SSO is not configured")
        code = qs.get("code", [""])[0]
        if not code:
            return self.send_error_json(400, "Sign-in was cancelled or failed")
        try:
            doc = oidc_discovery()
            redirect = OIDC["REDIRECT_URI"] or (self.public_base() +
                                                "/auth/oidc/callback")
            data = urllib.parse.urlencode({
                "grant_type": "authorization_code", "code": code,
                "redirect_uri": redirect, "client_id": OIDC["CLIENT_ID"],
                "client_secret": OIDC["CLIENT_SECRET"]}).encode()
            req = urllib.request.Request(doc["token_endpoint"], data=data)
            with _oidc_urlopen(req) as r:
                tokens = json.loads(r.read().decode())
            req = urllib.request.Request(
                doc["userinfo_endpoint"],
                headers={"Authorization": "Bearer " + tokens["access_token"]})
            with _oidc_urlopen(req) as r:
                claims = json.loads(r.read().decode())
        except Exception as exc:
            return self.send_error_json(502, "KirraNAS sign-in failed: %s" % exc)
        username = claims.get("preferred_username") or claims.get("name") or \
            claims.get("sub", "")
        subject = claims.get("sub", "")
        is_admin = bool(claims.get("admin") or claims.get("is_admin") or
                        "admin" in (claims.get("groups") or []))
        with db() as c:
            row = c.execute("SELECT * FROM users WHERE oidc_subject=? AND"
                            " oidc_subject<>''", (subject,)).fetchone()
            if not row:
                row = c.execute("SELECT * FROM users WHERE username=?",
                                (username,)).fetchone()
        if row:
            user_id = row["id"]
            with _db_lock, db() as c:
                c.execute("UPDATE users SET oidc_subject=?, is_admin=MAX(is_admin,?)"
                          " WHERE id=?", (subject, 1 if is_admin else 0, user_id))
        else:
            user_id = create_user(username, "", is_admin=is_admin,
                                  oidc_subject=subject)
        audit(username, "oidc_login")
        headers = self.login_cookie(user_id)
        self.send_response(302)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", headers["Set-Cookie"])
        self.send_header("Content-Length", "0")
        self.end_headers()

    # API: GET ------------------------------------------------------------
    def api_get(self, path, qs):
        if path == "/api/status":
            user = self.current_user()
            return self.send_json({
                "app": APP_NAME, "version": VERSION,
                "needs_setup": user_count() == 0,
                "user": ({"username": user["username"],
                          "is_admin": bool(user["is_admin"])} if user else None),
                "ffmpeg": bool(ffmpeg_path()),
                "oidc_enabled": oidc_enabled(),
                "online_metadata": False})
        user = self.require_user()
        if not user:
            return
        if path == "/api/me":
            return self.send_json({"username": user["username"],
                                   "is_admin": bool(user["is_admin"])})
        if path == "/api/browse":
            if not self.require_admin():
                return
            return self.api_browse(qs.get("path", [""])[0])
        if path == "/api/libraries":
            with db() as c:
                rows = c.execute(
                    "SELECT l.*, COUNT(t.id) track_count FROM libraries l"
                    " LEFT JOIN tracks t ON t.library_id=l.id"
                    " GROUP BY l.id ORDER BY l.name").fetchall()
            return self.send_json([dict(r) for r in rows])
        m = re.match(r"^/api/scans/([\w-]+)$", path)
        if m:
            with _scans_lock:
                state = _scans.get(m.group(1))
            if not state:
                return self.send_error_json(404, "Scan not found")
            return self.send_json(state)
        if path == "/api/tracks":
            return self.api_tracks(qs)
        if path == "/api/facets":
            with db() as c:
                facets = {}
                for key, col in (("artists", "artist"), ("albums", "album"),
                                 ("genres", "genre"), ("years", "year")):
                    facets[key] = [r[0] for r in c.execute(
                        "SELECT DISTINCT %s FROM tracks WHERE %s<>'' AND %s<>0"
                        " ORDER BY %s" % (col, col, col, col))]
            return self.send_json(facets)
        m = re.match(r"^/api/tracks/(\d+)/stream-url$", path)
        if m:
            track = get_track(int(m.group(1)))
            if not track:
                return self.send_error_json(404, "Track not found")
            transcode = qs.get("transcode", ["0"])[0] == "1"
            exp, _ = sign_stream(track["id"], transcode)
            return self.send_json({
                "url": stream_url(self.public_base(), track["id"], transcode),
                "expires": exp,
                "transcoded": bool(transcode and ffmpeg_path()),
                "needs_transcode": needs_transcode(track),
                "ffmpeg": bool(ffmpeg_path())})
        if path == "/api/playlists":
            with db() as c:
                rows = c.execute(
                    "SELECT p.id,p.name,COUNT(pt.track_id) track_count"
                    " FROM playlists p LEFT JOIN playlist_tracks pt"
                    " ON pt.playlist_id=p.id WHERE p.user_id=?"
                    " GROUP BY p.id ORDER BY p.name", (user["id"],)).fetchall()
            return self.send_json([dict(r) for r in rows])
        m = re.match(r"^/api/playlists/(\d+)/export\.m3u$", path)
        if m:
            pl = self.own_playlist(user, int(m.group(1)))
            if not pl:
                return
            body = export_m3u(pl["id"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "audio/x-mpegurl")
            self.send_header("Content-Disposition",
                             'attachment; filename="%s.m3u"' %
                             re.sub(r"[^\w -]", "", pl["name"]))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        m = re.match(r"^/api/playlists/(\d+)$", path)
        if m:
            pl = self.own_playlist(user, int(m.group(1)))
            if not pl:
                return
            return self.send_json({"id": pl["id"], "name": pl["name"],
                                   "tracks": playlist_tracks(pl["id"])})
        if path == "/api/recent":
            with db() as c:
                rows = c.execute(
                    "SELECT t.*, p.position, p.played_at FROM progress p"
                    " JOIN tracks t ON t.id=p.track_id WHERE p.user_id=?"
                    " ORDER BY p.played_at DESC LIMIT 50",
                    (user["id"],)).fetchall()
            return self.send_json([track_dict(r) | {
                "position": r["position"], "played_at": r["played_at"]}
                for r in rows])
        if path == "/api/cast/rooms":
            rooms = poll_rooms(known_devices())
            diagnostics = [] if any(r["online"] for r in rooms) \
                else NO_SPEAKERS_DIAGNOSTICS
            return self.send_json({"rooms": rooms, "diagnostics": diagnostics,
                                   "kirra_rooms": kirra_rooms()})
        m = re.match(r"^/api/cast/rooms/(.+)/queue$", path)
        if m:
            dev = get_device(urllib.parse.unquote(m.group(1)))
            if not dev:
                return self.send_error_json(404, "Room not found")
            st = room_state(dev["id"])
            tracks = []
            for tid in st["queue"]:
                t = get_track(tid)
                if t:
                    tracks.append({"id": t["id"], "title": t["title"],
                                   "artist": t["artist"]})
            return self.send_json({"tracks": tracks, "index": st["index"]})
        return self.send_error_json(404, "Not found")

    def own_playlist(self, user, playlist_id):
        with db() as c:
            row = c.execute("SELECT * FROM playlists WHERE id=? AND user_id=?",
                            (playlist_id, user["id"])).fetchone()
        if not row:
            self.send_error_json(404, "Playlist not found")
            return None
        return dict(row)

    def api_browse(self, path):
        roots = []
        home = os.path.expanduser("~")
        for name, p in (("Home folder", home), ("Music", os.path.join(home, "Music")),
                        ("Mounted drives & network shares", "/mnt"),
                        ("Removable media", "/media"), ("Whole computer", "/")):
            if os.path.isdir(p):
                roots.append({"name": name, "path": p})
        extra = os.environ.get("KIRRAPLAY_BROWSE_ROOTS", "")
        for p in extra.split(":"):
            if p and os.path.isdir(p):
                roots.append({"name": os.path.basename(p) or p, "path": p})
        if not path:
            return self.send_json({"path": "", "parent": None, "dirs": [],
                                   "roots": roots})
        path = os.path.normpath(path)
        if not os.path.isdir(path):
            return self.send_error_json(400, "That folder is not reachable")
        dirs = []
        try:
            for name in sorted(os.listdir(path), key=str.lower):
                full = os.path.join(path, name)
                if os.path.isdir(full) and not name.startswith("."):
                    dirs.append({"name": name, "path": full})
        except PermissionError:
            return self.send_error_json(403, "No permission to open that folder")
        parent = os.path.dirname(path) if path != "/" else None
        return self.send_json({"path": path, "parent": parent, "dirs": dirs,
                               "roots": roots})

    def api_tracks(self, qs):
        where, args = [], []
        q = qs.get("q", [""])[0].strip()
        if q:
            where.append("(title LIKE ? OR artist LIKE ? OR album LIKE ?)")
            args += ["%" + q + "%"] * 3
        for param, col in (("artist", "artist"), ("album", "album"),
                           ("genre", "genre")):
            val = qs.get(param, [""])[0]
            if val:
                where.append("%s=?" % col)
                args.append(val)
        year = qs.get("year", [""])[0]
        if year.isdigit():
            where.append("year=?")
            args.append(int(year))
        sort = qs.get("sort", ["artist"])[0]
        order = {"title": "title COLLATE NOCASE",
                 "artist": "artist COLLATE NOCASE, album COLLATE NOCASE, track_no, title",
                 "album": "album COLLATE NOCASE, track_no, title",
                 "year": "year DESC, artist COLLATE NOCASE, album COLLATE NOCASE",
                 "recent": "id DESC"}.get(sort, "artist COLLATE NOCASE")
        limit = min(int(qs.get("limit", ["200"])[0] or 200), 1000)
        offset = int(qs.get("offset", ["0"])[0] or 0)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        with db() as c:
            total = c.execute("SELECT COUNT(*) n FROM tracks" + clause,
                              args).fetchone()["n"]
            rows = c.execute("SELECT * FROM tracks" + clause +
                             " ORDER BY " + order + " LIMIT ? OFFSET ?",
                             args + [limit, offset]).fetchall()
        return self.send_json({"tracks": [track_dict(r) for r in rows],
                               "total": total})

    # API: POST -----------------------------------------------------------
    def api_post(self, path, body):
        if path == "/api/setup":
            if user_count() > 0:
                return self.send_error_json(409, "Setup is already done — "
                                            "please sign in")
            username = (body.get("username") or "").strip()
            password = body.get("password") or ""
            if len(username) < 2 or len(password) < 8:
                return self.send_error_json(
                    400, "Choose a username and a password of at least "
                         "8 characters")
            uid = create_user(username, password, is_admin=True)
            audit(username, "setup_admin_created")
            return self.send_json({"ok": True, "username": username},
                                  extra_headers=self.login_cookie(uid))
        if path == "/api/login":
            username = (body.get("username") or "").strip()
            password = body.get("password") or ""
            if login_locked(username):
                return self.send_error_json(
                    429, "Too many failed sign-ins — wait a few minutes "
                         "and try again")
            with db() as c:
                row = c.execute("SELECT * FROM users WHERE username=?",
                                (username,)).fetchone()
            if row and row["password_hash"] and \
                    check_password(password, row["password_hash"]):
                record_login(username, True)
                audit(username, "login")
                return self.send_json(
                    {"ok": True, "username": username,
                     "is_admin": bool(row["is_admin"])},
                    extra_headers=self.login_cookie(row["id"]))
            record_login(username, False)
            audit(username, "login_failed")
            return self.send_error_json(401, "Username or password is wrong")
        if path == "/api/logout":
            drop_session(self.cookie_token())
            return self.send_json({"ok": True}, extra_headers={
                "Set-Cookie": "kirra_session=; Path=/; HttpOnly; Max-Age=0"})
        user = self.require_user()
        if not user:
            return
        m = re.match(r"^/api/tracks/(\d+)/stream-url$", path)
        if m:
            track = get_track(int(m.group(1)))
            if not track:
                return self.send_error_json(404, "Track not found")
            transcode = bool(body.get("transcode"))
            exp, _ = sign_stream(track["id"], transcode)
            return self.send_json({
                "url": stream_url(self.public_base(), track["id"], transcode),
                "expires": exp,
                "transcoded": bool(transcode and ffmpeg_path()),
                "needs_transcode": needs_transcode(track),
                "ffmpeg": bool(ffmpeg_path())})
        if path == "/api/libraries":
            if not self.require_admin():
                return
            name = (body.get("name") or "").strip() or "Music"
            lib_path = os.path.normpath(body.get("path") or "")
            if not os.path.isdir(lib_path):
                return self.send_error_json(
                    400, "That folder is not reachable — pick it with the "
                         "folder browser")
            with _db_lock, db() as c:
                try:
                    cur = c.execute("INSERT INTO libraries(name,path) VALUES(?,?)",
                                    (name, lib_path))
                    lib_id = cur.lastrowid
                except sqlite3.IntegrityError:
                    return self.send_error_json(409, "That folder is already "
                                                "a library")
            audit(user["username"], "library_added", lib_path)
            return self.send_json({"id": lib_id, "name": name, "path": lib_path})
        m = re.match(r"^/api/libraries/(\d+)/scan$", path)
        if m:
            if not self.require_admin():
                return
            return self.send_json({"scan_id": start_scan(int(m.group(1)))})
        if path == "/api/playlists":
            name = (body.get("name") or "").strip()
            if not name:
                return self.send_error_json(400, "Give the playlist a name")
            with _db_lock, db() as c:
                cur = c.execute(
                    "INSERT INTO playlists(user_id,name,created_at) VALUES(?,?,?)",
                    (user["id"], name, int(time.time())))
            return self.send_json({"id": cur.lastrowid, "name": name})
        if path == "/api/playlists/import":
            pid, matched, unmatched = import_m3u(
                user["id"], (body.get("name") or "").strip(),
                body.get("content") or "")
            return self.send_json({"id": pid, "matched": matched,
                                   "unmatched": unmatched})
        if path == "/api/progress":
            track_id = body.get("track_id")
            if not get_track(track_id or 0):
                return self.send_error_json(404, "Track not found")
            with _db_lock, db() as c:
                c.execute(
                    "INSERT INTO progress VALUES(?,?,?,?,?)"
                    " ON CONFLICT(user_id,track_id) DO UPDATE SET position=?,"
                    "duration=?,played_at=?",
                    (user["id"], track_id, float(body.get("position") or 0),
                     float(body.get("duration") or 0), int(time.time()),
                     float(body.get("position") or 0),
                     float(body.get("duration") or 0), int(time.time())))
            return self.send_json({"ok": True})
        if path == "/api/cast/discover":
            found = ssdp_discover()
            for dev in found:
                remember_device(dev)
            audit(user["username"], "cast_discover", str(len(found)))
            return self.send_json({"found": len(found)})
        if path == "/api/cast/rooms/manual":
            return self.api_cast_manual(body)
        if path == "/api/cast/kirra-rooms":
            name = (body.get("name") or "").strip()
            if not name:
                return self.send_error_json(400, "Give the room a name")
            with _db_lock, db() as c:
                cur = c.execute(
                    "INSERT INTO kirra_rooms(name,created_at) VALUES(?,?)",
                    (name, int(time.time())))
                room_id = cur.lastrowid
            audit(user["username"], "kirra_room_create", name)
            return self.send_json({"ok": True, "id": room_id,
                                   "kirra_rooms": kirra_rooms()})
        m = re.match(r"^/api/cast/kirra-rooms/(\d+)/(members|play|ungroup|"
                     r"volume|delete|rename)$", path)
        if m:
            return self.api_kirra_room(user, int(m.group(1)), m.group(2), body)
        m = re.match(r"^/api/cast/rooms/(.+)/rename$", path)
        if m:
            dev = get_device(urllib.parse.unquote(m.group(1)))
            if not dev:
                return self.send_error_json(404, "Speaker not found")
            name = (body.get("name") or "").strip()
            if not name:
                return self.send_error_json(400, "Give the speaker a name")
            accepted = rename_speaker(dev, name)
            audit(user["username"], "cast_rename", name)
            return self.send_json({"ok": True, "speaker_updated": accepted,
                                   "room": poll_room(get_device(dev["id"]))})
        m = re.match(r"^/api/cast/rooms/(.+)/(play|pause|resume|stop|next|"
                     r"seek|volume|mute|takeover|queue)$", path)
        if m:
            return self.api_cast_action(user, urllib.parse.unquote(m.group(1)),
                                        m.group(2), body)
        return self.send_error_json(404, "Not found")

    def api_kirra_room(self, user, room_id, action, body):
        rooms = {r["id"]: r for r in kirra_rooms()}
        room = rooms.get(room_id)
        if not room:
            return self.send_error_json(404, "Room not found")
        members = [get_device(d) for d in room["members"]]
        members = [d for d in members if d]
        try:
            if action == "members":
                device_id = body.get("device_id") or ""
                if not get_device(device_id):
                    return self.send_error_json(404, "Speaker not found")
                with _db_lock, db() as c:
                    if body.get("add", True):
                        c.execute("INSERT OR IGNORE INTO kirra_room_members"
                                  " VALUES(?,?)", (room_id, device_id))
                    else:
                        c.execute("DELETE FROM kirra_room_members WHERE"
                                  " room_id=? AND device_id=?",
                                  (room_id, device_id))
            elif action == "rename":
                name = (body.get("name") or "").strip()
                if not name:
                    return self.send_error_json(400, "Give the room a name")
                with _db_lock, db() as c:
                    c.execute("UPDATE kirra_rooms SET name=? WHERE id=?",
                              (name, room_id))
            elif action == "delete":
                with _db_lock, db() as c:
                    c.execute("DELETE FROM kirra_room_members WHERE room_id=?",
                              (room_id,))
                    c.execute("DELETE FROM kirra_rooms WHERE id=?", (room_id,))
            elif action == "volume":
                volume = max(0, min(100, int(body.get("volume") or 0)))
                for dev in members:
                    if dev.get("rendering_url"):
                        soap_call(dev["rendering_url"], RCS, "SetVolume", {
                            "InstanceID": 0, "Channel": "Master",
                            "DesiredVolume": volume})
                        room_state(dev["id"])["cache"] = None
            elif action == "ungroup":
                for dev in members:
                    if is_sonos(dev):
                        try:
                            group_leave(dev)
                        except Exception:
                            pass
            elif action == "play":
                if not members:
                    return self.send_error_json(
                        400, "Add at least one speaker to this room first")
                track_ids = body.get("track_ids") or \
                    ([body["track_id"]] if body.get("track_id") else [])
                track_ids = [int(t) for t in track_ids if get_track(int(t))]
                if not track_ids:
                    return self.send_error_json(400, "Choose a track to play")
                index = min(int(body.get("start_index") or 0),
                            len(track_ids) - 1)
                coordinator = members[0]
                # Sonos members join the coordinator for true sync;
                # other speakers get the same stream directly.
                joined, direct = [], []
                for dev in members[1:]:
                    if is_sonos(dev) and is_sonos(coordinator):
                        group_join(coordinator, dev)
                        joined.append(dev["name"])
                    else:
                        direct.append(dev)
                st = room_state(coordinator["id"])
                st["queue"], st["index"] = track_ids, index
                host = urllib.parse.urlparse(
                    coordinator["description_url"]).hostname or ""
                cast_play(coordinator, get_track(track_ids[index]),
                          self.public_base(toward_host=host), user["id"])
                for dev in direct:
                    dhost = urllib.parse.urlparse(
                        dev["description_url"]).hostname or ""
                    cast_play(dev, get_track(track_ids[index]),
                              self.public_base(toward_host=dhost), user["id"])
                audit(user["username"], "kirra_room_play", room["name"])
                return self.send_json({
                    "ok": True, "coordinator": coordinator["name"],
                    "joined": joined,
                    "direct": [d["name"] for d in direct],
                    "kirra_rooms": kirra_rooms()})
        except Exception as exc:
            return self.send_error_json(
                502, "A speaker in this room did not answer (%s)." % exc)
        audit(user["username"], "kirra_room_" + action, room["name"])
        return self.send_json({"ok": True, "kirra_rooms": kirra_rooms()})

    def api_cast_manual(self, body):
        address = (body.get("address") or "").strip()
        if not address:
            return self.send_error_json(400, "Enter the speaker's address")
        candidates = [address] if address.startswith("http") else [
            "http://%s:1400/xml/device_description.xml" % address,
            "http://%s/description.xml" % address,
            "http://%s:49152/description.xml" % address,
            "http://%s:7676/description.xml" % address]
        for url in candidates:
            try:
                devices = fetch_description(url)
            except Exception:
                continue
            if devices:
                for dev in devices:
                    remember_device(dev, manual=True)
                return self.send_json({"found": len(devices),
                                       "rooms": [d["name"] for d in devices]})
        return self.send_error_json(
            404, "No speaker answered at that address. Check the address in "
                 "your router's device list, and that the speaker is on "
                 "the same network.")

    def api_cast_action(self, user, device_id, action, body):
        dev = get_device(device_id)
        if not dev:
            return self.send_error_json(404, "Room not found — tap Discover")
        st = room_state(device_id)
        host = urllib.parse.urlparse(dev["description_url"]).hostname or ""
        try:
            if action == "play":
                track_ids = body.get("track_ids") or \
                    ([body["track_id"]] if body.get("track_id") else [])
                track_ids = [int(t) for t in track_ids if get_track(int(t))]
                if not track_ids:
                    return self.send_error_json(400, "Choose a track to play")
                index = min(int(body.get("start_index") or 0), len(track_ids) - 1)
                st["queue"], st["index"] = track_ids, index
                cast_play(dev, get_track(track_ids[index]),
                          self.public_base(toward_host=host), user["id"])
            elif action == "queue":
                track_id = int(body.get("track_id") or 0)
                if not get_track(track_id):
                    return self.send_error_json(404, "Track not found")
                if body.get("mode") == "next" and st["queue"]:
                    st["queue"].insert(st["index"] + 1, track_id)
                else:
                    st["queue"].append(track_id)
                return self.send_json({"ok": True, "queue_length": len(st["queue"])})
            elif action == "next":
                if st["index"] + 1 >= len(st["queue"]):
                    return self.send_error_json(400, "Nothing next in the queue")
                st["index"] += 1
                cast_play(dev, get_track(st["queue"][st["index"]]),
                          self.public_base(toward_host=host), user["id"])
            elif action == "takeover":
                if not st["queue"] or st["index"] < 0:
                    return self.send_error_json(
                        400, "Nothing queued here to take over with — "
                             "choose a track and press play")
                cast_play(dev, get_track(st["queue"][st["index"]]),
                          self.public_base(toward_host=host), user["id"])
            elif action == "pause":
                soap_call(dev["avtransport_url"], AVT, "Pause", {"InstanceID": 0})
            elif action == "resume":
                soap_call(dev["avtransport_url"], AVT, "Play",
                          {"InstanceID": 0, "Speed": 1})
            elif action == "stop":
                soap_call(dev["avtransport_url"], AVT, "Stop", {"InstanceID": 0})
                st["owner"] = None
                st["expected_uri"] = ""
            elif action == "seek":
                soap_call(dev["avtransport_url"], AVT, "Seek", {
                    "InstanceID": 0, "Unit": "REL_TIME",
                    "Target": _seconds_to_hms(float(body.get("position") or 0))})
            elif action == "volume":
                if not dev.get("rendering_url"):
                    return self.send_error_json(400, "This speaker does not "
                                                "expose volume control")
                volume = max(0, min(100, int(body.get("volume") or 0)))
                soap_call(dev["rendering_url"], RCS, "SetVolume", {
                    "InstanceID": 0, "Channel": "Master",
                    "DesiredVolume": volume})
            elif action == "mute":
                if not dev.get("rendering_url"):
                    return self.send_error_json(400, "This speaker does not "
                                                "expose mute control")
                soap_call(dev["rendering_url"], RCS, "SetMute", {
                    "InstanceID": 0, "Channel": "Master",
                    "DesiredMute": 1 if body.get("muted") else 0})
        except Exception as exc:
            return self.send_error_json(
                502, "The speaker did not answer (%s). Is it still on the "
                     "same network?" % exc)
        st["cache"] = None
        audit(user["username"], "cast_" + action, dev["name"])
        return self.send_json({"ok": True, "room": poll_room(dev)})

    # API: PUT / DELETE ---------------------------------------------------
    def api_put(self, path, body):
        user = self.require_user()
        if not user:
            return
        m = re.match(r"^/api/playlists/(\d+)$", path)
        if m:
            pl = self.own_playlist(user, int(m.group(1)))
            if not pl:
                return
            with _db_lock, db() as c:
                if body.get("name"):
                    c.execute("UPDATE playlists SET name=? WHERE id=?",
                              (body["name"].strip(), pl["id"]))
                if body.get("track_ids") is not None:
                    ids = [int(t) for t in body["track_ids"] if get_track(int(t))]
                    c.execute("DELETE FROM playlist_tracks WHERE playlist_id=?",
                              (pl["id"],))
                    c.executemany("INSERT INTO playlist_tracks VALUES(?,?,?)",
                                  [(pl["id"], i, t) for i, t in enumerate(ids)])
            return self.send_json({"ok": True})
        return self.send_error_json(404, "Not found")

    def api_delete(self, path):
        user = self.require_user()
        if not user:
            return
        m = re.match(r"^/api/libraries/(\d+)$", path)
        if m:
            if not self.require_admin():
                return
            with _db_lock, db() as c:
                c.execute("DELETE FROM tracks WHERE library_id=?",
                          (int(m.group(1)),))
                c.execute("DELETE FROM libraries WHERE id=?", (int(m.group(1)),))
            return self.send_json({"ok": True})
        m = re.match(r"^/api/playlists/(\d+)$", path)
        if m:
            pl = self.own_playlist(user, int(m.group(1)))
            if not pl:
                return
            with _db_lock, db() as c:
                c.execute("DELETE FROM playlist_tracks WHERE playlist_id=?",
                          (pl["id"],))
                c.execute("DELETE FROM playlists WHERE id=?", (pl["id"],))
            return self.send_json({"ok": True})
        return self.send_error_json(404, "Not found")

def main():
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--port", type=int,
                        default=int(os.environ.get("KIRRAPLAY_PORT", "8771")))
    parser.add_argument("--host", default=os.environ.get("KIRRAPLAY_HOST", "0.0.0.0"))
    args = parser.parse_args()
    init_db()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print("%s %s listening on http://%s:%s/  (data: %s)" %
          (APP_NAME, VERSION, args.host, args.port, HOME), flush=True)
    print("Concept, idea, product vision and project management — "
          "Rasel Mahmud (founder, KirraSyncAU)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()
