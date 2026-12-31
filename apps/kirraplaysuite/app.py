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
import argparse, base64, hashlib, hmac, ipaddress, json, mimetypes, os, re, secrets
import shutil, socket, sqlite3, struct, subprocess, sys, threading, time
import urllib.parse, urllib.request, xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "0.7.9"
BUILD = "0.7.9+20261231"
# Help -> About standard (Rasel, 30 Dec 2026): no separate About tab;
# About lives inside Help, mode-aware (standalone play/media/cast modes
# name their own app and repo; suite mode names KirraPlaySuite).
MODE_REPOS = {"suite": "KirraPlaySuite", "play": "KirraPlay",
              "media": "KirraMedia", "cast": "KirraCast"}
ORG = "KirraSyncAU"
CONTACT = "KirraSyncAU@gmail.com"


def about_info():
    """Help -> About details for the running mode. No secrets, ever."""
    repo = MODE_REPOS.get(MODE, "KirraPlaySuite")
    base = "https://github.com/KirraSyncAU/" + repo
    return {
        "app": APP_NAME, "version": VERSION, "build": BUILD,
        "mode": MODE, "repo": repo, "repo_url": base,
        "org": ORG, "org_url": "https://github.com/KirraSyncAU",
        "releases_url": base + "/releases",
        "changelog_url": base + "/blob/main/CHANGELOG.md",
        "issues_url": base + "/issues",
        "licence": "MIT", "contact": CONTACT,
        "credit": ("Concept, idea, product vision and project "
                   "management \u2014 Rasel Mahmud (founder, "
                   "KirraSyncAU). Developers: Ashi and Arizrah."),
    }

# Standalone modes (Phase 2 step 4): one codebase, four entry points.
# KIRRAPLAY_MODE=suite (default, all three apps) | play | media | cast.
# A single-app mode opens on that app and hides the other apps' nav;
# the shared library/accounts/casting engine underneath is unchanged,
# so data is identical whichever mode a household runs.
MODES = {"suite": ("KirraPlay Suite", ["play", "media", "cast"]),
         "play": ("KirraPlay", ["play"]),
         "media": ("KirraMedia", ["media"]),
         "cast": ("KirraCast", ["cast"])}
MODE = os.environ.get("KIRRAPLAY_MODE", "suite").strip().lower()
if MODE not in MODES:
    MODE = "suite"
APP_NAME, MODE_AREAS = MODES[MODE]
DEFAULT_AREA = MODE_AREAS[0]
AUDIO_EXTS = {".mp3", ".flac", ".ogg", ".oga", ".wav", ".m4a", ".aac", ".opus"}
VIDEO_EXTS = {".mp4", ".m4v", ".mkv", ".webm", ".avi", ".mov", ".wmv",
              ".flv", ".mpg", ".mpeg", ".ts", ".m2ts", ".3gp", ".ogv"}
MEDIA_EXTS = AUDIO_EXTS | VIDEO_EXTS
MIME = {".mp3": "audio/mpeg", ".flac": "audio/flac", ".ogg": "audio/ogg",
        ".oga": "audio/ogg", ".opus": "audio/ogg", ".wav": "audio/wav",
        ".m4a": "audio/mp4", ".aac": "audio/aac",
        ".mp4": "video/mp4", ".m4v": "video/mp4", ".mkv": "video/x-matroska",
        ".webm": "video/webm", ".avi": "video/x-msvideo",
        ".mov": "video/quicktime", ".wmv": "video/x-ms-wmv",
        ".flv": "video/x-flv", ".mpg": "video/mpeg", ".mpeg": "video/mpeg",
        ".ts": "video/mp2t", ".m2ts": "video/mp2t", ".3gp": "video/3gpp",
        ".ogv": "video/ogg"}
# Containers/codecs browsers generally play directly; anything else is
# converted on demand (progress shown) when FFmpeg is present.
BROWSER_VIDEO_EXTS = {".mp4", ".m4v", ".webm", ".ogv"}
BROWSER_VIDEO_CODECS = {"h264", "vp8", "vp9", "av1", "theora", ""}
BROWSER_AUDIO_CODECS = {"aac", "mp3", "opus", "vorbis", "flac", ""}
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
  mtime INTEGER DEFAULT 0, sample_rate INTEGER DEFAULT 0,
  media_type TEXT DEFAULT 'audio', show TEXT DEFAULT '',
  season INTEGER DEFAULT 0, episode INTEGER DEFAULT 0,
  width INTEGER DEFAULT 0, height INTEGER DEFAULT 0,
  video_codec TEXT DEFAULT '', audio_codec TEXT DEFAULT '');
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
  manual INTEGER DEFAULT 0, kind TEXT DEFAULT 'speaker',
  manufacturer TEXT DEFAULT '', connection_url TEXT DEFAULT '',
  sink_protocols TEXT DEFAULT '', custom_name TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS kirra_rooms(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_at INTEGER NOT NULL,
  preset INTEGER DEFAULT 0, sort_order INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS kirra_room_members(
  room_id INTEGER NOT NULL, device_id TEXT NOT NULL,
  sort_order INTEGER DEFAULT 0,
  PRIMARY KEY(room_id, device_id));
CREATE TABLE IF NOT EXISTS user_state(
  user_id INTEGER NOT NULL, track_id INTEGER NOT NULL,
  favorite INTEGER DEFAULT 0, played INTEGER DEFAULT 0,
  play_count INTEGER DEFAULT 0, last_played INTEGER DEFAULT 0,
  PRIMARY KEY(user_id, track_id));
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, at INTEGER NOT NULL, username TEXT DEFAULT '',
  action TEXT NOT NULL, detail TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS downloads(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, url TEXT NOT NULL,
  video_id TEXT DEFAULT '', title TEXT DEFAULT '', thumbnail TEXT DEFAULT '',
  duration REAL DEFAULT 0, format_choice TEXT DEFAULT 'best',
  library_id INTEGER DEFAULT 0, dest_path TEXT DEFAULT '',
  status TEXT DEFAULT 'queued', progress REAL DEFAULT 0,
  speed TEXT DEFAULT '', eta TEXT DEFAULT '', error TEXT DEFAULT '',
  file_path TEXT DEFAULT '', filename_template TEXT DEFAULT '',
  created_at INTEGER NOT NULL,
  finished_at INTEGER DEFAULT 0);
"""

def db():
    os.makedirs(HOME, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with _db_lock, db() as c:
        c.executescript(SCHEMA)
        # Migrate pre-video databases in place (Phase 2 video support).
        cols = {r[1] for r in c.execute("PRAGMA table_info(tracks)")}
        lib_cols = {r[1] for r in c.execute("PRAGMA table_info(libraries)")}
        if "kind" not in lib_cols:
            c.execute("ALTER TABLE libraries ADD COLUMN kind TEXT DEFAULT 'mixed'")
        for col, ddl in (("media_type", "TEXT DEFAULT 'audio'"),
                         ("show", "TEXT DEFAULT ''"),
                         ("season", "INTEGER DEFAULT 0"),
                         ("episode", "INTEGER DEFAULT 0"),
                         ("width", "INTEGER DEFAULT 0"),
                         ("height", "INTEGER DEFAULT 0"),
                         ("video_codec", "TEXT DEFAULT ''"),
                         ("audio_codec", "TEXT DEFAULT ''"),
                         ("added_at", "INTEGER DEFAULT 0"),
                         ("art_path", "TEXT DEFAULT ''")):
            if col not in cols:
                c.execute("ALTER TABLE tracks ADD COLUMN %s %s" % (col, ddl))
        dev_cols = {r[1] for r in c.execute("PRAGMA table_info(devices)")}
        for col, ddl in (("kind", "TEXT DEFAULT 'speaker'"),
                         ("manufacturer", "TEXT DEFAULT ''"),
                         ("connection_url", "TEXT DEFAULT ''"),
                         ("sink_protocols", "TEXT DEFAULT ''"),
                         ("custom_name", "TEXT DEFAULT ''")):
            if col not in dev_cols:
                c.execute("ALTER TABLE devices ADD COLUMN %s %s" % (col, ddl))
        dl_cols = {r[1] for r in c.execute("PRAGMA table_info(downloads)")}
        if dl_cols and "filename_template" not in dl_cols:
            c.execute("ALTER TABLE downloads ADD COLUMN "
                      "filename_template TEXT DEFAULT ''")
        room_cols = {r[1] for r in c.execute("PRAGMA table_info(kirra_rooms)")}
        if "preset" not in room_cols:
            c.execute("ALTER TABLE kirra_rooms ADD COLUMN preset INTEGER DEFAULT 0")
        if "sort_order" not in room_cols:
            c.execute("ALTER TABLE kirra_rooms ADD COLUMN sort_order INTEGER DEFAULT 0")
            for i, r in enumerate(c.execute(
                    "SELECT id FROM kirra_rooms ORDER BY preset DESC, name")):
                c.execute("UPDATE kirra_rooms SET sort_order=? WHERE id=?",
                          (i, r[0]))
        member_cols = {r[1] for r in c.execute(
            "PRAGMA table_info(kirra_room_members)")}
        if member_cols and "sort_order" not in member_cols:
            c.execute("ALTER TABLE kirra_room_members "
                      "ADD COLUMN sort_order INTEGER DEFAULT 0")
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
    """Audio: speaker caps (hi-res/WAV). Video: browser cannot play it
    directly, so convert on demand when FFmpeg is present."""
    if (track.get("media_type") or "audio") == "video":
        return not browser_playable(track)
    return (track.get("sample_rate") or 0) > 48000 or \
        (track.get("format") or "") in (".wav", ".aac")


# ------------------------------------------------------------------- video
_EP_RE = re.compile(r"(?i)\bS(\d{1,2})\s*E(\d{1,3})\b")
_EP_ALT_RE = re.compile(r"\b(\d{1,2})x(\d{1,3})\b")
_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
_JUNK_RE = re.compile(
    r"(?i)\b(480p|720p|1080p|2160p|4k|hdr|bluray|blu-ray|web[- ]?dl|webrip|"
    r"hdrip|dvdrip|x264|x265|h264|h265|hevc|aac|ac3|dts|proper|repack)\b.*$")

def _clean_video_title(text):
    text = re.sub(r"[._]+", " ", text or "")
    text = _JUNK_RE.sub("", text)
    text = re.sub(r"\(\s*\)|\[\s*\]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -")
    return text

def parse_video_name(path):
    """Offline movie/show basics from folder + filename only.
    'Show Name/Season 1/Show.Name.S01E02.Title.mkv' -> show/season/episode;
    'Movie Name (2024).mp4' -> title + year. Folder is the show fallback."""
    stem = os.path.splitext(os.path.basename(path))[0]
    folder = os.path.basename(os.path.dirname(path))
    parent = os.path.basename(os.path.dirname(os.path.dirname(path)))
    m = _EP_RE.search(stem) or _EP_ALT_RE.search(stem)
    year_m = _YEAR_RE.search(stem)
    year = int(year_m.group(0)) if year_m else 0
    if m:
        season, episode = int(m.group(1)), int(m.group(2))
        show = _clean_video_title(stem[:m.start()])
        ep_title = _clean_video_title(stem[m.end():])
        if not show:
            show = folder
            if re.match(r"(?i)season\s*\d+$", folder or "") and parent:
                show = parent
        show = re.sub(r"(?i)\s*season\s*\d+$", "", show or "").strip()
        title = ep_title or ("Episode %d" % episode)
        return {"title": title, "show": show, "season": season,
                "episode": episode, "year": year, "media_type": "video"}
    title = _clean_video_title(_YEAR_RE.sub("", stem)) or stem
    return {"title": title, "show": "", "season": 0, "episode": 0,
            "year": year, "media_type": "video"}

def probe_media(path):
    """ffprobe (upstream, credited) duration + stream codecs/size."""
    out = {"duration": 0.0, "width": 0, "height": 0, "video_codec": "",
           "audio_codec": "", "sample_rate": 0}
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return out
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-show_streams", "-show_format",
             "-of", "json", path], capture_output=True, text=True, timeout=20)
        data = json.loads(r.stdout or "{}")
        out["duration"] = float((data.get("format") or {}).get("duration") or 0)
        for st in data.get("streams") or []:
            if st.get("codec_type") == "video" and not out["video_codec"]:
                out["video_codec"] = st.get("codec_name") or ""
                out["width"] = int(st.get("width") or 0)
                out["height"] = int(st.get("height") or 0)
            elif st.get("codec_type") == "audio" and not out["audio_codec"]:
                out["audio_codec"] = st.get("codec_name") or ""
                out["sample_rate"] = int(st.get("sample_rate") or 0)
    except Exception:
        pass
    return out

def read_video_tags(path):
    tags = parse_video_name(path)
    probe = probe_media(path)
    tags.update(probe)
    tags.update({"artist": "", "album": tags.get("show") or "", "genre": "",
                 "track_no": tags.get("episode") or 0})
    return tags

def browser_playable(track):
    if (track.get("media_type") or "audio") != "video":
        return True
    return ((track.get("format") or "") in BROWSER_VIDEO_EXTS and
            (track.get("video_codec") or "") in BROWSER_VIDEO_CODECS and
            (track.get("audio_codec") or "") in BROWSER_AUDIO_CODECS)

def sidecar_subtitles(path):
    """Subtitle files beside the video: Name.srt, Name.en.srt, Name.vtt."""
    folder = os.path.dirname(path)
    stem = os.path.splitext(os.path.basename(path))[0]
    found = []
    try:
        names = sorted(os.listdir(folder))
    except Exception:
        return found
    for name in names:
        base, ext = os.path.splitext(name)
        if ext.lower() not in (".srt", ".vtt"):
            continue
        if base == stem:
            lang = ""
        elif base.startswith(stem + "."):
            lang = base[len(stem) + 1:]
        else:
            continue
        found.append({"file": os.path.join(folder, name), "lang": lang,
                      "label": lang.upper() if lang else "Subtitles",
                      "format": ext.lower().lstrip(".")})
    return found

def srt_to_vtt(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", text)
    return "WEBVTT\n\n" + text.lstrip("\ufeff").strip() + "\n"

def thumb_path(track):
    folder = os.path.join(HOME, "thumbs")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "%s-%s.jpg" % (track["id"], track.get("mtime") or 0))

def make_thumbnail(track):
    """One frame via FFmpeg (upstream, credited), cached under HOME."""
    dest = thumb_path(track)
    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
        return dest
    ff = ffmpeg_path()
    if not ff or not os.path.isfile(track["path"]):
        return ""
    at = min(10.0, max(1.0, (track.get("duration") or 0) / 2.0))
    tmp = dest + ".tmp.jpg"
    try:
        subprocess.run(
            [ff, "-v", "error", "-ss", str(at), "-i", track["path"],
             "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4",
             "-y", tmp], capture_output=True, timeout=30, check=True)
        os.replace(tmp, dest)
        return dest
    except Exception:
        try:
            os.remove(tmp)
        except Exception:
            pass
        return ""

# Transcode-on-demand jobs (browser-incompatible video -> cached MP4).
_transcodes = {}
_transcodes_lock = threading.Lock()

def transcode_cache_path(track):
    folder = os.path.join(HOME, "transcodes")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "%s-%s.mp4" % (track["id"], track.get("mtime") or 0))

def transcode_state(track):
    dest = transcode_cache_path(track)
    with _transcodes_lock:
        job = dict(_transcodes.get(track["id"]) or {})
    if os.path.isfile(dest) and os.path.getsize(dest) > 0 and \
            job.get("status") != "running":
        return {"status": "ready", "progress": 100, "ready": True}
    if job:
        job["ready"] = job.get("status") == "ready"
        return job
    return {"status": "idle", "progress": 0, "ready": False}

def start_transcode(track):
    state = transcode_state(track)
    if state["ready"] or state["status"] == "running":
        return state
    if not ffmpeg_path():
        return {"status": "error", "progress": 0, "ready": False,
                "error": "Conversion (FFmpeg) is not available on the server."}
    job = {"status": "running", "progress": 0, "ready": False}
    with _transcodes_lock:
        _transcodes[track["id"]] = job
    threading.Thread(target=_run_transcode, args=(dict(track), job),
                     daemon=True).start()
    return dict(job)

def _run_transcode(track, job):
    dest = transcode_cache_path(track)
    tmp = dest + ".part.mp4"
    duration = float(track.get("duration") or 0)
    cmd = [ffmpeg_path(), "-v", "error", "-i", track["path"],
           "-map", "0:v:0", "-map", "0:a:0?",
           "-codec:v", "libx264", "-preset", "veryfast", "-crf", "21",
           "-pix_fmt", "yuv420p", "-codec:a", "aac", "-b:a", "160k",
           "-movflags", "+faststart", "-progress", "pipe:2", "-y", tmp]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, text=True)
        for line in proc.stderr:
            m = re.match(r"out_time_ms=(\d+)", line.strip())
            if m and duration > 0:
                job["progress"] = min(99, int(
                    int(m.group(1)) / 1_000_000 / duration * 100))
        if proc.wait() != 0 or not os.path.isfile(tmp):
            raise RuntimeError("conversion failed")
        os.replace(tmp, dest)
        job.update(status="ready", progress=100, ready=True)
    except Exception as exc:
        job.update(status="error", ready=False,
                   error="Could not convert this video (%s)." % exc)
        try:
            os.remove(tmp)
        except Exception:
            pass

ART_NAMES = ("poster", "cover", "folder", "album", "front", "artwork")
ART_EXTS = (".jpg", ".jpeg", ".png", ".webp")

def find_folder_art(media_path):
    """Offline artwork: poster/cover/folder image beside the file (or one
    folder up for season/album layouts). Never writes to source folders."""
    folder = os.path.dirname(media_path)
    stem = os.path.splitext(os.path.basename(media_path))[0].lower()
    for base in (folder, os.path.dirname(folder)):
        try:
            names = os.listdir(base)
        except OSError:
            continue
        by_stem = {}
        for name in names:
            stem2, ext = os.path.splitext(name)
            if ext.lower() in ART_EXTS:
                by_stem[stem2.lower()] = os.path.join(base, name)
        if stem in by_stem:
            return by_stem[stem]
        for wanted in ART_NAMES:
            if wanted in by_stem:
                return by_stem[wanted]
    return ""

# --------------------------------------------------------------- libraries
class _Desc:
    """Reverse-order wrapper for descending string sort."""
    def __init__(self, v): self.v = v
    def __lt__(self, o): return self.v > o.v
    def __eq__(self, o): return self.v == o.v

LIBRARY_KINDS = ("mixed", "music", "movies", "shows", "music_videos")

def _cleanup_track_rows(c, track_ids):
    """Drop indexed state for tracks being un-indexed. Files on disk are
    never touched — this only cleans KirraMedia's own database rows."""
    ids = [(int(t),) for t in track_ids]
    if not ids:
        return
    c.executemany("DELETE FROM user_state WHERE track_id=?", ids)
    c.executemany("DELETE FROM progress WHERE track_id=?", ids)
    c.executemany("DELETE FROM playlist_tracks WHERE track_id=?", ids)
    c.executemany("DELETE FROM tracks WHERE id=?", ids)

def modify_library(library_id, body):
    """Rename / re-type / re-point a library. Returns (status, payload).
    A folder change remaps indexed tracks that exist at the same relative
    path in the new folder (keeping favourites/resume/playlists); tracks
    with no counterpart are un-indexed. Caller rescans afterwards."""
    body = body or {}
    name = kind = lib_path = None
    if "name" in body:
        name = (body.get("name") or "").strip()
        if not name:
            return 400, {"error": "Give the library a name"}
    if "kind" in body:
        kind = body.get("kind")
        if kind not in LIBRARY_KINDS:
            return 400, {"error": "Library type must be mixed, music, "
                                  "movies or shows"}
    if "path" in body:
        lib_path = os.path.normpath(body.get("path") or "")
        if not os.path.isdir(lib_path):
            return 400, {"error": "That folder is not reachable — pick it "
                                  "with the folder browser"}
    remapped = removed = 0
    with _db_lock, db() as c:
        lib = c.execute("SELECT * FROM libraries WHERE id=?",
                        (library_id,)).fetchone()
        if not lib:
            return 404, {"error": "Library not found"}
        new_name = name if name is not None else lib["name"]
        new_kind = kind if kind is not None else (lib["kind"] or "mixed")
        new_path = lib_path if lib_path is not None else lib["path"]
        path_changed = new_path != lib["path"]
        if path_changed and c.execute(
                "SELECT id FROM libraries WHERE path=? AND id<>?",
                (new_path, library_id)).fetchone():
            return 409, {"error": "That folder is already a library"}
        if path_changed:
            taken = {r[0] for r in c.execute(
                "SELECT path FROM tracks WHERE library_id<>?", (library_id,))}
            gone = []
            for t in c.execute("SELECT id,path,art_path FROM tracks "
                               "WHERE library_id=?", (library_id,)).fetchall():
                rel = os.path.relpath(t["path"], lib["path"])
                candidate = os.path.join(new_path, rel)
                if rel.startswith("..") or candidate in taken or \
                        not os.path.isfile(candidate):
                    gone.append(t["id"])
                    continue
                art = t["art_path"] or ""
                if art:
                    art_rel = os.path.relpath(art, lib["path"])
                    art = "" if art_rel.startswith("..") else \
                        os.path.join(new_path, art_rel)
                c.execute("UPDATE tracks SET path=?,art_path=? WHERE id=?",
                          (candidate, art, t["id"]))
                taken.add(candidate)
                remapped += 1
            _cleanup_track_rows(c, gone)
            removed = len(gone)
        c.execute("UPDATE libraries SET name=?,kind=?,path=?,last_scan=? "
                  "WHERE id=?",
                  (new_name, new_kind, new_path,
                   0 if path_changed else lib["last_scan"], library_id))
    return 200, {"id": library_id, "name": new_name, "kind": new_kind,
                 "path": new_path, "path_changed": path_changed,
                 "tracks_remapped": remapped, "tracks_removed": removed}

def remove_library(library_id):
    """Remove a library entry and its indexed tracks/state. The media
    files themselves are NOT deleted. Returns (status, payload)."""
    with _db_lock, db() as c:
        lib = c.execute("SELECT * FROM libraries WHERE id=?",
                        (library_id,)).fetchone()
        if not lib:
            return 404, {"error": "Library not found"}
        ids = [r[0] for r in c.execute(
            "SELECT id FROM tracks WHERE library_id=?", (library_id,))]
        _cleanup_track_rows(c, ids)
        c.execute("UPDATE downloads SET library_id=0 WHERE library_id=?",
                  (library_id,))
        c.execute("DELETE FROM libraries WHERE id=?", (library_id,))
    return 200, {"ok": True, "id": library_id, "name": lib["name"],
                 "removed_tracks": len(ids), "files_deleted": False,
                 "message": "Library removed. Your files were not deleted."}

_scans = {}
_scans_lock = threading.Lock()

def start_scan(library_id):
    scan_id = secrets.token_hex(6)
    state = {"id": scan_id, "library_id": library_id, "status": "running",
             "found": 0, "found_audio": 0, "found_video": 0,
             "added": 0, "updated": 0, "removed": 0,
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
                if ext not in MEDIA_EXTS:
                    continue
                path = os.path.join(dirpath, name)
                seen.add(path)
                state["found"] += 1
                state["found_video" if ext in VIDEO_EXTS else "found_audio"] += 1
                try:
                    st = os.stat(path)
                    old = existing.get(path)
                    if old and old["size"] == st.st_size and \
                            old["mtime"] == int(st.st_mtime):
                        continue                      # unchanged: skip re-read
                    tags = read_video_tags(path) if ext in VIDEO_EXTS else read_tags(path)
                    with _db_lock, db() as c:
                        vals = (library_id, path, tags["title"], tags["artist"],
                                tags["album"], tags["genre"], tags["year"],
                                tags["track_no"], tags["duration"], ext,
                                st.st_size, int(st.st_mtime),
                                tags.get("sample_rate") or 0,
                                tags.get("media_type") or "audio",
                                tags.get("show") or "",
                                tags.get("season") or 0,
                                tags.get("episode") or 0,
                                tags.get("width") or 0,
                                tags.get("height") or 0,
                                tags.get("video_codec") or "",
                                tags.get("audio_codec") or "",
                                int(time.time()), find_folder_art(path))
                        c.execute(
                            "INSERT INTO tracks(library_id,path,title,artist,album,"
                            "genre,year,track_no,duration,format,size,mtime,"
                            "sample_rate,media_type,show,season,episode,width,"
                            "height,video_codec,audio_codec,added_at,art_path)"
                            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                            " ON CONFLICT(path) DO UPDATE SET library_id=?,title=?,"
                            "artist=?,album=?,genre=?,year=?,track_no=?,duration=?,"
                            "format=?,size=?,mtime=?,sample_rate=?,media_type=?,"
                            "show=?,season=?,episode=?,width=?,height=?,"
                            "video_codec=?,audio_codec=?,art_path=?",
                            vals + vals[:1] + vals[2:-2] + vals[-1:])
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

def track_dict(row, state=None):
    d = dict(row)
    path = d.pop("path", "")
    art = d.pop("art_path", "") or ""
    d.setdefault("media_type", "audio")
    d["favorite"] = bool(state and state.get("favorite"))
    d["played"] = bool(state and state.get("played"))
    d["play_count"] = int(state.get("play_count") or 0) if state else 0
    d["position"] = float(state.get("position") or 0) if state else 0
    if art:
        d["art_url"] = "/api/tracks/%s/art" % d["id"]
    elif d["media_type"] == "video":
        d["art_url"] = "/api/tracks/%s/thumb" % d["id"]
    else:
        d["art_url"] = "" 
    if d["media_type"] == "video":
        d["browser_playable"] = browser_playable(d)
        d["needs_transcode"] = needs_transcode(d)
        d["subtitles"] = [{"lang": s["lang"], "label": s["label"],
                           "url": "/api/tracks/%s/subtitles/%d.vtt" % (d["id"], i)}
                          for i, s in enumerate(sidecar_subtitles(path))]
        d["thumb_url"] = "/api/tracks/%s/thumb" % d["id"]
    return d

def get_track(track_id):
    with db() as c:
        row = c.execute("SELECT * FROM tracks WHERE id=?", (track_id,)).fetchone()
    return dict(row) if row else None

def user_states(user_id, track_ids=None):
    """Per-user favorite/played/resume state keyed by track id."""
    with db() as c:
        rows = c.execute(
            "SELECT t.id track_id, COALESCE(s.favorite,0) favorite,"
            " COALESCE(s.played,0) played, COALESCE(s.play_count,0) play_count,"
            " COALESCE(p.position,0) position, COALESCE(p.played_at,0) played_at"
            " FROM tracks t"
            " LEFT JOIN user_state s ON s.track_id=t.id AND s.user_id=?"
            " LEFT JOIN progress p ON p.track_id=t.id AND p.user_id=?",
            (user_id, user_id)).fetchall()
    out = {r["track_id"]: dict(r) for r in rows}
    if track_ids is not None:
        return {i: out.get(i, {}) for i in track_ids}
    return out

def tracks_with_state(user_id, rows):
    states = user_states(user_id)
    return [track_dict(r, states.get(r["id"])) for r in rows]

def mark_played(user_id, track_id, count=True):
    with _db_lock, db() as c:
        c.execute(
            "INSERT INTO user_state(user_id,track_id,played,play_count,last_played)"
            " VALUES(?,?,1,?,?) ON CONFLICT(user_id,track_id) DO UPDATE SET"
            " played=1, play_count=play_count+?, last_played=?",
            (user_id, track_id, 1 if count else 0, int(time.time()),
             1 if count else 0, int(time.time())))

# --------------------------------------------------------- signed streams
def sign_stream(track_id, transcode=False, ttl=STREAM_TTL):
    exp = int(time.time()) + ttl
    msg = "%s.%s.%s" % (track_id, exp, 1 if transcode else 0)
    sig = hmac.new(setting("stream_secret").encode(), msg.encode(),
                   hashlib.sha256).hexdigest()
    return exp, sig

def stream_url(base, track_id, transcode=False, audio_only=False):
    exp, sig = sign_stream(track_id, transcode or audio_only)
    return "%s/stream/%s?exp=%s&sig=%s%s%s" % (
        base.rstrip("/"), track_id, exp, sig,
        "&t=1" if transcode else "", "&a=1" if audio_only else "")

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


def library_folders(user, qs):
    """Folder view inside one library: subfolders + tracks at a relative
    folder, search/filter within library/folder, recursive Play All ids."""
    try:
        library_id = int(qs.get("library_id", ["0"])[0])
    except ValueError:
        return 400, {"error": "Choose a library."}
    rel = (qs.get("folder", [""])[0] or "").strip("/")
    if ".." in rel.split("/"):
        return 400, {"error": "That folder is outside the library."}
    q = (qs.get("q", [""])[0] or "").strip().lower()
    mtype = qs.get("type", [""])[0]
    with db() as c:
        lib = c.execute("SELECT * FROM libraries WHERE id=?",
                        (library_id,)).fetchone()
        if not lib:
            return 404, {"error": "Library not found."}
        rows = c.execute("SELECT * FROM tracks WHERE library_id=? "
                         "ORDER BY path", (library_id,)).fetchall()
    root = os.path.normpath(lib["path"])
    def rel_of(path):
        r = os.path.relpath(path, root)
        return "" if r == "." else r.replace(os.sep, "/")
    def matches(row):
        if mtype in ("audio", "video") and (row["media_type"] or "audio") != mtype:
            return False
        if q:
            hay = " ".join(str(row[k] or "") for k in
                           ("title", "artist", "album", "show", "path")).lower()
            if q not in hay:
                return False
        return True
    prefix = (rel + "/") if rel else ""
    folders, direct, recursive = {}, [], []
    for row in rows:
        r = rel_of(row["path"])
        if rel and not (r == rel or r.startswith(prefix)):
            continue
        if not matches(row):
            continue
        recursive.append(row)
        rest = r[len(prefix):]
        if "/" in rest:
            name = rest.split("/")[0]
            f = folders.setdefault(name, {"name": name,
                "folder": prefix + name, "count": 0})
            f["count"] += 1
        else:
            direct.append(row)
    crumbs = [{"name": lib["name"], "folder": ""}]
    parts = rel.split("/") if rel else []
    for i, part in enumerate(parts):
        crumbs.append({"name": part, "folder": "/".join(parts[:i+1])})
    return 200, {"library": {"id": lib["id"], "name": lib["name"],
                             "kind": lib["kind"]},
                 "folder": rel, "breadcrumbs": crumbs,
                 "folders": sorted(folders.values(), key=lambda f: f["name"].lower()),
                 "tracks": tracks_with_state(user["id"], direct),
                 "play_all_ids": [r["id"] for r in recursive],
                 "play_all_tracks": tracks_with_state(user["id"], recursive),
                 "total": len(recursive)}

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
CMS = "urn:schemas-upnp-org:service:ConnectionManager:1"

_TV_HINTS = ("tv", "linuxtv", "linux tv", "television", "display panel", "projector", "oled",
             "qled", "led tv", "smart tv", "android tv", "google tv",
             "fire tv", "roku tv", "bravia", "webos", "tizen", "vidaa")

def classify_device(name="", model="", manufacturer="", device_type="",
                    sink_protocols=""):
    """TV vs speaker. Strongest signal first: what the device says it can
    play (ConnectionManager sink protocols), then its UPnP device type,
    then plain words in its name/model. Internal hints only — the UI
    just says TV or Speaker, never a competitor brand."""
    sink = (sink_protocols or "").lower()
    if "video/" in sink:
        return "tv"
    dtype = (device_type or "").lower()
    if ":tv:" in dtype or dtype.endswith(":tv") or "television" in dtype:
        return "tv"
    text = " %s %s %s " % ((name or "").lower(), (model or "").lower(),
                           (manufacturer or "").lower())
    if any(" %s " % h in text or " %s" % h in text for h in _TV_HINTS):
        return "tv"
    if sink and "audio/" in sink and "video/" not in sink:
        return "speaker"
    return "speaker"

def device_kind(dev):
    return dev.get("kind") or classify_device(
        dev.get("name"), dev.get("model"), dev.get("manufacturer"),
        "", dev.get("sink_protocols"))

def device_supports_video(dev):
    sink = (dev.get("sink_protocols") or "").lower()
    if sink:
        return "video/" in sink
    return device_kind(dev) == "tv"

def display_name(dev):
    return dev.get("custom_name") or dev.get("name") or "Speaker"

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
        cms = next((u for t, u in services.items() if t.startswith(CMS)), "")
        if avt:
            name = _xml_text(device, "friendlyName") or "Speaker"
            model = _xml_text(device, "modelName")
            maker = _xml_text(device, "manufacturer")
            found.append({
                "id": _xml_text(device, "UDN") or base_url,
                "name": name,
                "model": model,
                "manufacturer": maker,
                "device_type": _xml_text(device, "deviceType"),
                "kind": classify_device(
                    name, model, maker, _xml_text(device, "deviceType")),
                "description_url": base_url,
                "avtransport_url": avt,
                "rendering_url": rcs,
                "connection_url": cms,
                "sink_protocols": "",
            })
    return found

def fetch_description(url, timeout=5):
    req = urllib.request.Request(url, headers={"User-Agent": "KirraCast/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        devices = parse_device_description(r.read(), url)
    for dev in devices:
        enrich_protocols(dev, timeout=min(timeout, 3))
    return devices

def enrich_protocols(dev, timeout=3):
    """Ask the renderer what it can play (ConnectionManager
    GetProtocolInfo). A TV advertises video/* sink protocols; a speaker
    advertises audio only. Best-effort: silence keeps the name-based
    classification."""
    if not dev.get("connection_url"):
        return dev
    try:
        values = _soap_values(soap_call(
            dev["connection_url"], CMS, "GetProtocolInfo", {}, timeout=timeout))
        sink = values.get("Sink", "")
        if sink:
            dev["sink_protocols"] = sink
            dev["kind"] = classify_device(
                dev.get("name"), dev.get("model"), dev.get("manufacturer"),
                dev.get("device_type"), sink)
    except Exception:
        pass
    return dev

def remember_device(dev, manual=False):
    with _db_lock, db() as c:
        c.execute(
            "INSERT INTO devices(id,name,model,description_url,avtransport_url,"
            "rendering_url,last_seen,manual,kind,manufacturer,connection_url,"
            "sink_protocols) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET name=?,model=?,description_url=?,"
            "avtransport_url=?,rendering_url=?,last_seen=?,"
            "manual=MAX(manual,?),kind=?,manufacturer=?,connection_url=?,"
            "sink_protocols=CASE WHEN excluded.sink_protocols<>''"
            " THEN excluded.sink_protocols ELSE sink_protocols END",
            (dev["id"], dev["name"], dev.get("model", ""), dev["description_url"],
             dev["avtransport_url"], dev.get("rendering_url", ""),
             int(time.time()), 1 if manual else 0,
             dev.get("kind") or classify_device(dev.get("name"), dev.get("model")),
             dev.get("manufacturer", ""), dev.get("connection_url", ""),
             dev.get("sink_protocols", ""),
             dev["name"], dev.get("model", ""), dev["description_url"],
             dev["avtransport_url"], dev.get("rendering_url", ""),
             int(time.time()), 1 if manual else 0,
             dev.get("kind") or classify_device(dev.get("name"), dev.get("model")),
             dev.get("manufacturer", ""), dev.get("connection_url", "")))

SSDP_TARGETS = [
    # Sonos speakers are ZonePlayers with an embedded MediaRenderer;
    # many ignore MediaRenderer/ssdp:all searches, so ask for the
    # ZonePlayer device and AVTransport service explicitly.
    "urn:schemas-upnp-org:device:ZonePlayer:1",
    "urn:schemas-upnp-org:service:AVTransport:1",
    "urn:schemas-upnp-org:device:MediaRenderer:1",
    "urn:schemas-upnp-org:device:MediaRenderer:2",
    "urn:schemas-upnp-org:device:MediaRenderer:3",
    "urn:schemas-upnp-org:device:TV:1",
    "upnp:rootdevice", "ssdp:all"]

def _local_ipv4_addresses():
    """Every local IPv4 address, so M-SEARCH goes out each interface.
    Multi-homed hosts (two LANs, Docker/Hyper-V bridges) otherwise
    search only the default-route network and miss speakers."""
    addrs = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET):
            addrs.add(info[4][0])
    except OSError:
        pass
    for probe in ("192.168.1.1", "10.0.0.1", "172.16.0.1", "8.8.8.8"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((probe, 9)); addrs.add(s.getsockname()[0]); s.close()
        except OSError:
            pass
    return sorted(a for a in addrs if not a.startswith("127."))

def ssdp_discover(timeout=5.0):
    """M-SEARCH for media renderers; returns list of device dicts."""
    locations = set()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 4)
    except OSError:
        pass
    sock.settimeout(0.5)
    interfaces = _local_ipv4_addresses()
    try:
        for _burst in range(2):
            for st in SSDP_TARGETS:
                msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
                       "MAN: \"ssdp:discover\"\r\nMX: 3\r\nST: %s\r\n\r\n" % st)
                # Default interface first, then each local address.
                for iface in [None] + interfaces:
                    try:
                        if iface:
                            sock.setsockopt(socket.IPPROTO_IP,
                                            socket.IP_MULTICAST_IF,
                                            socket.inet_aton(iface))
                        sock.sendto(msg.encode(), ("239.255.255.250", 1900))
                    except OSError:
                        pass
            if _burst == 0:
                time.sleep(0.4)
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
    devices, seen = [], set()
    def _fetch(loc):
        try:
            return fetch_description(loc, timeout=3)
        except Exception:
            return []
    if locations:
        with ThreadPoolExecutor(max_workers=min(16, len(locations))) as ex:
            for found in ex.map(_fetch, sorted(locations)):
                for dev in found:
                    if dev["id"] not in seen:
                        seen.add(dev["id"]); devices.append(dev)
    return devices

# --- Wide-network speaker scan (Rasel: enter subnets, or leave blank) ---
# Blank = default SSDP multicast scan only. With subnets entered, also
# probe every host in those subnets directly (unicast SSDP + known
# description addresses), so speakers on another subnet/VLAN that
# multicast cannot reach are still found, as long as this server can
# route to them. Private (home/LAN) ranges only, capped, cancellable.
_PRIVATE_NETS = [ipaddress.ip_network(n) for n in
                 ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
MAX_SCAN_HOSTS = 4096
MAX_SCAN_SUBNETS = 16
DESCRIPTION_CANDIDATES = [
    # Speakers first, then common TV DLNA description addresses
    # (Samsung/LG/Sony/Panasonic/Philips/Android-TV style endpoints).
    (1400, "/xml/device_description.xml"), (9197, "/dmr"),
    (7676, "/description.xml"), (7676, "/smp_2_"),
    (8080, "/description.xml"), (55000, "/nrc/ddd.xml"),
    (55000, "/description.xml"), (52323, "/dmr.xml"),
    (49152, "/description.xml"), (49153, "/description.xml"),
    (49154, "/description.xml"), (8008, "/description.xml"),
    (2870, "/description.xml"), (9000, "/description.xml"),
    (5000, "/description.xml"), (7000, "/description.xml"),
    (49152, "/dmr.xml"), (8080, "/dmr.xml"), (9197, "/description.xml"), (80, "/description.xml"),
    (80, "/rootDesc.xml"), (8080, "/rootDesc.xml"),
    (49152, "/rootDesc.xml"), (1400, "/status/zp")]

def parse_scan_subnets(value):
    """Validate/normalise entered subnets -> (networks, hosts).
    Accepts a list or text separated by commas, semicolons or lines;
    each entry is CIDR (192.168.22.0/24) or a single address."""
    if value is None:
        value = ""
    if isinstance(value, (list, tuple)):
        parts = [str(v) for v in value]
    else:
        parts = re.split(r"[,;\s]+", str(value))
    parts = [p.strip() for p in parts if p and p.strip()]
    if len(parts) > MAX_SCAN_SUBNETS:
        raise ValueError("Too many subnets — enter at most %d." % MAX_SCAN_SUBNETS)
    networks, hosts, seen = [], [], set()
    for part in parts:
        if "-" in part and "/" not in part:
            # IP range: 192.168.11.100-120 or 192.168.11.100-192.168.11.120
            lo_s, _, hi_s = part.partition("-")
            try:
                lo = ipaddress.IPv4Address(lo_s.strip())
                hi_s = hi_s.strip()
                hi = (ipaddress.IPv4Address(hi_s) if "." in hi_s else
                      ipaddress.IPv4Address(
                          str(lo).rsplit(".", 1)[0] + "." + hi_s))
            except ValueError:
                raise ValueError(
                    "\u201c%s\u201d is not a valid range. Use a form like "
                    "192.168.11.100-120." % part)
            if int(hi) < int(lo):
                raise ValueError(
                    "\u201c%s\u201d ends before it starts." % part)
            if not any(lo in priv and hi in priv for priv in _PRIVATE_NETS):
                raise ValueError(
                    "\u201c%s\u201d is not a private home-network range." % part)
            networks.append(part)
            for value in range(int(lo), int(hi) + 1):
                host = str(ipaddress.IPv4Address(value))
                if host not in seen:
                    seen.add(host); hosts.append(host)
            if len(hosts) > MAX_SCAN_HOSTS:
                raise ValueError(
                    "That covers more than %d addresses \u2014 narrow the "
                    "scan and try again." % MAX_SCAN_HOSTS)
            continue
        try:
            net = ipaddress.ip_network(part, strict=False)
        except ValueError:
            raise ValueError(
                "\u201c%s\u201d is not valid. Use a subnet like "
                "192.168.22.0/24, a single address like 192.168.11.110, "
                "or a range like 192.168.11.100-120." % part)
        if not isinstance(net, ipaddress.IPv4Network) or not any(
                net.subnet_of(priv) for priv in _PRIVATE_NETS):
            raise ValueError(
                "\u201c%s\u201d is not a private home-network range. "
                "Only 192.168.x.x, 10.x.x.x and 172.16\u201331.x.x subnets "
                "can be scanned." % part)
        if net.prefixlen < 20:
            raise ValueError(
                "\u201c%s\u201d is too wide. Use /20 or narrower "
                "(for example 192.168.22.0/24)." % part)
        networks.append(net)
        for host in net.hosts() if net.prefixlen < 31 else [net.network_address]:
            if str(host) not in seen:
                seen.add(str(host)); hosts.append(str(host))
        if len(hosts) > MAX_SCAN_HOSTS:
            raise ValueError(
                "That covers more than %d addresses — narrow the subnets "
                "and try again." % MAX_SCAN_HOSTS)
    return networks, hosts

def saved_scan_subnets():
    return setting("cast_scan_subnets", "")

def save_scan_subnets(value):
    networks, hosts = parse_scan_subnets(value)
    text = ", ".join(str(n) for n in networks)
    with _db_lock, db() as c:
        c.execute("INSERT INTO settings VALUES('cast_scan_subnets',?)"
                  " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (text,))
    return text, hosts

def kind_counts(devices):
    tvs = sum(1 for d in devices if d.get("kind") == "tv")
    return {"found": len(devices), "found_tvs": tvs,
            "found_speakers": len(devices) - tvs}

def record_last_scan(focus, devices, subnets_text):
    info = kind_counts(devices)
    info.update({"focus": focus, "subnets": subnets_text,
                 "at": int(time.time())})
    try:
        with _db_lock, db() as c:
            c.execute("INSERT INTO settings VALUES('cast_last_scan',?)"
                      " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (json.dumps(info),))
    except Exception:
        pass  # a scan result must never fail because bookkeeping did
    return info

def last_scan():
    try:
        return json.loads(setting("cast_last_scan", "") or "null")
    except ValueError:
        return None

def _unicast_ssdp_locations(host, timeout=0.7):
    locations = set()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.settimeout(0.25)
    try:
        for st in SSDP_TARGETS:
            msg = ("M-SEARCH * HTTP/1.1\r\nHOST: %s:1900\r\n"
                   "MAN: \"ssdp:discover\"\r\nMX: 1\r\nST: %s\r\n\r\n"
                   % (host, st))
            try:
                sock.sendto(msg.encode(), (host, 1900))
            except OSError:
                return locations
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
    return locations

def probe_host(host, timeout=0.7):
    """Find a renderer at one address: unicast SSDP first, then the
    usual description addresses (only where the port answers)."""
    devices, seen = [], set()
    urls = sorted(_unicast_ssdp_locations(host, timeout))
    for port, path in DESCRIPTION_CANDIDATES:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                pass
        except OSError:
            continue
        urls.append("http://%s:%d%s" % (host, port, path))
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        try:
            found = fetch_description(url, timeout=3)
        except Exception:
            continue
        if found:
            devices.extend(found)
            break
    return devices

_cast_scans = {}
_cast_scans_lock = threading.Lock()

def start_cast_scan(hosts, subnets_text, focus="all"):
    scan_id = secrets.token_hex(6)
    state = {"id": scan_id, "status": "running", "subnets": subnets_text,
             "total": len(hosts), "checked": 0, "found": 0, "percent": 0,
             "focus": focus, "found_tvs": 0, "found_speakers": 0,
             "devices": [], "error": "", "cancelled": False}
    with _cast_scans_lock:
        _cast_scans[scan_id] = state
    threading.Thread(target=_run_cast_scan, args=(hosts, state),
                     daemon=True).start()
    return state

def _run_cast_scan(hosts, state):
    found, seen = [], set()
    def add(devices):
        for dev in devices:
            key = dev.get("id") or dev.get("description_url")
            if key in seen:
                continue
            seen.add(key); found.append(dev); remember_device(dev)
        state.update(kind_counts(found))
        state["devices"] = [{"name": display_name(d),
                              "kind": d.get("kind", "speaker"),
                              "model": d.get("model", "")} for d in found]
    try:
        # Default multicast scan runs alongside the wide probe; results merge.
        multi = {}
        def _multi():
            try:
                multi["devices"] = ssdp_discover()
            except Exception:
                multi["devices"] = []
        t = threading.Thread(target=_multi, daemon=True); t.start()
        with ThreadPoolExecutor(max_workers=32) as ex:
            futures = {ex.submit(probe_host, h): h for h in hosts}
            for fut in as_completed(futures):
                if state["cancelled"]:
                    for f in futures:
                        f.cancel()
                    break
                state["checked"] += 1
                state["percent"] = int(100 * state["checked"] / max(1, len(hosts)))
                try:
                    add(fut.result())
                except Exception:
                    pass
        t.join(timeout=8)
        if not state["cancelled"]:
            add(multi.get("devices", []))
        state["percent"] = 100 if not state["cancelled"] else state["percent"]
        state["status"] = "cancelled" if state["cancelled"] else "done"
        state["last_scan"] = record_last_scan(
            state.get("focus", "all"), found, state["subnets"])
    except Exception as exc:
        state["status"] = "error"
        state["error"] = "The wide scan stopped: %s" % exc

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

def didl_metadata(track, uri, mime, art_uri=""):
    title = _xml_escape(track.get("title") or "Track")
    artist = _xml_escape(track.get("artist") or track.get("show") or "")
    album = _xml_escape(track.get("album") or track.get("show") or "")
    dur = _seconds_to_hms(track.get("duration") or 0)
    video = (track.get("media_type") or "audio") == "video"
    cls = ("object.item.videoItem.movie" if video
           else "object.item.audioItem.musicTrack")
    art = ("<upnp:albumArtURI>%s</upnp:albumArtURI>" % _xml_escape(art_uri)
           if art_uri else "")
    return ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/"'
            ' xmlns:dc="http://purl.org/dc/elements/1.1/"'
            ' xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
            '<item id="kirra-%s" parentID="0" restricted="1">'
            '<dc:title>%s</dc:title><dc:creator>%s</dc:creator>'
            '<upnp:artist>%s</upnp:artist><upnp:album>%s</upnp:album>%s'
            '<upnp:class>%s</upnp:class>'
            '<res protocolInfo="http-get:*:%s:*" duration="%s">%s</res>'
            '</item></DIDL-Lite>'
            % (track.get("id", 0), title, artist, artist, album, art, cls,
               mime, dur, _xml_escape(uri)))

def parse_didl(meta):
    """Pull title/artist/album/art out of a renderer's TrackMetaData."""
    out = {"title": "", "artist": "", "album": "", "art_url": ""}
    if not meta:
        return out
    for key, tag in (("title", "dc:title"), ("artist", "upnp:artist"),
                     ("album", "upnp:album"),
                     ("art_url", "upnp:albumArtURI")):
        m = re.search(r"<%s[^>]*>([^<]+)</%s>" % (tag, tag), meta)
        if m:
            out[key] = _xml_unescape(m.group(1).strip())
    if not out["artist"]:
        m = re.search(r"<dc:creator[^>]*>([^<]+)</dc:creator>", meta)
        if m:
            out["artist"] = _xml_unescape(m.group(1).strip())
    return out

def _xml_unescape(text):
    return (text.replace("&lt;", "<").replace("&gt;", ">")
            .replace("&quot;", '"').replace("&apos;", "'")
            .replace("&amp;", "&"))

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
            "SELECT * FROM kirra_rooms ORDER BY sort_order, preset DESC, name")]
        for room in rooms:
            room["members"] = [r[0] for r in c.execute(
                "SELECT device_id FROM kirra_room_members WHERE room_id=? "
                "ORDER BY sort_order, device_id", (room["id"],))]
            room["preset"] = bool(room.get("preset"))
    return rooms

# Group runtime state per Kirra room: who coordinates, who joined in
# sync, who got the stream directly — shown as the sync state display.
_group_state = {}

def kirra_rooms_enriched(polled=None):
    """Rooms plus live sync state for the UI: coordinator, joined/direct
    members, online count, queue position, now playing."""
    polled = {r["id"]: r for r in (polled or [])}
    out = []
    for room in kirra_rooms():
        gs = _group_state.get(room["id"], {})
        members = [polled.get(mid) or {"id": mid, "name": mid,
                                       "online": False}
                   for mid in room["members"]]
        online = [m for m in members if m.get("online")]
        coord = polled.get(gs.get("coordinator") or "")
        st = room_state(gs["coordinator"]) if gs.get("coordinator") else {}
        if not members:
            sync = "empty"
        elif not online:
            sync = "offline"
        elif gs.get("coordinator") and coord and coord.get("state") == "playing":
            sync = "playing-together" if len(online) > 1 else "playing"
        elif gs.get("coordinator"):
            sync = "grouped"
        else:
            sync = "not-grouped"
        room = dict(room)
        room.update({
            "member_names": [m.get("name") for m in members],
            "online_count": len(online),
            "coordinator": coord.get("name") if coord else None,
            "joined": gs.get("joined", []),
            "direct": gs.get("direct", []),
            "sync_state": sync,
            "queue_length": len(st.get("queue") or []),
            "queue_index": st.get("index", -1),
            "now_playing": coord.get("now_playing") if coord else None,
            "state": coord.get("state") if coord else None,
        })
        out.append(room)
    return out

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
        c.execute("UPDATE devices SET custom_name=? WHERE id=?",
                  (name, dev["id"]))
    room_state(dev["id"])["cache"] = None
    return accepted

def forget_device(device_id):
    """Forget a remembered device: removes it and any room membership.
    The device itself is untouched and can be discovered again."""
    with _db_lock, db() as c:
        c.execute("DELETE FROM kirra_room_members WHERE device_id=?",
                  (device_id,))
        cur = c.execute("DELETE FROM devices WHERE id=?", (device_id,))
    _rooms.pop(device_id, None)
    return cur.rowcount > 0

_reconnect_attempts = {}

def reconnect_device(dev):
    """Remembered-device auto-reconnect: re-read the description at the
    last known address and repair control URLs (device rebooted, port
    changed). Throttled so an offline device is not hammered."""
    now = time.time()
    if now - _reconnect_attempts.get(dev["id"], 0) < 30:
        return None
    _reconnect_attempts[dev["id"]] = now
    try:
        found = fetch_description(dev["description_url"], timeout=2)
    except Exception:
        return None
    for fresh in found:
        if fresh["id"] == dev["id"] or len(found) == 1:
            fresh["id"] = dev["id"]
            remember_device(fresh, manual=bool(dev.get("manual")))
            return get_device(dev["id"])
    return None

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
    info = {"id": dev["id"], "name": display_name(dev),
            "device_name": dev["name"], "model": dev.get("model", ""),
            "manufacturer": dev.get("manufacturer", ""),
            "kind": device_kind(dev),
            "supports_video": device_supports_video(dev),
            "online": False, "last_seen": dev.get("last_seen", 0),
            "state": "offline", "volume": None, "muted": False,
            "now_playing": None, "position": 0, "duration": 0,
            "progress_pct": 0,
            "queue_length": len(st["queue"]), "queue_index": st["index"],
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
        if info["duration"] > 0:
            info["progress_pct"] = round(
                100 * min(info["position"], info["duration"])
                / info["duration"], 1)
        meta = parse_didl(position.get("TrackMetaData", ""))
        if uri:
            np = {"title": meta["title"], "artist": meta["artist"],
                  "album": meta["album"], "art_url": meta["art_url"],
                  "uri": uri, "media_type": "audio", "track_id": None}
            # Our own stream: enrich from the library (art/title/artist).
            m = re.search(r"/stream/(\d+)", uri)
            if m:
                track = get_track(int(m.group(1)))
                if track:
                    np.update({
                        "title": track.get("title") or np["title"],
                        "artist": track.get("artist") or track.get("show")
                        or np["artist"],
                        "album": track.get("album") or track.get("show")
                        or np["album"],
                        "media_type": track.get("media_type") or "audio",
                        "track_id": track["id"],
                        "art_url": ("/api/tracks/%s/art" % track["id"]
                                    if track.get("art_path") else
                                    "/api/tracks/%s/thumb" % track["id"]
                                    if (track.get("media_type") == "video")
                                    else np["art_url"]),
                    })
            info["now_playing"] = np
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
        # Remembered device not answering: try to repair its control
        # URLs from its description (auto-reconnect), then poll once.
        fresh = reconnect_device(dev)
        if fresh and fresh.get("avtransport_url") != dev.get("avtransport_url"):
            st["cache"] = None
            st["last_poll"] = 0
            return poll_room(fresh, timeout=timeout)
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
    """Point the renderer at a signed stream URL and press play.
    Speakers are audio-only: video to a speaker is refused plainly.
    TVs (DLNA renderers advertising video) get video + audio."""
    video = (track.get("media_type") or "audio") == "video"
    audio_only = video and not device_supports_video(dev)
    if audio_only and not ffmpeg_path():
        raise ValueError(
            "Speakers play audio only, and FFmpeg is needed on the server "
            "to extract this video's audio track. Pick a TV, or install "
            "FFmpeg and try again.")
    transcode = needs_transcode(track) and bool(ffmpeg_path())
    uri = stream_url(base_url, track["id"], transcode and not audio_only,
                     audio_only=audio_only)
    if audio_only:
        mime = "audio/mpeg"
    elif transcode:
        mime = "video/mp4" if video else "audio/mpeg"
    else:
        mime = MIME.get(track.get("format"),
                        "video/mp4" if video else "audio/mpeg")
    art_uri = ""
    if track.get("art_path") or video:
        exp, sig = sign_stream(track["id"], False)
        art_uri = "%s/cast-art/%s?exp=%s&sig=%s" % (
            base_url.rstrip("/"), track["id"], exp, sig)
    soap_call(dev["avtransport_url"], AVT, "SetAVTransportURI", {
        "InstanceID": 0, "CurrentURI": uri,
        "CurrentURIMetaData": didl_metadata(track, uri, mime, art_uri)})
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

def cast_diagnostics(rooms):
    """Plain-words checks for the KirraCast page: what we can see, what
    is remembered but offline, and the usual network traps."""
    online = [r for r in rooms if r.get("online")]
    offline = [r for r in rooms if not r.get("online")]
    tvs = [r for r in online if r.get("kind") == "tv"]
    checks = []
    checks.append({
        "ok": bool(online),
        "label": "Devices answering now",
        "detail": ("%d online (%d TV, %d speaker)" % (
            len(online), len(tvs), len(online) - len(tvs))) if online
        else "Nothing is answering discovery right now."})
    if offline:
        checks.append({
            "ok": False,
            "label": "Remembered but offline",
            "detail": ", ".join(
                "%s (last seen %s)" % (
                    r["name"],
                    time.strftime("%d %b %H:%M",
                                  time.localtime(r.get("last_seen") or 0)))
                for r in offline)
            + ". They reconnect automatically when they come back; "
              "Forget removes one for good."})
    in_docker = os.path.exists("/.dockerenv")
    checks.append({
        "ok": not in_docker,
        "label": "Server networking",
        "detail": ("Running in Docker — the container needs host "
                   "networking to hear speakers/TVs announcing "
                   "themselves (the included docker-compose sets this)."
                   if in_docker else
                   "Running directly on this machine, so discovery can "
                   "hear the local network.")})
    hints = list(NO_SPEAKERS_DIAGNOSTICS)
    hints.append(
        "TVs: switch the TV on and make sure its network/media-sharing "
        "setting is enabled — many TVs only announce themselves while "
        "awake, and some need 'media renderer' or 'DLNA' turned on in "
        "network settings.")
    hints.append(
        "Different network sections (VLANs) and mesh/guest Wi-Fi are "
        "the usual reason a TV or speaker never appears: discovery "
        "announcements do not cross between sections without a "
        "reflector/repeater on the router. Adding by address below "
        "works across sections when routing allows it.")
    return {"checks": checks, "hints": hints,
            "online": len(online), "offline": len(offline),
            "tvs": len(tvs)}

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

# ---------------------------------------------------------------- YouTube
# Watch in KirraPlay (embedded player) and download to your own library
# for content you have the right to keep. Downloads use yt-dlp (upstream,
# credited, never rebranded) when present; it is never installed silently.
# No DRM bypass, no cookie harvesting: age-gated/blocked videos fail with
# a plain message.
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com",
                 "music.youtube.com", "youtube-nocookie.com",
                 "www.youtube-nocookie.com", "youtu.be", "www.youtu.be"}
def _cap_selector(cap):
    # Prefer AVC video + AAC audio: merges cleanly into MP4 and plays in
    # browsers. The old bv*+ba often picked VP9+Opus, which cannot merge
    # into MP4 (download failed where other tools succeeded). Wide
    # fallbacks follow so a format is found whenever one exists.
    return ("bv*[height<=%d][vcodec^=avc1]+ba[acodec^=mp4a]/"
            "bv*[height<=%d]+ba/b[height<=%d]/b" % (cap, cap, cap))

DOWNLOAD_FORMATS = {
    "best": ("Best quality (video + audio)",
             "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/bv*+ba/b"),
    "2160": ("Up to 2160p (4K)", _cap_selector(2160)),
    "1440": ("Up to 1440p", _cap_selector(1440)),
    "1080": ("Up to 1080p", _cap_selector(1080)),
    "720": ("Up to 720p", _cap_selector(720)),
    "480": ("Up to 480p", _cap_selector(480)),
    "360": ("Up to 360p", _cap_selector(360)),
    "audio-mp3": ("Audio only · MP3", "ba/b"),
    "audio-m4a": ("Audio only · M4A", "ba[ext=m4a]/ba/b"),
    "audio-opus": ("Audio only · Opus", "ba[ext=webm]/ba/b"),
}

def parse_youtube_url(raw):
    """Validate a YouTube URL; return ids + watch/embed URLs or None."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parsed = urllib.parse.urlparse(raw)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        return None
    qs = urllib.parse.parse_qs(parsed.query)
    video_id = (qs.get("v") or [""])[0]
    playlist_id = (qs.get("list") or [""])[0]
    parts = [p for p in parsed.path.split("/") if p]
    if host.endswith("youtu.be") and parts:
        video_id = parts[0]
    elif len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
        video_id = parts[1]
    if video_id and not re.fullmatch(r"[\w-]{6,20}", video_id):
        video_id = ""
    if playlist_id and not re.fullmatch(r"[\w-]{6,60}", playlist_id):
        playlist_id = ""
    if not video_id and not playlist_id:
        return None
    return {
        "video_id": video_id, "playlist_id": playlist_id,
        "is_playlist": bool(playlist_id and not video_id),
        "watch_url": ("https://www.youtube.com/watch?v=" + video_id
                      if video_id else
                      "https://www.youtube.com/playlist?list=" + playlist_id),
        "embed_url": ("https://www.youtube-nocookie.com/embed/" + video_id
                      + "?rel=0" if video_id else
                      "https://www.youtube-nocookie.com/embed/videoseries"
                      "?list=" + playlist_id + "&rel=0"),
        "thumbnail": ("https://i.ytimg.com/vi/%s/hqdefault.jpg" % video_id
                      if video_id else ""),
    }

def ytdlp_path():
    """Find yt-dlp: explicit env, KirraPlay data-dir install, then PATH."""
    candidates = [os.environ.get("KIRRAPLAY_YTDLP", ""),
                  os.path.join(HOME, "tools", "yt-dlp-venv", "bin", "yt-dlp"),
                  os.path.join(HOME, "tools", "yt-dlp"),
                  shutil.which("yt-dlp") or ""]
    for cand in candidates:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return ""

_ytdlp_install = {"status": "idle", "progress": 0, "message": ""}
_ytdlp_lock = threading.Lock()

def js_runtime_path():
    """Find deno/node for yt-dlp YouTube challenge checks: explicit env,
    PATH, the KirraPlay data-folder tools (Docker bundle drops deno
    there), then the usual system locations (native bundle). PATH alone
    missed the data-folder deno when the service PATH was minimal, so
    fetch/download failed 'format not available' on hub12 while the
    same build worked on a host with deno on PATH."""
    env = os.environ.get("KIRRAPLAY_JS_RUNTIME", "")
    cands = [("deno", env), ("deno", shutil.which("deno") or ""),
             ("deno", os.path.join(HOME, "tools", "deno")),
             ("deno", "/usr/local/bin/deno"), ("deno", "/usr/bin/deno"),
             ("node", shutil.which("node") or ""),
             ("node", os.path.join(HOME, "tools", "node")),
             ("node", "/usr/local/bin/node"), ("node", "/usr/bin/node")]
    for name, path in cands:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return name, path
    return "", ""

def ytdlp_status():
    path = ytdlp_path()
    version = ""
    if path:
        try:
            out = subprocess.run([path, "--version"], capture_output=True,
                                 text=True, timeout=10)
            version = (out.stdout or "").strip().splitlines()[0] \
                if out.stdout.strip() else ""
        except Exception:
            version = ""
    with _ytdlp_lock:
        install = dict(_ytdlp_install)
    js_name, js_path = js_runtime_path()
    return {"available": bool(path), "version": version, "install": install,
            "js_runtime": js_name, "js_runtime_path": js_path,
            "formats": [{"id": k, "label": v[0]}
                        for k, v in DOWNLOAD_FORMATS.items()],
            "guidance": ("" if path else
                         "The downloader (yt-dlp) is not installed on this "
                         "server yet. An admin can install it into the "
                         "KirraPlay data folder with the button below — "
                         "nothing is installed silently — or install it "
                         "on the server yourself (for example: "
                         "pip install --user yt-dlp) and restart.")}

def start_ytdlp_install():
    with _ytdlp_lock:
        if _ytdlp_install["status"] == "running":
            return dict(_ytdlp_install)
        _ytdlp_install.update(status="running", progress=5,
                              message="Preparing a private install folder…")
    threading.Thread(target=_run_ytdlp_install, daemon=True).start()
    return {"status": "running", "progress": 5}

def _run_ytdlp_install():
    venv = os.path.join(HOME, "tools", "yt-dlp-venv")
    def step(progress, message):
        with _ytdlp_lock:
            _ytdlp_install.update(progress=progress, message=message)
    try:
        os.makedirs(os.path.dirname(venv), exist_ok=True)
        if not os.path.isfile(os.path.join(venv, "bin", "python")):
            step(15, "Creating the install folder (Python environment)…")
            subprocess.run([sys.executable, "-m", "venv", venv],
                           check=True, capture_output=True, text=True,
                           timeout=300)
        step(45, "Downloading the downloader (yt-dlp)…")
        pip = os.path.join(venv, "bin", "pip")
        subprocess.run([pip, "install", "--upgrade", "yt-dlp[default]"],
                       check=True, capture_output=True, text=True,
                       timeout=900)
        if not ytdlp_path():
            raise RuntimeError("install finished but yt-dlp was not found")
        with _ytdlp_lock:
            _ytdlp_install.update(status="done", progress=100,
                                  message="Downloader installed and ready.")
    except Exception as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        with _ytdlp_lock:
            _ytdlp_install.update(
                status="error", progress=0,
                message="Could not install automatically (%s). You can "
                        "install yt-dlp on the server yourself, for "
                        "example: pip install --user yt-dlp, then restart "
                        "KirraPlay Suite." % str(detail).strip()[-200:])

def ytdlp_common_args():
    """Args every yt-dlp call needs on current YouTube: a JavaScript
    runtime (deno/node) + the EJS challenge solver, otherwise formats
    come back missing/storyboard-only and downloads fail with
    'Requested format is not available' even though the video is fine
    (other downloaders bundle this). No cookies, no DRM/age bypass."""
    name, path = js_runtime_path()
    if path:
        return ["--js-runtimes", "%s:%s" % (name, path),
                "--remote-components", "ejs:github"]
    return []

def _ytdlp_json(url, playlist=False, timeout=60):
    cmd = [ytdlp_path(), "--dump-single-json", "--no-warnings",
           "--flat-playlist" if playlist else "--no-playlist"] \
        + ytdlp_common_args() + [url]
    out = subprocess.run(cmd, capture_output=True, text=True,
                         timeout=timeout)
    if out.returncode != 0:
        raise RuntimeError(_plain_ytdlp_error(out.stderr))
    return json.loads(out.stdout)

def _plain_ytdlp_error(stderr):
    text = (stderr or "").strip()
    low = text.lower()
    if "sign in to confirm your age" in low or "age" in low and "restrict" in low:
        return "This video is age-restricted, so it cannot be fetched here."
    if "requested format is not available" in low:
        return ("YouTube did not offer a downloadable format to the "
                "server (often a missing JavaScript runtime for its "
                "challenge checks — install deno or node on the server). "
                "Exact yt-dlp error is in the job log below.")
    if "private video" in low:
        return "This video is private."
    if "video unavailable" in low or "not available" in low:
        return "This video is unavailable (removed, or blocked in this region)."
    if "drm" in low:
        return "This content is DRM-protected and cannot be downloaded."
    tail = text.splitlines()[-1] if text else "unknown error"
    return "Could not fetch this video: " + tail[:240]

def ytdlp_error_detail(stderr, limit=1200):
    """Exact yt-dlp ERROR lines, shown in the UI job log — never hidden."""
    lines = [ln.strip() for ln in (stderr or "").splitlines()
             if "ERROR" in ln or "WARNING" in ln]
    if not lines:
        lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()][-3:]
    return "\n".join(lines)[:limit]


def estimate_sizes(data):
    """Estimated bytes per quality preset from yt-dlp format metadata.
    Uses filesize / filesize_approx; None where YouTube does not say."""
    formats = [f for f in (data.get("formats") or []) if isinstance(f, dict)]
    def size_of(f):
        return f.get("filesize") or f.get("filesize_approx") or None
    def best_audio():
        cands = [f for f in formats if f.get("vcodec") in (None, "none")
                 and f.get("acodec") not in (None, "none") and size_of(f)]
        return max((size_of(f) for f in cands), default=None)
    audio = best_audio()
    out = {}
    for preset in DOWNLOAD_FORMATS:
        if preset.startswith("audio-"):
            out[preset] = audio
            continue
        cap = None if preset == "best" else int(preset)
        vids = [f for f in formats
                if f.get("vcodec") not in (None, "none") and size_of(f)
                and (cap is None or (f.get("height") or 0) <= cap)]
        if not vids:
            out[preset] = None
            continue
        # Prefer the tallest stream at/under the cap, largest size there.
        top = max((f.get("height") or 0) for f in vids)
        vsize = max(size_of(f) for f in vids if (f.get("height") or 0) == top)
        combined = any(f.get("acodec") not in (None, "none")
                       for f in vids if size_of(f) == vsize)
        out[preset] = vsize if combined or not audio else vsize + audio
    return out

def clean_filename_template(template):
    template = (template or "").strip()
    if not template:
        return ""
    if "/" in template or "\\" in template or ".." in template:
        raise ValueError("The file name pattern cannot contain folders "
                         "or '..' — it names the file only.")
    if "%(ext)s" not in template:
        template += ".%(ext)s"
    return template[:200]

def youtube_info(raw_url):
    """Metadata for a pasted URL: yt-dlp when present, else oEmbed."""
    parsed = parse_youtube_url(raw_url)
    if not parsed:
        raise ValueError("That does not look like a YouTube video or "
                         "playlist link. Paste a youtube.com or youtu.be "
                         "address.")
    info = dict(parsed, title="", uploader="", duration=0,
                thumbnail=parsed["thumbnail"], entries=[],
                estimates={}, source="embed-only")
    if ytdlp_path():
        data = _ytdlp_json(parsed["watch_url"],
                           playlist=parsed["is_playlist"])
        info["source"] = "yt-dlp"
        info["title"] = data.get("title") or ""
        info["uploader"] = data.get("uploader") or data.get("channel") or ""
        info["duration"] = data.get("duration") or 0
        info["thumbnail"] = data.get("thumbnail") or info["thumbnail"]
        info["estimates"] = estimate_sizes(data)
        for entry in (data.get("entries") or [])[:100]:
            if not entry:
                continue
            eid = entry.get("id") or ""
            info["entries"].append({
                "video_id": eid, "title": entry.get("title") or eid,
                "duration": entry.get("duration") or 0,
                "uploader": entry.get("uploader") or entry.get("channel") or "",
                "url": entry.get("url") if str(entry.get("url", "")).startswith("http")
                       else "https://www.youtube.com/watch?v=" + eid,
                "thumbnail": "https://i.ytimg.com/vi/%s/hqdefault.jpg" % eid
                             if eid else ""})
        if info["entries"] and not info["title"]:
            info["title"] = "Playlist (%d videos)" % len(info["entries"])
        return info
    # Graceful fallback: public oEmbed gives title/author/thumbnail.
    if parsed["video_id"]:
        try:
            oembed = ("https://www.youtube.com/oembed?format=json&url=" +
                      urllib.parse.quote(parsed["watch_url"], safe=""))
            req = urllib.request.Request(
                oembed, headers={"User-Agent": "KirraPlaySuite/" + VERSION})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
            info.update(title=data.get("title") or "",
                        uploader=data.get("author_name") or "",
                        thumbnail=data.get("thumbnail_url") or info["thumbnail"],
                        source="oembed")
        except Exception:
            pass
    if not info["title"]:
        info["title"] = "YouTube video" if parsed["video_id"] else "YouTube playlist"
    return info


# ------------------------------------------------- watch here (streaming)
# "Watch here" streams through the KirraPlay player, NOT the YouTube
# embed: owners often disable embedding ("This video is unavailable" in
# the iframe) while the video itself is fine. yt-dlp resolves direct
# media URLs; combined audio+video formats are proxied with Range
# support, separate video+audio (typical above 720p) are muxed live by
# FFmpeg into fragmented MP4 (seeking restarts the stream at an offset).
# Embed remains only as an explicit fallback in the UI.
_yt_streams = {}
_embed_files = {}  # token -> {path, expires} File Browser preview
_yt_streams_lock = threading.Lock()
YT_STREAM_TTL = 2 * 3600

def _yt_upstream_ok(url):
    try:
        parsed = urllib.parse.urlparse(url or "")
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and (host == "googlevideo.com" or
                                     host.endswith(".googlevideo.com")):
        return True
    # Tests only: allow a loopback mock upstream when explicitly enabled.
    return (os.environ.get("KIRRAPLAY_YT_STREAM_ALLOW_LOCAL") == "1"
            and host in ("127.0.0.1", "localhost"))

def _yt_watch_cap(format_choice):
    if format_choice in DOWNLOAD_FORMATS and format_choice.isdigit():
        return min(int(format_choice), 1080)
    return 1080

def pick_youtube_stream(formats, cap=1080):
    """Choose playable stream(s). Returns dict or None.
    Prefer separate AVC+AAC up to cap (mux) when taller than the best
    combined format; otherwise the best combined MP4/WebM (proxy)."""
    def ok(f):
        return (isinstance(f, dict) and f.get("url")
                and _yt_upstream_ok(f["url"])
                and f.get("protocol") in (None, "https", "http")
                and f.get("vcodec") not in (None, "none")
                and (f.get("height") or 0) <= cap
                and (f.get("ext") or "") in ("mp4", "webm", "m4v"))
    vids = [f for f in formats if ok(f)]
    combined = [f for f in vids if f.get("acodec") not in (None, "none")]
    separate = [f for f in vids if f.get("acodec") in (None, "none")
                and str(f.get("vcodec") or "").startswith("avc1")]
    audios = [f for f in formats if isinstance(f, dict) and f.get("url")
              and _yt_upstream_ok(f["url"])
              and f.get("vcodec") in (None, "none")
              and str(f.get("acodec") or "").startswith("mp4a")]
    def rank(f):  # tallest, then AVC/MP4 (widest browser support)
        return ((f.get("height") or 0),
                1 if str(f.get("vcodec") or "").startswith("avc1") else 0,
                f.get("tbr") or 0)
    best_combined = max(combined, key=rank, default=None)
    best_separate = max(separate, key=rank, default=None)
    best_audio = max(audios, key=lambda f: f.get("abr") or f.get("tbr") or 0,
                     default=None)
    if (best_separate and best_audio and ffmpeg_path() and
            (not best_combined or
             (best_separate.get("height") or 0) >
             (best_combined.get("height") or 0))):
        return {"mode": "mux", "video": best_separate, "audio": best_audio,
                "height": best_separate.get("height") or 0}
    if best_combined:
        return {"mode": "direct", "video": best_combined, "audio": None,
                "height": best_combined.get("height") or 0}
    if best_separate and best_audio and ffmpeg_path():
        return {"mode": "mux", "video": best_separate, "audio": best_audio,
                "height": best_separate.get("height") or 0}
    return None

def _yt_expiry(urls):
    exp = int(time.time()) + YT_STREAM_TTL
    for url in urls:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        try:
            exp = min(exp, int((qs.get("expire") or [exp])[0]))
        except (TypeError, ValueError):
            pass
    return exp

def resolve_youtube_stream(raw_url, format_choice="1080"):
    parsed = parse_youtube_url(raw_url)
    if not parsed or not parsed["video_id"]:
        raise ValueError("Paste a single YouTube video link to watch here "
                         "(playlists: use Watch on one video).")
    if not ytdlp_path():
        raise ValueError("Watching here needs yt-dlp on the server — an "
                         "admin can install it from the YouTube card. "
                         "The embedded player is offered as a fallback.")
    data = _ytdlp_json(parsed["watch_url"])
    if data.get("is_live"):
        raise ValueError("This is a live stream — KirraPlay cannot stream "
                         "it directly yet; use the embedded player "
                         "fallback or watch on YouTube.")
    cap = _yt_watch_cap(format_choice)
    picked = pick_youtube_stream(data.get("formats") or [], cap)
    if not picked:
        raise ValueError("YouTube offered no browser-playable stream for "
                         "this video (it may need a JavaScript runtime — "
                         "deno or node — on the server). Try Download, "
                         "or the embedded player fallback.")
    token = secrets.token_urlsafe(24)
    urls = [picked["video"]["url"]] + \
        ([picked["audio"]["url"]] if picked["audio"] else [])
    session = {
        "watch_url": parsed["watch_url"], "format_choice": format_choice,
        "title": data.get("title") or "YouTube video",
        "duration": data.get("duration") or 0,
        "mode": picked["mode"], "height": picked["height"],
        "video_url": picked["video"]["url"],
        "audio_url": picked["audio"]["url"] if picked["audio"] else "",
        "headers": picked["video"].get("http_headers") or {},
        "content_type": "video/mp4" if picked["mode"] == "mux" or
                        (picked["video"].get("ext") or "mp4") == "mp4"
                        else "video/webm",
        "expires": _yt_expiry(urls)}
    with _yt_streams_lock:
        # Prune expired sessions so the map cannot grow forever.
        now = int(time.time())
        for key in [k for k, v in _yt_streams.items()
                    if v["expires"] < now - 3600]:
            _yt_streams.pop(key, None)
        _yt_streams[token] = session
    return {"stream_url": "/yt-stream/" + token, "mode": session["mode"],
            "height": session["height"], "title": session["title"],
            "duration": session["duration"], "expires": session["expires"],
            "seek": "range" if session["mode"] == "direct" else "restart"}

def _refresh_yt_session(token):
    """Re-resolve expired upstream URLs in place (same token)."""
    with _yt_streams_lock:
        old = dict(_yt_streams.get(token) or {})
    if not old:
        return None
    fresh = resolve_youtube_stream(old["watch_url"], old["format_choice"])
    new_token = fresh["stream_url"].rsplit("/", 1)[1]
    with _yt_streams_lock:
        session = _yt_streams.pop(new_token, None)
        if session:
            _yt_streams[token] = session
    return session

# ------------------------------------------------------------ download queue
_download_procs = {}
_download_lock = threading.Lock()
_download_wake = threading.Event()

def download_dict(row):
    d = dict(row)
    d["format_label"] = DOWNLOAD_FORMATS.get(
        d["format_choice"], ("", ""))[0] or d["format_choice"]
    return d

def queue_downloads(user, items, format_choice, library_id,
                    filename_template=""):
    """Create queued jobs; returns list of job dicts. items: [{url,title,
    thumbnail,duration}] already validated as YouTube URLs."""
    if format_choice not in DOWNLOAD_FORMATS:
        raise ValueError("Choose a download format.")
    filename_template = clean_filename_template(filename_template)
    if not ytdlp_path():
        raise ValueError("The downloader (yt-dlp) is not installed yet — "
                         "an admin can install it from the YouTube card.")
    with db() as c:
        lib = None
        if library_id:
            lib = c.execute("SELECT * FROM libraries WHERE id=?",
                            (library_id,)).fetchone()
            if not lib:
                raise ValueError("That library folder no longer exists.")
        else:
            lib = c.execute("SELECT * FROM libraries ORDER BY id LIMIT 1").fetchone()
    if not lib:
        dest = os.path.join(HOME, "downloads")
        os.makedirs(dest, exist_ok=True)
        with _db_lock, db() as c:
            cur = c.execute("INSERT INTO libraries(name,path,kind) "
                            "VALUES('Downloads',?,'mixed')", (dest,))
            lib_id = cur.lastrowid
        lib = {"id": lib_id, "path": dest, "name": "Downloads"}
    if not os.path.isdir(lib["path"]):
        raise ValueError("The chosen library folder is not reachable.")
    jobs = []
    with _db_lock, db() as c:
        for item in items[:100]:
            parsed = parse_youtube_url(item.get("url") or "")
            if not parsed or not parsed["video_id"]:
                continue
            cur = c.execute(
                "INSERT INTO downloads(user_id,url,video_id,title,thumbnail,"
                "duration,format_choice,library_id,dest_path,status,"
                "filename_template,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,'queued',?,?)",
                (user["id"], parsed["watch_url"], parsed["video_id"],
                 (item.get("title") or "")[:300], item.get("thumbnail") or
                 parsed["thumbnail"], float(item.get("duration") or 0),
                 format_choice, lib["id"], lib["path"], filename_template,
                 int(time.time())))
            jobs.append(cur.lastrowid)
    if not jobs:
        raise ValueError("No downloadable video link was found in that paste.")
    audit(user["username"], "youtube_download_queued",
          "%d job(s), %s -> %s" % (len(jobs), format_choice, lib["path"]))
    _download_wake.set()
    with db() as c:
        return [download_dict(r) for r in c.execute(
            "SELECT * FROM downloads WHERE id IN (%s) ORDER BY id" %
            ",".join("?" * len(jobs)), jobs)]

def _update_download(job_id, **fields):
    if not fields:
        return
    cols = ", ".join("%s=?" % k for k in fields)
    with _db_lock, db() as c:
        c.execute("UPDATE downloads SET %s WHERE id=?" % cols,
                  tuple(fields.values()) + (job_id,))

def _download_cmd(job, fallback=False):
    # Fallback retry: simplest combined format, no merge — for videos
    # whose separate streams/merge fail where a combined file exists.
    fmt = ("b[ext=mp4]/b" if fallback and
           not job["format_choice"].startswith("audio-")
           else DOWNLOAD_FORMATS[job["format_choice"]][1])
    cmd = [ytdlp_path(), "--no-playlist", "--newline", "--no-warnings",
           "--progress", "-f", fmt] + ytdlp_common_args() + [
           "-o", os.path.join(job["dest_path"],
                              job.get("filename_template") or
                              "%(title).180B [%(id)s].%(ext)s"),
           "--print", "after_move:filepath", "--no-simulate"]
    if job["format_choice"].startswith("audio-"):
        cmd += ["-x", "--audio-format",
                {"audio-mp3": "mp3", "audio-opus": "opus"}.get(
                    job["format_choice"], "m4a"),
                "--audio-quality", "0"]
    elif not fallback:
        cmd += ["--merge-output-format", "mp4"]
    if ffmpeg_path():
        cmd += ["--ffmpeg-location", ffmpeg_path()]
    cmd.append(job["url"])
    return cmd

_PROGRESS_RE = re.compile(
    r"\[download\]\s+([\d.]+)%(?:\s+of\s+~?\s*[\d.]+\w+)?"
    r"(?:\s+at\s+(\S+))?(?:\s+ETA\s+(\S+))?")

def _run_download(job):
    code, tail, file_path = _run_download_attempt(job, fallback=False)
    if code not in (0, None) and not job["format_choice"].startswith("audio-"):
        joined = "\n".join(tail).lower()
        if any(k in joined for k in ("requested format", "merge",
                                     "postprocessing", "ffmpeg")):
            _update_download(job["id"], status="downloading", progress=0,
                             error="First format failed; retrying with a "
                                   "simpler combined format…")
            code2, tail2, file2 = _run_download_attempt(job, fallback=True)
            if code2 == 0:
                code, tail, file_path = code2, tail2, file2
            else:
                tail = tail + ["--- retry with combined format ---"] + tail2
    _finish_download(job, code, tail, file_path)

def _run_download_attempt(job, fallback=False):
    _update_download(job["id"], status="downloading", progress=0,
                     error="" if not fallback else
                     "Retrying with a simpler combined format…")
    file_path, tail = "", []
    try:
        proc = subprocess.Popen(_download_cmd(job, fallback=fallback),
                                stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True)
    except Exception as exc:
        return None, ["Could not start the downloader: %s" % exc], ""
    with _download_lock:
        _download_procs[job["id"]] = proc
    last_write = 0.0
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            tail.append(line)
            tail = tail[-30:]
            m = _PROGRESS_RE.search(line)
            if m:
                now = time.time()
                if now - last_write >= 1.0:
                    last_write = now
                    _update_download(
                        job["id"], progress=float(m.group(1)),
                        speed=m.group(2) or "", eta=m.group(3) or "")
            elif "[ExtractAudio]" in line or "[Merger]" in line:
                _update_download(job["id"], status="converting",
                                 progress=99, speed="", eta="")
            elif os.path.isfile(line) and \
                    os.path.abspath(line).startswith(
                        os.path.abspath(job["dest_path"])):
                file_path = line
        code = proc.wait()
    finally:
        with _download_lock:
            _download_procs.pop(job["id"], None)
    return code, tail, file_path

def _finish_download(job, code, tail, file_path):
    with db() as c:
        current = c.execute("SELECT status FROM downloads WHERE id=?",
                            (job["id"],)).fetchone()
    if current and current["status"] == "cancelled":
        _cleanup_partials(job)
        return
    if code != 0:
        detail = ytdlp_error_detail("\n".join(tail))
        _update_download(
            job["id"], status="error", progress=0,
            error=_plain_ytdlp_error("\n".join(tail)) +
                  ("\nJob log (exact yt-dlp output):\n" + detail
                   if detail else ""),
            finished_at=int(time.time()))
        _cleanup_partials(job)
        return
    if not file_path:   # fall back: newest media file in the folder
        try:
            cands = [os.path.join(job["dest_path"], n)
                     for n in os.listdir(job["dest_path"])
                     if os.path.splitext(n)[1].lower() in MEDIA_EXTS]
            if cands:
                file_path = max(cands, key=os.path.getmtime)
        except OSError:
            pass
    title = job["title"]
    if file_path and not title:
        title = os.path.splitext(os.path.basename(file_path))[0]
    _update_download(job["id"], status="done", progress=100, speed="",
                     eta="", file_path=file_path, title=title,
                     finished_at=int(time.time()))
    if job["library_id"]:
        start_scan(job["library_id"])   # appears in KirraMedia

def _cleanup_partials(job):
    try:
        for name in os.listdir(job["dest_path"]):
            if job["video_id"] in name and name.endswith((".part", ".ytdl")):
                try:
                    os.remove(os.path.join(job["dest_path"], name))
                except OSError:
                    pass
    except OSError:
        pass

def cancel_download(job_id):
    with _download_lock:
        proc = _download_procs.get(job_id)
    _update_download(job_id, status="cancelled", speed="", eta="",
                     finished_at=int(time.time()))
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

def _download_worker():
    while True:
        with db() as c:
            row = c.execute(
                "SELECT * FROM downloads WHERE status='queued' "
                "ORDER BY id LIMIT 1").fetchone()
        if row:
            _run_download(dict(row))
            continue
        _download_wake.wait(timeout=30)
        _download_wake.clear()

_download_worker_started = False

def ensure_download_worker():
    global _download_worker_started
    with _download_lock:
        if _download_worker_started:
            return
        _download_worker_started = True
    # Jobs left mid-flight by a restart go back to the queue.
    with _db_lock, db() as c:
        c.execute("UPDATE downloads SET status='queued', progress=0 "
                  "WHERE status IN ('downloading','converting')")
    threading.Thread(target=_download_worker, daemon=True).start()
    _download_wake.set()


# ------------------------------------------- Jellyfin-compatible API layer
# Compatibility layer so existing media-client apps that speak the
# Jellyfin client API can browse/play a KirraMedia library. Reference
# only: this is KirraMedia, not that project — no branding, no fork,
# upstream credited in docs/JELLYFIN-COMPAT.md with honest limits.
# Auth reuses KirraPlay accounts/sessions (token = session token).
import uuid as _uuid
_JF_NS = _uuid.UUID("6b697272-612d-4d65-6469-612d73756974")  # "kirra-media-suit"

def jf_id(kind, key):
    return _uuid.uuid5(_JF_NS, "%s:%s" % (kind, key)).hex

def jf_server_id():
    return jf_id("server", setting("stream_secret")[:16] or "kirramedia")

def jf_parse_id(raw):
    """Map a client item id back to (kind, key) by scanning known ids."""
    raw = (raw or "").replace("-", "").lower()
    with db() as c:
        for row in c.execute("SELECT id FROM libraries"):
            if jf_id("library", row["id"]) == raw:
                return ("library", row["id"])
        for row in c.execute("SELECT id FROM tracks"):
            if jf_id("track", row["id"]) == raw:
                return ("track", row["id"])
    return (None, None)

def jf_user_dto(user):
    return {"Id": jf_id("user", user["id"]), "Name": user["username"],
            "ServerId": jf_server_id(),
            "HasPassword": bool(user.get("password_hash")),
            "Policy": {"IsAdministrator": bool(user["is_admin"]),
                       "IsDisabled": False, "EnableMediaPlayback": True,
                       "EnableAllFolders": True},
            "Configuration": {"PlayDefaultAudioTrack": True,
                              "SubtitleLanguagePreference": "",
                              "DisplayMissingEpisodes": False}}

def jf_view_dto(lib):
    kind = lib.get("kind") or "mixed"
    ctype = {"movies": "movies", "shows": "tvshows",
             "music": "music"}.get(kind, "mixed")
    return {"Id": jf_id("library", lib["id"]), "Name": lib["name"],
            "ServerId": jf_server_id(), "Type": "CollectionFolder",
            "CollectionType": ctype, "IsFolder": True,
            "MediaType": "Unknown", "ImageTags": {}}

def jf_item_dto(track, state=None):
    state = state or {}
    is_video = (track.get("media_type") or "audio") == "video"
    if is_video and track.get("show"):
        itype = "Episode"
    elif is_video:
        itype = "Movie"
    else:
        itype = "Audio"
    duration = track.get("duration") or 0
    position = state.get("position") or 0
    dto = {
        "Id": jf_id("track", track["id"]),
        "Name": track.get("title") or "Untitled",
        "ServerId": jf_server_id(), "Type": itype,
        "MediaType": "Video" if is_video else "Audio",
        "IsFolder": False, "IsPlaceHolder": False,
        "RunTimeTicks": int(duration * 10_000_000) if duration else None,
        "ProductionYear": track.get("year") or None,
        "ParentId": jf_id("library", track["library_id"]),
        "ImageTags": ({"Primary": jf_id("img", track["id"])}
                      if is_video or track.get("art_path") else {}),
        "BackdropImageTags": [],
        "UserData": {
            "PlaybackPositionTicks": int(position * 10_000_000),
            "PlayCount": state.get("play_count") or 0,
            "IsFavorite": bool(state.get("favorite")),
            "Played": bool(state.get("played")),
            "Key": str(track["id"])},
        "MediaSources": [{
            "Id": jf_id("track", track["id"]),
            "Name": track.get("title") or "Untitled",
            "Container": (track.get("format") or "").lstrip("."),
            "Size": track.get("size") or None,
            "RunTimeTicks": int(duration * 10_000_000) if duration else None,
            "SupportsDirectPlay": True, "SupportsDirectStream": True,
            "SupportsTranscoding": bool(ffmpeg_path()),
            "MediaStreams": _jf_streams(track)}],
        "MediaStreams": _jf_streams(track),
    }
    if itype == "Episode":
        dto.update(SeriesName=track.get("show") or "",
                   SeasonName="Season %s" % (track.get("season") or 1),
                   IndexNumber=track.get("episode") or None,
                   ParentIndexNumber=track.get("season") or None)
    if itype == "Audio":
        dto.update(Artists=[track["artist"]] if track.get("artist") else [],
                   AlbumArtist=track.get("artist") or "",
                   Album=track.get("album") or "",
                   IndexNumber=track.get("track_no") or None,
                   Genres=[track["genre"]] if track.get("genre") else [])
    return dto

def _jf_streams(track):
    is_video = (track.get("media_type") or "audio") == "video"
    streams = []
    if is_video:
        streams.append({"Type": "Video", "Index": 0,
                        "Codec": track.get("video_codec") or "",
                        "Width": track.get("width") or None,
                        "Height": track.get("height") or None,
                        "IsDefault": True})
    streams.append({"Type": "Audio", "Index": len(streams),
                    "Codec": track.get("audio_codec") or
                    (track.get("format") or "").lstrip("."),
                    "IsDefault": True})
    return streams

def jf_query_items(user, qs):
    """Browse/search honouring the params real clients send."""
    def q(name, default=""):
        for k, v in qs.items():
            if k.lower() == name.lower():
                return v[0]
        return default
    parent = q("ParentId")
    search = q("SearchTerm").lower()
    types = {t.strip().lower() for t in q("IncludeItemTypes").split(",") if t.strip()}
    start = max(0, int(q("StartIndex", "0") or 0))
    limit = int(q("Limit", "0") or 0)
    filters = {f.strip().lower() for f in q("Filters").split(",") if f.strip()}
    with db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM tracks ORDER BY show, season, episode, "
            "artist, album, track_no, title")]
        libs = [dict(r) for r in c.execute("SELECT * FROM libraries ORDER BY name")]
    if parent:
        kind, key = jf_parse_id(parent)
        if kind == "library":
            rows = [r for r in rows if r["library_id"] == key]
        elif kind == "track":
            rows = [r for r in rows if r["id"] == key]
        else:
            rows = []
    states = user_states(user["id"])
    out = []
    for track in rows:
        dto = jf_item_dto(track, states.get(track["id"], {}))
        if types and dto["Type"].lower() not in types:
            continue
        if search and search not in " ".join(
                str(track.get(k) or "") for k in
                ("title", "artist", "album", "show", "genre")).lower():
            continue
        if "isfavorite" in filters and not dto["UserData"]["IsFavorite"]:
            continue
        if "isunplayed" in filters and dto["UserData"]["Played"]:
            continue
        if "isresumable" in filters and not dto["UserData"]["PlaybackPositionTicks"]:
            continue
        out.append(dto)
    total = len(out)
    if limit:
        out = out[start:start + limit]
    elif start:
        out = out[start:]
    return {"Items": out, "TotalRecordCount": total, "StartIndex": start}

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

    def jf_token(self, qs=None):
        auth = self.headers.get("Authorization") or \
            self.headers.get("X-Emby-Authorization") or ""
        m = re.search(r'Token="?([^",]+)"?', auth)
        if m:
            return m.group(1)
        if self.headers.get("X-Emby-Token"):
            return self.headers["X-Emby-Token"]
        if qs:
            for k in ("api_key", "ApiKey"):
                if qs.get(k):
                    return qs[k][0]
        return ""

    def jf_user(self, qs=None):
        return session_user(self.jf_token(qs)) or self.current_user()

    def jf_require(self, qs=None):
        user = self.jf_user(qs)
        if not user:
            self.send_error_json(401, "Please sign in")
        return user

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

    def _cookie_attrs(self):
        # Behind the KirraNAS HTTPS proxy (Gatekeeper iframe, possibly
        # NAS hostname vs app IP = cross-site) SameSite=Lax cookies are
        # dropped in the frame and SSO loops back to loading/login.
        # Forwarded-https requests get SameSite=None; Secure; direct
        # LAN HTTP keeps Lax (None requires Secure).
        if (self.headers.get("X-Forwarded-Proto") or "").lower() == "https":
            return "SameSite=None; Secure"
        return "SameSite=Lax"

    def login_cookie(self, user_id):
        token = new_session(user_id)
        return {"Set-Cookie": "kirra_session=%s; Path=/; HttpOnly; "
                "%s; Max-Age=%d" % (token, self._cookie_attrs(),
                                    SESSION_DAYS * 86400)}

    def public_base(self, toward_host=None):
        configured = os.environ.get("KIRRAPLAY_PUBLIC_URL", "")
        if configured:
            return configured.rstrip("/")
        port = self.server.server_address[1]
        if toward_host:
            return "http://%s:%s" % (local_ip_toward(toward_host), port)
        # Behind the KirraNAS HTTPS proxy Host is rewritten to
        # 127.0.0.1:<backend>; the public address is in
        # X-Forwarded-Host/Proto. Ignoring it built
        # http://127.0.0.1:8772 redirect/stream URLs (SSO loop,
        # broken download/stream links over HTTPS).
        fwd_host = (self.headers.get("X-Forwarded-Host") or "").strip()
        fwd_proto = (self.headers.get("X-Forwarded-Proto") or "").strip()
        if fwd_host and fwd_proto in ("http", "https"):
            return "%s://%s" % (fwd_proto, fwd_host)
        host = self.headers.get("Host") or ("127.0.0.1:%s" % port)
        return "http://" + host


    def jf_route(self, path, qs, method):
        """Jellyfin-compatible client API (see docs/JELLYFIN-COMPAT.md).
        Returns True when handled. Paths are case-insensitive, as real
        clients vary. KirraMedia branding throughout."""
        low = path.lower().rstrip("/") or "/"
        jf_prefixes = ("/system/", "/users", "/userviews", "/items",
                       "/videos/", "/audio/", "/sessions", "/search/")
        if not low.startswith(jf_prefixes):
            return False
        body = {}
        if method in ("POST", "PUT"):
            body = self.read_json()
        def bget(*names):
            for n in names:
                for k, v in body.items():
                    if k.lower() == n.lower():
                        return v
            return None
        # --- public info / auth ---
        if low == "/system/info/public" and method == "GET":
            self.send_json({
                "LocalAddress": self.public_base(),
                "ServerName": "KirraMedia", "Version": VERSION,
                "ProductName": "KirraMedia", "Id": jf_server_id(),
                "StartupWizardCompleted": user_count() > 0})
            return True
        if low == "/users/authenticatebyname" and method == "POST":
            username = str(bget("Username") or "")
            password = str(bget("Pw") or bget("Password") or "")
            if login_locked(username):
                self.send_error_json(401, "Too many failed sign-ins — wait a few minutes")
                return True
            with db() as c:
                row = c.execute("SELECT * FROM users WHERE username=?",
                                (username,)).fetchone()
            user = dict(row) if row else None
            ok = bool(user and user["password_hash"] and
                      check_password(password, user["password_hash"]))
            record_login(username, ok)
            if not ok:
                self.send_error_json(401, "Invalid username or password")
                return True
            token = new_session(user["id"])
            audit(username, "jellyfin_compat_login")
            self.send_json({
                "User": jf_user_dto(user), "AccessToken": token,
                "ServerId": jf_server_id(),
                "SessionInfo": {"Id": jf_id("session", token[:12]),
                                "UserId": jf_id("user", user["id"]),
                                "UserName": username,
                                "ServerId": jf_server_id(),
                                "Client": "KirraMedia compat",
                                "SupportsRemoteControl": False}})
            return True
        user = self.jf_require(qs)
        if not user:
            return True
        states = None
        def item_dto(track):
            return jf_item_dto(track, user_states(user["id"]).get(track["id"], {}))
        if low == "/system/info" and method == "GET":
            self.send_json({"ServerName": "KirraMedia", "Version": VERSION,
                            "ProductName": "KirraMedia",
                            "Id": jf_server_id(),
                            "LocalAddress": self.public_base(),
                            "HasPendingRestart": False,
                            "HasUpdateAvailable": False})
            return True
        if low == "/users/me" and method == "GET":
            self.send_json(jf_user_dto(user)); return True
        m = re.match(r"^/users/([0-9a-f-]+)(/views)?$", low)
        if m and method == "GET":
            if m.group(2):
                with db() as c:
                    libs = [dict(r) for r in c.execute(
                        "SELECT * FROM libraries ORDER BY name")]
                items = [jf_view_dto(l) for l in libs]
                self.send_json({"Items": items,
                                "TotalRecordCount": len(items),
                                "StartIndex": 0})
            else:
                self.send_json(jf_user_dto(user))
            return True
        if low == "/userviews" and method == "GET":
            with db() as c:
                libs = [dict(r) for r in c.execute(
                    "SELECT * FROM libraries ORDER BY name")]
            items = [jf_view_dto(l) for l in libs]
            self.send_json({"Items": items, "TotalRecordCount": len(items),
                            "StartIndex": 0})
            return True
        # --- items browse/search/detail ---
        if (low == "/items" or re.match(r"^/users/[0-9a-f-]+/items$", low)) \
                and method == "GET":
            self.send_json(jf_query_items(user, qs)); return True
        if re.match(r"^/users/[0-9a-f-]+/items/(resume|latest)$", low) \
                and method == "GET":
            q = dict(qs)
            if low.endswith("/resume"):
                q["Filters"] = ["IsResumable"]
            result = jf_query_items(user, q)
            self.send_json(result["Items"] if low.endswith("/latest")
                           else result)
            return True
        m = re.match(r"^(?:/users/[0-9a-f-]+)?/items/([0-9a-f-]+)$", low)
        if m and method == "GET":
            kind, key = jf_parse_id(m.group(1))
            if kind == "track":
                track = get_track(key)
                if track:
                    self.send_json(item_dto(track)); return True
            if kind == "library":
                with db() as c:
                    lib = c.execute("SELECT * FROM libraries WHERE id=?",
                                    (key,)).fetchone()
                if lib:
                    self.send_json(jf_view_dto(dict(lib))); return True
            self.send_error_json(404, "Item not found"); return True
        m = re.match(r"^/items/([0-9a-f-]+)/images/(\w+)$", low)
        if m and method == "GET":
            kind, key = jf_parse_id(m.group(1))
            track = get_track(key) if kind == "track" else None
            if track and track.get("art_path"):
                self.api_art(key)
            elif track and (track.get("media_type") or "") == "video":
                self.api_thumb(key)
            else:
                self.send_error_json(404, "No image for that item")
            return True
        if low == "/search/hints" and method == "GET":
            result = jf_query_items(user, qs)
            self.send_json({"SearchHints": [
                {"Id": i["Id"], "Name": i["Name"], "Type": i["Type"],
                 "MediaType": i["MediaType"]} for i in result["Items"]],
                "TotalRecordCount": result["TotalRecordCount"]})
            return True
        # --- playback info + streams ---
        m = re.match(r"^/items/([0-9a-f-]+)/playbackinfo$", low)
        if m and method in ("GET", "POST"):
            kind, key = jf_parse_id(m.group(1))
            track = get_track(key) if kind == "track" else None
            if not track:
                self.send_error_json(404, "Item not found"); return True
            dto = item_dto(track)
            self.send_json({"MediaSources": dto["MediaSources"],
                            "PlaySessionId": jf_id("playsession", key)})
            return True
        m = re.match(r"^/(videos|audio)/([0-9a-f-]+)/stream(?:\.\w+)?$", low)
        if m and method == "GET":
            kind, key = jf_parse_id(m.group(2))
            track = get_track(key) if kind == "track" else None
            if not track or not os.path.isfile(track["path"]):
                self.send_error_json(404, "Item not found"); return True
            self.stream_file(track); return True
        # --- progress / favourites / watched ---
        if low in ("/sessions/playing", "/sessions/playing/progress",
                   "/sessions/playing/stopped") and method == "POST":
            kind, key = jf_parse_id(str(bget("ItemId") or ""))
            if kind == "track":
                ticks = bget("PositionTicks") or 0
                position = float(ticks) / 10_000_000
                track = get_track(key)
                duration = (track or {}).get("duration") or 0
                with _db_lock, db() as c:
                    c.execute(
                        "INSERT INTO progress VALUES(?,?,?,?,?) "
                        "ON CONFLICT(user_id,track_id) DO UPDATE SET "
                        "position=?,duration=?,played_at=?",
                        (user["id"], key, position, duration,
                         int(time.time()), position, duration,
                         int(time.time())))
                    if low.endswith("/stopped"):
                        played = 1 if duration and position >= 0.9 * duration else 0
                        c.execute(
                            "INSERT INTO user_state(user_id,track_id,played,"
                            "play_count,last_played) VALUES(?,?,?,1,?) "
                            "ON CONFLICT(user_id,track_id) DO UPDATE SET "
                            "played=MAX(played,?),play_count=play_count+1,"
                            "last_played=?",
                            (user["id"], key, played, int(time.time()),
                             played, int(time.time())))
            self.send_response(204); self.send_header("Content-Length", "0")
            self.end_headers(); return True
        m = re.match(r"^/users/[0-9a-f-]+/(favoriteitems|playeditems)/([0-9a-f-]+)$", low)
        if m and method in ("POST", "DELETE"):
            kind, key = jf_parse_id(m.group(2))
            if kind != "track":
                self.send_error_json(404, "Item not found"); return True
            col = "favorite" if m.group(1) == "favoriteitems" else "played"
            value = 1 if method == "POST" else 0
            with _db_lock, db() as c:
                c.execute(
                    "INSERT INTO user_state(user_id,track_id,%s) VALUES(?,?,?) "
                    "ON CONFLICT(user_id,track_id) DO UPDATE SET %s=?" % (col, col),
                    (user["id"], key, value, value))
            track = get_track(key)
            self.send_json(item_dto(track)["UserData"]); return True
        self.send_error_json(404, "Not supported by the KirraMedia "
                             "compatibility layer yet")
        return True

    # routing -------------------------------------------------------------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path, qs = parsed.path, urllib.parse.parse_qs(parsed.query)
        try:
            if path.startswith("/stream/"):
                return self.handle_stream(path, qs)
            if path.startswith("/embed-stream/"):
                return self.handle_embed_stream(path)
            if path.startswith("/yt-stream/"):
                return self.handle_yt_stream(path, qs)
            if self.jf_route(path, qs, "GET"):
                return
            if path.startswith("/cast-art/"):
                return self.handle_cast_art(path, qs)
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
            if self.jf_route(parsed.path,
                             urllib.parse.parse_qs(parsed.query), "POST"):
                return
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
            if self.jf_route(parsed.path,
                             urllib.parse.parse_qs(parsed.query), "DELETE"):
                return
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
    def handle_cast_art(self, path, qs):
        """Signed artwork for TVs/speakers (they cannot log in)."""
        try:
            track_id = int(path.rsplit("/", 1)[1])
        except ValueError:
            return self.send_error_json(404, "Not found")
        if not verify_stream(track_id, qs.get("exp", [""])[0],
                             qs.get("sig", [""])[0], False):
            return self.send_error_json(403, "This artwork link has expired")
        track = get_track(track_id)
        if not track:
            return self.send_error_json(404, "Not found")
        if track.get("art_path"):
            return self.api_art(track_id)
        return self.api_thumb(track_id)


    def handle_yt_stream(self, path, qs):
        """Proxy/mux a resolved YouTube stream (token from
        /api/youtube/stream; upstream URLs never reach the browser)."""
        token = path.rsplit("/", 1)[1]
        with _yt_streams_lock:
            session = dict(_yt_streams.get(token) or {})
        if not session:
            return self.send_error_json(
                404, "This play link has expired — press Watch here again")
        if session["expires"] <= int(time.time()):
            try:
                session = _refresh_yt_session(token) or session
            except Exception:
                pass
        try:
            start = max(0.0, float(qs.get("start", ["0"])[0]))
        except ValueError:
            start = 0.0
        if session["mode"] == "mux":
            return self._yt_mux(session, start)
        return self._yt_proxy(token, session, retry=True)

    def _yt_proxy(self, token, session, retry=False):
        headers = {"User-Agent": "Mozilla/5.0 (KirraPlaySuite/%s)" % VERSION}
        for k, v in (session.get("headers") or {}).items():
            if k.lower() not in ("host", "range", "accept-encoding"):
                headers[k] = v
        if self.headers.get("Range"):
            headers["Range"] = self.headers["Range"]
        req = urllib.request.Request(session["video_url"], headers=headers)
        try:
            resp = urllib.request.urlopen(req, timeout=30)
        except urllib.error.HTTPError as exc:
            if retry and exc.code in (403, 410):
                try:
                    fresh = _refresh_yt_session(token)
                except Exception:
                    fresh = None
                if fresh:
                    return self._yt_proxy(token, fresh, retry=False)
            return self.send_error_json(
                502, "YouTube refused the stream (HTTP %s) — press "
                     "Watch here again for a fresh link." % exc.code)
        except Exception as exc:
            return self.send_error_json(
                502, "Could not reach the video stream: %s" % exc)
        with resp:
            self.send_response(resp.status)
            for name in ("Content-Type", "Content-Length",
                         "Content-Range", "Accept-Ranges"):
                value = resp.headers.get(name)
                if value:
                    self.send_header(name, value)
            if not resp.headers.get("Content-Type"):
                self.send_header("Content-Type", session["content_type"])
            self.end_headers()
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _yt_mux(self, session, start=0.0):
        """Separate video+audio -> live fragmented MP4 (FFmpeg copy).
        No byte ranges; seeking restarts at ?start=seconds."""
        if not ffmpeg_path():
            return self.send_error_json(
                502, "FFmpeg is needed on the server to combine this "
                     "video's separate audio and video streams.")
        cmd = [ffmpeg_path(), "-v", "error"]
        if start > 0:
            cmd += ["-ss", "%.3f" % start]
        cmd += ["-i", session["video_url"]]
        if start > 0:
            cmd += ["-ss", "%.3f" % start]
        cmd += ["-i", session["audio_url"], "-map", "0:v:0", "-map", "1:a:0",
                "-c", "copy", "-movflags",
                "frag_keyframe+empty_moov+default_base_moof",
                "-f", "mp4", "pipe:1"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
        try:
            first = proc.stdout.read(65536)
            if not first:
                return self.send_error_json(
                    502, "The stream could not be combined — it may have "
                         "expired. Press Watch here again.")
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"%X\r\n%s\r\n" % (len(first), first))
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

    def stream_audio_only(self, track):
        """FFmpeg-extracted audio track of a video, for speakers."""
        if not ffmpeg_path():
            return self.send_error_json(
                502, "FFmpeg is needed on the server to extract audio.")
        cmd = [ffmpeg_path(), "-v", "error", "-i", track["path"],
               "-vn", "-codec:a", "libmp3lame", "-b:a", "192k",
               "-f", "mp3", "pipe:1"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)
        try:
            first = proc.stdout.read(65536)
            if not first:
                return self.send_error_json(
                    502, "This video has no audio track to play on a speaker.")
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"%X\r\n%s\r\n" % (len(first), first))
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

    def handle_embed_stream(self, path):
        token = path.rsplit("/", 1)[1]
        entry = _embed_files.get(token) or {}
        if not entry or entry.get("expires", 0) < int(time.time()):
            return self.send_error_json(
                404, "This preview link has expired — reopen the file.")
        if not os.path.isfile(entry["path"]):
            return self.send_error_json(404, "That file is no longer there")
        return self.stream_file({"path": entry["path"],
                                 "format": os.path.splitext(
                                     entry["path"])[1].lower()})

    def handle_stream(self, path, qs):
        try:
            track_id = int(path.rsplit("/", 1)[1])
        except ValueError:
            return self.send_error_json(404, "Not found")
        transcode = qs.get("t", ["0"])[0] == "1"
        audio_only = qs.get("a", ["0"])[0] == "1"
        if not verify_stream(track_id, qs.get("exp", [""])[0],
                             qs.get("sig", [""])[0],
                             transcode or audio_only):
            return self.send_error_json(403, "This play link has expired — "
                                        "press play again to get a fresh one")
        track = get_track(track_id)
        if not track or not os.path.isfile(track["path"]):
            return self.send_error_json(404, "That file is no longer there")
        if audio_only:
            return self.stream_audio_only(track)
        if transcode and (track.get("media_type") or "audio") == "video":
            state = transcode_state(track)
            if state["ready"]:
                return self.stream_file(
                    track, path=transcode_cache_path(track),
                    content_type="video/mp4")
            start_transcode(track)
            return self.send_error_json(
                409, "This video is being converted for your browser — "
                     "progress is shown in the player.")
        if transcode and ffmpeg_path():
            return self.stream_transcoded(track)
        return self.stream_file(track)

    def stream_file(self, track, path=None, content_type=None):
        path = path or track["path"]
        size = os.path.getsize(path)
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
        self.send_header("Content-Type", content_type or
                         MIME.get(track["format"], "application/octet-stream"))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if partial:
            self.send_header("Content-Range",
                             "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        with open(path, "rb") as f:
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
                         "%s; Max-Age=600" % (state, self._cookie_attrs()))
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
                "app": APP_NAME, "version": VERSION, "build": BUILD,
                "about": about_info(),
                "mode": MODE, "areas": MODE_AREAS,
                "default_area": DEFAULT_AREA,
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
        if path == "/api/youtube/status":
            return self.send_json(ytdlp_status())
        if path == "/api/youtube/downloads":
            with db() as c:
                rows = c.execute(
                    "SELECT * FROM downloads WHERE user_id=? "
                    "ORDER BY id DESC LIMIT 100", (user["id"],)).fetchall()
            return self.send_json([download_dict(r) for r in rows])
        if path == "/api/browse":
            if not self.require_admin():
                return
            return self.api_browse(qs.get("path", [""])[0])
        if path == "/api/libraries":
            with db() as c:
                rows = c.execute(
                    "SELECT l.*, COUNT(t.id) track_count,"
                    " SUM(CASE WHEN t.media_type='video' AND COALESCE(t.show,'')='' THEN 1 ELSE 0 END) movie_count,"
                    " SUM(CASE WHEN t.media_type='video' AND COALESCE(t.show,'')<>'' THEN 1 ELSE 0 END) episode_count,"
                    " SUM(CASE WHEN COALESCE(t.media_type,'audio')='audio' THEN 1 ELSE 0 END) song_count"
                    " FROM libraries l"
                    " LEFT JOIN tracks t ON t.library_id=l.id"
                    " GROUP BY l.id ORDER BY l.name").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["free_bytes"] = shutil.disk_usage(d["path"]).free
                except OSError:
                    d["free_bytes"] = None
                out.append(d)
            return self.send_json(out)
        m = re.match(r"^/api/scans/([\w-]+)$", path)
        if m:
            with _scans_lock:
                state = _scans.get(m.group(1))
            if not state:
                return self.send_error_json(404, "Scan not found")
            return self.send_json(state)
        if path == "/api/home":
            return self.api_home(user)
        if path == "/api/catalog":
            return self.api_catalog(user, qs)
        if path == "/api/library-folders":
            code, payload = library_folders(user, qs)
            return self.send_json(payload, code)
        if path == "/api/detail":
            return self.api_detail(user, qs)
        if path == "/api/search":
            return self.api_search(user, qs)
        m = re.match(r"^/api/tracks/(\d+)/art$", path)
        if m:
            return self.api_art(int(m.group(1)))
        if path == "/api/tracks":
            return self.api_tracks(qs, user)
        if path == "/api/shows":
            return self.api_shows(qs)
        m = re.match(r"^/api/tracks/(\d+)/thumb$", path)
        if m:
            return self.api_thumb(int(m.group(1)))
        m = re.match(r"^/api/tracks/(\d+)/subtitles/(\d+)\.vtt$", path)
        if m:
            return self.api_subtitle(int(m.group(1)), int(m.group(2)))
        m = re.match(r"^/api/tracks/(\d+)/transcode$", path)
        if m:
            track = get_track(int(m.group(1)))
            if not track:
                return self.send_error_json(404, "Track not found")
            return self.send_json(transcode_state(track))
        if path == "/api/facets":
            with db() as c:
                facets = {}
                for key, col in (("artists", "artist"), ("albums", "album"),
                                 ("genres", "genre"), ("years", "year"),
                                 ("shows", "show")):
                    facets[key] = [r[0] for r in c.execute(
                        "SELECT DISTINCT %s FROM tracks WHERE %s<>'' AND %s<>0"
                        " ORDER BY %s" % (col, col, col, col))]
                facets["types"] = {r[0]: r[1] for r in c.execute(
                    "SELECT COALESCE(media_type,'audio'), COUNT(*) FROM tracks"
                    " GROUP BY media_type")}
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
            states = user_states(user["id"])
            return self.send_json([track_dict(r, states.get(r["id"])) | {
                "position": r["position"], "played_at": r["played_at"]}
                for r in rows])
        if path == "/api/cast/rooms":
            rooms = poll_rooms(known_devices())
            diag = cast_diagnostics(rooms)
            diagnostics = [] if any(r["online"] for r in rooms) \
                else diag["hints"]
            return self.send_json({
                "rooms": rooms, "diagnostics": diagnostics,
                "diagnostics_detail": diag,
                "kirra_rooms": kirra_rooms_enriched(rooms)})
        if path == "/api/cast/scan-settings":
            text = saved_scan_subnets()
            try:
                _, hosts = parse_scan_subnets(text)
            except ValueError:
                hosts = []
            return self.send_json({"subnets": text, "hosts": len(hosts),
                                   "max_hosts": MAX_SCAN_HOSTS,
                                   "last_scan": last_scan()})
        m = re.match(r"^/api/cast/discover/([\w-]+)$", path)
        if m:
            with _cast_scans_lock:
                state = _cast_scans.get(m.group(1))
            if not state:
                return self.send_error_json(404, "Scan not found")
            return self.send_json(state)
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

    def api_shows(self, qs):
        """Movie/show grouping basics: episodes grouped by show + season;
        movies (video with no show) listed separately."""
        q = qs.get("q", [""])[0].strip()
        clause, args = "", []
        if q:
            clause = " AND (show LIKE ? OR title LIKE ?)"
            args = ["%" + q + "%"] * 2
        with db() as c:
            rows = c.execute(
                "SELECT * FROM tracks WHERE media_type='video'" + clause +
                " ORDER BY show COLLATE NOCASE, season, episode, title",
                args).fetchall()
        shows, movies = {}, []
        for r in rows:
            t = track_dict(r)
            if t.get("show"):
                show = shows.setdefault(t["show"], {
                    "show": t["show"], "episodes": [], "seasons": [],
                    "thumb_url": t.get("thumb_url", "")})
                show["episodes"].append(t)
                if t.get("season") and t["season"] not in show["seasons"]:
                    show["seasons"].append(t["season"])
            else:
                movies.append(t)
        for show in shows.values():
            show["seasons"].sort()
            show["episode_count"] = len(show["episodes"])
        return self.send_json({"shows": sorted(shows.values(),
                                               key=lambda x: x["show"].lower()),
                               "movies": movies})

    def api_thumb(self, track_id):
        track = get_track(track_id)
        if not track or (track.get("media_type") or "audio") != "video":
            return self.send_error_json(404, "No thumbnail for that item")
        dest = make_thumbnail(track)
        if dest:
            with open(dest, "rb") as f:
                body = f.read()
            ctype = "image/jpeg"
        else:
            body = (b'<svg xmlns="http://www.w3.org/2000/svg" width="480" '
                    b'height="270"><rect width="100%" height="100%" '
                    b'fill="#241a3d"/><text x="50%" y="52%" fill="#cbb8ff" '
                    b'font-family="sans-serif" font-size="28" '
                    b'text-anchor="middle">KirraPlay video</text></svg>')
            ctype = "image/svg+xml"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def api_subtitle(self, track_id, index):
        track = get_track(track_id)
        if not track:
            return self.send_error_json(404, "Track not found")
        subs = sidecar_subtitles(track["path"])
        if index >= len(subs):
            return self.send_error_json(404, "Subtitle not found")
        sub = subs[index]
        with open(sub["file"], "rb") as f:
            text = f.read().decode("utf-8", "replace")
        body = (text if sub["format"] == "vtt" else srt_to_vtt(text)).encode()
        if not body.startswith(b"WEBVTT"):
            body = b"WEBVTT\n\n" + body
        self.send_response(200)
        self.send_header("Content-Type", "text/vtt; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # KirraMedia library GUI ------------------------------------------------
    def api_art(self, track_id):
        track = get_track(track_id)
        art = (track or {}).get("art_path") or ""
        if not track or not art or not os.path.isfile(art):
            return self.send_error_json(404, "No artwork for that item")
        ext = os.path.splitext(art)[1].lower()
        ctype = {".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")
        with open(art, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def _continue_rows(self, user, media_type):
        with db() as c:
            rows = c.execute(
                "SELECT t.*, p.position, p.duration pdur, p.played_at"
                " FROM progress p JOIN tracks t ON t.id=p.track_id"
                " WHERE p.user_id=? AND COALESCE(t.media_type,'audio')=?"
                " AND p.position>5 AND (p.duration=0 OR p.position<p.duration*0.92)"
                " ORDER BY p.played_at DESC LIMIT 24",
                (user["id"], media_type)).fetchall()
        states = user_states(user["id"])
        out = []
        for r in rows:
            d = track_dict(r, states.get(r["id"]))
            d["position"] = r["position"]
            d["progress_pct"] = (round(100 * r["position"] / r["pdur"])
                                 if r["pdur"] else 0)
            out.append(d)
        return out

    def api_home(self, user):
        states = user_states(user["id"])
        with db() as c:
            recent = c.execute(
                "SELECT * FROM tracks ORDER BY COALESCE(added_at,0) DESC, id DESC"
                " LIMIT 24").fetchall()
            favs = c.execute(
                "SELECT t.* FROM user_state s JOIN tracks t ON t.id=s.track_id"
                " WHERE s.user_id=? AND s.favorite=1 ORDER BY s.last_played DESC"
                " LIMIT 24", (user["id"],)).fetchall()
            counts = {r[0]: r[1] for r in c.execute(
                "SELECT COALESCE(media_type,'audio'), COUNT(*) FROM tracks"
                " GROUP BY media_type")}
            movies = c.execute(
                "SELECT COUNT(*) FROM tracks WHERE media_type='video'"
                " AND COALESCE(show,'')=''").fetchone()[0]
            shows = c.execute(
                "SELECT COUNT(DISTINCT show) FROM tracks WHERE media_type='video'"
                " AND COALESCE(show,'')<>''").fetchone()[0]
            music_videos = c.execute(
                "SELECT COUNT(*) FROM tracks WHERE media_type='video'"
                " AND EXISTS (SELECT 1 FROM libraries l WHERE l.id=tracks.library_id"
                " AND l.kind='music_videos')").fetchone()[0]
            albums = c.execute(
                "SELECT COUNT(DISTINCT album) FROM tracks"
                " WHERE COALESCE(media_type,'audio')='audio' AND album<>''").fetchone()[0]
            artists = c.execute(
                "SELECT COUNT(DISTINCT artist) FROM tracks"
                " WHERE COALESCE(media_type,'audio')='audio' AND artist<>''").fetchone()[0]
        return self.send_json({
            "continue_watching": self._continue_rows(user, "video"),
            "continue_listening": self._continue_rows(user, "audio"),
            "recently_added": [track_dict(r, states.get(r["id"])) for r in recent],
            "favorites": [track_dict(r, states.get(r["id"])) for r in favs],
            "counts": {"movies": movies, "shows": shows, "music_videos": music_videos, "albums": albums,
                       "artists": artists, "songs": counts.get("audio", 0),
                       "videos": counts.get("video", 0)}})

    def api_catalog(self, user, qs):
        kind = qs.get("kind", ["movies"])[0]
        q = qs.get("q", [""])[0].strip()
        sort = qs.get("sort", ["title"])[0]
        only = qs.get("only", [""])[0]      # favorites | unplayed
        library_id = qs.get("library_id", [""])[0]
        states = user_states(user["id"])
        where, args = [], []
        if library_id.isdigit():
            where.append("library_id=?"); args.append(int(library_id))
        if q:
            where.append("(title LIKE ? OR artist LIKE ? OR album LIKE ?"
                         " OR show LIKE ? OR genre LIKE ?)")
            args += ["%" + q + "%"] * 5
        clause = (" AND " + " AND ".join(where)) if where else ""
        with db() as c:
            if kind in ("movies", "music_videos"):
                mv = ("EXISTS (SELECT 1 FROM libraries l WHERE l.id=tracks.library_id"
                      " AND l.kind='music_videos')")
                cond = mv if kind == "music_videos" else "NOT " + mv
                rows = c.execute(
                    "SELECT * FROM tracks WHERE media_type='video'"
                    " AND COALESCE(show,'')='' AND " + cond + clause, args).fetchall()
                items = [track_dict(r, states.get(r["id"])) for r in rows]
            elif kind == "shows":
                rows = c.execute(
                    "SELECT * FROM tracks WHERE media_type='video'"
                    " AND COALESCE(show,'')<>''" + clause +
                    " ORDER BY show COLLATE NOCASE, season, episode", args).fetchall()
                grouped = {}
                for r in rows:
                    t = track_dict(r, states.get(r["id"]))
                    g = grouped.setdefault(t["show"], {
                        "kind": "show", "name": t["show"], "episodes": [],
                        "seasons": [], "art_url": t.get("art_url", ""),
                        "year": t.get("year") or 0, "added_at": t.get("added_at") or 0})
                    g["episodes"].append(t)
                    if t.get("season") and t["season"] not in g["seasons"]:
                        g["seasons"].append(t["season"])
                    g["added_at"] = max(g["added_at"], t.get("added_at") or 0)
                items = []
                for g in grouped.values():
                    g["seasons"].sort()
                    g["episode_count"] = len(g["episodes"])
                    g["unplayed_count"] = sum(1 for e in g["episodes"]
                                              if not e["played"])
                    g["favorite"] = any(e["favorite"] for e in g["episodes"])
                    g["duration"] = sum(e.get("duration") or 0 for e in g["episodes"])
                    g["play_count"] = sum(e.get("play_count") or 0 for e in g["episodes"])
                    g["played"] = g["unplayed_count"] == 0
                    g["first_unplayed_id"] = next(
                        (e["id"] for e in g["episodes"] if not e["played"]),
                        g["episodes"][0]["id"] if g["episodes"] else None)
                    items.append(g)
            elif kind in ("albums", "artists"):
                rows = c.execute(
                    "SELECT * FROM tracks WHERE COALESCE(media_type,'audio')='audio'"
                    + clause + " ORDER BY artist COLLATE NOCASE,"
                    " album COLLATE NOCASE, track_no, title", args).fetchall()
                grouped = {}
                for r in rows:
                    t = track_dict(r, states.get(r["id"]))
                    if kind == "albums":
                        key = (t.get("artist") or "Unknown artist",
                               t.get("album") or "Unknown album")
                        g = grouped.setdefault(key, {
                            "kind": "album", "name": key[1], "artist": key[0],
                            "tracks": [], "art_url": t.get("art_url", ""),
                            "year": t.get("year") or 0,
                            "added_at": t.get("added_at") or 0})
                    else:
                        key = t.get("artist") or "Unknown artist"
                        g = grouped.setdefault(key, {
                            "kind": "artist", "name": key, "tracks": [],
                            "albums": [], "art_url": t.get("art_url", ""),
                            "added_at": t.get("added_at") or 0})
                        if t.get("album") and t["album"] not in g["albums"]:
                            g["albums"].append(t["album"])
                    g["tracks"].append(t)
                    if not g["art_url"]:
                        g["art_url"] = t.get("art_url", "")
                    g["added_at"] = max(g["added_at"], t.get("added_at") or 0)
                items = []
                for g in grouped.values():
                    g["track_count"] = len(g["tracks"])
                    g["favorite"] = any(t["favorite"] for t in g["tracks"])
                    g["duration"] = sum(t.get("duration") or 0 for t in g["tracks"])
                    g["play_count"] = sum(t.get("play_count") or 0 for t in g["tracks"])
                    g["played"] = all(t["played"] for t in g["tracks"])
                    items.append(g)
            else:
                return self.send_error_json(400, "Unknown library section")
        if only == "favorites":
            items = [i for i in items if i.get("favorite")]
        elif only in ("unplayed", "unwatched"):
            items = [i for i in items if not i.get("played")]
        elif only in ("played", "watched"):
            items = [i for i in items if i.get("played")]
        keyfns = {
            "title": lambda i: (i.get("title") or i.get("name") or "").lower(),
            "year": lambda i: (-(i.get("year") or 0),
                               (i.get("title") or i.get("name") or "").lower()),
            "recent": lambda i: -(i.get("added_at") or 0),
            "artist": lambda i: ((i.get("artist") or i.get("name") or "").lower(),
                                 (i.get("title") or i.get("name") or "").lower()),
            "duration": lambda i: (-(i.get("duration") or 0),
                                   (i.get("title") or i.get("name") or "").lower()),
            "duration_asc": lambda i: ((i.get("duration") or 0),
                                       (i.get("title") or i.get("name") or "").lower()),
            "rating": lambda i: (-(1 if i.get("favorite") else 0),
                                 -(i.get("play_count") or 0),
                                 (i.get("title") or i.get("name") or "").lower()),
            "favorite": lambda i: (-(1 if i.get("favorite") else 0),
                                   (i.get("title") or i.get("name") or "").lower()),
            "title_desc": lambda i: _Desc((i.get("title") or i.get("name") or "").lower()),
        }
        items.sort(key=keyfns.get(sort, keyfns["title"]))
        return self.send_json({"kind": kind, "items": items, "total": len(items)})

    def api_detail(self, user, qs):
        kind = qs.get("kind", [""])[0]
        states = user_states(user["id"])
        with db() as c:
            if kind in ("movie", "music_video"):
                tid = qs.get("id", [""])[0]
                row = c.execute("SELECT * FROM tracks WHERE id=?",
                                (tid,)).fetchone() if tid.isdigit() else None
                if not row:
                    return self.send_error_json(404, "Movie not found")
                item = track_dict(row, states.get(row["id"]))
                return self.send_json({"kind": kind, "item": item,
                                       "tracks": [item]})
            if kind == "show":
                name = qs.get("name", [""])[0]
                rows = c.execute(
                    "SELECT * FROM tracks WHERE media_type='video' AND show=?"
                    " ORDER BY season, episode, title", (name,)).fetchall()
                if not rows:
                    return self.send_error_json(404, "Show not found")
                tracks = [track_dict(r, states.get(r["id"])) for r in rows]
                seasons = {}
                for t in tracks:
                    seasons.setdefault(t.get("season") or 0, []).append(t)
                return self.send_json({
                    "kind": "show", "name": name, "tracks": tracks,
                    "art_url": tracks[0].get("art_url", ""),
                    "seasons": [{"season": k, "episodes": v}
                                for k, v in sorted(seasons.items())]})
            if kind == "album":
                artist, album = qs.get("artist", [""])[0], qs.get("name", [""])[0]
                rows = c.execute(
                    "SELECT * FROM tracks WHERE COALESCE(media_type,'audio')='audio'"
                    " AND artist=? AND album=? ORDER BY track_no, title",
                    (artist, album)).fetchall()
                if not rows:
                    return self.send_error_json(404, "Album not found")
                tracks = [track_dict(r, states.get(r["id"])) for r in rows]
                return self.send_json({
                    "kind": "album", "name": album, "artist": artist,
                    "year": tracks[0].get("year") or 0,
                    "art_url": next((t["art_url"] for t in tracks
                                     if t.get("art_url")), ""),
                    "tracks": tracks})
            if kind == "artist":
                name = qs.get("name", [""])[0]
                rows = c.execute(
                    "SELECT * FROM tracks WHERE COALESCE(media_type,'audio')='audio'"
                    " AND artist=? ORDER BY album COLLATE NOCASE, track_no, title",
                    (name,)).fetchall()
                if not rows:
                    return self.send_error_json(404, "Artist not found")
                tracks = [track_dict(r, states.get(r["id"])) for r in rows]
                albums = {}
                for t in tracks:
                    albums.setdefault(t.get("album") or "Unknown album",
                                      []).append(t)
                return self.send_json({
                    "kind": "artist", "name": name, "tracks": tracks,
                    "art_url": next((t["art_url"] for t in tracks
                                     if t.get("art_url")), ""),
                    "albums": [{"name": k, "tracks": v,
                                "art_url": next((t["art_url"] for t in v
                                                 if t.get("art_url")), "")}
                               for k, v in sorted(albums.items(),
                                                  key=lambda kv: kv[0].lower())]})
        return self.send_error_json(400, "Unknown detail kind")

    def api_search(self, user, qs):
        q = qs.get("q", [""])[0].strip()
        if not q:
            return self.send_json({"tracks": [], "shows": [], "albums": [],
                                   "artists": []})
        like = "%" + q + "%"
        states = user_states(user["id"])
        with db() as c:
            rows = c.execute(
                "SELECT * FROM tracks WHERE title LIKE ? OR artist LIKE ?"
                " OR album LIKE ? OR show LIKE ? OR genre LIKE ?"
                " ORDER BY title COLLATE NOCASE LIMIT 100",
                (like,) * 5).fetchall()
            shows = [r[0] for r in c.execute(
                "SELECT DISTINCT show FROM tracks WHERE show LIKE ?"
                " ORDER BY show COLLATE NOCASE LIMIT 24", (like,))]
            albums = [{"artist": r[0], "name": r[1]} for r in c.execute(
                "SELECT DISTINCT artist, album FROM tracks WHERE album LIKE ?"
                " AND album<>'' ORDER BY album COLLATE NOCASE LIMIT 24", (like,))]
            artists = [r[0] for r in c.execute(
                "SELECT DISTINCT artist FROM tracks WHERE artist LIKE ?"
                " AND artist<>'' ORDER BY artist COLLATE NOCASE LIMIT 24", (like,))]
        return self.send_json({
            "tracks": [track_dict(r, states.get(r["id"])) for r in rows],
            "shows": shows, "albums": albums, "artists": artists})


    def api_tracks(self, qs, user=None):
        where, args = [], []
        q = qs.get("q", [""])[0].strip()
        if q:
            where.append("(title LIKE ? OR artist LIKE ? OR album LIKE ?"
                         " OR show LIKE ?)")
            args += ["%" + q + "%"] * 4
        mtype = qs.get("type", [""])[0]
        if mtype in ("audio", "video"):
            where.append("COALESCE(media_type,'audio')=?")
            args.append(mtype)
        show = qs.get("show", [""])[0]
        if show:
            where.append("show=?")
            args.append(show)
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
                 "recent": "id DESC",
                 "show": "show COLLATE NOCASE, season, episode, title",
                 "duration": "duration DESC"}.get(
                     sort, "artist COLLATE NOCASE")
        limit = min(int(qs.get("limit", ["200"])[0] or 200), 1000)
        offset = int(qs.get("offset", ["0"])[0] or 0)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        with db() as c:
            total = c.execute("SELECT COUNT(*) n FROM tracks" + clause,
                              args).fetchone()["n"]
            rows = c.execute("SELECT * FROM tracks" + clause +
                             " ORDER BY " + order + " LIMIT ? OFFSET ?",
                             args + [limit, offset]).fetchall()
        tracks = (tracks_with_state(user["id"], rows) if user
                  else [track_dict(r) for r in rows])
        return self.send_json({"tracks": tracks, "total": total})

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
                "Set-Cookie": "kirra_session=; Path=/; HttpOnly; %s; "
                "Max-Age=0" % self._cookie_attrs()})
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
        m = re.match(r"^/api/tracks/(\d+)/transcode$", path)
        if m:
            track = get_track(int(m.group(1)))
            if not track:
                return self.send_error_json(404, "Track not found")
            if (track.get("media_type") or "audio") != "video":
                return self.send_error_json(400, "Only video needs conversion")
            return self.send_json(start_transcode(track))
        if path == "/api/embed/open":
            user = self.require_user()
            if not user:
                return
            fpath = os.path.normpath(body.get("path") or "")
            ext = os.path.splitext(fpath)[1].lower()
            if ext not in AUDIO_EXTS and ext not in VIDEO_EXTS:
                return self.send_error_json(
                    400, "KirraPlay preview is for audio and video files.")
            if not os.path.isfile(fpath):
                return self.send_error_json(404, "That file is no longer there")
            token = secrets.token_urlsafe(24)
            _embed_files[token] = {"path": fpath,
                                   "expires": int(time.time()) + 3600}
            return self.send_json({
                "title": os.path.splitext(os.path.basename(fpath))[0],
                "media_type": "video" if ext in VIDEO_EXTS else "audio",
                "url": "/embed-stream/" + token})
        if path == "/api/libraries":
            if not self.require_admin():
                return
            name = (body.get("name") or "").strip() or "Music"
            kind = body.get("kind") if body.get("kind") in (
                "mixed", "music", "movies", "shows", "music_videos") else "mixed"
            lib_path = os.path.normpath(body.get("path") or "")
            if not os.path.isdir(lib_path):
                return self.send_error_json(
                    400, "That folder is not reachable — pick it with the "
                         "folder browser")
            with _db_lock, db() as c:
                try:
                    cur = c.execute(
                        "INSERT INTO libraries(name,path,kind) VALUES(?,?,?)",
                        (name, lib_path, kind))
                    lib_id = cur.lastrowid
                except sqlite3.IntegrityError:
                    return self.send_error_json(409, "That folder is already "
                                                "a library")
            audit(user["username"], "library_added", lib_path)
            return self.send_json({"id": lib_id, "name": name,
                                   "path": lib_path, "kind": kind})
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
            pos = float(body.get("position") or 0)
            dur = float(body.get("duration") or 0)
            with _db_lock, db() as c:
                c.execute(
                    "INSERT INTO progress VALUES(?,?,?,?,?)"
                    " ON CONFLICT(user_id,track_id) DO UPDATE SET position=?,"
                    "duration=?,played_at=?",
                    (user["id"], track_id, pos, dur, int(time.time()),
                     pos, dur, int(time.time())))
            if dur > 0 and pos >= dur * 0.9:
                mark_played(user["id"], track_id)
            return self.send_json({"ok": True})
        m = re.match(r"^/api/tracks/(\d+)/state$", path)
        if m:
            track = get_track(int(m.group(1)))
            if not track:
                return self.send_error_json(404, "Track not found")
            with _db_lock, db() as c:
                c.execute(
                    "INSERT INTO user_state(user_id,track_id) VALUES(?,?)"
                    " ON CONFLICT(user_id,track_id) DO NOTHING",
                    (user["id"], track["id"]))
                if "favorite" in body:
                    c.execute("UPDATE user_state SET favorite=? WHERE"
                              " user_id=? AND track_id=?",
                              (1 if body.get("favorite") else 0,
                               user["id"], track["id"]))
                if "played" in body:
                    c.execute("UPDATE user_state SET played=?, last_played=?"
                              " WHERE user_id=? AND track_id=?",
                              (1 if body.get("played") else 0,
                               int(time.time()), user["id"], track["id"]))
            st = user_states(user["id"]).get(track["id"], {})
            return self.send_json({"ok": True,
                                   "favorite": bool(st.get("favorite")),
                                   "played": bool(st.get("played"))})
        if path == "/api/youtube/install":
            if not self.require_admin():
                return
            audit(user["username"], "youtube_downloader_install")
            return self.send_json(start_ytdlp_install())
        if path == "/api/youtube/info":
            try:
                return self.send_json(youtube_info(body.get("url") or ""))
            except ValueError as exc:
                return self.send_error_json(400, str(exc))
            except Exception as exc:
                return self.send_error_json(502, str(exc))
        if path == "/api/youtube/stream":
            try:
                return self.send_json(resolve_youtube_stream(
                    body.get("url") or "", body.get("format") or "1080"))
            except ValueError as exc:
                return self.send_error_json(400, str(exc))
            except Exception as exc:
                return self.send_error_json(502, str(exc))
        if path == "/api/youtube/downloads":
            items = body.get("items") or [{"url": body.get("url") or "",
                                           "title": body.get("title") or "",
                                           "thumbnail": body.get("thumbnail") or "",
                                           "duration": body.get("duration") or 0}]
            try:
                jobs = queue_downloads(
                    user, items, body.get("format") or "best",
                    int(body.get("library_id") or 0),
                    body.get("filename_template") or "")
            except ValueError as exc:
                return self.send_error_json(400, str(exc))
            return self.send_json({"jobs": jobs})
        m = re.match(r"^/api/youtube/downloads/(\d+)/cancel$", path)
        if m:
            with db() as c:
                row = c.execute(
                    "SELECT * FROM downloads WHERE id=? AND user_id=?",
                    (int(m.group(1)), user["id"])).fetchone()
            if not row:
                return self.send_error_json(404, "Download not found")
            if row["status"] in ("queued", "downloading", "converting"):
                cancel_download(row["id"])
            return self.send_json({"ok": True})
        if path == "/api/cast/scan-settings":
            try:
                text, hosts = save_scan_subnets(body.get("subnets", ""))
            except ValueError as exc:
                return self.send_error_json(400, str(exc))
            audit(user["username"], "cast_scan_settings", text or "(default)")
            return self.send_json({"ok": True, "subnets": text,
                                   "hosts": len(hosts)})
        m = re.match(r"^/api/cast/discover/([\w-]+)/cancel$", path)
        if m:
            with _cast_scans_lock:
                state = _cast_scans.get(m.group(1))
            if not state:
                return self.send_error_json(404, "Scan not found")
            state["cancelled"] = True
            return self.send_json({"ok": True, "status": state["status"]})
        if path == "/api/cast/discover":
            # Blank subnets = default network scan. Entered subnets are
            # saved and scanned wide, merged with the default results.
            try:
                if "subnets" in body:
                    text, hosts = save_scan_subnets(body.get("subnets", ""))
                else:
                    text = saved_scan_subnets()
                    _, hosts = parse_scan_subnets(text)
            except ValueError as exc:
                return self.send_error_json(400, str(exc))
            focus = body.get("focus") or "all"
            if focus not in ("all", "speakers", "tvs"):
                return self.send_error_json(400, "Scan for speakers, TVs, or both.")
            if hosts:
                state = start_cast_scan(hosts, text, focus)
                audit(user["username"], "cast_discover_wide", text)
                return self.send_json({"scan_id": state["id"],
                                       "status": "running", "focus": focus,
                                       "subnets": text, "total": len(hosts)})
            found = ssdp_discover()
            for dev in found:
                remember_device(dev)
            audit(user["username"], "cast_discover", str(len(found)))
            info = record_last_scan(focus, found, "")
            return self.send_json({
                "found": len(found), "found_tvs": info["found_tvs"],
                "found_speakers": info["found_speakers"], "focus": focus,
                "last_scan": info, "status": "done", "subnets": "",
                "devices": [{"name": display_name(d),
                             "kind": d.get("kind", "speaker"),
                             "model": d.get("model", "")} for d in found]})
        if path == "/api/cast/rooms/manual":
            return self.api_cast_manual(body)
        if path == "/api/cast/kirra-rooms":
            name = (body.get("name") or "").strip()
            if not name:
                return self.send_error_json(400, "Give the room a name")
            with _db_lock, db() as c:
                nxt = c.execute("SELECT COALESCE(MAX(sort_order),-1)+1 "
                                "FROM kirra_rooms").fetchone()[0]
                cur = c.execute(
                    "INSERT INTO kirra_rooms(name,created_at,sort_order) "
                    "VALUES(?,?,?)", (name, int(time.time()), nxt))
                room_id = cur.lastrowid
            audit(user["username"], "kirra_room_create", name)
            return self.send_json({"ok": True, "id": room_id,
                                   "kirra_rooms": kirra_rooms_enriched()})
        m = re.match(r"^/api/cast/kirra-rooms/(\d+)/(members|play|ungroup|"
                     r"volume|delete|rename|preset|apply|reorder|next|prev|pause|"
                     r"resume|stop)$", path)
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
                     r"prev|seek|volume|mute|takeover|queue|forget)$", path)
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
                if isinstance(body.get("device_ids"), list):
                    # Bulk edit from the Edit group panel: exact member
                    # list, in the order given (first = coordinator).
                    wanted = [str(d) for d in body["device_ids"]
                              if get_device(str(d))]
                    with _db_lock, db() as c:
                        c.execute("DELETE FROM kirra_room_members "
                                  "WHERE room_id=?", (room_id,))
                        for i, device_id in enumerate(wanted):
                            c.execute("INSERT OR IGNORE INTO "
                                      "kirra_room_members VALUES(?,?,?)",
                                      (room_id, device_id, i))
                else:
                    device_id = body.get("device_id") or ""
                    if not get_device(device_id):
                        return self.send_error_json(404, "Speaker not found")
                    with _db_lock, db() as c:
                        if body.get("add", True):
                            nxt = c.execute(
                                "SELECT COALESCE(MAX(sort_order),-1)+1 "
                                "FROM kirra_room_members WHERE room_id=?",
                                (room_id,)).fetchone()[0]
                            c.execute("INSERT OR IGNORE INTO "
                                      "kirra_room_members VALUES(?,?,?)",
                                      (room_id, device_id, nxt))
                        else:
                            c.execute("DELETE FROM kirra_room_members WHERE"
                                      " room_id=? AND device_id=?",
                                      (room_id, device_id))
            elif action == "reorder":
                # Move this group up/down the list, or a member within it.
                direction = -1 if body.get("direction") == "up" else 1
                with _db_lock, db() as c:
                    if body.get("device_id"):
                        ids = [r[0] for r in c.execute(
                            "SELECT device_id FROM kirra_room_members "
                            "WHERE room_id=? ORDER BY sort_order, device_id",
                            (room_id,))]
                        table, key = "kirra_room_members", "device_id"
                        target = body["device_id"]
                        where = " AND room_id=%d" % room_id
                    else:
                        ids = [r[0] for r in c.execute(
                            "SELECT id FROM kirra_rooms "
                            "ORDER BY sort_order, preset DESC, name")]
                        table, key, target, where = "kirra_rooms", "id", room_id, ""
                    if target in ids:
                        i = ids.index(target)
                        j = i + direction
                        if 0 <= j < len(ids):
                            ids[i], ids[j] = ids[j], ids[i]
                    for pos, value in enumerate(ids):
                        c.execute("UPDATE %s SET sort_order=? WHERE %s=?"
                                  "%s" % (table, key, where), (pos, value))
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
            elif action == "preset":
                with _db_lock, db() as c:
                    c.execute("UPDATE kirra_rooms SET preset=? WHERE id=?",
                              (1 if body.get("preset", True) else 0, room_id))
            elif action == "apply":
                if not members:
                    return self.send_error_json(
                        400, "Add at least one speaker or TV to this room first")
                coordinator = members[0]
                joined, direct = [], []
                for dev in members[1:]:
                    if is_sonos(dev) and is_sonos(coordinator):
                        group_join(coordinator, dev)
                        joined.append(display_name(dev))
                    else:
                        direct.append(display_name(dev))
                _group_state[room_id] = {
                    "coordinator": coordinator["id"], "joined": joined,
                    "direct": direct, "at": int(time.time())}
                audit(user["username"], "kirra_room_apply", room["name"])
                return self.send_json({
                    "ok": True, "coordinator": display_name(coordinator),
                    "joined": joined, "direct": direct,
                    "kirra_rooms": kirra_rooms_enriched(
                        poll_rooms(known_devices()))})
            elif action in ("next", "prev", "pause", "resume", "stop"):
                gs = _group_state.get(room_id, {})
                coord_id = gs.get("coordinator") or (
                    members[0]["id"] if members else None)
                if not coord_id:
                    return self.send_error_json(
                        400, "Add at least one speaker or TV to this room first")
                return self.api_cast_action(user, coord_id, action, body)
            elif action == "ungroup":
                for dev in members:
                    if is_sonos(dev):
                        try:
                            group_leave(dev)
                        except Exception:
                            pass
                _group_state.pop(room_id, None)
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
                _group_state[room_id] = {
                    "coordinator": coordinator["id"], "joined": joined,
                    "direct": [display_name(d) for d in direct],
                    "at": int(time.time())}
                audit(user["username"], "kirra_room_play", room["name"])
                return self.send_json({
                    "ok": True, "coordinator": display_name(coordinator),
                    "joined": joined,
                    "direct": [display_name(d) for d in direct],
                    "kirra_rooms": kirra_rooms_enriched(
                        poll_rooms(known_devices()))})
        except Exception as exc:
            return self.send_error_json(
                502, "A speaker in this room did not answer (%s)." % exc)
        audit(user["username"], "kirra_room_" + action, room["name"])
        return self.send_json({"ok": True, "kirra_rooms": kirra_rooms_enriched(
            poll_rooms(known_devices()))})

    def api_cast_manual(self, body):
        address = (body.get("address") or "").strip()
        if not address:
            return self.send_error_json(400, "Enter the speaker's address")
        if address.startswith("http"):
            try:
                devices = fetch_description(address)
            except Exception:
                devices = []
        else:
            # Probe the address like a scan of one: unicast SSDP plus
            # every known speaker/TV description port.
            devices = probe_host(address.split(":")[0], timeout=1.2)
        if devices:
            for dev in devices:
                remember_device(dev, manual=True)
            return self.send_json({
                "found": len(devices),
                "rooms": [d["name"] for d in devices],
                "devices": [{"name": d["name"],
                             "kind": d.get("kind", "speaker")}
                            for d in devices]})
        return self.send_error_json(
            404, "No speaker or TV answered at %s. We checked DLNA/UPnP "
                 "discovery and the usual speaker/TV ports (1400, 9197, "
                 "7676, 8080, 55000, 49152 and more). Check the TV is on "
                 "(not standby), its DLNA / media-sharing / network "
                 "remote setting is enabled, and it is on the same "
                 "network as this server. Some TVs only answer while "
                 "their media app or screen-sharing is open." % address)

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
            elif action == "prev":
                if st["index"] <= 0:
                    return self.send_error_json(
                        400, "Nothing before this in the queue")
                st["index"] -= 1
                cast_play(dev, get_track(st["queue"][st["index"]]),
                          self.public_base(toward_host=host), user["id"])
            elif action == "forget":
                forget_device(dev["id"])
                audit(user["username"], "cast_forget", display_name(dev))
                return self.send_json({"ok": True, "forgotten": True})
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
        except ValueError as exc:
            return self.send_error_json(400, str(exc))
        except Exception as exc:
            return self.send_error_json(
                502, "The device did not answer (%s). Is it still on the "
                     "same network?" % exc)
        st["cache"] = None
        audit(user["username"], "cast_" + action, display_name(dev))
        return self.send_json({"ok": True, "room": poll_room(dev)})

    # API: PUT / DELETE ---------------------------------------------------
    def api_put(self, path, body):
        user = self.require_user()
        if not user:
            return
        m = re.match(r"^/api/libraries/(\d+)$", path)
        if m:
            if not self.require_admin():
                return
            status, payload = modify_library(int(m.group(1)), body)
            if status == 200:
                audit(user["username"], "library_modified",
                      "%s -> %s" % (payload["name"], payload["path"]))
                return self.send_json(payload)
            return self.send_error_json(status, payload["error"])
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
        if path == "/api/youtube/downloads":
            with _db_lock, db() as c:
                c.execute("DELETE FROM downloads WHERE user_id=? AND "
                          "status IN ('done','error','cancelled')",
                          (user["id"],))
            return self.send_json({"ok": True})
        m = re.match(r"^/api/libraries/(\d+)$", path)
        if m:
            if not self.require_admin():
                return
            status, payload = remove_library(int(m.group(1)))
            if status == 200:
                audit(user["username"], "library_removed", payload["name"])
                return self.send_json(payload)
            return self.send_error_json(status, payload["error"])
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
    parser.add_argument("--about", action="store_true",
                        help="print Help -> About details and exit")
    parser.add_argument("--mode", choices=sorted(MODES), default=MODE,
                        help="suite (default) or a standalone app: "
                             "play, media or cast")
    args = parser.parse_args()
    if args.mode != MODE:
        globals()["MODE"] = args.mode
        globals()["APP_NAME"], globals()["MODE_AREAS"] = MODES[args.mode]
        globals()["DEFAULT_AREA"] = MODE_AREAS[0]
    if args.about:
        info = about_info()
        print("⭐ About %s %s (build %s)" % (info["app"],
              info["version"], info["build"]))
        print("In the app: Help → ⭐ About, with 📋 Copy system info "
              "(no passwords, tokens or secrets).")
        print(info["credit"])
        print("GitHub: %s (org %s)" % (info["repo_url"], info["org_url"]))
        print("Releases/updates: %s" % info["releases_url"])
        print("Changelog: %s" % info["changelog_url"])
        print("Report an issue: %s" % info["issues_url"])
        print("Licence: MIT. Copyright contact: " + CONTACT)
        return
    init_db()
    ensure_download_worker()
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
