"""KirraNAS Windows Agent — sync engine (sample).

Safe by default:
- one-way copy PC folder -> NAS folder (SMB path or local path)
- never deletes on the NAS (no delete-mirroring)
- conflict copy kept when both sides changed
- SHA-256 verify after copy; only verified files count as done
- dry-run first; plain-English Agent Actions log entries
Concept, idea and project management — Rasel Mahmud. MIT (c) Rasel Mahmud.
"""
from __future__ import annotations
import hashlib, os, shutil, time
from dataclasses import dataclass, field
from pathlib import Path

@dataclass
class Pair:
    source: str
    dest: str
    direction: str = "pc_to_nas"   # sample: pc_to_nas only; two_way planned
    enabled: bool = True

@dataclass
class Nas:
    name: str
    address: str = ""              # e.g. 192.0.2.5 or kirranas.local
    share: str = ""                # e.g. \\kirranas\home  (SMB) or D:\NAS-test
    username: str = ""             # case-insensitive; password never stored here
    schedule_minutes: int = 60     # 0 = manual only
    paused: bool = False
    pairs: list = field(default_factory=list)

def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def plan(pair: Pair):
    """Return list of (action, src, dst, reason). No changes made."""
    src, dst = Path(pair.source), Path(pair.dest)
    out = []
    if not src.is_dir():
        return [("error", str(src), str(dst), "Source folder not found")]
    for root, _dirs, files in os.walk(src):
        for name in files:
            s = Path(root) / name
            d = dst / s.relative_to(src)
            if not d.exists():
                out.append(("copy", str(s), str(d), "New file"))
            elif s.stat().st_size != d.stat().st_size or sha256(s) != sha256(d):
                if d.stat().st_mtime > s.stat().st_mtime:
                    out.append(("conflict", str(s), str(d), "NAS copy newer — keep both"))
                else:
                    out.append(("copy", str(s), str(d), "Changed on PC"))
            else:
                out.append(("skip", str(s), str(d), "Already in sync"))
    return out

def run(pair: Pair, dry_run: bool = True, progress=None, log=None):
    """Execute plan. progress(done,total,current); log(plain, detail)."""
    items = plan(pair)
    todo = [i for i in items if i[0] in ("copy", "conflict")]
    done = copied = conflicts = errors = 0
    for action, s, d, reason in items:
        if action == "skip":
            continue
        done += 1
        if progress:
            progress(done, max(len(todo), 1), Path(s).name)
        if dry_run:
            if log: log(f"Would {action}: {Path(s).name}", f"{s} -> {d} ({reason})")
            continue
        try:
            Path(d).parent.mkdir(parents=True, exist_ok=True)
            target = Path(d)
            if action == "conflict":
                stamp = time.strftime("%Y%m%d-%H%M%S")
                target = Path(d).with_name(f"{Path(d).stem}.conflict-{stamp}{Path(d).suffix}")
                conflicts += 1
            tmp = target.with_suffix(target.suffix + ".kirra-part")
            shutil.copy2(s, tmp)
            if sha256(Path(s)) != sha256(tmp):
                tmp.unlink(missing_ok=True)
                raise IOError("Checksum mismatch after copy — original kept")
            tmp.replace(target)
            copied += 1
            if log: log(f"Synced {Path(s).name}", f"{s} -> {target} · SHA-256 verified")
        except Exception as e:  # keep going, report plainly
            errors += 1
            if log: log(f"Could not sync {Path(s).name}", str(e))
    summary = {"planned": len(todo), "copied": copied, "conflicts": conflicts,
               "errors": errors, "dry_run": dry_run,
               "skipped": len(items) - len(todo)}
    if log:
        log(("Dry-run complete" if dry_run else "Sync complete") +
            f" — {copied} copied, {conflicts} conflicts kept, {errors} errors",
            str(summary))
    return summary
