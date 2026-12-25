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
import argparse, hashlib, hmac, html, json, mimetypes, os, platform
import secrets, shutil, struct, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

VERSION = "0.1.1"
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
LOCKED_EXT = ".kplock"
SESSIONS = {}
LOCK = threading.Lock()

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
                     "locked": None, "setup_done": False}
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

# ----------------------------------------------------------------- web ----
CSS = """
body{font-family:system-ui,sans-serif;background:#0f1226;color:#eef;margin:0}
header{padding:14px 20px;background:#171b38;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
header b{font-size:20px}.warn{background:#5a3b00;color:#ffe1a8;padding:12px 20px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:12px;padding:16px}
.card{background:#1c2147;border-radius:12px;overflow:hidden}
.card img{width:100%;height:150px;object-fit:cover;display:block;background:#111}
.card .meta{padding:8px;font-size:13px;word-break:break-all}
button,.btn{background:#6c5ce7;color:#fff;border:0;border-radius:8px;padding:7px 12px;cursor:pointer;text-decoration:none;display:inline-block}
button:disabled{background:#444;cursor:not-allowed}
input{padding:9px;border-radius:8px;border:1px solid #444;background:#11142e;color:#eef}
.box{max-width:460px;margin:40px auto;background:#1c2147;padding:24px;border-radius:14px}
.tabs a{color:#cfd3ff;margin-right:14px}.msg{padding:10px 20px;color:#9fe8b1}
.err{padding:10px 20px;color:#ff9a9a}footer{padding:18px 20px;color:#9aa;font-size:13px}
.card img{cursor:zoom-in}
#kpViewer{position:fixed;inset:0;background:rgba(5,3,14,.96);z-index:50;display:none;place-items:center}
#kpViewer.open{display:grid}
#kpViewer img,#kpViewer video{max-width:96vw;max-height:86vh;object-fit:contain}
.kpArrow{position:absolute;top:50%;transform:translateY(-50%);font-size:44px;line-height:1;
 padding:10px 18px;border-radius:50%;background:rgba(20,12,40,.8);border:1px solid #7c5cff;z-index:2}
#kpPrev{left:12px}#kpNext{right:12px}
#kpBar{position:absolute;top:0;left:0;right:0;display:flex;gap:10px;align-items:center;
 padding:12px 16px;color:#fff;flex-wrap:wrap}
"""

VIEWER_HTML = """
<div id=kpViewer role=dialog aria-label="KirraPhotos viewer">
 <div id=kpBar><b id=kpName></b><span id=kpCount></span>
 <button id=kpPrevBtn title="Previous (Left arrow)">‹ Prev</button>
 <button id=kpNextBtn title="Next (Right arrow)">Next ›</button>
 <a class=btn id=kpTab target=_blank>↗ Tab</a>
 <button id=kpClose title="Close (Esc)">✕ Close</button>
 <span>‹ › arrows · ← → keys · swipe on phone</span></div>
 <button class=kpArrow id=kpPrev aria-label="Previous photo">‹</button>
 <div id=kpMedia></div>
 <button class=kpArrow id=kpNext aria-label="Next photo">›</button>
</div>
<script>
let kpIdx=0;
function kpShow(){
 const it=(window.KP_ITEMS||[])[kpIdx]; if(!it)return;
 document.getElementById('kpName').textContent=it.name;
 document.getElementById('kpCount').textContent=(kpIdx+1)+' / '+window.KP_ITEMS.length;
 document.getElementById('kpTab').href=it.src;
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
function closeViewer(){document.getElementById('kpViewer').classList.remove('open');
 document.getElementById('kpMedia').innerHTML='';}
document.getElementById('kpPrev').onclick=document.getElementById('kpPrevBtn').onclick=()=>kpStep(-1);
document.getElementById('kpNext').onclick=document.getElementById('kpNextBtn').onclick=()=>kpStep(1);
document.getElementById('kpClose').onclick=closeViewer;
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

def page(title, body):
    warn = f'<div class="warn">{html.escape(LIMITED_WARNING)}</div>' if not IS_64 else ""
    return (f"<!doctype html><meta charset=utf-8><meta name=viewport "
            f"content='width=device-width,initial-scale=1'><title>{html.escape(title)}"
            f" — KirraPhotos</title><style>{CSS}</style>"
            f"<header><b>📷 KirraPhotos</b><span>{ARCH}-bit"
            f"{'' if IS_64 else ' limited'}</span>"
            f"<nav class=tabs><a href='/'>Photos</a><a href='/archive'>Archive</a>"
            f"<a href='/locked'>🔒 Locked</a><a href='/logout'>Sign out</a></nav></header>"
            f"{warn}{body}{VIEWER_HTML}<footer>KirraPhotos {VERSION} · concept, idea and project "
            f"management — Rasel Mahmud, founder · Ashi + Arizrah developers · "
            f"KirraSyncAU@gmail.com · MIT</footer>").encode()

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

    def new_session(self, user):
        token = secrets.token_urlsafe(32)
        SESSIONS[token] = user
        return f"kpsession={token}; HttpOnly; SameSite=Lax; Path=/"

    # -- GET -------------------------------------------------------------
    def do_GET(self):
        u = urlparse(self.path)
        path, qs = u.path, parse_qs(u.query)
        try:
            if path == "/health":
                return self.send_bytes(200, json.dumps(
                    {"app": "KirraPhotos", "version": VERSION, "arch": ARCH,
                     "features": FEATURES}).encode(), "application/json")
            if not CFG.data.get("setup_done"):
                return self.setup_page()
            if path == "/login":
                return self.login_page()
            if path == "/logout":
                return self.redirect("/login", "kpsession=; Max-Age=0; Path=/")
            if not self.session_user():
                return self.redirect("/login")
            if path == "/":
                return self.photos_page(qs)
            if path == "/archive":
                return self.archive_page()
            if path == "/locked":
                return self.locked_page()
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
        body = f"""<div class=box><h2>Sign in</h2><p class=err>{html.escape(err)}</p>
        <form method=post action=/login>
        <p>Username<br><input name=username required></p>
        <p>Password<br><input type=password name=password required></p>
        <button>Sign in</button></form></div>"""
        self.send_bytes(200, page("Sign in", body))

    def cards(self, items, kind):
        out = []
        viewer_items = [{"src": ("/file/" if kind == "photos" else "/archive-file/")
                         + quote(it["path"]), "name": it["name"],
                         "video": bool(it["video"])} for it in items]
        for idx, it in enumerate(items):
            p = quote(it["path"])
            src = ("/file/" if kind == "photos" else "/archive-file/") + p
            img = (f"<img loading=lazy src='{src}' onclick='openViewer({idx})' "
                   f"title='Open in KirraPhotos viewer (‹ › arrows, keyboard, swipe)'>"
                   if not it["video"] else
                   f"<div style='height:150px;display:grid;place-items:center;font-size:44px;cursor:pointer' "
                   f"onclick='openViewer({idx})' title='Play in KirraPhotos viewer'>🎞️</div>")
            actions = ""
            if kind == "photos":
                actions = (f"<form method=post action=/archive-photo>"
                           f"<input type=hidden name=path value='{html.escape(it['path'])}'>"
                           f"<button>📦 Archive</button></form>")
                if FEATURES["locked_folder"]:
                    actions += (f"<form method=post action=/lock-photo>"
                                f"<input type=hidden name=path value='{html.escape(it['path'])}'>"
                                f"<input type=password name=password placeholder='Locked password' size=14>"
                                f"<button>🔒 Lock</button></form>")
                else:
                    actions += "<button disabled title='64-bit only'>🔒 Lock (64-bit only)</button>"
            elif kind == "archive":
                actions = (f"<form method=post action=/restore-photo>"
                           f"<input type=hidden name=path value='{html.escape(it['path'])}'>"
                           f"<button>↩ Restore</button></form>")
            out.append(f"<div class=card>{img}<div class=meta>{html.escape(it['name'])}"
                       f"<br>{it['size']//1024} KB{actions}</div></div>")
        script = ("<script>window.KP_ITEMS=" + json.dumps(viewer_items) + ";</script>"
                  if viewer_items else "")
        return script + ("".join(out) or "<p class=msg>No photos here yet. Add photos to the library folder.</p>")

    def photos_page(self, qs):
        items = scan_photos(CFG.library)
        page_no = max(1, int(qs.get("page", ["1"])[0] or 1))
        chunk = items[(page_no - 1) * PAGE_SIZE: page_no * PAGE_SIZE]
        nav = ""
        if page_no > 1:
            nav += f"<a class=btn href='/?page={page_no-1}'>← Newer</a> "
        if page_no * PAGE_SIZE < len(items):
            nav += f"<a class=btn href='/?page={page_no+1}'>Older →</a>"
        body = (f"<p class=msg>{len(items)} photos · library "
                f"{html.escape(str(CFG.library))}</p><div class=grid>"
                f"{self.cards(chunk, 'photos')}</div><p style='padding:0 16px'>{nav}</p>")
        self.send_bytes(200, page("Photos", body))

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

    def serve_file(self, root, rel):
        target = safe_join(root, rel)
        if not target.is_file():
            return self.send_bytes(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_bytes(200, target.read_bytes(), ctype)

    # -- POST ------------------------------------------------------------
    def do_POST(self):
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
                return self.redirect("/", self.new_session(user))
            if path == "/login":
                admin = CFG.data.get("admin") or {}
                if (f.get("username") == admin.get("username")
                        and check_password(f.get("password", ""), admin)):
                    return self.redirect("/", self.new_session(admin["username"]))
                return self.login_page("Wrong username or password.")
            if not self.session_user():
                return self.redirect("/login")
            if path == "/archive-photo":
                archive_photo(f["path"]); return self.redirect("/")
            if path == "/restore-photo":
                restore_photo(f["path"]); return self.redirect("/archive")
            if path == "/lock-photo":
                lock_photo(f["path"], f.get("password", "")); return self.redirect("/locked")
            if path == "/unlock-photo":
                unlock_photo(f["path"], f.get("password", "")); return self.redirect("/")
            if path == "/set-locked-password":
                if not IS_64:
                    raise ValueError("Locked folder is 64-bit only.")
                with LOCK:
                    CFG.data["locked"] = hash_password(f["password"]); CFG.save()
                return self.redirect("/locked")
            return self.send_bytes(404, page("Not found", "<p class=err>Not found.</p>"))
        except Exception as e:
            return self.send_bytes(400, page("Error", f"<p class=err>{html.escape(str(e))}</p>"
                                             f"<p><a class=btn href='/'>Back</a></p>"))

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
