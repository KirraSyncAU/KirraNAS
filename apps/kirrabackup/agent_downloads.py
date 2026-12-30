#!/usr/bin/env python3
"""KirraBackup & Sync agent download -- Setup EXE + MSI only.

Rasel, 30 Dec 2026: end users download ONLY the Windows Setup EXE
or the MSI. No BuildKit, no portable ZIP/EXE, no script and no
checksum-file download is offered in any panel or endpoint; build
scripts stay in the repo for developers and are never linked as an
end-user download.

The two files are the KirraBackup & Sync 0.3.8 Final Apps builds
(hashed on the share 30 Dec 2026). Version, size and SHA-256 below
are shown in the panel. A file is downloadable from this server
only when that exact file has been placed in the download folder
(``agent-downloads/`` beside this file, or
$KIRRABACKUP_AGENT_DOWNLOAD_DIR) AND its bytes hash to the SHA-256
shown -- a same-named file with different bytes is refused, never
served under the published hash. No binary is committed to GitHub.

Standalone and KirraNAS-embedded use the same code: syncing this
module + kirrabackup_service.py + dashboard.py into the KirraNAS
embed (apps/kirrabackup) gives the embedded app the same panel.

Concept, idea and project management -- Rasel Mahmud (founder).
Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com
"""
import hashlib
import os
from pathlib import Path

APP = "KirraBackup & Sync"
APP_VERSION = "0.3.8"
AGENT_VERSION = "0.3.8"
REPO = "https://github.com/KirraSyncAU/KirraBackup-Sync"
ENV_DIR = "KIRRABACKUP_AGENT_DOWNLOAD_DIR"

FILES = [
    {"name": "KirraBackup-Setup-0.3.8.exe", "kind": "exe",
     "label": "Setup EXE (recommended)",
     "note": "Run as admin on the Windows PC: silent background "
             "service + tray + dashboard at http://127.0.0.1:8766/. "
             "Config/state in %ProgramData%\\KirraBackup is kept on "
             "upgrade/uninstall.",
     "size": 11694857,
     "sha256": "0fd2555bc6260d263fd97a91cb60f0a1958dbc8d0a3e29664c7cbbfbe7dbedf0"},
    {"name": "KirraBackup-0.3.8.msi", "kind": "msi",
     "label": "MSI (managed PCs)",
     "note": "Same app as the Setup EXE, for managed/silent deployment.",
     "size": 9596928,
     "sha256": "7e2c273bb2818991efe9be50fdd6010177199971bbc62e600c1765916a7a641f"},
]

SOURCE_LINKS = [
    {"label": "GitHub releases (Setup EXE / MSI)",
     "url": REPO + "/releases"},
    {"label": "Installation guide",
     "url": REPO + "/blob/main/docs/INSTALLATION.md"},
]

STEPS = [
    "Download the Setup EXE (recommended) or the MSI above. Those "
    "are the only Windows downloads offered -- there is no kit, "
    "portable or script download for end users.",
    "Check the SHA-256 shown here matches the file you downloaded "
    "before running it (PowerShell: Get-FileHash "
    ".\\KirraBackup-Setup-0.3.8.exe).",
    "Install as admin (Setup EXE or MSI -- same app). Unsigned "
    "build: SmartScreen -> More info -> Run anyway, only for a "
    "download whose SHA-256 matches above. The silent service "
    "starts and the dashboard opens; closing the browser never "
    "stops backups.",
    "Connect it with the Agent URL + EXISTING agent token from "
    "Integrations -> Main settings (do not generate a new token "
    "for another agent), or add your KirraNAS server in the app.",
    "Add a job, Dry-run first, then Run now, and confirm progress "
    "and the Agent Actions log entry.",
]


def download_dir():
    env = os.environ.get(ENV_DIR, "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parent / "agent-downloads"


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _verified_path(spec, folder):
    """Placed file only when its bytes match the published hash."""
    path = folder / spec["name"]
    if not path.is_file():
        return None, False
    if path.stat().st_size != spec["size"]:
        return None, True
    if _sha256(path) != spec["sha256"]:
        return None, True
    return path, False


def manifest(base=None):
    """Setup EXE + MSI manifest: version/size/SHA-256 always shown;
    downloadable only when the exact verified file is hosted here."""
    folder = Path(base) if base else download_dir()
    files = []
    for spec in FILES:
        path, mismatch = _verified_path(spec, folder)
        files.append({
            **spec,
            "version": AGENT_VERSION,
            "available": path is not None,
            "hosted_on_server": path is not None,
            "hash_mismatch": mismatch,
            "download_url": ("/api/agent-downloads/" + spec["name"]
                             if path is not None else None),
        })
    return {
        "app": APP,
        "app_version": APP_VERSION,
        "agent_version": AGENT_VERSION,
        "download_folder": str(folder),
        "files": files,
        "source_links": SOURCE_LINKS,
        "steps": STEPS,
        "note": ("Setup EXE and MSI only. A file is downloadable "
                 "from this server only when the exact verified "
                 "0.3.8 file has been placed in the download "
                 "folder; otherwise take the same Setup EXE/MSI "
                 "from the GitHub release. No kit, portable or "
                 "script download is offered."),
    }


def resolve(name, base=None):
    """Return the Path for an allowlisted, hash-verified download.

    Only the Setup EXE and MSI names above are ever served -- no
    directory traversal, no arbitrary file read, and a same-named
    file whose bytes do not match the published SHA-256 is refused.
    """
    spec = next((f for f in FILES if f["name"] == name), None)
    if spec is None:
        return None
    folder = Path(base) if base else download_dir()
    path, _mismatch = _verified_path(spec, folder)
    return path
