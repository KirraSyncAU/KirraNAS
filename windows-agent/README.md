# KirraNAS Agent for Windows (sample)

**Sync this PC to your KirraNAS — multiple NAS in tabs, schedule per NAS,
tray icon, plain-English Agent Actions log. LAN-only, no subscription.**

▶ Try the live demo (sample data, nothing to install): `demo/index.html`
(planned: https://kirrasyncau.github.io/KirraNAS/agent-demo/ once merged
into the KirraNAS repo — Rasel approval pending for repo processing)

## The idea
Your files live on the PC; your KirraNAS is the safe copy. This agent
keeps chosen folders synced to one or more KirraNAS boxes, on a schedule
you pick per NAS, and explains every action in plain English.

## Features at a glance
- **Multi-NAS tabs** — add as many KirraNAS boxes as you have; each tab
  has its own address, share, username, folder pairs and schedule
- **Sync schedule per NAS** — every N minutes or manual; pause anytime
- **Folder pairs** — PC folder → NAS folder (SMB `\\NAS\share`)
- **Safe by default** — never deletes on the NAS, conflict copies kept,
  SHA-256 verified after copy, dry-run preview first
- **Progress bar + status** on every sync; result in Agent Actions log
- **Tray icon** — Open / Sync all now / Exit; close minimises to tray
- **Themes** — Purple (default), White, Kirra, Midnight, Ocean, saved
- **Usernames case-insensitive**, passwords case-sensitive and never
  stored in config (Credential Manager/DPAPI planned)
- **EXE + MSI** build kit for Rasel's desktop (below)

## Honest maturity (sample)
One-way PC→NAS sync engine is real and tested. Two-way sync, VSS locked
files, bandwidth limit, DPAPI credential store and Agent Actions
reporting into the KirraNAS portal are planned. Unsigned installers:
SmartScreen → More info → Run anyway, only for builds you trust.

## Build it yourself (Windows desktop)
Unzip, open `windows-installer\`, double-click **Build-All.cmd**
(normal window, not admin). Winget auto-installs Python 3.12, Inno
Setup 6, .NET SDK 8 and WiX 5.0.2 (pinned) if missing, then builds
`KirraNASAgent-Setup-0.1.1.exe` + `KirraNASAgent-0.1.1.msi` in `dist\`
with `SHA256SUMS.txt`.

## Run from source
```
python app\kirranas_agent.py            (GUI)
python app\kirranas_agent.py --once --dry-run
python tests\test_sync.py
```
Config: `%ProgramData%\KirraNASAgent\config.json` (upgrade keeps it;
uninstall keeps it unless you delete that folder).

Docs: `docs/END-USER-GUIDE.md`, `docs/TECH-SOP.md`.
Concept, idea and project management — Rasel Mahmud. MIT © Rasel Mahmud.

**Browse picker:** 📁 Browse picker everywhere: Share Browse, pair PC/NAS Browse folder/file, edit/remove selected pair.
