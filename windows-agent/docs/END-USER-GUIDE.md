# KirraNAS Agent — End-User Guide (sample)

1. Install `KirraNASAgent-Setup-0.1.1.exe` (or MSI). Tick
   "Start at logon" to keep the tray icon.
2. Open **KirraNAS Agent**. Each **tab is one NAS** — press **＋ Add NAS**
   for a second box.
3. Fill NAS name, address (e.g. `kirranas.local`), share
   (e.g. `\\kirranas\home`) and your KirraNAS username
   (case-insensitive). Sign in to the share once in Windows Explorer;
   the agent never stores your password.
4. **＋ Add folder pair**: pick the PC folder, then the NAS folder.
5. Set **Sync every (minutes)** for that NAS (0 = manual only), or press
   **▶ Sync now**. **🔍 Dry-run** previews without copying.
6. Watch the progress bar; every result lands in the **Agent Actions**
   log in plain English.
7. **⏸ Pause schedule** stops automatic sync for that NAS.
8. Pick a **Theme** (Purple/White/Kirra/Midnight/Ocean) — saved.
9. Closing the window minimises to the **tray**; right-click tray icon
   for Open / Sync all now / Exit.

Safety: the agent never deletes files on the NAS. If both sides changed,
the NAS copy is kept and yours arrives as a `.conflict-…` copy.
LAN-only — never port-forward your NAS for this.

Concept, idea and project management — Rasel Mahmud. MIT © Rasel Mahmud.

**Browse picker:** 📁 Browse picker everywhere: Share Browse, pair PC/NAS Browse folder/file, edit/remove selected pair.
