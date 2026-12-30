#!/usr/bin/env python3
"""KirraPhotos — photo viewer, archive and locked folder for KirraNAS.

Phase 1 (Rasel approved 25 Dec 2026): viewer / archive / locked folder.
Built 64-bit first. On 32-bit systems KirraPhotos runs in limited mode:
viewer + archive only, smaller pages, with a clear warning/disclaimer.
Locked folder and all later features (face recognition, AI search,
video transcoding, RAW processing) are 64-bit only.

Stdlib only. Photos stay in plain folders on your NAS:
  <library>/            your photos (scanned, never modified in place)
  <library>/.archive/   archived photos (move in / restore out)
  <library>/.locked/    locked photos, encrypted at rest (64-bit only)

Credit: concept, idea and project management — Rasel Mahmud, founder;
Ashi and Arizrah developers on his team. Copyright: KirraSyncAU@gmail.com
MIT licensed. Clean-room implementation; no upstream code or branding.
"""
import argparse, datetime, hashlib, hmac, html, json, mimetypes, os, platform
import secrets, shutil, ssl, struct, subprocess, sys, threading, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

VERSION = "0.2.5"
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".svg",
              ".heic", ".heif", ".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
LOCKED_EXT = ".kplock"
SESSIONS = {}
SESSION_INFO = {}  # token -> {user, admin, via}
LOCK = threading.Lock()
_CURRENT = threading.local()  # user for header profile icon

# ---------------------------------------------------------------- arch ----
def detect_arch():
    """Return '64' or '32'. Env override exists for tests/support."""
    override = os.environ.get("KIRRAPHOTOS_ARCH", "").strip()
    if override in ("32", "64"):
        return override
    machine = platform.machine().lower()
    if machine in ("i386", "i486", "i586", "i686", "armv7l", "armv6l"):
        return "32"
    return "64" if struct.calcsize("P") * 8 == 64 else "32"

ARCH = detect_arch()
IS_64 = ARCH == "64"
# Feature gates: 64-bit is the base; 32-bit gets what it can handle.
FEATURES = {
    "viewer": True,
    "thumbnails": True,   # cached grid previews, photos + video posters
    "archive": True,
    "locked_folder": IS_64,          # encryption + memory: 64-bit only
    "face_recognition": IS_64,       # phase 2+, 64-bit only
    "ai_search": IS_64,              # phase 2+, 64-bit only
    "video_transcoding": IS_64,      # phase 2+, 64-bit only
    "raw_processing": IS_64,         # phase 2+, 64-bit only
}
PAGE_SIZE = 120 if IS_64 else 40    # 32-bit: smaller pages, less memory
LIMITED_WARNING = (
    "⚠️ 32-bit limited mode: this system is 32-bit, so KirraPhotos runs "
    "viewer + archive only, with smaller pages. Locked folder, face "
    "recognition, AI search, video transcoding and RAW processing are "
    "64-bit only and are disabled here. Your photos are not changed by "
    "this limit — move the library to a 64-bit KirraNAS to unlock them."
)

# -------------------------------------------------------------- config ----
class Config:
    def __init__(self, home):
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.path = self.home / "config.json"
        self.data = {"library": str(self.home / "photos"), "admin": None,
                     "locked": None, "setup_done": False, "roots": [],
                     "favourites": [], "sso_user": None, "metadata": {},
                     "shares": [], "known_users": []}
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text()))
            except Exception:
                pass
        Path(self.data["library"]).mkdir(parents=True, exist_ok=True)

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    @property
    def library(self):
        return Path(self.data["library"])

    @property
    def archive_dir(self):
        d = self.library / ".archive"; d.mkdir(exist_ok=True); return d

    @property
    def locked_dir(self):
        d = self.library / ".locked"; d.mkdir(exist_ok=True); return d

CFG = None  # set in main()

# ------------------------------------------------------------ passwords ---
def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                 bytes.fromhex(salt), 200_000).hex()
    return {"salt": salt, "hash": digest}

def check_password(password, record):
    if not record:
        return False
    got = hash_password(password, record["salt"])["hash"]
    return hmac.compare_digest(got, record["hash"])

# ------------------------------------------------- locked-folder crypto ---
# Authenticated encryption from stdlib primitives: PBKDF2 key, SHA-256
# counter-mode keystream, HMAC-SHA256 over header+ciphertext (encrypt-
# then-MAC). Wrong password or tampering fails the MAC before decrypt.
def _keystream(key, nonce, length):
    out, counter = bytearray(), 0
    while len(out) < length:
        out += hashlib.sha256(key + nonce + counter.to_bytes(8, "big")).digest()
        counter += 1
    return bytes(out[:length])

def encrypt_bytes(password, plaintext):
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    cipher = bytes(a ^ b for a, b in zip(plaintext, _keystream(key, nonce, len(plaintext))))
    header = b"KPL1" + salt + nonce
    mac = hmac.new(key, header + cipher, hashlib.sha256).digest()
    return header + mac + cipher

def decrypt_bytes(password, blob):
    if len(blob) < 4 + 16 + 16 + 32 or blob[:4] != b"KPL1":
        raise ValueError("not a KirraPhotos locked file")
    salt, nonce, mac, cipher = blob[4:20], blob[20:36], blob[36:68], blob[68:]
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    expect = hmac.new(key, blob[:36] + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expect):
        raise ValueError("wrong locked-folder password or file damaged")
    return bytes(a ^ b for a, b in zip(cipher, _keystream(key, nonce, len(cipher))))

# ------------------------------------------------------------ library -----
def scan_photos(root, include_videos=True):
    """List photos under root (relative paths), newest first."""
    root = Path(root)
    items = []
    if not root.exists():
        return items
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        ext = p.suffix.lower()
        if ext in PHOTO_EXTS or (include_videos and ext in VIDEO_EXTS):
            st = p.stat()
            items.append({"path": rel.as_posix(), "name": p.name,
                          "size": st.st_size, "mtime": int(st.st_mtime),
                          "video": ext in VIDEO_EXTS})
    items.sort(key=lambda x: -x["mtime"])
    return items

# ------------------------------------------------------- KirraNAS SSO ---
# Continue with KirraNAS (gatekeeper) must land straight in the gallery,
# never on KirraPhotos' own login/setup (Rasel 26 Dec 2026). KirraNAS
# provisions OIDC env on Docker + native install; standalone installs
# without it keep the own-admin setup/login.
def oidc_cfg():
    return {"issuer": os.environ.get("KIRRAPHOTOS_OIDC_ISSUER", "").rstrip("/"),
            "client_id": os.environ.get("KIRRAPHOTOS_OIDC_CLIENT_ID", "kirranas-kirraphotos-app"),
            "client_secret": os.environ.get("KIRRAPHOTOS_OIDC_CLIENT_SECRET", ""),
            "ca_file": os.environ.get("KIRRAPHOTOS_OIDC_CA_FILE", ""),
            "redirect_uri": os.environ.get("KIRRAPHOTOS_OIDC_REDIRECT_URI", "")}

def oidc_exchange(cfg, code, redirect_uri):
    ca = cfg.get("ca_file") or ""
    if ca and not Path(ca).exists():
        # Native/Docker CA path drift (hub5 SSO failure): fall back to
        # the known KirraNAS CA locations before giving up.
        for cand in ("/opt/kirranas/ca.pem", "/kirranas-ca.pem"):
            if Path(cand).exists(): ca = cand; break
    ctx = ssl.create_default_context(cafile=ca) if ca and Path(ca).exists() else None
    data = urlencode({"grant_type": "authorization_code", "code": code,
        "redirect_uri": redirect_uri, "client_id": cfg["client_id"],
        "client_secret": cfg.get("client_secret", "")}).encode()
    req = urllib.request.Request(cfg["issuer"] + "/oidc/token", data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=15, context=ctx) as r:
        tok = json.loads(r.read())
    req = urllib.request.Request(cfg["issuer"] + "/oidc/userinfo",
        headers={"Authorization": "Bearer " + tok["access_token"]})
    with urllib.request.urlopen(req, timeout=15, context=ctx) as r:
        return json.loads(r.read())

def _has_photos(d, limit=4000):
    try:
        n = 0
        for p in Path(d).rglob("*"):
            n += 1
            if n > limit:
                return False
            if p.is_file() and p.suffix.lower() in PHOTO_EXTS | VIDEO_EXTS \
                    and not any(x.startswith(".") for x in p.relative_to(d).parts):
                return True
    except Exception:
        pass
    return False

def discover_roots(user=""):
    """Auto gallery: folders KirraPhotos finds by itself so SSO users
    see their photos immediately — no setup, no path typing."""
    cands = []
    env = os.environ.get("KIRRAPHOTOS_LIBRARY", "")
    if env:
        cands.append(env)
    if user:
        # home + pools are the default gallery (Rasel 26 Dec)
        for sub in ("Pictures", "Photos", "DCIM", ""):
            cands.append(f"/home/{user}/{sub}" if sub else f"/home/{user}")
    for base in ("/srv", "/mnt"):
        try:
            for child in sorted(Path(base).iterdir()):
                if child.is_dir():
                    for sub in ("Photos", "Pictures", "DCIM", ""):
                        cands.append(str(child / sub) if sub else str(child))
        except Exception:
            pass
    roots, seen = [], set()
    for c in cands:
        try:
            rp = str(Path(c).resolve())
        except Exception:
            continue
        if rp in seen or not Path(rp).is_dir():
            continue
        # skip a parent already covered / child of an added root
        if any(rp == r or rp.startswith(r + "/") for r in roots):
            continue
        if _has_photos(rp):
            roots.append(rp); seen.add(rp)
        if len(roots) >= 8:
            break
    return roots

def gallery_roots(user=""):
    roots = [str(CFG.library)]
    for r in CFG.data.get("roots") or []:
        if r not in roots and Path(r).is_dir():
            roots.append(r)
    if len(roots) == 1:
        for r in discover_roots(user or CFG.data.get("sso_user") or ""):
            if r not in roots:
                roots.append(r)
    return roots

def exif_date(path):
    """JPEG EXIF DateTimeOriginal (stdlib, bounded) or None."""
    try:
        with open(path, "rb") as f:
            data = f.read(262144)
        if data[:2] != b"\xff\xd8":
            return None
        i = 2
        while i + 4 < len(data):
            if data[i] != 0xFF:
                break
            marker, size = data[i+1], struct.unpack(">H", data[i+2:i+4])[0]
            seg = data[i+4:i+2+size]
            if marker == 0xE1 and seg[:6] == b"Exif\x00\x00":
                t = seg[6:]
                endian = "<" if t[:2] == b"II" else ">"
                def u16(o): return struct.unpack(endian+"H", t[o:o+2])[0]
                def u32(o): return struct.unpack(endian+"I", t[o:o+4])[0]
                def entries(off):
                    out = {}
                    for k in range(u16(off)):
                        e = off + 2 + k * 12
                        out[u16(e)] = (u16(e+2), u32(e+4), e + 8)
                    return out
                ifd0 = entries(u32(4))
                exif_off = None
                if 0x8769 in ifd0:
                    exif_off = u32(ifd0[0x8769][2])
                for table in ([entries(exif_off)] if exif_off else []) + [ifd0]:
                    for tag in (0x9003, 0x0132):
                        if tag in table:
                            typ, count, voff = table[tag]
                            raw = t[voff:voff+count] if count <= 4 else t[u32(voff):u32(voff)+count]
                            txt = raw.split(b"\x00")[0].decode("ascii", "ignore").strip()
                            dt = datetime.datetime.strptime(txt, "%Y:%m:%d %H:%M:%S")
                            return int(dt.timestamp())
                return None
            i += 2 + size
    except Exception:
        return None
    return None

def scan_gallery(user=""):
    """All gallery items across auto-discovered roots, newest first.
    Date = EXIF DateTimeOriginal for JPEGs, else file mtime."""
    items = []
    roots = gallery_roots(user)
    SCAN_STATE.update(running=True, done=0, total=len(roots), root="")
    for idx, root in enumerate(roots):
        SCAN_STATE.update(done=idx, root=root)
        for it in scan_photos(root):
            it = dict(it)
            it["root"] = idx
            it["root_path"] = root
            it["album"] = str(Path(it["path"]).parent) if str(Path(it["path"]).parent) != "." else Path(root).name
            if not it["video"] and Path(it["name"]).suffix.lower() in (".jpg", ".jpeg"):
                ed = exif_date(Path(root) / it["path"])
                if ed:
                    it["mtime"] = ed
                it["geo"] = exif_geo(Path(root) / it["path"])
            it["date"] = datetime.datetime.fromtimestamp(it["mtime"]).strftime("%Y-%m-%d")
            items.append(it)
    items.sort(key=lambda x: -x["mtime"])
    SCAN_STATE.update(running=False, done=len(roots), root="", finished=int(time.time()))
    return apply_metadata(items)

def timeline_groups(items):
    groups, order = {}, []
    today = datetime.date.today()
    for it in items:
        d = datetime.date.fromisoformat(it["date"])
        if d == today:
            label = "Today"
        elif d == today - datetime.timedelta(days=1):
            label = "Yesterday"
        else:
            label = d.strftime("%a %d %b %Y")
        if label not in groups:
            groups[label] = []; order.append(label)
        groups[label].append(it)
    return [(label, groups[label]) for label in order]

def albums_of(items):
    """Albums grouped by (root, folder) — same-named folders in
    different roots (home vs pool) stay separate albums, so album
    archive/lock acts on exactly the album Rasel picked."""
    albums = {}
    for it in items:
        key = (it.get("root", 0), it["album"])
        a = albums.setdefault(key, {"name": it["album"], "root": key[0],
                                    "items": [], "cover": None})
        a["items"].append(it)
        if a["cover"] is None and not it["video"]:
            a["cover"] = it
    for a in albums.values():
        if a["cover"] is None and a["items"]:
            a["cover"] = a["items"][0]  # video-only album: poster thumb
    return sorted(albums.values(), key=lambda a: -max(i["mtime"] for i in a["items"]))

def album_items(items, root, name):
    return [i for i in items if i.get("root", 0) == root and i["album"] == name]

def search_items(items, q):
    q = (q or "").strip().lower()
    if not q:
        return items
    out = []
    for it in items:
        hay = (f"{it['name']} {it['path']} {it['album']} {it['date']} "
               f"{it.get('title','')} {it.get('description','')} {it.get('tags','')} "
               f"{'video' if it['video'] else 'photo'} "
               f"{'geo place location' if it.get('geo') else ''}").lower()
        if all(word in hay for word in q.split()):
            out.append(it)
    return out

def item_src(it, kind="photos"):
    if it.get("shared_id"):
        return f"/shared-file/{it['shared_id']}/" + quote(it["path"])
    if kind == "archive":
        return "/archive-file/" + quote(it["path"])
    return f"/file-r/{it.get('root', 0)}/" + quote(it["path"])

# --------------------------------------------------------- thumbnails ---
# Grid previews (Rasel 26 Dec: "Photos worked. No thumbnail preview.
# Video thumbs missing."): the grid used to load full-size originals
# (slow/blank on big photos) and videos showed a bare icon. Now every
# card loads a small cached JPEG: photos resized, videos get a poster
# frame. Engine: Pillow if present, else ffmpeg (KirraNAS installs it;
# bundle Docker installs it on first start), else original/placeholder
# fallback so the grid never breaks. Cache lives in the app home,
# keyed by path+mtime+size — originals are never modified.
THUMB_W = 400 if IS_64 else 256
_THUMB_LOCKS = {}
_THUMB_ENGINE = None

def thumb_engine():
    global _THUMB_ENGINE
    if _THUMB_ENGINE is None:
        try:
            import PIL.Image  # noqa
            _THUMB_ENGINE = "pillow+ffmpeg" if shutil.which("ffmpeg") else "pillow"
        except Exception:
            _THUMB_ENGINE = "ffmpeg" if shutil.which("ffmpeg") else "none"
    return _THUMB_ENGINE

def thumb_cache_path(src, width):
    st = Path(src).stat()
    key = hashlib.sha256(
        f"{Path(src).resolve()}|{st.st_mtime_ns}|{st.st_size}|{width}".encode()
    ).hexdigest()
    d = CFG.home / "thumbs" / key[:2]
    d.mkdir(parents=True, exist_ok=True)
    return d / (key + ".jpg")

def _thumb_pillow(src, dest, width):
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((width, width))
        im.save(dest, "JPEG", quality=80)

def _thumb_ffmpeg(src, dest, width, video):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not installed")
    vf = f"scale='min({width},iw)':-2"
    # poster frame ~1s in; retry at 0s for very short clips
    for ss in (["-ss", "1"] if video else []), (["-ss", "0"] if video else []):
        r = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *ss,
             "-i", str(src), "-frames:v", "1", "-vf", vf, "-q:v", "4",
             str(dest)], capture_output=True, timeout=30)
        if r.returncode == 0 and Path(dest).exists() and Path(dest).stat().st_size:
            return
    raise RuntimeError("ffmpeg thumbnail failed")

def make_thumbnail(src, width=THUMB_W):
    """Cached JPEG preview for a photo or video; None if no engine
    could make one (caller falls back to original/placeholder)."""
    src = Path(src)
    if not src.is_file() or src.suffix.lower() == ".svg":
        return None
    width = max(64, min(1600, int(width)))
    dest = thumb_cache_path(src, width)
    if dest.exists() and dest.stat().st_size:
        return dest
    with LOCK:
        lock = _THUMB_LOCKS.setdefault(str(dest), threading.Lock())
    with lock:
        if dest.exists() and dest.stat().st_size:
            return dest
        tmp = dest.with_suffix(f".{secrets.token_hex(4)}.tmp.jpg")
        video = src.suffix.lower() in VIDEO_EXTS
        try:
            if not video:
                try:
                    _thumb_pillow(src, tmp, width)
                except Exception:
                    _thumb_ffmpeg(src, tmp, width, video=False)
            else:
                _thumb_ffmpeg(src, tmp, width, video=True)
            tmp.replace(dest)
            return dest
        except Exception:
            tmp.unlink(missing_ok=True)
            return None

def item_thumb(it, kind="photos"):
    if it.get("shared_id"):
        return f"/shared-thumb/{it['shared_id']}/" + quote(it["path"])
    if kind == "archive":
        return "/archive-thumb/" + quote(it["path"])
    return f"/thumb-r/{it.get('root', 0)}/" + quote(it["path"])

def viewer_src(it, kind="photos"):
    # Browsers cannot render HEIC/TIFF originals: viewer gets a large
    # cached JPEG instead; everything else streams the original.
    if Path(it["name"]).suffix.lower() in (".heic", ".heif", ".tif", ".tiff"):
        return item_thumb(it, kind) + "?w=1600"
    return item_src(it, kind)

def auto_provision_sso(user):
    """First KirraNAS SSO sign-in: no setup wizard, gallery auto-found."""
    with LOCK:
        CFG.data["setup_done"] = True
        CFG.data["sso_user"] = user
        roots = discover_roots(user)
        # primary library = first discovered root with photos (archive/
        # locked live beside it); keep existing library if it has photos
        if roots and not _has_photos(CFG.library):
            CFG.data["library"] = roots[0]
        CFG.data["roots"] = roots
        CFG.save()
    return roots


# ------------------------------------------------ scan progress / geo ---
SCAN_STATE = {"running": False, "done": 0, "total": 0, "root": "", "finished": 0}
_SCAN_CACHE = {"items": None, "at": 0, "user": None}

def _gps_coord(vals, ref):
    try:
        d = vals[0] + vals[1] / 60 + vals[2] / 3600
        return -d if ref in ("S", "W") else d
    except Exception:
        return None

def exif_geo(path):
    """JPEG EXIF GPS (lat, lon) or None. Stdlib, bounded read."""
    try:
        with open(path, "rb") as f:
            data = f.read(262144)
        if data[:2] != b"\xff\xd8":
            return None
        i = 2
        while i + 4 < len(data):
            if data[i] != 0xFF:
                break
            marker, size = data[i+1], struct.unpack(">H", data[i+2:i+4])[0]
            seg = data[i+4:i+2+size]
            if marker == 0xE1 and seg[:6] == b"Exif\x00\x00":
                t = seg[6:]
                endian = "<" if t[:2] == b"II" else ">"
                def u16(o): return struct.unpack(endian+"H", t[o:o+2])[0]
                def u32(o): return struct.unpack(endian+"I", t[o:o+4])[0]
                def entries(off):
                    return {u16(off+2+k*12): (u16(off+2+k*12+2), u32(off+2+k*12+4), off+2+k*12+8)
                            for k in range(u16(off))}
                def raw(entry):
                    typ, count, voff = entry
                    sizes = {1:1,2:1,3:2,4:4,5:8,7:1,9:4,10:8}
                    n = count * sizes.get(typ, 1)
                    return t[voff:voff+n] if n <= 4 else t[u32(voff):u32(voff)+n]
                def rationals(entry):
                    b = raw(entry); out = []
                    for k in range(0, len(b) - 7, 8):
                        num, den = struct.unpack(endian+"II", b[k:k+8])
                        out.append(num / den if den else 0)
                    return out
                ifd0 = entries(u32(4))
                if 0x8825 not in ifd0:
                    return None
                gps = entries(u32(ifd0[0x8825][2]))
                if not all(k in gps for k in (1, 2, 3, 4)):
                    return None
                lat = _gps_coord(rationals(gps[2]), raw(gps[1]).split(b"\x00")[0].decode("ascii","ignore"))
                lon = _gps_coord(rationals(gps[4]), raw(gps[3]).split(b"\x00")[0].decode("ascii","ignore"))
                if lat is None or lon is None or (lat == 0 and lon == 0):
                    return None
                return (round(lat, 6), round(lon, 6))
            i += 2 + size
    except Exception:
        return None
    return None

def places_of(items):
    """Group geo-tagged photos by ~1km place cell."""
    places = {}
    for it in items:
        if it.get("geo"):
            key = (round(it["geo"][0], 2), round(it["geo"][1], 2))
            p = places.setdefault(key, {"lat": key[0], "lon": key[1], "items": []})
            p["items"].append(it)
    return sorted(places.values(), key=lambda p: -len(p["items"]))

def folder_tree(user=""):
    """Browse roots (home + pools by default) and their subfolders."""
    out = []
    for idx, root in enumerate(gallery_roots(user)):
        subs = {}
        for it in scan_photos(root):
            folder = str(Path(it["path"]).parent)
            subs[folder] = subs.get(folder, 0) + 1
        out.append({"root": idx, "path": root,
                    "label": ("🏠 " if root.startswith("/home/") else
                              "🗄️ " if root.startswith("/srv") else "📁 ") + root,
                    "folders": sorted(subs.items())})
    return out

def metadata_all():
    return CFG.data.get("metadata") or {}

def apply_metadata(items):
    meta = metadata_all()
    for it in items:
        m = meta.get(item_src(it)) or {}
        it["title"] = m.get("title", "")
        it["description"] = m.get("description", "")
        it["tags"] = m.get("tags", "")
    return items


def safe_join(root, rel):
    """Resolve rel inside root; refuse traversal outside it."""
    root = Path(root).resolve()
    target = (root / unquote(rel)).resolve()
    if target != root and root not in target.parents:
        raise ValueError("path outside library")
    return target

def archive_photo(rel):
    src = safe_join(CFG.library, rel)
    if not src.is_file():
        raise ValueError("photo not found")
    dest = CFG.archive_dir / src.name
    n = 1
    while dest.exists():
        dest = CFG.archive_dir / f"{src.stem}-{n}{src.suffix}"; n += 1
    shutil.move(str(src), str(dest))
    return dest.name

def restore_photo(name):
    src = safe_join(CFG.archive_dir, name)
    if not src.is_file():
        raise ValueError("archived photo not found")
    dest = CFG.library / src.name
    n = 1
    while dest.exists():
        dest = CFG.library / f"{src.stem}-{n}{src.suffix}"; n += 1
    shutil.move(str(src), str(dest))
    return dest.name

def lock_photo(rel, password):
    if not FEATURES["locked_folder"]:
        raise ValueError("Locked folder is 64-bit only. " + LIMITED_WARNING)
    if not check_password(password, CFG.data.get("locked")):
        raise ValueError("wrong locked-folder password")
    src = safe_join(CFG.library, rel)
    if not src.is_file():
        raise ValueError("photo not found")
    dest = CFG.locked_dir / (src.name + LOCKED_EXT)
    n = 1
    while dest.exists():
        dest = CFG.locked_dir / f"{src.stem}-{n}{src.suffix}{LOCKED_EXT}"; n += 1
    dest.write_bytes(encrypt_bytes(password, src.read_bytes()))
    os.chmod(dest, 0o600)
    src.unlink()
    return dest.name

def unlock_photo(name, password):
    if not FEATURES["locked_folder"]:
        raise ValueError("Locked folder is 64-bit only. " + LIMITED_WARNING)
    src = safe_join(CFG.locked_dir, name)
    if not src.is_file():
        raise ValueError("locked photo not found")
    plain = decrypt_bytes(password, src.read_bytes())  # raises if wrong
    out_name = src.name[:-len(LOCKED_EXT)] if src.name.endswith(LOCKED_EXT) else src.name
    dest = CFG.library / out_name
    n = 1
    while dest.exists():
        dest = CFG.library / f"{Path(out_name).stem}-{n}{Path(out_name).suffix}"; n += 1
    dest.write_bytes(plain)
    src.unlink()
    return dest.name

# ------------------------------------------- profile / sharing / reset ---
def note_known_user(user):
    if user:
        with LOCK:
            known = CFG.data.get("known_users") or []
            if user not in known:
                known.append(user); CFG.data["known_users"] = known; CFG.save()

def can_reset_lock(user, is_admin=False):
    """Who can reset a forgotten locked-folder password: a KirraNAS
    admin (OIDC groups), the KirraPhotos admin, or the owner who
    first signed in with KirraNAS SSO. Not every signed-in user."""
    if not user:
        return False
    admin = (CFG.data.get("admin") or {}).get("username")
    return bool(is_admin or user == admin or user == CFG.data.get("sso_user"))

def reset_lock_password(user, new_password, is_admin=False):
    if not FEATURES["locked_folder"]:
        raise ValueError("Locked folder is 64-bit only. " + LIMITED_WARNING)
    if not can_reset_lock(user, is_admin):
        raise ValueError("Only a KirraNAS admin or the KirraPhotos owner "
                         "can reset the locked-folder password.")
    if len(new_password or "") < 4:
        raise ValueError("New locked-folder password needs 4+ characters.")
    with LOCK:
        CFG.data["locked"] = hash_password(new_password)
        CFG.data["locked_reset"] = {"by": user, "at": int(time.time())}
        CFG.save()

def shares_all():
    return CFG.data.get("shares") or []

def share_album(owner, root, name, recipients):
    """Share one album with other KirraNAS users by username. The
    server resolves the album from the owner's gallery scan; the
    recipient only ever sees that album folder, read-only."""
    items = album_items(scan_gallery(owner), root, name)
    if not items:
        raise ValueError("album not found")
    recips = []
    for r in recipients:
        r = (r or "").strip()
        if r and r != owner and r not in recips:
            recips.append(r)
    if not recips:
        raise ValueError("enter at least one KirraNAS username to share with")
    first = items[0]
    album_rel = str(Path(first["path"]).parent)
    with LOCK:
        shares = shares_all()
        for sh in shares:
            if (sh["owner"] == owner and sh["name"] == name
                    and sh["root_path"] == first["root_path"]
                    and sh["album_rel"] == album_rel):
                for r in recips:
                    if r not in sh["recipients"]:
                        sh["recipients"].append(r)
                CFG.data["shares"] = shares; CFG.save()
                return sh
        sh = {"id": secrets.token_hex(6), "owner": owner, "name": name,
              "root_path": first["root_path"], "album_rel": album_rel,
              "recipients": recips, "created": int(time.time())}
        shares.append(sh); CFG.data["shares"] = shares; CFG.save()
        return sh

def share_by_id(share_id):
    return next((sh for sh in shares_all() if sh["id"] == share_id), None)

def share_access(sh, user):
    return bool(sh and user and (user == sh["owner"]
                                 or user in (sh.get("recipients") or [])))

def shared_items(sh):
    folder = Path(sh["root_path"]) / sh["album_rel"]
    out = []
    for it in scan_photos(folder):
        # only this album folder itself, not nested sub-albums
        if str(Path(it["path"]).parent) != ".":
            continue
        it = dict(it); it["root"] = -1; it["shared_id"] = sh["id"]
        it["album"] = sh["name"]; it["date"] = datetime.datetime.fromtimestamp(
            it["mtime"]).strftime("%Y-%m-%d")
        out.append(it)
    return sorted(out, key=lambda x: -x["mtime"])

def unshare_album(share_id, user):
    with LOCK:
        shares = shares_all()
        for sh in list(shares):
            if sh["id"] != share_id:
                continue
            if user == sh["owner"]:
                shares.remove(sh)
            elif user in (sh.get("recipients") or []):
                sh["recipients"].remove(user)
                if not sh["recipients"]:
                    shares.remove(sh)
            else:
                raise ValueError("not your share")
            CFG.data["shares"] = shares; CFG.save()
            return True
    raise ValueError("share not found")

# ----------------------------------------------------------------- web ----
CSS = """
body{font-family:system-ui,sans-serif;background:#0f1226;color:#eef;margin:0}
header{padding:14px 20px;background:#171b38;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
header b{font-size:20px}
.kpProfile{margin-left:auto;display:flex;align-items:center;gap:9px;color:#eef;text-decoration:none}
.kpAvatar{width:40px;height:40px;border-radius:50%;background:linear-gradient(135deg,#6c5ce7,#c9a227);
 display:grid;place-items:center;font-weight:800;font-size:18px;color:#fff;
 border:2px solid rgba(255,255,255,.55);flex:none}
.kpAvatar.big{width:76px;height:76px;font-size:34px}.warn{background:#5a3b00;color:#ffe1a8;padding:12px 20px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:12px;padding:16px}
.card{background:#1c2147;border-radius:12px;overflow:visible}
.card img{border-radius:12px 12px 0 0}
.card:has(.kpMenu.open){z-index:20}
.card img{width:100%;height:150px;object-fit:cover;display:block;background:#111}
.card .meta{padding:8px;font-size:13px;word-break:break-all}
button,.btn{background:#6c5ce7;color:#fff;border:0;border-radius:8px;padding:7px 12px;cursor:pointer;text-decoration:none;display:inline-block}
button:disabled{background:#444;cursor:not-allowed}
input{padding:9px;border-radius:8px;border:1px solid #444;background:#11142e;color:#eef}
.box{max-width:460px;margin:40px auto;background:#1c2147;padding:24px;border-radius:14px}
.tabs a{color:#cfd3ff;margin-right:14px}.msg{padding:10px 20px;color:#9fe8b1}
.err{padding:10px 20px;color:#ff9a9a}footer{padding:18px 20px;color:#9aa;font-size:13px}
.card img{cursor:zoom-in}
.grid{grid-template-columns:repeat(auto-fill,minmax(160px,1fr))}
.card{position:relative}.card img{height:160px;aspect-ratio:1}
.card .ov{position:absolute;left:0;right:0;bottom:44px;padding:18px 8px 6px;font-size:12px;
 background:linear-gradient(transparent,rgba(0,0,0,.75));color:#fff;pointer-events:none}
h2.day{position:sticky;top:0;background:#0f1226;padding:10px 16px;margin:0;z-index:3;font-size:17px}
.chips{padding:10px 16px 0;display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.chips a{color:#cfd3ff;background:#1c2147;padding:6px 12px;border-radius:999px;text-decoration:none}
.chips a.on{background:#6c5ce7;color:#fff}
.albumGrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px;padding:16px}
.album{background:#1c2147;border-radius:14px;overflow:visible;color:#eef;text-decoration:none;position:relative}
.album img{border-radius:14px 14px 0 0}
.album:has(.kpMenu.open){z-index:20}
.album a{color:#eef;text-decoration:none;display:block}
.album.kpSel{outline:3px solid #ffd166;outline-offset:-3px}
.album.kpSel .kpCheck{background:#ffd166;color:#221a00;border-color:#ffd166}
body.kpSelecting .album{cursor:pointer}
.album img{width:100%;height:150px;object-fit:cover;display:block;background:#111}
.album div{padding:10px}
#kpInfo{position:absolute;bottom:0;left:0;right:0;padding:12px 16px;color:#ddd;
 background:linear-gradient(transparent,rgba(0,0,0,.8));font-size:13px}
#kpViewer{position:fixed;inset:0;background:rgba(5,3,14,.96);z-index:50;display:none;place-items:center}
#kpViewer.open{display:grid}
#kpViewer img,#kpViewer video{max-width:96vw;max-height:86vh;object-fit:contain}
.kpArrow{position:absolute;top:50%;transform:translateY(-50%);font-size:44px;line-height:1;
 padding:10px 18px;border-radius:50%;background:rgba(20,12,40,.8);border:1px solid #7c5cff;z-index:2}
#kpPrev{left:12px}#kpNext{right:12px}
/* card actions hidden until corner/right-click/select (Rasel 26 Dec) */
.corner{position:absolute;top:6px;right:6px;z-index:4;width:34px;height:34px;
 border-radius:50%;background:rgba(10,8,30,.72);color:#fff;font-size:19px;
 line-height:1;padding:0;border:1px solid rgba(255,255,255,.35)}
.corner:hover{background:#6c5ce7}
.kpMenu{position:absolute;top:44px;right:6px;z-index:6;background:#232856;
 border:1px solid #4a4f8f;border-radius:10px;padding:6px;display:none;
 min-width:190px;box-shadow:0 10px 30px rgba(0,0,0,.55)}
.kpMenu.open{display:block}
.kpMenu button{display:block;width:100%;text-align:left;background:none;
 padding:9px 10px;border-radius:7px;font-size:14px}
.kpMenu button:hover{background:#6c5ce7}
.kpCheck{position:absolute;top:6px;left:6px;z-index:4;width:30px;height:30px;
 border-radius:50%;background:rgba(10,8,30,.72);color:#fff;display:none;
 place-items:center;font-size:17px;border:2px solid rgba(255,255,255,.6);
 display:grid;cursor:pointer}
.kpCheck:hover{border-color:#ffd166}
body.kpSelecting .card{cursor:pointer}
.card.kpSel{outline:3px solid #ffd166;outline-offset:-3px}
.card.kpSel .kpCheck{background:#ffd166;color:#221a00;border-color:#ffd166}
#kpBulk{position:fixed;left:50%;transform:translateX(-50%);bottom:16px;z-index:60;
 background:#232856;border:1px solid #6c5ce7;border-radius:14px;padding:10px 14px;
 display:none;gap:8px;align-items:center;flex-wrap:wrap;max-width:94vw;
 box-shadow:0 12px 36px rgba(0,0,0,.6)}
#kpBulk.open{display:flex}
/* view options: list / grid sizes (Rasel 26 Dec) */
body.kpGridS .grid{grid-template-columns:repeat(auto-fill,minmax(105px,1fr));gap:7px}
body.kpGridS .card img{height:105px}
body.kpGridL .grid{grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}
body.kpGridL .card img{height:240px}
body.kpList .grid{grid-template-columns:1fr;gap:6px}
body.kpList .card{display:flex;align-items:center}
body.kpList .card img{width:74px;height:56px;flex:none}
body.kpList .card .ov{display:none}
body.kpList .card .meta{flex:1}
body.kpList .corner{top:50%;transform:translateY(-50%)}
body.kpList .kpCheck{top:50%;transform:translateY(-50%);left:84px}
body.kpList .kpMenu{top:8px}
.kpViewBar{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.kpViewBar button{background:#1c2147;padding:6px 11px;border-radius:999px}
.kpViewBar button.on{background:#6c5ce7}
#kpToast{position:fixed;left:50%;bottom:96px;transform:translateX(-50%) translateY(16px);
 background:#141a3d;color:#fff;border:1px solid #6c5ce7;border-radius:14px;padding:12px 18px;
 z-index:9999;opacity:0;pointer-events:none;transition:.25s;max-width:92vw;text-align:center;
 box-shadow:0 12px 36px rgba(0,0,0,.6);font-weight:600}
#kpToast.open{opacity:1;transform:translateX(-50%) translateY(0)}
#kpToast.err{border-color:#e74c3c}
#kpModal{position:fixed;inset:0;background:rgba(5,7,24,.72);z-index:10000;display:none;
 align-items:center;justify-content:center;padding:18px}
#kpModal.open{display:flex}
#kpModal .box{background:#141a3d;color:#fff;border:1px solid #3a4178;border-radius:18px;
 padding:22px;max-width:420px;width:100%;box-shadow:0 18px 50px rgba(0,0,0,.65)}
#kpModal h3{margin:0 0 10px}
#kpModal input{width:100%;box-sizing:border-box;padding:11px;border-radius:10px;margin:8px 0 14px}
#kpModal .row{display:flex;gap:10px;justify-content:flex-end}
#kpBar{position:absolute;top:0;left:0;right:0;display:flex;gap:10px;align-items:center;
 padding:12px 16px;color:#fff;flex-wrap:wrap}
"""

VIEWER_HTML = """
<div id=kpToast role=status aria-live=polite></div>
<div id=kpModal role=dialog aria-modal=true><div class=box>
 <h3 id=kpModalTitle></h3><div id=kpModalMsg></div>
 <input id=kpModalInput type=password autocomplete=current-password style="display:none">
 <div class=row><button id=kpModalCancel>Cancel</button>
 <button id=kpModalOk style="background:#c9a227;color:#111;font-weight:700">OK</button></div>
</div></div>
<div id=kpBulk role=toolbar aria-label="Selected photos actions">
 <b id=kpBulkCount>0 selected</b>
 <button id=kpBulkFav onclick="kpBulk('favourite')">⭐ Favourite</button>
 <button onclick="kpBulk('archive')">📦 Archive</button>
 <button onclick="kpBulk('lock')">🔒 Lock</button>
 <button onclick="kpClearSel()">✕ Clear</button>
 <button onclick="kpToggleSelect(false)">Done</button></div>
<div id=kpViewer role=dialog aria-label="KirraPhotos viewer">
 <div id=kpBar><b id=kpName></b><span id=kpCount></span>
 <button id=kpPrevBtn title="Previous (Left arrow)">‹ Prev</button>
 <button id=kpNextBtn title="Next (Right arrow)">Next ›</button>
 <a class=btn id=kpTab target=_blank>↗ Tab</a>
 <a class=btn id=kpDl download>⬇ Download</a>
 <button id=kpPlay title="Slideshow">▶ Slideshow</button>
 <button id=kpFull title="Fullscreen">⛶ Full</button>
 <button id=kpClose title="Close (Esc)">✕ Close</button>
 <span>‹ › arrows · ← → keys · swipe</span></div>
 <div id=kpInfo></div>
 <button class=kpArrow id=kpPrev aria-label="Previous photo">‹</button>
 <div id=kpMedia></div>
 <button class=kpArrow id=kpNext aria-label="Next photo">›</button>
</div>
<script>
let kpIdx=0;
function kpSetView(v){document.body.classList.remove('kpGridS','kpGridL','kpList');
 if(v==='small')document.body.classList.add('kpGridS');
 if(v==='large')document.body.classList.add('kpGridL');
 if(v==='list')document.body.classList.add('kpList');
 try{localStorage.setItem('kpView',v);}catch(e){}
 document.querySelectorAll('[data-kpview]').forEach(b=>
  b.classList.toggle('on',b.dataset.kpview===v));}
document.addEventListener('DOMContentLoaded',()=>{
 let v='medium';try{v=localStorage.getItem('kpView')||'medium';}catch(e){}
 kpSetView(v);});
/* --- card actions: top-corner menu, right-click, select mode --- */
function kpCard(el){return el.closest('.card,.album');}
function kpCloseMenus(){document.querySelectorAll('.kpMenu.open')
 .forEach(m=>m.classList.remove('open'));}
function kpMenu(btn,ev){if(ev)ev.stopPropagation();
 const m=kpCard(btn).querySelector('.kpMenu'),was=m.classList.contains('open');
 kpCloseMenus();if(!was)m.classList.add('open');}
function kpContext(ev){ev.preventDefault();
 const card=kpCard(ev.target);if(!card)return;
 kpCloseMenus();card.querySelector('.kpMenu').classList.add('open');}
document.addEventListener('click',e=>{
 if(!e.target.closest('.kpMenu')&&!e.target.closest('.corner'))kpCloseMenus();});
function kpPost(url,data){return fetch(url,{method:'POST',
 headers:{'Content-Type':'application/x-www-form-urlencoded'},
 body:new URLSearchParams(data)});}
let kpToastTimer=null;
function kpToast(msg,err){const t=document.getElementById('kpToast');
 t.textContent=msg;t.className='open'+(err?' err':'');
 clearTimeout(kpToastTimer);kpToastTimer=setTimeout(()=>t.className='',3400);}
function kpModal(title,msg,needPw){return new Promise(res=>{
 const m=document.getElementById('kpModal'),inp=document.getElementById('kpModalInput');
 document.getElementById('kpModalTitle').textContent=title;
 document.getElementById('kpModalMsg').textContent=msg;
 inp.style.display=needPw?'':'none';inp.value='';
 inp.type=needPw==='text'?'text':'password';m.classList.add('open');
 if(needPw)setTimeout(()=>inp.focus(),50);
 const done=v=>{m.classList.remove('open');
  document.getElementById('kpModalOk').onclick=null;
  document.getElementById('kpModalCancel').onclick=null;res(v);};
 document.getElementById('kpModalOk').onclick=()=>done(needPw?inp.value:true);
 document.getElementById('kpModalCancel').onclick=()=>done(needPw?'':false);
 inp.onkeydown=e=>{if(e.key==='Enter')done(inp.value);
  if(e.key==='Escape')done('');};});}
function kpAction(action,btn){const c=kpCard(btn);kpCloseMenus();
 const src=c.dataset.src,path=c.dataset.path,kind=c.dataset.kind;
 if(action==='open'){c.querySelector('img').click();return;}
 if(action==='download'){location.href=src;return;}
 if(action==='edit'){location.href='/edit?src='+encodeURIComponent(src);return;}
 if(action==='favourite'){kpPost('/favourite',{src}).then(()=>location.reload());return;}
 if(action==='restore'){kpPost('/restore-photo',{path}).then(()=>location.reload());return;}
 if(action==='archive'){kpModal('📦 Archive','Archive '+c.dataset.name+'?').then(ok=>{
   if(ok)kpPost('/archive-photo',{path}).then(()=>{kpToast('Archived '+c.dataset.name);
    setTimeout(()=>location.reload(),700);});});return;}
 if(action==='lock'){kpModal('🔒 Lock','Locked folder password for '+c.dataset.name,true)
   .then(pw=>{if(pw)kPPostLock(path,pw);});return;}}
function kPPostLock(path,pw){kpPost('/lock-photo',{path,password:pw})
 .then(r=>{if(r.ok)location.reload();
  else r.text().then(t=>kpToast('Lock failed — wrong password?',true));});}
function kpToggleSelect(force){const on=force!==undefined?force:
 !document.body.classList.contains('kpSelecting');
 document.body.classList.toggle('kpSelecting',on);
 document.getElementById('kpBulk').classList.toggle('open',on);
 const b=document.getElementById('kpSelectBtn');
 if(b)b.textContent=on?'☑ Selecting…':'☑ Select';
 if(!on)kpClearSel();kpBulkCount();}
function kpCardClick(ev,idx){if(document.body.classList.contains('kpSelecting')){
 ev.stopPropagation();const c=kpCard(ev.target);
 c.classList.toggle('kpSel');
 const on=c.classList.contains('kpSel'),chk=c.querySelector('.kpCheck');
 chk.textContent=on?'✓':'';chk.setAttribute('aria-checked',on?'true':'false');
 kpBulkCount();return;}openViewer(idx);}
function kpCheckClick(ev,el){ev.stopPropagation();ev.preventDefault();
 if(!document.body.classList.contains('kpSelecting'))kpToggleSelect(true);
 const c=kpCard(el);c.classList.toggle('kpSel');
 const on=c.classList.contains('kpSel');
 el.textContent=on?'✓':'';el.setAttribute('aria-checked',on?'true':'false');
 kpBulkCount();}
function kpSelected(){return[...document.querySelectorAll('.card.kpSel,.album.kpSel')];}
function kpSelAlbums(){return[...document.querySelectorAll('.album.kpSel')];}
function kpClearSel(){kpSelected().forEach(c=>{c.classList.remove('kpSel');
 const chk=c.querySelector('.kpCheck');chk.textContent='';
 chk.setAttribute('aria-checked','false');});kpBulkCount();}
function kpBulkCount(){const n=kpSelected().length,na=kpSelAlbums().length;
 document.getElementById('kpBulkCount').textContent=
  na?n+' album(s) selected':n+' selected';
 const fav=document.getElementById('kpBulkFav');
 if(fav)fav.style.display=na?'none':'';}
function kpAlbumAction(action,btn){const c=kpCard(btn);kpCloseMenus();
 const name=c.dataset.name,count=c.dataset.count;
 if(action==='open'){location.href='/album?name='+encodeURIComponent(name)+
  '&root='+c.dataset.root;return;}
 if(action==='share'){kpModal('👥 Share album',
   'Share "'+name+'" with other KirraNAS users — usernames, comma separated. '+
   'They see this album read-only in Shared with me.','text')
   .then(who=>{if(!who)return;
    kpPost('/share-album',{root:c.dataset.root,name,recipients:who})
    .then(r=>r.json()).then(d=>{kpToast(d.message||'Shared',!d.ok);
     setTimeout(()=>location.reload(),1000);})
    .catch(()=>kpToast('Share failed',true));});return;}
 if(action==='unshare'){kpModal('👥 Unshare','Stop sharing "'+name+'"?')
   .then(ok=>{if(ok)kpPost('/unshare-album',{id:c.dataset.share})
    .then(()=>location.reload());});return;}
 if(action==='select'){if(!document.body.classList.contains('kpSelecting'))
   kpToggleSelect(true);
  if(!c.classList.contains('kpSel'))kpCheckClick({stopPropagation(){},
   preventDefault(){}},c.querySelector('.kpCheck'));return;}
 kpPostAlbums(action,[c]);}
async function kpPostAlbums(action,cards){
 const total=cards.reduce((n,c)=>n+(+c.dataset.count||0),0);
 let password='';
 if(action==='lock'){password=await kpModal('🔒 Lock album(s)',
   'Locked folder password — '+total+' item(s) in '+cards.length+
   ' album(s) will be encrypted',true);if(!password)return;}
 if(action==='archive'&&!await kpModal('📦 Archive album(s)',
   'Archive '+total+' item(s) from '+cards.length+' album(s)?'))return;
 kpToast('Working…');
 kpPost('/bulk-albums',{action,password,
  albums:JSON.stringify(cards.map(c=>({root:+c.dataset.root,
   name:c.dataset.name})))})
 .then(r=>r.json()).then(d=>{kpToast(d.message||'Done',!d.ok);
   setTimeout(()=>location.reload(),1100);})
 .catch(()=>kpToast('Album action failed',true));}
async function kpBulk(action){const sel=kpSelected(),albums=kpSelAlbums();
 if(albums.length){if(action==='favourite'){
   kpToast('Favourite works on photos, not albums.',true);return;}
  return kpPostAlbums(action,albums);}
 if(!sel.length){kpToast('Select photos or albums first — tap the tick box.',true);return;}
 let password='';
 if(action==='lock'){password=await kpModal('🔒 Lock '+sel.length+' photo(s)',
   'Locked folder password',true);if(!password)return;}
 if(action==='archive'&&!await kpModal('📦 Archive',
   'Archive '+sel.length+' photo(s)?'))return;
 kpToast('Working…');
 kpPost('/bulk',{action,password,
  srcs:JSON.stringify(sel.map(c=>c.dataset.src)),
  paths:JSON.stringify(sel.map(c=>c.dataset.path))})
 .then(r=>r.json()).then(d=>{kpToast(d.message||'Done');
   setTimeout(()=>location.reload(),900);})
 .catch(()=>kpToast('Bulk action failed',true))}
function kpShow(){
 const it=(window.KP_ITEMS||[])[kpIdx]; if(!it)return;
 document.getElementById('kpName').textContent=it.name;
 document.getElementById('kpCount').textContent=(kpIdx+1)+' / '+window.KP_ITEMS.length;
 document.getElementById('kpTab').href=it.src;
 document.getElementById('kpDl').href=it.src;
 document.getElementById('kpInfo').textContent=(it.title?it.title+' · ':'')+(it.date||'')+' · '+(it.album||'')+(it.tags?' · 🏷 '+it.tags:'')+(it.geo?' · 📍 '+it.geo[0]+', '+it.geo[1]:'')+' · '+Math.round((it.size||0)/1024)+' KB';
 document.getElementById('kpMedia').innerHTML=it.video
  ?'<video src="'+it.src+'" controls autoplay></video>'
  :'<img src="'+it.src+'" alt="">';
 const multi=window.KP_ITEMS.length>1;
 document.getElementById('kpPrev').style.display=multi?'':'none';
 document.getElementById('kpNext').style.display=multi?'':'none';
 [kpIdx-1,kpIdx+1].forEach(i=>{const n=window.KP_ITEMS[(i+window.KP_ITEMS.length)%window.KP_ITEMS.length];
  if(n&&!n.video)new Image().src=n.src;});
}
function kpStep(d){const n=window.KP_ITEMS.length;kpIdx=(kpIdx+d+n)%n;kpShow();}
function openViewer(i){kpIdx=i;document.getElementById('kpViewer').classList.add('open');kpShow();}
function closeViewer(){if(window.kpTimer){clearInterval(kpTimer);kpTimer=null;}document.getElementById('kpViewer').classList.remove('open');
 document.getElementById('kpMedia').innerHTML='';}
document.getElementById('kpPrev').onclick=document.getElementById('kpPrevBtn').onclick=()=>kpStep(-1);
document.getElementById('kpNext').onclick=document.getElementById('kpNextBtn').onclick=()=>kpStep(1);
document.getElementById('kpClose').onclick=closeViewer;
let kpTimer=null;
document.getElementById('kpPlay').onclick=e=>{
 if(kpTimer){clearInterval(kpTimer);kpTimer=null;e.target.textContent='▶ Slideshow';}
 else{kpTimer=setInterval(()=>kpStep(1),3500);e.target.textContent='⏸ Pause';}};
document.getElementById('kpFull').onclick=()=>{
 const v=document.getElementById('kpViewer');
 if(document.fullscreenElement)document.exitFullscreen();
 else if(v.requestFullscreen)v.requestFullscreen();};
document.addEventListener('keydown',e=>{
 if(!document.getElementById('kpViewer').classList.contains('open'))return;
 if(e.key==='ArrowLeft')kpStep(-1);else if(e.key==='ArrowRight')kpStep(1);
 else if(e.key==='Home'){kpIdx=0;kpShow();}
 else if(e.key==='End'){kpIdx=window.KP_ITEMS.length-1;kpShow();}
 else if(e.key==='Escape')closeViewer();});
let kpTx=null,kpTy=null;const kpV=document.getElementById('kpViewer');
kpV.addEventListener('touchstart',e=>{kpTx=e.touches[0].clientX;kpTy=e.touches[0].clientY;},{passive:true});
kpV.addEventListener('touchend',e=>{if(kpTx===null)return;
 const dx=e.changedTouches[0].clientX-kpTx,dy=e.changedTouches[0].clientY-kpTy;kpTx=kpTy=null;
 if(Math.abs(dx)>40&&Math.abs(dx)>Math.abs(dy))kpStep(dx<0?1:-1);},{passive:true});
</script>
"""

def profile_icon_html():
    user = getattr(_CURRENT, "user", None)
    if not user:
        return ""
    initial = html.escape(user.strip()[:1].upper() or "?")
    return (f"<a class=kpProfile href='/profile' title='Profile — {html.escape(user)}'>"
            f"<span>{html.escape(user)}</span>"
            f"<span class=kpAvatar aria-label='Profile'>{initial}</span></a>")

def page(title, body):
    warn = f'<div class="warn">{html.escape(LIMITED_WARNING)}</div>' if not IS_64 else ""
    return (f"<!doctype html><meta charset=utf-8><meta name=viewport "
            f"content='width=device-width,initial-scale=1'><title>{html.escape(title)}"
            f" — KirraPhotos</title><style>{CSS}</style>"
            f"<header><b>📷 KirraPhotos</b><span>{ARCH}-bit"
            f"{'' if IS_64 else ' limited'}</span>"
            f"<nav class=tabs><a href='/'>🕘 Timeline</a><a href='/albums'>🗂 Albums</a>"
            f"<a href='/folders'>📁 Folders</a><a href='/places'>📍 Places</a>"
            f"<a href='/search'>🔍 Search</a><a href='/favourites'>⭐ Favourites</a>"
            f"<a href='/archive'>Archive</a>"
            "<span class=kpViewBar title='View options'>👁"
            "<button data-kpview=list onclick=\"kpSetView('list')\" title='List view'>☰ List</button>"
            "<button data-kpview=small onclick=\"kpSetView('small')\" title='Small thumbnails'>▦ S</button>"
            "<button data-kpview=medium onclick=\"kpSetView('medium')\" title='Medium thumbnails'>▦ M</button>"
            "<button data-kpview=large onclick=\"kpSetView('large')\" title='Large thumbnails'>▦ L</button></span>"
            "<a href='#' id=kpSelectBtn onclick='kpToggleSelect();return false' "
            "title='Select photos for bulk actions'>☑ Select</a>"
            f"<a href='/locked'>🔒 Locked</a><a href='/help'>❓ Help</a></nav>"
            f"{profile_icon_html()}</header>"
            f"{warn}<div id=kpScan style='display:none;padding:8px 16px'>"
            f"🔍 Scanning gallery… <progress id=kpScanBar max=100 value=0 style='width:220px'></progress> "
            f"<span id=kpScanTxt></span></div>"
            f"<script>fetch('/api/scan').then(r=>r.json()).then(d=>{{"
            f"if(d.running){{document.getElementById('kpScan').style.display='block';"
            f"const t=setInterval(()=>fetch('/api/scan').then(r=>r.json()).then(d=>{{"
            f"document.getElementById('kpScanBar').value=d.total?100*d.done/d.total:0;"
            f"document.getElementById('kpScanTxt').textContent=d.root||'';"
            f"if(!d.running){{clearInterval(t);location.reload();}}}}),800);}}}}).catch(()=>{{}});</script>"
            f"{body}{VIEWER_HTML}<footer><a href='/help#about' title='Help → About'>KirraPhotos {VERSION}</a> · concept, idea and project "
            f"management — Rasel Mahmud, founder · Ashi + Arizrah developers · "
            f"KirraSyncAU@gmail.com · MIT</footer>").encode()

def help_page():
    """Help, with About inside it (Kirra standard: no separate About tab)."""
    return page("Help", f"""
<div style='padding:20px;max-width:860px;margin:auto'>
<h2>❓ Help</h2>
<p>Your photos stay in plain folders on your NAS; originals are never
modified. Archive moves photos out of the main view (nothing is deleted);
the locked folder encrypts at rest with your locked-folder password — if
you forget it, locked photos cannot be recovered. On 32-bit systems
KirraPhotos runs in limited mode (viewer + archive only). Stuck?
Help → ⭐ About → Copy system info, then Report an issue
(no passwords or tokens).</p>
<h3 id=about>⭐ About KirraPhotos</h3>
<p>Version <b>{VERSION}</b> · Build {VERSION} · Open source, no limitations, no subscription.
Embedded in KirraNAS as a default-installed app; a standalone repository is
still to be created, so repository/releases/issues currently live with KirraNAS.</p>
<p>Concept, idea and project management — <b>Rasel Mahmud</b> (founder). Developers: <b>Ashi and Arizrah</b> on his team.</p>
<p>🌐 Repository: <a href="https://github.com/KirraSyncAU/KirraNAS" target=_blank rel=noopener>github.com/KirraSyncAU/KirraNAS</a> · Organisation: <a href="https://github.com/KirraSyncAU" target=_blank rel=noopener>github.com/KirraSyncAU</a><br>⬇️ <a href="https://github.com/KirraSyncAU/KirraNAS/releases" target=_blank rel=noopener>Releases / updates</a> · 📜 <a href="https://github.com/KirraSyncAU/KirraNAS/blob/main/CHANGELOG.md" target=_blank rel=noopener>Changelog</a> · 🐛 <a href="https://github.com/KirraSyncAU/KirraNAS/issues" target=_blank rel=noopener>Report an issue</a></p>
<p>MIT licence. Copyright contact: KirraSyncAU@gmail.com.</p>
<p><button onclick="copySysInfo(this)">📋 Copy system info</button>
For issue reports — version + browser only, no passwords or tokens.</p>
<script>function copySysInfo(btn){{const t=['App: KirraPhotos','Version: '+'0.2.5','Build: '+'0.2.5','Browser: '+navigator.userAgent,'Language: '+navigator.language,'Platform: '+(navigator.platform||'')].join('\n');(navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).then(()=>{{if(btn)btn.textContent='✓ Copied — no passwords or tokens'}}).catch(()=>{{const p=document.createElement('pre');p.textContent=t;if(btn)btn.after(p)}})}}</script></div>""")

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_bytes(self, code, data, ctype="text/html; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to, cookie=None):
        extra = {"Location": to}
        if cookie:
            extra["Set-Cookie"] = cookie
        self.send_bytes(302, b"", extra=extra)

    def form(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode() if length else ""
        return {k: v[0] for k, v in parse_qs(raw).items()}

    def session_user(self):
        cookie = self.headers.get("Cookie", "")
        for part in cookie.split(";"):
            if part.strip().startswith("kpsession="):
                return SESSIONS.get(part.strip()[10:])
        return None

    def session_info(self):
        cookie = self.headers.get("Cookie", "")
        for part in cookie.split(";"):
            if part.strip().startswith("kpsession="):
                return SESSION_INFO.get(part.strip()[10:]) or {}
        return {}

    def new_session(self, user, admin=False, via="own"):
        token = secrets.token_urlsafe(32)
        SESSIONS[token] = user
        SESSION_INFO[token] = {"user": user, "admin": bool(admin), "via": via}
        note_known_user(user)
        return f"kpsession={token}; HttpOnly; SameSite=Lax; Path=/"

    # -- GET -------------------------------------------------------------
    def do_GET(self):
        _CURRENT.user = self.session_user()
        u = urlparse(self.path)
        path, qs = u.path, parse_qs(u.query)
        try:
            if path == "/health":
                return self.send_bytes(200, json.dumps(
                    {"app": "KirraPhotos", "version": VERSION, "arch": ARCH,
                     "features": FEATURES, "sso": bool(oidc_cfg()["issuer"]), "sso_secret_set": bool(oidc_cfg()["client_secret"]), "sso_ca_exists": bool(oidc_cfg()["ca_file"] and Path(oidc_cfg()["ca_file"]).exists()),
                     "setup_done": bool(CFG.data.get("setup_done")),
                     "thumbnails": thumb_engine()}).encode(), "application/json")
            if path == "/oidc/login":
                return self.oidc_login()
            if path == "/oidc/callback":
                return self.oidc_callback(qs)
            if not CFG.data.get("setup_done"):
                # KirraNAS SSO configured: straight to KirraNAS sign-in,
                # then auto-provisioned gallery — never own setup/login.
                if oidc_cfg()["issuer"] and path != "/login":
                    return self.redirect("/oidc/login")
                if path == "/login" and oidc_cfg()["issuer"]:
                    return self.login_page()
                return self.setup_page()
            if path == "/login":
                return self.login_page()
            if path == "/logout":
                return self.redirect("/login", "kpsession=; Max-Age=0; Path=/")
            if not self.session_user():
                if oidc_cfg()["issuer"] and path == "/":
                    return self.redirect("/oidc/login")
                return self.redirect("/login")
            if path == "/":
                return self.photos_page(qs)
            if path == "/help":
                return self.send_bytes(200, help_page())
            if path == "/albums":
                return self.albums_page()
            if path == "/album":
                return self.album_page(qs)
            if path == "/search":
                return self.search_page(qs)
            if path == "/favourites":
                return self.favourites_page()
            if path == "/folders":
                return self.folders_page(qs)
            if path == "/places":
                return self.places_page(qs)
            if path == "/edit":
                return self.edit_page(qs)
            if path == "/api/scan":
                return self.send_bytes(200, json.dumps(SCAN_STATE).encode(),
                                       "application/json")
            if path == "/archive":
                return self.archive_page()
            if path == "/locked":
                return self.locked_page()
            if path == "/profile":
                return self.profile_page(qs)
            if path == "/shared-album":
                return self.shared_album_page(qs)
            if path.startswith("/shared-file/") or path.startswith("/shared-thumb/"):
                thumb = path.startswith("/shared-thumb/")
                rest = path[len("/shared-thumb/") if thumb else len("/shared-file/"):]
                sid, _, rel = rest.partition("/")
                sh = share_by_id(sid)
                if not share_access(sh, self.session_user()):
                    return self.send_bytes(403, b"not shared with you", "text/plain")
                folder = Path(sh["root_path"]) / sh["album_rel"]
                return (self.serve_thumb(folder, rel, qs) if thumb
                        else self.serve_file(folder, rel))
            if path.startswith("/thumb-r/"):
                rest = path[9:]
                idx, _, rel = rest.partition("/")
                roots = gallery_roots(self.session_user() or "")
                if not idx.isdigit() or int(idx) >= len(roots):
                    return self.send_bytes(404, b"not found", "text/plain")
                return self.serve_thumb(Path(roots[int(idx)]), rel, qs)
            if path.startswith("/thumb/"):
                return self.serve_thumb(CFG.library, path[7:], qs)
            if path.startswith("/archive-thumb/"):
                return self.serve_thumb(CFG.archive_dir, path[15:], qs)
            if path.startswith("/file-r/"):
                rest = path[8:]
                idx, _, rel = rest.partition("/")
                roots = gallery_roots(self.session_user() or "")
                if not idx.isdigit() or int(idx) >= len(roots):
                    return self.send_bytes(404, b"not found", "text/plain")
                return self.serve_file(Path(roots[int(idx)]), rel)
            if path.startswith("/file/"):
                return self.serve_file(CFG.library, path[6:])
            if path.startswith("/archive-file/"):
                return self.serve_file(CFG.archive_dir, path[14:])
            return self.send_bytes(404, page("Not found", "<p class=err>Not found.</p>"))
        except Exception as e:
            return self.send_bytes(500, page("Error", f"<p class=err>{html.escape(str(e))}</p>"))

    def setup_page(self, err=""):
        locked = ("<p>🔒 Locked folder password (64-bit): "
                  "<input type=password name=locked_password></p>" if IS_64 else
                  f"<p>{html.escape(LIMITED_WARNING)}</p>")
        body = f"""<div class=box><h2>Welcome to KirraPhotos</h2>
        <p>First-run setup: create your KirraPhotos admin account. In KirraNAS
        you can also open KirraPhotos through the gatekeeper with your
        KirraNAS login — this account is for standalone use.</p>
        <p class=err>{html.escape(err)}</p>
        <form method=post action=/setup>
        <p>Admin username<br><input name=username required></p>
        <p>Admin password<br><input type=password name=password required></p>
        <p>Photo library folder<br><input name=library value="{html.escape(CFG.data['library'])}" size=40></p>
        {locked}<button>Create admin &amp; start</button></form></div>"""
        self.send_bytes(200, page("Setup", body))

    def login_page(self, err=""):
        sso = ("<p><a class=btn href='/oidc/login' style='font-size:17px'>"
               "Continue with KirraNAS</a></p><p>— or KirraPhotos own login —</p>"
               if oidc_cfg()["issuer"] else "")
        body = f"""<div class=box><h2>Sign in</h2>{sso}<p class=err>{html.escape(err)}</p>
        <form method=post action=/login>
        <p>Username<br><input name=username required></p>
        <p>Password<br><input type=password name=password required></p>
        <button>Sign in</button></form></div>"""
        self.send_bytes(200, page("Sign in", body))

    def cards(self, items, kind, offset=0):
        out = []
        viewer_items = [{"src": viewer_src(it, kind), "name": it["name"],
                         "video": bool(it["video"]), "size": it.get("size", 0),
                         "date": it.get("date", ""), "album": it.get("album", ""), "title": it.get("title", ""), "tags": it.get("tags", ""), "geo": it.get("geo")}
                        for it in items]
        for idx, it in enumerate(items):
            src = item_src(it, kind)
            thumb = item_thumb(it, kind)
            # cached thumbnail preview (video = poster frame); if the
            # thumb cannot be made, fall back to the original photo.
            # Actions are hidden (Rasel 26 Dec): top-corner ⋯ menu,
            # right-click menu, or ☑ Select mode for bulk actions —
            # no Archive/Lock buttons cluttering every photo.
            img = (f"<img loading=lazy src='{thumb}' "
                   f"onerror=\"this.onerror=null;this.src='{src}'\" "
                   f"onclick='kpCardClick(event,{idx + offset})' "
                   f"title='Open in KirraPhotos viewer (‹ › arrows, keyboard, swipe); "
                   f"right-click for actions'>")
            fav = item_src(it) in (CFG.data.get("favourites") or [])
            menu = [f"<button onclick=\"kpAction('open',this)\">👁 Open</button>"]
            if kind == "photos":
                menu.append(f"<button onclick=\"kpAction('favourite',this)\">"
                            f"{'⭐ Unfavourite' if fav else '☆ Favourite'}</button>")
                menu.append("<button onclick=\"kpAction('edit',this)\">✏️ Edit title/tags</button>")
            menu.append("<button onclick=\"kpAction('download',this)\">⬇ Download</button>")
            if kind == "photos" and it.get("root", 0) == 0:
                menu.append("<button onclick=\"kpAction('archive',this)\">📦 Archive</button>")
                if FEATURES["locked_folder"]:
                    menu.append("<button onclick=\"kpAction('lock',this)\">🔒 Lock</button>")
                else:
                    menu.append("<button disabled title='64-bit only'>🔒 Lock (64-bit only)</button>")
            elif kind == "archive":
                menu.append("<button onclick=\"kpAction('restore',this)\">↩ Restore</button>")
            menu.append("<button onclick=\"kpToggleSelect(true);kpCloseMenus()\">☑ Select…</button>")
            ov = (f"<div class=ov>{html.escape(it.get('title') or it.get('date',''))}"
                  f"{' · 🎞️' if it['video'] else ''}{' · 📍' if it.get('geo') else ''}"
                  f"{' · ⭐' if fav else ''}</div>") if kind == "photos" else ""
            out.append(
                f"<div class=card data-kind='{kind}' data-src='{html.escape(src)}' "
                f"data-path='{html.escape(it['path'])}' data-name='{html.escape(it['name'])}' "
                f"oncontextmenu='kpContext(event)'>"
                f"<span class=kpCheck role=checkbox aria-checked=false tabindex=0 "
                f"title='Tick to select' onclick='kpCheckClick(event,this)'></span>"
                f"<button class=corner title='Actions (or right-click)' "
                f"onclick='kpMenu(this,event)'>⋯</button>"
                f"<div class=kpMenu>{''.join(menu)}</div>"
                f"{img}{ov}<div class=meta>{html.escape(it['name'])}"
                f"<br>{it['size']//1024} KB</div></div>")
        script = ("<script>window.KP_ITEMS=" + json.dumps(viewer_items) + ";</script>"
                  if viewer_items else "")
        return script + ("".join(out) or "<p class=msg>No photos here yet. Add photos to the library folder.</p>")


    def _public_base(self):
        cfg = oidc_cfg()
        if cfg["redirect_uri"]:
            return cfg["redirect_uri"].rsplit("/oidc/callback", 1)[0]
        proto = self.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip()
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host", "localhost")
        return f"{proto}://{host}"

    def oidc_login(self):
        cfg = oidc_cfg()
        if not cfg["issuer"]:
            return self.redirect("/login")
        state = secrets.token_urlsafe(16)
        SESSIONS["oidc:" + state] = "pending"
        redirect_uri = cfg["redirect_uri"] or self._public_base() + "/oidc/callback"
        url = (cfg["issuer"] + "/oidc/authorize?response_type=code"
               f"&client_id={quote(cfg['client_id'])}&scope=openid%20profile"
               f"&redirect_uri={quote(redirect_uri, safe='')}&state={state}")
        return self.redirect(url)

    def oidc_callback(self, qs):
        cfg = oidc_cfg()
        code = qs.get("code", [""])[0]
        state = qs.get("state", [""])[0]
        if not cfg["issuer"] or not code or SESSIONS.pop("oidc:" + state, None) is None:
            return self.login_page("KirraNAS sign-in failed — try again.")
        redirect_uri = cfg["redirect_uri"] or self._public_base() + "/oidc/callback"
        try:
            info = oidc_exchange(cfg, code, redirect_uri)
        except Exception as e:
            print(f"KirraPhotos OIDC exchange failed: {type(e).__name__}: {e}", flush=True)
            return self.login_page(f"KirraNAS sign-in failed ({type(e).__name__}) — reinstall KirraPhotos from App Store to refresh SSO, or check issuer/CA.")
        user = info.get("preferred_username") or info.get("sub") or "kirranas-user"
        auto_provision_sso(user)   # auto gallery, no setup wizard
        is_admin = "admin" in (info.get("groups") or [])
        return self.redirect("/", self.new_session(user, admin=is_admin, via="kirranas"))

    def _chips(self, qs, base="/"):
        kind = qs.get("kind", ["all"])[0]
        chips = "".join(
            f"<a class='{'on' if kind == k else ''}' href='{base}?kind={k}'>{label}</a>"
            for k, label in (("all", "All"), ("photos", "📷 Photos"), ("videos", "🎞️ Videos")))
        return kind, f"<div class=chips>{chips}</div>"

    def _filter_kind(self, items, kind):
        if kind == "photos":
            return [i for i in items if not i["video"]]
        if kind == "videos":
            return [i for i in items if i["video"]]
        return items

    def photos_page(self, qs):
        """Timeline: date-grouped gallery over auto-discovered roots."""
        items = self._filter_kind(scan_gallery(self.session_user() or ""),
                                  qs.get("kind", ["all"])[0])
        kind, chips = self._chips(qs)
        page_no = max(1, int(qs.get("page", ["1"])[0] or 1))
        chunk = items[(page_no - 1) * PAGE_SIZE: page_no * PAGE_SIZE]
        nav = ""
        if page_no > 1:
            nav += f"<a class=btn href='/?kind={kind}&page={page_no-1}'>← Newer</a> "
        if page_no * PAGE_SIZE < len(items):
            nav += f"<a class=btn href='/?kind={kind}&page={page_no+1}'>Older →</a>"
        roots = gallery_roots(self.session_user() or "")
        body = (f"<p class=msg>🕘 Timeline · {len(items)} photos &amp; videos · "
                f"gallery folders found automatically: "
                f"{html.escape(', '.join(roots))}</p>{chips}")
        if not chunk:
            body += ("<p class=msg>No photos found yet. Put photos in "
                     "~/Pictures, ~/Photos or a pool Photos folder — "
                     "KirraPhotos finds them automatically.</p>")
        # viewer index must run across the whole page chunk: cards() is
        # called per day-group, so offset indexes via a shared list
        offset = 0
        for label, group in timeline_groups(chunk):
            body += f"<h2 class=day>{html.escape(label)} · {len(group)}</h2>"
            body += f"<div class=grid>{self.cards(group, 'photos', offset)}</div>"
            offset += len(group)
        # one KP_ITEMS for the whole chunk (cards() emitted per-group
        # scripts; this final one wins and matches offset indexes)
        viewer_items = [{"src": viewer_src(it), "name": it["name"],
                         "video": bool(it["video"]), "size": it.get("size", 0),
                         "date": it.get("date", ""), "album": it.get("album", ""), "title": it.get("title", ""), "tags": it.get("tags", ""), "geo": it.get("geo")}
                        for it in chunk]
        body += "<script>window.KP_ITEMS=" + json.dumps(viewer_items) + ";</script>"
        body += f"<p style='padding:0 16px'>{nav}</p>"
        self.send_bytes(200, page("Timeline", body))

    def albums_page(self):
        # Albums get the same tick-box + ⋯/right-click actions as
        # photos (Rasel 26 Dec): select albums, then Archive or Lock
        # the whole album from the bulk bar or its own menu.
        items = scan_gallery(self.session_user() or "")
        cards = []
        for a in albums_of(items):
            cover = item_thumb(a["cover"]) if a["cover"] else ""
            img = f"<img loading=lazy src='{cover}'>" if cover else "<div style='height:150px;display:grid;place-items:center;font-size:44px'>🎞️</div>"
            menu = ["<button onclick=\"kpAlbumAction('open',this)\">👁 Open album</button>"]
            if a["root"] == 0:
                menu.append("<button onclick=\"kpAlbumAction('archive',this)\">📦 Archive album</button>")
                if FEATURES["locked_folder"]:
                    menu.append("<button onclick=\"kpAlbumAction('lock',this)\">🔒 Lock album</button>")
                else:
                    menu.append("<button disabled title='64-bit only'>🔒 Lock album (64-bit only)</button>")
            else:
                menu.append("<button disabled title='Only main-library albums can archive/lock'>📦 Archive / 🔒 Lock (main library only)</button>")
            menu.append("<button onclick=\"kpAlbumAction('share',this)\">👥 Share album…</button>")
            menu.append("<button onclick=\"kpAlbumAction('select',this)\">☑ Select…</button>")
            href = f"/album?name={quote(a['name'])}&root={a['root']}"
            cards.append(
                f"<div class=album data-root='{a['root']}' "
                f"data-name='{html.escape(a['name'])}' data-count='{len(a['items'])}' "
                f"oncontextmenu='kpContext(event)'>"
                f"<span class=kpCheck role=checkbox aria-checked=false tabindex=0 "
                f"title='Tick to select album' onclick='kpCheckClick(event,this)'></span>"
                f"<button class=corner title='Album actions (or right-click)' "
                f"onclick='kpMenu(this,event)'>⋯</button>"
                f"<div class=kpMenu>{''.join(menu)}</div>"
                f"<a href='{href}'>{img}"
                f"<div><b>🗂 {html.escape(a['name'])}</b><br>{len(a['items'])} items</div></a></div>")
        body = (f"<p class=msg>🗂 Albums — your folders, automatically. "
                f"Tick albums to select, ⋯ or right-click to archive/lock/share a whole album.</p>"
                f"<div class=albumGrid>{''.join(cards) or '<p class=msg>No albums yet.</p>'}</div>")
        user = self.session_user() or ""
        shared = [sh for sh in shares_all()
                  if user in (sh.get("recipients") or [])]
        if shared:
            scards = []
            for sh in shared:
                its = shared_items(sh)
                cover = item_thumb(its[0]) if its else ""
                img = f"<img loading=lazy src='{cover}'>" if cover else "<div style='height:150px;display:grid;place-items:center;font-size:44px'>🗂</div>"
                scards.append(
                    f"<div class=album data-share='{sh['id']}' data-name='{html.escape(sh['name'])}' "
                    f"oncontextmenu='kpContext(event)'>"
                    f"<button class=corner title='Shared album actions' onclick='kpMenu(this,event)'>⋯</button>"
                    f"<div class=kpMenu><button onclick=\"location.href='/shared-album?id={sh['id']}'\">👁 Open album</button>"
                    f"<button onclick=\"kpAlbumAction('unshare',this)\">✕ Remove from my albums</button></div>"
                    f"<a href='/shared-album?id={sh['id']}'>{img}"
                    f"<div><b>👥 {html.escape(sh['name'])}</b><br>{len(its)} items · "
                    f"shared by {html.escape(sh['owner'])}</div></a></div>")
            body += (f"<h2 class=day>👥 Shared with me</h2>"
                     f"<div class=albumGrid>{''.join(scards)}</div>")
        mine = [sh for sh in shares_all() if sh["owner"] == user]
        if mine:
            rows = "".join(
                f"<p>👥 <b>{html.escape(sh['name'])}</b> shared with "
                f"{html.escape(', '.join(sh['recipients']))} "
                f"<form method=post action=/unshare-album style='display:inline'>"
                f"<input type=hidden name=id value='{sh['id']}'><button>Unshare</button></form></p>"
                for sh in mine)
            body += f"<div class=box style='max-width:760px;margin:16px'><h3>Albums you share</h3>{rows}</div>"
        self.send_bytes(200, page("Albums", body))

    def album_page(self, qs):
        name = qs.get("name", [""])[0]
        all_items = scan_gallery(self.session_user() or "")
        if "root" in qs:
            try:
                items = album_items(all_items, int(qs["root"][0]), name)
            except ValueError:
                items = []
        else:
            items = [i for i in all_items if i["album"] == name]
        body = (f"<p class=msg>🗂 {html.escape(name)} · {len(items)} items · "
                f"<a href='/albums'>← Albums</a></p><div class=grid>"
                f"{self.cards(items, 'photos')}</div>")
        self.send_bytes(200, page(name or "Album", body))

    def search_page(self, qs):
        q = qs.get("q", [""])[0]
        items = search_items(scan_gallery(self.session_user() or ""), q)
        body = (f"<form method=get action=/search class=chips>"
                f"<input name=q value='{html.escape(q)}' size=36 autofocus "
                f"placeholder='Search name, folder, date (2026-12), video…'>"
                f"<button>🔍 Search</button></form>"
                f"<p class=msg>{len(items)} result(s)"
                f"{' for ' + html.escape(q) if q else ''}</p>"
                f"<div class=grid>{self.cards(items[:PAGE_SIZE], 'photos')}</div>")
        self.send_bytes(200, page("Search", body))

    def favourites_page(self):
        favs = set(CFG.data.get("favourites") or [])
        items = [i for i in scan_gallery(self.session_user() or "")
                 if item_src(i) in favs]
        body = (f"<p class=msg>⭐ Favourites · {len(items)}</p>"
                f"<div class=grid>{self.cards(items, 'photos')}</div>")
        self.send_bytes(200, page("Favourites", body))


    def folders_page(self, qs):
        """Browse home/pools roots and subfolders."""
        root_q, folder_q = qs.get("root", [""])[0], qs.get("folder", [""])[0]
        if root_q.isdigit() and folder_q:
            items = [i for i in scan_gallery(self.session_user() or "")
                     if i["root"] == int(root_q)
                     and str(Path(i["path"]).parent) == folder_q]
            body = (f"<p class=msg>📁 {html.escape(folder_q)} · {len(items)} items · "
                    f"<a href='/folders'>← Folders</a></p><div class=grid>"
                    f"{self.cards(items, 'photos')}</div>")
            return self.send_bytes(200, page("Folder", body))
        body = "<p class=msg>📁 Folders — home and pools by default.</p>"
        for r in folder_tree(self.session_user() or ""):
            rows = "".join(
                f"<p><a class=btn href='/folders?root={r['root']}&folder={quote(f)}'>"
                f"📁 {html.escape(f)}</a> {n} items</p>" for f, n in r["folders"])
            body += (f"<div class=box style='max-width:760px;margin:16px'>"
                     f"<h3>{html.escape(r['label'])}</h3>{rows or '<p>No photos.</p>'}</div>")
        self.send_bytes(200, page("Folders", body))

    def places_page(self, qs):
        items = scan_gallery(self.session_user() or "")
        places = places_of(items)
        lat, lon = qs.get("lat", [""])[0], qs.get("lon", [""])[0]
        if lat and lon:
            sel = [i for p in places if str(p["lat"]) == lat and str(p["lon"]) == lon
                   for i in p["items"]]
            body = (f"<p class=msg>📍 {html.escape(lat)}, {html.escape(lon)} · "
                    f"{len(sel)} photos · <a href='/places'>← Places</a></p>"
                    f"<div class=grid>{self.cards(sel, 'photos')}</div>")
            return self.send_bytes(200, page("Place", body))
        rows = "".join(
            f"<p><a class=btn href='/places?lat={p['lat']}&lon={p['lon']}'>"
            f"📍 {p['lat']}, {p['lon']}</a> {len(p['items'])} photos · "
            f"<a target=_blank href='https://www.openstreetmap.org/?mlat={p['lat']}&mlon={p['lon']}#map=12/{p['lat']}/{p['lon']}'>map ↗</a></p>"
            for p in places)
        body = (f"<p class=msg>📍 Places — from photo GPS (EXIF), grouped nearby. "
                f"No location leaves your NAS unless you open a map link.</p>"
                f"<div style='padding:0 16px'>{rows or '<p>No geo-tagged photos found.</p>'}</div>")
        self.send_bytes(200, page("Places", body))

    def edit_page(self, qs):
        src = qs.get("src", [""])[0]
        m = metadata_all().get(src) or {}
        item = next((i for i in scan_gallery(self.session_user() or "")
                     if item_src(i) == src), None)
        name = item["name"] if item else src
        geo = (f"<p>📍 {item['geo'][0]}, {item['geo'][1]}</p>"
               if item and item.get("geo") else "")
        body = f"""<div class=box><h2>✏️ Edit metadata</h2>
        <p>{html.escape(name)}</p>{geo}
        <p>Saved in KirraPhotos only — the original photo file is never changed.</p>
        <form method=post action=/edit>
        <input type=hidden name=src value="{html.escape(src)}">
        <p>Title<br><input name=title size=40 value="{html.escape(m.get('title',''))}"></p>
        <p>Description<br><input name=description size=40 value="{html.escape(m.get('description',''))}"></p>
        <p>Tags (comma separated)<br><input name=tags size=40 value="{html.escape(m.get('tags',''))}"></p>
        <button>Save</button> <a class=btn href='/'>Cancel</a></form></div>"""
        self.send_bytes(200, page("Edit metadata", body))

    def archive_page(self):
        items = scan_photos(CFG.archive_dir)
        body = (f"<p class=msg>📦 Archive — {len(items)} photos kept out of the "
                f"main view, restorable any time.</p><div class=grid>"
                f"{self.cards(items, 'archive')}</div>")
        self.send_bytes(200, page("Archive", body))

    def locked_page(self, msg="", err=""):
        if not FEATURES["locked_folder"]:
            body = (f"<div class=box><h2>🔒 Locked folder — 64-bit only</h2>"
                    f"<p>{html.escape(LIMITED_WARNING)}</p></div>")
            return self.send_bytes(200, page("Locked", body))
        names = sorted(p.name for p in CFG.locked_dir.glob("*" + LOCKED_EXT))
        rows = "".join(
            f"<div class=card><div style='height:150px;display:grid;place-items:center;"
            f"font-size:44px'>🔒</div><div class=meta>{html.escape(n)}"
            f"<form method=post action=/unlock-photo>"
            f"<input type=hidden name=path value='{html.escape(n)}'>"
            f"<input type=password name=password placeholder='Locked password' size=14>"
            f"<button>🔓 Unlock</button></form></div></div>" for n in names)
        body = (f"<p class=msg>{html.escape(msg)}</p><p class=err>{html.escape(err)}</p>"
                f"<p class=msg>🔒 Locked folder — {len(names)} photos encrypted at rest. "
                f"Unlocking returns the photo to the library.</p>"
                f"<div class=grid>{rows or '<p class=msg>No locked photos.</p>'}</div>")
        self.send_bytes(200, page("Locked", body))

    def shared_album_page(self, qs):
        sh = share_by_id(qs.get("id", [""])[0])
        if not share_access(sh, self.session_user()):
            return self.send_bytes(403, page("Shared album",
                "<p class=err>This album is not shared with you.</p>"))
        items = shared_items(sh)
        body = (f"<p class=msg>👥 {html.escape(sh['name'])} · {len(items)} items · "
                f"shared by {html.escape(sh['owner'])} (read-only) · "
                f"<a href='/albums'>← Albums</a></p><div class=grid>"
                f"{self.cards(items, 'shared')}</div>")
        self.send_bytes(200, page(sh["name"], body))

    def profile_page(self, qs):
        user = self.session_user() or ""
        info = self.session_info()
        msg = qs.get("msg", [""])[0]; err = qs.get("err", [""])[0]
        via = "KirraNAS SSO" if info.get("via") == "kirranas" else "KirraPhotos own login"
        role = "admin" if info.get("admin") or can_reset_lock(user) else "user"
        roots = gallery_roots(user)
        known = ", ".join(CFG.data.get("known_users") or []) or user
        can_reset = can_reset_lock(user, info.get("admin"))
        reset = ""
        if FEATURES["locked_folder"]:
            reset = f"""
            <h3>🔒 Locked-folder password</h3>
            <form method=post action=/change-locked-password>
             <p>Current password<br><input type=password name=current required></p>
             <p>New password<br><input type=password name=new required></p>
             <p>Confirm new<br><input type=password name=confirm required></p>
             <button>Change locked password</button></form>
            <h4>Forgot it?</h4>
            <p>A KirraNAS admin or the KirraPhotos owner can reset it here.
            <b>Resetting does not unlock photos already locked</b> — they stay
            encrypted with the old password and still need that password to
            unlock. The new password applies to photos locked from now on.</p>"""
            if can_reset:
                reset += """
            <form method=post action=/reset-locked-password>
             <p>Type RESET to confirm<br><input name=confirm_reset required></p>
             <p>New locked password<br><input type=password name=new required></p>
             <p>Confirm new<br><input type=password name=confirm required></p>
             <button style="background:#c0392b">Reset locked password</button></form>"""
            else:
                reset += ("<p>Your account cannot reset it — ask a KirraNAS "
                          "admin or the KirraPhotos owner.</p>")
        body = f"""<div class=box style='max-width:640px'>
         <p><span class='kpAvatar big'>{html.escape(user[:1].upper() or '?')}</span></p>
         <h2>{html.escape(user)}</h2>
         <p class=msg>{html.escape(msg)}</p><p class=err>{html.escape(err)}</p>
         <p>Signed in with: <b>{via}</b> · Role: <b>{role}</b></p>
         <p>Gallery folders:<br>{html.escape(', '.join(roots))}</p>
         <p>KirraNAS users seen in KirraPhotos: {html.escape(known)}<br>
         Share an album from Albums → ⋯ → 👥 Share album… using their username.</p>
         {reset}
         <p><a class=btn href='/albums'>🗂 Albums</a>
         <a class=btn href='/logout'>Sign out</a></p></div>"""
        self.send_bytes(200, page("Profile", body))

    def serve_file(self, root, rel):
        target = safe_join(root, rel)
        if not target.is_file():
            return self.send_bytes(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_bytes(200, target.read_bytes(), ctype)

    def serve_thumb(self, root, rel, qs):
        target = safe_join(root, rel)
        if not target.is_file():
            return self.send_bytes(404, b"not found", "text/plain")
        try:
            width = int(qs.get("w", [THUMB_W])[0])
        except Exception:
            width = THUMB_W
        thumb = make_thumbnail(target, width)
        cache = {"Cache-Control": "private, max-age=604800"}
        if thumb:
            return self.send_bytes(200, thumb.read_bytes(), "image/jpeg", cache)
        # No engine / undecodable: browser-renderable photos fall back
        # to the original; videos/HEIC get a labelled placeholder.
        if target.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif",
                                      ".webp", ".bmp", ".avif", ".svg"):
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            return self.send_bytes(200, target.read_bytes(), ctype, cache)
        icon = "🎞️" if target.suffix.lower() in VIDEO_EXTS else "📷"
        svg = (f"<svg xmlns='http://www.w3.org/2000/svg' width='400' height='300'>"
               f"<rect width='400' height='300' fill='#1c2147'/>"
               f"<text x='200' y='165' font-size='64' text-anchor='middle'>{icon}</text></svg>")
        return self.send_bytes(200, svg.encode(), "image/svg+xml", cache)

    # -- POST ------------------------------------------------------------
    def do_POST(self):
        _CURRENT.user = self.session_user()
        path = urlparse(self.path).path
        f = self.form()
        try:
            if path == "/setup" and not CFG.data.get("setup_done"):
                user, pw = f.get("username", "").strip(), f.get("password", "")
                if not user or len(pw) < 6:
                    return self.setup_page("Username and a password of 6+ characters are required.")
                with LOCK:
                    CFG.data["admin"] = {"username": user, **hash_password(pw)}
                    if f.get("library"):
                        CFG.data["library"] = f["library"]
                        Path(f["library"]).mkdir(parents=True, exist_ok=True)
                    if IS_64 and f.get("locked_password"):
                        CFG.data["locked"] = hash_password(f["locked_password"])
                    CFG.data["setup_done"] = True
                    CFG.save()
                return self.redirect("/", self.new_session(user, admin=True))
            if path == "/login":
                admin = CFG.data.get("admin") or {}
                if (f.get("username") == admin.get("username")
                        and check_password(f.get("password", ""), admin)):
                    return self.redirect("/", self.new_session(admin["username"], admin=True))
                return self.login_page("Wrong username or password.")
            if not self.session_user():
                return self.redirect("/login")
            if path == "/favourite":
                src = f.get("src", "")
                with LOCK:
                    favs = CFG.data.get("favourites") or []
                    CFG.data["favourites"] = ([x for x in favs if x != src]
                                              if src in favs else favs + [src])
                    CFG.save()
                ref = urlparse(self.headers.get("Referer", "/"))
                return self.redirect((ref.path or "/") + (("?" + ref.query) if ref.query else ""))
            if path == "/edit":
                src = f.get("src", "")
                if src:
                    with LOCK:
                        meta = CFG.data.get("metadata") or {}
                        meta[src] = {"title": f.get("title", "")[:200],
                                     "description": f.get("description", "")[:1000],
                                     "tags": f.get("tags", "")[:300]}
                        CFG.data["metadata"] = meta
                        CFG.save()
                return self.redirect("/")
            if path == "/bulk":
                return self.bulk_action(f)
            if path == "/bulk-albums":
                return self.bulk_albums_action(f)
            if path == "/archive-photo":
                archive_photo(f["path"]); return self.redirect("/")
            if path == "/restore-photo":
                restore_photo(f["path"]); return self.redirect("/archive")
            if path == "/lock-photo":
                lock_photo(f["path"], f.get("password", "")); return self.redirect("/locked")
            if path == "/unlock-photo":
                unlock_photo(f["path"], f.get("password", "")); return self.redirect("/")
            if path == "/share-album":
                sh = share_album(self.session_user(), int(f.get("root", -1)),
                                 f.get("name", ""),
                                 f.get("recipients", "").split(","))
                return self.send_bytes(200, json.dumps(
                    {"ok": True, "id": sh["id"],
                     "message": f"Shared with {', '.join(sh['recipients'])}"}).encode(),
                    "application/json")
            if path == "/unshare-album":
                unshare_album(f.get("id", ""), self.session_user())
                ref = urlparse(self.headers.get("Referer", "/albums"))
                return self.redirect((ref.path or "/albums"))
            if path == "/change-locked-password":
                if not check_password(f.get("current", ""), CFG.data.get("locked")):
                    return self.redirect("/profile?err=Current+locked+password+is+wrong")
                if f.get("new") != f.get("confirm") or len(f.get("new", "")) < 4:
                    return self.redirect("/profile?err=New+passwords+must+match+(4%2B+characters)")
                with LOCK:
                    CFG.data["locked"] = hash_password(f["new"]); CFG.save()
                return self.redirect("/profile?msg=Locked+password+changed")
            if path in ("/reset-locked-password", "/set-locked-password"):
                if path == "/reset-locked-password" and f.get("confirm_reset") != "RESET":
                    return self.redirect("/profile?err=Type+RESET+to+confirm+the+reset")
                new = f.get("new") or f.get("password", "")
                if f.get("confirm") and f.get("confirm") != new:
                    return self.redirect("/profile?err=New+passwords+do+not+match")
                try:
                    reset_lock_password(self.session_user(), new,
                                        self.session_info().get("admin"))
                except ValueError as e:
                    return self.redirect("/profile?err=" + quote(str(e)))
                return self.redirect("/profile?msg=Locked+password+reset.+Photos+already+locked+still+need+the+old+password+to+unlock.")
            return self.send_bytes(404, page("Not found", "<p class=err>Not found.</p>"))
        except Exception as e:
            return self.send_bytes(400, page("Error", f"<p class=err>{html.escape(str(e))}</p>"
                                             f"<p><a class=btn href='/'>Back</a></p>"))

    def bulk_action(self, f):
        """Select-mode bulk actions: favourite / archive / lock."""
        action = f.get("action", "")
        try:
            srcs = json.loads(f.get("srcs", "[]"))
            paths = json.loads(f.get("paths", "[]"))
        except Exception:
            srcs, paths = [], []
        done, failed = 0, 0
        if action == "favourite":
            with LOCK:
                favs = CFG.data.get("favourites") or []
                for src in srcs:
                    if src not in favs:
                        favs.append(src); done += 1
                CFG.data["favourites"] = favs; CFG.save()
        elif action in ("archive", "lock"):
            for src, path in zip(srcs, paths):
                # only library (root 0) photos can archive/lock
                if not src.startswith("/file-r/0/"):
                    failed += 1; continue
                try:
                    if action == "archive":
                        archive_photo(path)
                    else:
                        lock_photo(path, f.get("password", ""))
                    done += 1
                except Exception:
                    failed += 1
        else:
            return self.send_bytes(400, json.dumps(
                {"ok": False, "message": "Unknown bulk action."}).encode(),
                "application/json")
        msg = f"{done} photo(s) {action}d" if action != "favourite" else f"{done} favourited"
        if failed:
            msg += f", {failed} skipped (not in main library or failed)"
        return self.send_bytes(200, json.dumps(
            {"ok": True, "done": done, "failed": failed, "message": msg}).encode(),
            "application/json")

    def bulk_albums_action(self, f):
        """Whole-album archive/lock. The server resolves each album's
        items itself from the gallery scan by (root, name) — the
        browser never supplies file paths."""
        action = f.get("action", "")
        if action not in ("archive", "lock"):
            return self.send_bytes(400, json.dumps(
                {"ok": False, "message": "Unknown album action."}).encode(),
                "application/json")
        try:
            wanted = json.loads(f.get("albums", "[]"))
        except Exception:
            wanted = []
        items = scan_gallery(self.session_user() or "")
        done = failed = albums_done = 0
        for w in wanted:
            try:
                root, name = int(w.get("root", -1)), str(w.get("name", ""))
            except Exception:
                failed += 1; continue
            album = album_items(items, root, name)
            if not album:
                failed += 1; continue
            moved = 0
            for it in album:
                if it.get("root", 0) != 0:
                    failed += 1; continue  # main library only, as photos
                try:
                    if action == "archive":
                        archive_photo(it["path"])
                    else:
                        lock_photo(it["path"], f.get("password", ""))
                    done += 1; moved += 1
                except Exception:
                    failed += 1
            if moved:
                albums_done += 1
        verb = "archived" if action == "archive" else "locked"
        msg = f"{done} item(s) from {albums_done} album(s) {verb}"
        if failed:
            msg += f", {failed} skipped (not in main library, not found, or failed)"
        return self.send_bytes(200, json.dumps(
            {"ok": done > 0, "done": done, "failed": failed,
             "albums": albums_done, "message": msg}).encode(),
            "application/json")

def main():
    global CFG
    ap = argparse.ArgumentParser(description="KirraPhotos")
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--home", default=os.environ.get(
        "KIRRAPHOTOS_HOME", str(Path.home() / ".kirraphotos")))
    ap.add_argument("--demo", action="store_true",
                    help="demo mode: admin demo/demo, sample library")
    args = ap.parse_args()
    CFG = Config(args.home)
    if args.demo and not CFG.data.get("setup_done"):
        CFG.data["admin"] = {"username": "demo", **hash_password("demo")}
        CFG.data["locked"] = hash_password("demo") if IS_64 else None
        CFG.data["setup_done"] = True
        CFG.save()
        sample = CFG.library / "welcome.svg"
        if not sample.exists():
            sample.write_text("<svg xmlns='http://www.w3.org/2000/svg' width='400' "
                              "height='300'><rect width='400' height='300' fill='#6c5ce7'/>"
                              "<text x='30' y='160' fill='white' font-size='28'>"
                              "KirraPhotos demo</text></svg>")
    mode = "64-bit full" if IS_64 else "32-bit LIMITED (viewer+archive)"
    print(f"KirraPhotos {VERSION} [{mode}] http://{args.host}:{args.port}/ "
          f"library={CFG.library}", flush=True)
    if not IS_64:
        print(LIMITED_WARNING, flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()

if __name__ == "__main__":
    main()
