# Kirra agent download standard (SOP)

Rasel, 30 December 2026. Applies to every KirraSyncAU app that has
an agent, and to the KirraNAS server itself. Companion to the
token-panel standard (`docs/INTEGRATION-AGENT-TOKENS.md`) and the
menu/navigation SOP (`docs/MENU-NAVIGATION-SOP.md`). This file is
the standard; each app implements it in its own repo.

Concept, idea and project management — Rasel Mahmud (founder).
Developers: Ashi and Arizrah. MIT. Copyright contact:
KirraSyncAU@gmail.com.

## The rule in one paragraph

**Setup EXE and MSI only.** Wherever an app shows its agent token,
it also shows an **Agent download** section — **Integrations →
Agent download** (or inside the Integrations agent card, beside
the token panel) — listing only the Windows **Setup EXE** and
**MSI**, each with **version, size, SHA-256 and plain install
steps**. The same rule covers any KirraNAS **server** Windows
installer if one is offered: Setup EXE + MSI only. **No BuildKit,
kit ZIP, portable EXE/ZIP, script (.ps1) or checksum-file download
is ever offered to end users** — in panels, endpoints, docs or
releases. Build scripts stay in the repo for developers; they are
never linked as an end-user download. A normal user must never
have to hunt the repo, the share or a release page to find the
agent that connects to the portal they are looking at.

## No fake binaries (honesty rule)

- No EXE/MSI/ISO binary is committed to GitHub, and no placeholder,
  stub or renamed file is ever offered as a download.
- A file is downloadable **from the portal** only when the real
  built file has been placed in the app's `agent-downloads/` folder
  on that server (or the app's `*_AGENT_DOWNLOAD_DIR` environment
  variable points at a folder holding it, e.g. the Final Apps share
  mounted there) **and its bytes match the published size and
  SHA-256**. A same-named file with different bytes is refused,
  never served under the published hash.
- The panel always shows version, size and SHA-256. Download
  responses carry the hash header (`X-Checksum-Sha256`; KirraNAS
  also sends `X-KirraNAS-SHA256`). If the exact file is not hosted
  on that server, the panel says so plainly and the same Setup
  EXE/MSI is taken from the GitHub release — never a kit or
  portable substitute. Never invent a hash, a size, a version or
  a release.
- Serving is allowlist-only: exact Setup EXE/MSI manifest
  filenames, no directory traversal, no arbitrary file read. The
  manifest/endpoint is `GET /api/agent-downloads` (JSON) and
  `GET /api/agent-downloads/<filename>` (the file, or an honest
  404). KirraNAS serves its Windows Backup agent at
  `/download/windows-backup-agent/<file>` with the manifest at
  `/api/integration/windows-backup-agent`.
- Downloads sit behind the app's normal login/Gatekeeper, LAN-only,
  never port-forwarded. No token or password is ever inside a
  download.

## What the panel shows

For each of the two files: name, label (Setup EXE / MSI), version,
size, note (who runs it, where config lives, upgrade behaviour),
SHA-256, and a Download button. Below: GitHub releases link and
numbered steps — download Setup EXE or MSI → verify SHA-256
(`Get-FileHash`) → install as admin (unsigned: SmartScreen → More
info → Run anyway, only when the hash matches) → paste Agent URL
+ the **existing** token (do not generate a new one for another
agent; per-device-token apps say so) → confirm the device reports
in (heartbeat/status/tray) and the first job/action is logged in
Agent Actions.

## Audit table (30 Dec 2026, EXE/MSI-only update)

| App | Agent today | Download section |
|---|---|---|
| KirraWatch 0.5.3 | Windows agent Setup EXE/MSI (build scripts in repo, developer-only, not an end-user download); Linux/macOS install scripts | Integrations → KirraWatch Agent download block + `/api/agent-downloads` (`agent_downloads.py`) — to be brought to EXE/MSI-only wording by its worker |
| KirraBackup & Sync 0.3.8 | Windows app/agent Setup EXE `KirraBackup-Setup-0.3.8.exe` + MSI `KirraBackup-0.3.8.msi` only | Integrations → Agent download + `/api/agent-downloads` (`agent_downloads.py`, hash-verified hosting); KirraNAS embed syncs the same files; NAS-side panel serves the same two Final Apps 0.3.8 files with their share hashes |
| KirraNVR | Desktop Agent Setup EXE/MSI only | Own chat/worker — same standard, EXE/MSI only |
| KirraNAS | No Windows server installer is offered today (KirraNAS Agent for Windows is source-only, no EXE/MSI built yet — when built it is offered as Setup EXE + MSI only, never a kit/portable/script). Windows Backup agent 0.3.8 panel: Setup EXE + MSI only, version+size+SHA256 from Ashi's Final Apps share builds, signed-in endpoint serving the hash-verified file from NAS `agent-downloads/` when hosted else the KirraBackup-Sync v0.3.8 release asset, no binaries in git | Settings → Integration + KirraBackup panel — this standard's reference implementation on the NAS side |
| KirraGate | No KirraGate agent (OPNsense wizard; KirraWatch/Wazuh agents are third-party/other-app) | Docs note only (`docs/AGENT-DOWNLOAD.md`); add the section when an agent ships |
| KirraRMM | Planning — no agent/portal/UI | Docs note only; add the section when the agent ships |
| KirraDisk | No agent in repo (installed Linux app) | Docs note only; add the section when a deploy/imaging agent ships |
| KirraRescue | Planning — no ISO/agent | Docs note only; ISO + agent download listed here when it ships and boots on real hardware |

## When a new agent ships (checklist)

1. Developers build the Setup EXE + MSI from the repo build
   scripts (pinned toolchain, hashes produced with the outputs).
   The kit itself is never published as an end-user download.
2. `agent_downloads.py` manifest (Setup EXE + MSI names, version,
   size, SHA-256, notes, steps) + `/api/agent-downloads` endpoints
   + panel beside the token panel, exactly as KirraBackup does.
3. Tests: only EXE/MSI in the manifest; kit/portable/script names
   rejected; placed file served only when its hash matches;
   allowlist rejects traversal/other files; panel present.
4. Build on real Windows, install, tray/service/heartbeat proof —
   only then place the built EXE/MSI in `agent-downloads/` (or
   publish a GitHub release with only those two assets) and update
   the audit table above. Nothing is called ready on a checksum or
   a VM boot alone.
