# KirraNAS Agent — Tech SOP (sample)

- Engine `app/sync_engine.py`: walk source, SHA-256 compare, copy to
  `.kirra-part` temp, verify hash, atomic replace. No deletes. Conflict
  (dest newer + different) → `.conflict-YYYYMMDD-HHMMSS` copy.
- GUI `app/kirranas_agent.py`: Tkinter, tab per NAS, per-NAS scheduler
  thread (1-min tick), progress callback, Agent Actions log list,
  5 Kirra themes saved in config, optional pystray tray.
- Config `%ProgramData%\KirraNASAgent\config.json`; no passwords/tokens.
  Planned: DPAPI/Credential Manager, two-way sync, VSS, bandwidth cap,
  portal Agent Actions reporting, signed allowlisted jobs only.
- Build: `windows-installer\Build-All.cmd` → winget deps (Python 3.12,
  Inno 6, .NET 8, WiX 5.0.2 pinned) → PyInstaller onefile → Inno EXE +
  WiX MSI + SHA256SUMS. Upgrade keeps ProgramData config; uninstall
  removes app + startup shortcut, config kept unless deleted manually.
- Tests `tests/test_sync.py`: dry-run copies nothing; verified sync +
  no-delete; conflict keeps both. Run before every release.
- Update SOP: every change updates README, demo, guides, changelog,
  screenshots; demo = real layout, sample data, DEMO banner, rebuild
  after portal/agent changes; honest built/planned labels.

Concept, idea and project management — Rasel Mahmud. MIT © Rasel Mahmud.

**Browse picker:** 📁 Browse picker everywhere: Share Browse, pair PC/NAS Browse folder/file, edit/remove selected pair.
