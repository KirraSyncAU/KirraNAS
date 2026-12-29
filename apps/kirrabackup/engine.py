# KirraBackup & Sync 0.3.8 — embedded in KirraNAS (30 Dec 2026).
# Founder, concept and project management: Rasel Mahmud.
# Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com
"""KirraBackup Windows — backup engine (sample, real local copy + rclone).

Safe defaults: incremental copy never deletes at the destination.
Mirror (rclone sync / delete extras) only when a job explicitly sets
mode="mirror" AND confirm_mirror=true.
"""
import hashlib, json, os, re, shlex, shutil, subprocess, time
from datetime import datetime, timedelta
from pathlib import Path

VERSION = "0.3.8"

def home_dir():
    env = os.environ.get("KIRRABACKUP_HOME")
    if env: return Path(env)
    if os.name == "nt":
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "KirraBackup"
    return Path.home() / ".kirrabackup"

def default_config():
    return {"mode": "standalone",  # standalone | kirranas (legacy single-server)
            "device_name": os.environ.get("COMPUTERNAME", "this-pc"),
            "kirranas_url": "", "kirranas_token": "",
            # One app (Backup & Sync): multiple KirraNAS servers, each with
            # its own secret key; sync_pairs merged from KirraNAS Agent.
            "servers": [], "sync_pairs": [], "agent_id": "", "shares": [],
            "theme": "purple", "jobs": []}

def load_json(path, fallback):
    try: return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception: return fallback

def save_json(path, data):
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp"); tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(p)

class Store:
    def __init__(self, root=None):
        self.root = Path(root) if root else home_dir()
        self.config_path = self.root / "config.json"
        self.state_path = self.root / "state.json"
        self.config = {**default_config(), **load_json(self.config_path, {})}
        self.state = load_json(self.state_path, {"jobs": {}, "agent_actions": []})
    def save_config(self): save_json(self.config_path, self.config)
    def save_state(self): save_json(self.state_path, self.state)
    def log(self, headline, detail="", status="done"):
        self.state.setdefault("agent_actions", []).insert(0, {
            "time": datetime.now().isoformat(timespec="seconds"),
            "headline": headline, "detail": detail, "status": status})
        self.state["agent_actions"] = self.state["agent_actions"][:200]
        self.save_state()

def next_run(job, after=None):
    after = after or datetime.now()
    sched = job.get("schedule", "manual")
    if sched == "manual" or not job.get("enabled", True): return None
    if sched == "interval":
        return after + timedelta(minutes=max(5, int(job.get("interval_minutes", 60))))
    hh, mm = (job.get("time", "02:00").split(":") + ["0"])[:2]
    cand = after.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
    days = job.get("days") or []
    if days:  # exact KirraNAS sync schedule: chosen weekdays + time
        for add in range(8):
            c = cand + timedelta(days=add)
            if c > after and c.weekday() in [int(d) for d in days]: return c
        return None
    if sched == "daily":
        return cand if cand > after else cand + timedelta(days=1)
    if sched == "weekly":
        cand += timedelta(days=(int(job.get("weekday", 6)) - cand.weekday()) % 7)
        return cand if cand > after else cand + timedelta(days=7)
    if sched == "hourly":
        return after.replace(minute=int(mm), second=0, microsecond=0) + timedelta(hours=1)
    return None

def is_due(job, job_state, now=None):
    now = now or datetime.now()
    if not job.get("enabled", True) or job.get("schedule", "manual") == "manual": return False
    nxt = job_state.get("next_run")
    if nxt:
        try: return datetime.fromisoformat(nxt) <= now
        except Exception: return False
    return True  # enabled scheduled job never ran: run once, then schedule

_rclone_config_ready = False
def ensure_rclone_config():
    """Service runs as SYSTEM; the user's own rclone remotes (ip3/ip4)
    live in their profile, invisible to SYSTEM. Use one shared config in
    ProgramData/KirraBackup/rclone.conf for every rclone call, migrating
    (copy, never move/overwrite) the newest user-profile config first run."""
    global _rclone_config_ready
    if _rclone_config_ready or os.name != "nt": return
    _rclone_config_ready = True
    if os.environ.get("RCLONE_CONFIG"): return
    target = home_dir() / "rclone.conf"
    try:
        if not target.exists():
            cands = []
            appdata = os.environ.get("APPDATA")
            if appdata: cands.append(Path(appdata) / "rclone" / "rclone.conf")
            users = Path(os.environ.get("SystemDrive", "C:") + "\\Users")
            if users.is_dir():
                for u in users.iterdir():
                    if u.name.lower() in ("public", "default", "default user", "all users"): continue
                    cands.append(u / "AppData" / "Roaming" / "rclone" / "rclone.conf")
            found = [c for c in cands if c.is_file() and c.stat().st_size]
            if found:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(max(found, key=lambda c: c.stat().st_mtime), target)
        os.environ["RCLONE_CONFIG"] = str(target)
    except Exception:
        pass  # fall back to rclone default; remembered remotes still list

def rclone_path():
    ensure_rclone_config()
    return shutil.which("rclone") or shutil.which("rclone.exe")


# --- 0.3.8 UTF-8 safe subprocess output ---
# Windows text=True decodes with the locale charmap (cp1252), which crashed
# rclone runs on filenames containing bytes like 0x8d ("'charmap' codec
# can't decode byte 0x8d"). Every child process is now read as bytes and
# decoded UTF-8 with errors="replace": Bengali/Unicode names survive,
# stray non-UTF8 bytes become � in the shell log instead of killing the job.
def decode_output(raw):
    if raw is None: return ""
    if isinstance(raw, str): return raw
    return bytes(raw).decode("utf-8", errors="replace")

def child_env():
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env

def run_capture(cmd, timeout=None):
    """subprocess.run replacement: capture stdout/stderr, decode UTF-8
    errors=replace (never locale charmap). Returns CompletedProcess with
    str stdout/stderr, same shape callers used with text=True."""
    out = subprocess.run(cmd, capture_output=True, timeout=timeout, env=child_env())
    return subprocess.CompletedProcess(cmd, out.returncode,
                                       decode_output(out.stdout),
                                       decode_output(out.stderr))

def popen_lines(cmd):
    """Yield decoded stdout+stderr lines from a long-running child
    (rclone/Duplicati/UrBackup shell). Binary pipe + UTF-8 replace."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, bufsize=0, env=child_env())
    return proc

# --- 0.3.8 selectable rclone option flags (per job / sync pair) ---
# Grouped plain-English checkboxes in the dashboard; stored on the job as
# job["rclone_options"]. Defaults are safe: progress on, nothing that
# skips/errors/deletes beyond the chosen backup type.
RCLONE_BOOL_FLAGS = {
    # key: (flag, group, plain-English label, default)
    "progress": ("--progress", "Progress & logging",
                 "Show live progress in the shell window (--progress)", True),
    "ignore_existing": ("--ignore-existing", "Copy behaviour",
                 "Skip files that already exist at destination, even if changed (--ignore-existing)", False),
    "update": ("--update", "Copy behaviour",
                 "Only copy files newer than the destination copy (--update)", False),
    "size_only": ("--size-only", "Copy behaviour",
                 "Decide by file size only, ignore timestamps (--size-only)", False),
    "checksum": ("--checksum", "Copy behaviour",
                 "Compare by checksum/hash instead of size+time — slower, surest (--checksum)", False),
    "refresh_times": ("--refresh-times", "Copy behaviour",
                 "Refresh destination timestamps to match source (--refresh-times)", False),
    "create_empty_src_dirs": ("--create-empty-src-dirs", "Copy behaviour",
                 "Also create empty source folders at destination (--create-empty-src-dirs)", False),
    "ignore_errors": ("--ignore-errors", "Errors & retries",
                 "Keep going past errors instead of stopping (--ignore-errors)", False),
    "fast_list": ("--fast-list", "Performance",
                 "Faster listing on cloud remotes, uses more memory (--fast-list)", False),
    "check_first": ("--check-first", "Performance",
                 "Check everything before copying anything (--check-first)", False),
    "verbose": ("-v", "Progress & logging",
                 "Verbose log — one line per file action (-v)", False),
}
RCLONE_VALUE_FLAGS = {
    # key: (flag, group, label, default, validator-kind)
    "transfers": ("--transfers", "Performance", "Files copied at once (--transfers)", 4, "int:1:64"),
    "checkers": ("--checkers", "Performance", "Folders checked at once (--checkers)", 8, "int:1:128"),
    "retries": ("--retries", "Errors & retries", "Retry the whole run this many times (--retries)", 3, "int:0:10"),
    "low_level_retries": ("--low-level-retries", "Errors & retries", "Retry each file operation (--low-level-retries)", 10, "int:0:20"),
    "bwlimit": ("--bwlimit", "Performance", "Bandwidth limit e.g. 10M, 500k, off (--bwlimit)", "", "bwlimit"),
    "tpslimit": ("--tpslimit", "Performance", "Transactions per second limit (--tpslimit)", "", "float:0:1000"),
    "max_transfer": ("--max-transfer", "Limits & filters", "Stop after transferring e.g. 10G (--max-transfer)", "", "size"),
    "min_size": ("--min-size", "Limits & filters", "Skip files smaller than e.g. 1k (--min-size)", "", "size"),
    "max_size": ("--max-size", "Limits & filters", "Skip files larger than e.g. 2G (--max-size)", "", "size"),
    "max_age": ("--max-age", "Limits & filters", "Only files newer than e.g. 30d, 24h (--max-age)", "", "duration"),
    "min_age": ("--min-age", "Limits & filters", "Only files older than e.g. 7d (--min-age)", "", "duration"),
    "timeout": ("--timeout", "Errors & retries", "IO timeout e.g. 5m, 0 = off (--timeout)", "", "duration"),
    "contimeout": ("--contimeout", "Errors & retries", "Connect timeout e.g. 60s (--contimeout)", "", "duration"),
}
# Custom extra flags: allowlist only. Anything that deletes, purges, reads
# another config, runs commands, opens a remote-control server, or takes
# positional paths is refused with a plain-English reason.
_CUSTOM_BOOL = {"--links","--copy-links","--skip-links","--ignore-size",
    "--ignore-checksum","--ignore-times","--use-server-modtime",
    "--no-update-modtime","--no-check-dest","--immutable","--read-only",
    "--ignore-case-sync","--track-renames","--inplace","--no-traverse",
    "--one-file-system","--metadata","--create-empty-src-dirs"}
_CUSTOM_VALUE = {"--exclude","--include","--filter","--exclude-if-present",
    "--modify-window","--retries-sleep","--multi-thread-streams",
    "--multi-thread-cutoff","--buffer-size","--drive-chunk-size",
    "--s3-chunk-size","--max-backlog","--order-by","--suffix",
    "--backup-dir","--stats","--log-level"}
_CUSTOM_BLOCKED = ("--delete","--remove","--purge","--config","--password",
    "--ask-password","--interactive","--rc","--daemon","--dump",
    "--log-file","--dry-run","--command","--ask","--sftp-ask-password")
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_@%+=:,./\\*?\[\]{}!~^-]+$")

def parse_custom_flags(text):
    """Validate user-typed extra rclone flags. Returns (tokens, error).
    No shell is involved (argv list), and only allowlisted flags pass."""
    text = str(text or "").strip()
    if not text: return [], ""
    if any(c in text for c in ";|&><`$\n\r"):
        return None, "Custom flags cannot contain shell characters (; | & > < ` $). Type rclone flags only, e.g. --links --exclude *.tmp"
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError as e:
        return None, f"Custom flags could not be read ({e}) — check quotes."
    out, i = [], 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok.startswith("-"):
            return None, f"Custom flags: “{tok}” is not a flag — source/destination come from the job fields, not custom flags."
        name, eq, val = tok.partition("=")
        if any(name == b or name.startswith(b + "-") or name.startswith(b) and b in ("--delete","--remove")
               for b in _CUSTOM_BLOCKED):
            return None, f"Custom flag {name} is blocked for safety (delete/config/password/remote-control flags are not allowed here)."
        if name in _CUSTOM_BOOL:
            if eq: return None, f"Custom flag {name} takes no value."
            out.append(name); i += 1; continue
        if name in _CUSTOM_VALUE:
            if not eq:
                if i + 1 >= len(tokens) or tokens[i+1].startswith("--"):
                    return None, f"Custom flag {name} needs a value, e.g. {name} <value>."
                val = tokens[i+1]; i += 1
            if not val or not _SAFE_VALUE.match(val):
                return None, f"Custom flag {name} value “{val}” has characters that are not allowed."
            out += [name, val]; i += 1; continue
        return None, (f"Custom flag {name} is not in the safe list. Allowed examples: "
                      "--links, --copy-links, --ignore-times, --exclude <pattern>, "
                      "--include <pattern>, --modify-window <dur>, --buffer-size <size>. "
                      "Most options are checkboxes above — tick those instead.")
    return out, ""

def _valid_value(kind, val):
    v = str(val).strip()
    if kind.startswith("int:"):
        _, lo, hi = kind.split(":")
        return v.isdigit() and int(lo) <= int(v) <= int(hi)
    if kind.startswith("float:"):
        try: return 0 < float(v) <= 1000
        except ValueError: return False
    if kind == "bwlimit":
        return bool(re.match(r"^(off|\d+(\.\d+)?[kKmMgGtT]?(:\d+(\.\d+)?[kKmMgGtT]?)?)$", v))
    if kind == "size":
        return bool(re.match(r"^\d+(\.\d+)?[bBkKmMgGtTpP]?$", v))
    if kind == "duration":
        return bool(re.match(r"^(0|\d+(\.\d+)?(ms|s|m|h|d|w|y))+$", v))
    return False

def normalize_rclone_options(job):
    """Merge stored rclone_options with legacy top-level fields
    (transfers/bwlimit/checksum/exclude) + safe defaults.
    Returns (options dict, error string)."""
    raw = dict(job.get("rclone_options") or {})
    # legacy fields from pre-0.3.8 jobs still honoured
    for legacy in ("transfers", "bwlimit", "checksum"):
        if legacy not in raw and job.get(legacy) not in (None, ""):
            raw[legacy] = job[legacy]
    opts = {}
    for key, (flag, group, label, default) in RCLONE_BOOL_FLAGS.items():
        opts[key] = bool(raw[key]) if key in raw else default
    for key, (flag, group, label, default, kind) in RCLONE_VALUE_FLAGS.items():
        val = raw.get(key, default)
        if val in (None, ""):
            opts[key] = default if isinstance(default, int) else ""
            continue
        if not _valid_value(kind, val):
            return None, f"rclone option {flag}: “{val}” is not valid. {label}."
        opts[key] = int(val) if kind.startswith("int:") else str(val).strip()
    custom = str(raw.get("custom_flags") or "")
    tokens, err = parse_custom_flags(custom)
    if err: return None, err
    opts["custom_flags"] = custom.strip()
    opts["_custom_tokens"] = tokens
    excl = raw.get("exclude", job.get("exclude") or [])
    if isinstance(excl, str):
        excl = [x.strip() for x in excl.replace("\n", ",").split(",") if x.strip()]
    opts["exclude"] = [str(x)[:200] for x in (excl or [])][:50]
    return opts, ""

def build_rclone_cmd(job, dry_run=False, exe=None):
    exe = exe or rclone_path() or "rclone"
    mode = job.get("mode", "incremental")
    dest = job["destination"]
    if mode == "full":
        dest = dest.rstrip("/\\") + "/" + datetime.now().strftime("%Y-%m-%d_%H%M")
    if mode == "mirror":
        if not job.get("confirm_mirror"):
            raise ValueError("Mirror deletes extras at destination — tick confirm_mirror first.")
        verb = "sync"
    else:
        verb = "copy"  # never deletes
    opts, err = normalize_rclone_options(job)
    if err: raise ValueError(err)
    cmd = [exe, verb, job["source"], dest]
    for key, (flag, group, label, default) in RCLONE_BOOL_FLAGS.items():
        if opts[key]: cmd.append(flag)
    # shell % needs stats even if --progress unticked
    cmd += ["--stats=1s", "--stats-one-line"]
    for key, (flag, group, label, default, kind) in RCLONE_VALUE_FLAGS.items():
        val = opts[key]
        if val in ("", None): continue
        if isinstance(default, int) and int(val) == default and key not in ("transfers",):
            continue  # rclone default; keep command short, transfers always shown
        cmd += [flag, str(val)]
    for pat in opts["exclude"]: cmd += ["--exclude", pat]
    cmd += opts["_custom_tokens"]
    if dry_run: cmd += ["--dry-run"]
    return cmd

_PCT = re.compile(r"(\d{1,3})%")
def run_rclone(job, dry_run, progress):
    cmd = build_rclone_cmd(job, dry_run)
    progress(0, "Starting rclone…", "rclone shell: " + " ".join(cmd))
    proc = popen_lines(cmd)
    tail = []; pct = 0
    for raw_bytes in proc.stdout:
        raw = decode_output(raw_bytes)
        # rclone --progress redraws with carriage returns; split them so
        # every update reaches the bottom shell window live.
        for line in re.split(r"[\r\n]+", raw):
            line = line.strip()
            if not line: continue
            tail.append(line); tail = tail[-20:]
            m = _PCT.search(line)
            if m: pct = min(99, int(m.group(1)))
            progress(pct, line[:200], line)
    rc = proc.wait()
    if rc != 0: raise RuntimeError(f"rclone exited {rc}: " + " | ".join(tail[-3:]))
    progress(100, "rclone finished", f"rclone exit code 0 — {'dry-run, nothing copied' if dry_run else 'copy/sync complete'}")
    return {"engine": "rclone", "command": " ".join(cmd), "tail": tail[-5:]}

def _sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""): h.update(chunk)
    return h.hexdigest()

def run_builtin(job, dry_run, progress):
    """Local-folder engine when rclone is absent. Incremental, no deletes."""
    src, dst = Path(job["source"]), Path(job["destination"])
    if job.get("mode") == "full":
        dst = dst / datetime.now().strftime("%Y-%m-%d_%H%M")
    if job.get("mode") == "mirror" and not job.get("confirm_mirror"):
        raise ValueError("Mirror deletes extras at destination — tick confirm_mirror first.")
    if not src.exists(): raise FileNotFoundError(f"Source not found: {src}")
    opts, _err = normalize_rclone_options(job)
    if _err: raise ValueError(_err)
    progress(1, "Scanning source…", f"Kirra shell: scan {src} -> {dst} ({job.get('mode','incremental')}{', dry-run' if dry_run else ''})")
    if opts.get("create_empty_src_dirs") and src.is_dir() and not dry_run:
        for d in src.rglob("*"):
            if d.is_dir(): (dst / d.relative_to(src)).mkdir(parents=True, exist_ok=True)
    files = [p for p in src.rglob("*") if p.is_file()] if src.is_dir() else [src]
    progress(2, f"Found {len(files)} file(s) in source", f"Kirra shell: {len(files)} source file(s) found")
    copied = skipped = nbytes = 0
    for i, p in enumerate(files, 1):
        rel = p.relative_to(src) if src.is_dir() else Path(p.name)
        target = dst / rel
        exists = target.exists()
        if opts.get("ignore_existing") and exists:
            same = True
        elif opts.get("size_only") and exists:
            same = target.stat().st_size == p.stat().st_size
        elif opts.get("update") and exists and target.stat().st_mtime >= p.stat().st_mtime:
            same = True
        else:
            same = exists and target.stat().st_size == p.stat().st_size and (
                _sha256(p) == _sha256(target) if opts.get("checksum")
                else abs(target.stat().st_mtime - p.stat().st_mtime) < 2)
        if same and opts.get("refresh_times") and exists and not dry_run:
            try: os.utime(target, (p.stat().st_atime, p.stat().st_mtime))
            except OSError: pass
        pct = 2 + int(i * 93 / max(1, len(files)))
        if same:
            skipped += 1
            progress(pct, f"Skip unchanged: {rel}")
        else:
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(p, target)
                except OSError:
                    if not opts.get("ignore_errors"): raise
                    progress(pct, f"Error ignored: {rel}", f"ERROR ignored (--ignore-errors): {rel}")
                    continue
            copied += 1; nbytes += p.stat().st_size
            verb = "WOULD COPY" if dry_run else "COPY"
            progress(pct, f"{verb} {rel}", f"{verb} {rel} ({p.stat().st_size} bytes)")
    deleted = 0
    if job.get("mode") == "mirror" and src.is_dir() and dst.exists():
        progress(96, "Mirror: checking destination for extra files…",
                 "Kirra shell: mirror delete check — extra destination files " +
                 ("would be deleted (dry-run)" if dry_run else "will be deleted"))
        keep = {(p.relative_to(src)).as_posix() for p in files}
        extras = [p for p in sorted(dst.rglob("*"), reverse=True)
                  if p.is_file() and p.relative_to(dst).as_posix() not in keep]
        for i, p in enumerate(extras, 1):
            rel = p.relative_to(dst)
            if not dry_run: p.unlink()
            deleted += 1
            verb = "WOULD DELETE" if dry_run else "DELETE"
            progress(96 + int(i * 3 / max(1, len(extras))), f"{verb} {rel}",
                     f"{verb} extra at destination: {rel}")
        progress(99, f"Mirror delete check done: {deleted} extra file(s)",
                 f"Kirra shell: {deleted} extra destination file(s) {'would be deleted' if dry_run else 'deleted'}")
    progress(100, "Kirra shell finished",
             f"Kirra shell: copied {copied}, skipped unchanged {skipped}, deleted extra {deleted}, {nbytes} bytes")
    return {"engine": "builtin", "files_copied": copied, "files_skipped": skipped,
            "bytes": nbytes, "deleted": deleted}

def is_remote(path):
    return bool(re.match(r"^[A-Za-z0-9_-]+:", str(path))) and not re.match(r"^[A-Za-z]:[\\/]", str(path))

def run_job(store, job, dry_run=False, progress=None):
    progress = progress or (lambda pct, msg="", detail="": None)
    eng = job.get("engine", "")
    if eng in ("duplicati", "urbackup"):
        exe = shutil.which("duplicati-cli") if eng == "duplicati" else shutil.which("urbackupclientctl")
        label = "Duplicati" if eng == "duplicati" else "UrBackup"
        if dry_run:
            progress(100, f"Dry-run: {label} job plan OK — nothing copied",
                     f"{label} shell: dry-run plan {job.get('source')} -> {job.get('destination')} — nothing copied")
            return {"engine": eng, "dry_run": True, "installed": bool(exe)}
        if not exe:
            raise RuntimeError(f"{label} is not installed on this PC yet — use Install {label} bundle in KirraBackup & Sync, then run again.")
        cmd = [exe, "backup", job["destination"], job["source"]] if eng == "duplicati" else [exe, "start", "--full"]
        if eng == "duplicati" and job.get("encryption"):
            cmd += ["--encryption-module=aes"]  # passphrase stays in Duplicati config, never in job JSON
        progress(5, f"Starting {label}…", f"{label} shell: " + " ".join(cmd))
        proc = popen_lines(cmd)
        tail = []
        for raw_bytes in proc.stdout:
            raw = decode_output(raw_bytes)
            for line in re.split(r"[\r\n]+", raw):
                line = line.strip()
                if line:
                    tail.append(line); tail = tail[-20:]
                    m = _PCT.search(line)
                    progress(min(99, int(m.group(1))) if m else 50, line[:200], line)
        rc = proc.wait()
        if rc != 0: raise RuntimeError(f"{label} exited {rc}: " + " | ".join(tail[-3:]))
        progress(100, "Done", f"{label} shell: exit code 0")
        return {"engine": eng, "command": " ".join(cmd)}
    # Engine choice, stated plainly in the shell: rclone does the heavy
    # lifting whenever it is installed (local, share and cloud alike);
    # the built-in Kirra shell is the fallback when rclone is absent.
    use = job.get("use_rclone", "auto")
    if eng in ("rclone_versioned", "rclone_sync"):
        use = "always"
    if use == "always" and not rclone_path():
        raise RuntimeError("This job needs rclone, but rclone is not found on this PC — install rclone (or bundle rclone.exe beside the kit), then run again.")
    if use == "always" or (use == "auto" and rclone_path()):
        result = run_rclone(job, dry_run, progress)
    else:
        progress(0, "Starting Kirra shell…",
                 "Kirra shell: rclone not found on this PC — using the built-in Kirra copy engine")
        result = run_builtin(job, dry_run, progress)
    # retention (days) for dated/versioned local snapshots
    try:
        keep = int(job.get("retention_days") or 0)
        if keep and not dry_run and job.get("mode") == "full" and not is_remote(job["destination"]):
            cutoff = time.time() - keep * 86400
            for d in Path(job["destination"]).glob("20*"):
                if d.is_dir() and d.stat().st_mtime < cutoff: shutil.rmtree(d)
    except Exception: pass
    progress(100, "Done — see Agent Actions for the result")
    return result


# --- 0.2.2 standalone destinations + secure agent signing ---
DEST_KINDS = {
 "local_folder": "Folder on this computer",
 "local_disk": "Another disk in this computer",
 "external_disk": "External USB drive",
 "other_computer": "Another computer (network share)",
 "network_share": "Network share / NAS share",
 "cloud_remote": "Cloud remote (rclone)",
}
def classify_destination(path, kind=""):
    if kind in DEST_KINDS: return kind
    p=str(path or "")
    if is_remote(p): return "cloud_remote"
    if p.startswith("\\\\"): return "network_share"
    if re.match(r"^[A-Za-z]:[\\/]?$", p): return "local_disk"
    return "local_folder"
def _fmt_gb(n): return f"{n/1e9:.1f} GB"
def test_destination(path, kind="", label=""):
    """Plain-English destination check. No KirraNAS needed: local folder,
    another disk, external USB, another computer / network share (UNC),
    or cloud remote. Writes only a tiny probe file, then removes it."""
    kind=classify_destination(path, kind)
    if not str(path or "").strip():
        return {"ok": False, "kind": kind, "message": "Choose a destination folder first (Browse…)."}
    if kind=="cloud_remote":
        if not rclone_path():
            return {"ok": False, "kind": kind, "message": "Cloud remote needs rclone on this PC — install rclone, run rclone config, then test again."}
        return {"ok": True, "kind": kind, "message": f"Cloud remote {path} will be used via rclone. Run Dry-run to verify sign-in."}
    dst=Path(path)
    try:
        exists=dst.exists()
    except OSError as e:
        return {"ok": False, "kind": kind, "message": f"Cannot reach {path}: {e}. Check the drive is plugged in / the other computer is on and sharing."}
    target=dst if exists else dst.parent
    if not target.exists():
        return {"ok": False, "kind": kind, "message": f"Destination not found: {path}. Plug in the external drive or check the share name, then Browse… again."}
    # external-drive identity guard: marker file stops backing up to the wrong USB drive
    if kind=="external_disk" and label:
        marker=target/".kirrabackup-volume"
        try: found=marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
        except OSError: found=""
        if found!=label:
            return {"ok": False, "kind": kind, "message": "This is not the marked external drive (label mismatch). Plug in the correct drive, or mark this drive in the app."}
    try:
        probe=target/".kirrabackup-probe"
        probe.write_text("kirrabackup test", encoding="utf-8"); probe.unlink()
    except OSError as e:
        return {"ok": False, "kind": kind, "message": f"Destination is not writable: {path} ({e}). Check permissions / share access."}
    free=""
    try: free=f" Free space: {_fmt_gb(shutil.disk_usage(target).free)}."
    except OSError: pass
    where=DEST_KINDS[kind]
    return {"ok": True, "kind": kind, "free": free.strip(),
            "message": f"🟢 {where} is reachable and writable: {path}.{free}"}
def validate_job(job):
    src, dst = str(job.get("source","")).strip(), str(job.get("destination","")).strip()
    if not src or not dst: return "Source and destination are both required — use Browse…."
    if src.rstrip("\\/").lower()==dst.rstrip("\\/").lower():
        return "Source and destination are the same folder — pick a different destination."
    if not is_remote(src) and not is_remote(dst):
        try:
            sp, dp = Path(src).resolve(), Path(dst).resolve()
            if str(dp).lower().startswith(str(sp).lower()+os.sep):
                return "Destination is inside the source folder — that would copy into itself. Pick a folder outside the source."
        except OSError: pass
    if job.get("mode")=="mirror" and not job.get("confirm_mirror"):
        return "Mirror deletes extras at the destination — explicit confirmation required."
    _opts, _err = normalize_rclone_options(job)
    if _err: return _err
    if job.get("mode")=="mirror":
        d=dst.rstrip("\\/")
        root = (bool(re.match(r"^[A-Za-z]:$", d)) or d in ("", "/") or
                bool(re.match(r"^\\\\[^\\]+\\[^\\]+$", d)) or
                bool(re.match(r"^[A-Za-z0-9_-]+:$", d)))
        if root:
            return ("Mirror to a whole drive/share root ("+dst+") is blocked — it would delete "
                    "everything else there that is not in the source. Pick a sub-folder instead, "
                    "e.g. "+dst.rstrip("\\/")+"\\KirraBackup-Sync, then Dry-run first.")
    return ""
def mark_external_drive(path, label):
    dst=Path(path)
    if not dst.is_dir(): return {"ok": False, "message": f"Folder not found: {path}"}
    label=(label or dst.name or "external").strip()[:60]
    try: (dst/".kirrabackup-volume").write_text(label, encoding="utf-8")
    except OSError as e: return {"ok": False, "message": str(e)}
    return {"ok": True, "label": label, "message": f"Drive marked as “{label}”. Jobs for this drive will refuse a different USB drive."}
import base64 as _b64, hmac as _hmac
def sign_agent_request(secret, body_bytes, agent_id, timestamp, nonce):
    """KirraWatch-agent style signed heartbeat: HMAC-SHA256 over
    timestamp.nonce.body with the per-device secret key. Server checks
    timestamp window + nonce replay, so a captured request cannot be reused."""
    msg=f"{timestamp}.{nonce}.".encode()+body_bytes
    return _hmac.new(str(secret).encode(), msg, hashlib.sha256).hexdigest()
def protect_secret(secret):
    """Windows DPAPI (current user/machine) so the KirraNAS secret key is
    not plain text in config.json. Non-Windows: returned unchanged."""
    if os.name!="nt" or not secret or str(secret).startswith("dpapi:"): return secret
    try:
        import ctypes, ctypes.wintypes as wt
        class Blob(ctypes.Structure): _fields_=[("cb",wt.DWORD),("pb",ctypes.POINTER(ctypes.c_char))]
        data=str(secret).encode(); inp=Blob(len(data), ctypes.create_string_buffer(data,len(data)))
        out=Blob()
        if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(inp),None,None,None,None,0,ctypes.byref(out)):
            return secret
        enc=ctypes.string_at(out.pb,out.cb); ctypes.windll.kernel32.LocalFree(out.pb)
        return "dpapi:"+_b64.b64encode(enc).decode()
    except Exception: return secret
def unprotect_secret(secret):
    if not str(secret or "").startswith("dpapi:"): return secret or ""
    if os.name!="nt": return ""
    try:
        import ctypes, ctypes.wintypes as wt
        class Blob(ctypes.Structure): _fields_=[("cb",wt.DWORD),("pb",ctypes.POINTER(ctypes.c_char))]
        raw=_b64.b64decode(str(secret)[6:]); inp=Blob(len(raw), ctypes.create_string_buffer(raw,len(raw)))
        out=Blob()
        if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(inp),None,None,None,None,0,ctypes.byref(out)):
            return ""
        dec=ctypes.string_at(out.pb,out.cb); ctypes.windll.kernel32.LocalFree(out.pb)
        return dec.decode()
    except Exception: return ""

# --- 0.2.2 Integrations agent token + Settings Security TOTP (Watch SOP) ---
import base64, hmac, secrets as _secrets, struct
from urllib.parse import quote as _quote
def new_agent_token():
    return "kirra_" + _secrets.token_urlsafe(32)
def new_totp_secret():
    return base64.b32encode(_secrets.token_bytes(20)).decode().rstrip("=")
def otpauth_uri(secret, username, issuer="KirraBackup & Sync"):
    return (f"otpauth://totp/{_quote(issuer)}:{_quote(username)}"
            f"?secret={secret}&issuer={_quote(issuer)}&digits=6&period=30")
def totp_code(secret, at=None):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    counter = int((at if at is not None else time.time()) // 30)
    d = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    o = d[-1] & 0x0F
    return str((struct.unpack(">I", d[o:o+4])[0] & 0x7FFFFFFF) % 1000000).zfill(6)
def verify_totp(secret, code, at=None, consumed=None):
    code = str(code or "").strip().replace(" ", "")
    if not secret or len(code) != 6 or not code.isdigit(): return False, None
    now = at if at is not None else time.time()
    for delta in (-1, 0, 1):
        t = now + delta * 30
        if hmac.compare_digest(code, totp_code(secret, t)):
            step = int(t // 30)
            if consumed is not None and step in consumed: return False, step
            return True, step
    return False, None
