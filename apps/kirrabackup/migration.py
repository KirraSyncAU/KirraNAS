"""Migrate pre-0.3.x KirraBackup config to the unified format, losslessly.

Founder/concept/project management: Rasel Mahmud. Developers: Ashi, Arizrah.
Copyright contact: KirraSyncAU@gmail.com

Old format: {"jobs": [{name,type,source,destination,mode,schedule,time,
exclude,bwlimit,transfers,checksum,db_dump_cmd,...}]}
New format: {"version": 2, "jobs": [{id,...,engine,enabled,legacy:{...}}],
"settings": {...}}  Idempotent: a v2 config is returned unchanged.
Unknown old fields are preserved under "legacy" so nothing is dropped.
"""
import re

_KNOWN = {"name", "type", "source", "destination", "mode", "schedule",
          "time", "cron", "exclude", "bwlimit", "transfers", "checksum",
          "db_dump_cmd", "enabled", "retention_days", "encryption"}


def _slug(name, seen):
    base = re.sub(r"[^a-z0-9]+", "-", (name or "job").lower()).strip("-") or "job"
    slug, n = base, 2
    while slug in seen:
        slug = f"{base}-{n}"; n += 1
    seen.add(slug); return slug


def migrate_config(old):
    if not isinstance(old, dict):
        raise ValueError("config must be an object")
    if old.get("version") == 2:
        return old
    seen, jobs = set(), []
    for j in old.get("jobs", []):
        if not isinstance(j, dict):
            continue
        job = {"id": _slug(j.get("name"), seen),
               "name": j.get("name", "Untitled job"),
               "type": j.get("type", "folder"),
               "engine": j.get("engine", "rclone"),
               "source": j.get("source", ""),
               "destination": j.get("destination", ""),
               "mode": j.get("mode", "incremental"),
               "schedule": j.get("schedule", "daily"),
               "time": j.get("time", "02:00"),
               "enabled": j.get("enabled", True)}
        for k in ("cron", "exclude", "bwlimit", "transfers", "checksum",
                  "db_dump_cmd", "retention_days", "encryption"):
            if k in j:
                job[k] = j[k]
        legacy = {k: v for k, v in j.items() if k not in _KNOWN and k != "engine"}
        if legacy:
            job["legacy"] = legacy
        jobs.append(job)
    settings = dict(old.get("settings", {}))
    for k, v in old.items():
        if k not in ("jobs", "settings", "version"):
            settings.setdefault(k, v)
    return {"version": 2, "jobs": jobs, "settings": settings}
