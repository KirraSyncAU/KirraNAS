# Kirra agent download standard (SOP)

Rasel, 30 December 2026. Applies to every KirraSyncAU app that has
an agent. Companion to the token-panel standard
(`docs/INTEGRATION-AGENT-TOKENS.md`) and the menu/navigation SOP
(`docs/MENU-NAVIGATION-SOP.md`). This file is the standard; each
app implements it in its own repo.

Concept, idea and project management — Rasel Mahmud (founder).
Developers: Ashi and Arizrah. MIT. Copyright contact:
KirraSyncAU@gmail.com.

## The rule in one paragraph

Wherever an app shows its agent token, it also shows an
**Agent download** section — **Integrations → Agent download**
(or inside the Integrations agent card, beside the token panel) —
listing the Windows agent **EXE**, **MSI** and **BuildKit** (plus
Linux/macOS agents or a boot ISO where the app ships them), each
with **version, SHA-256, size when available, and plain install
steps**. A normal user must never have to hunt the repo, the share
or a release page to find the agent that connects to the portal
they are looking at.

## No fake binaries (honesty rule)

- No EXE/MSI/ISO binary is committed to GitHub, and no placeholder,
  stub or renamed file is ever offered as a download.
- A file is downloadable **from the portal** only when the real
  built file has been placed in the app's `agent-downloads/` folder
  on that server (or the app's `*_AGENT_DOWNLOAD_DIR` environment
  variable points at a folder holding it, e.g. the Final Apps share
  mounted there).
- The SHA-256 shown is **computed from that exact file** at request
  time (and sent as `X-Checksum-Sha256` on download). If the file
  is not there, the panel says so plainly — "not on this server
  yet" — and links the **BuildKit/source** in the repo and the
  **GitHub releases** page instead. Never invent a hash, a size, a
  version or a release.
- Serving is allowlist-only: exact manifest filenames, no directory
  traversal, no arbitrary file read. The manifest/endpoint is
  `GET /api/agent-downloads` (JSON) and
  `GET /api/agent-downloads/<filename>` (the file, or an honest
  404 explaining the BuildKit route).
- Downloads sit behind the app's normal login/Gatekeeper, LAN-only,
  never port-forwarded. No token or password is ever inside a
  download, a BuildKit or a checksum file.

## What the panel shows

For each file: name, label (EXE/MSI/BuildKit/checksums), version,
note (who runs it, where config lives, upgrade behaviour), SHA-256
or the honest not-yet note, and a Download button only when the
file is really there. Below: BuildKit/source links, releases link,
and numbered steps — download or build (Build-All.cmd, winget
auto-installs the pinned toolchain) → verify SHA-256 → install as
admin (unsigned: SmartScreen → More info → Run anyway, only for
your own build) → paste Agent URL + the **existing** token (do not
generate a new one for another agent; per-device-token apps say so)
→ confirm the device reports in (heartbeat/status/tray) and the
first job/action is logged in Agent Actions.

## Audit table (30 Dec 2026)

| App | Agent today | Download section |
|---|---|---|
| KirraWatch 0.5.3 | Windows agent EXE/MSI + BuildKit in repo (`agent/`, `Build-All.cmd`, `README-BUILD-KIT.md`); Linux/macOS install scripts | Integrations → KirraWatch Agent download block + `/api/agent-downloads` (`agent_downloads.py`) |
| KirraBackup & Sync 0.3.8 | Windows app/agent 0.1.2 EXE/MSI BuildKit in `windows/`; generated .ps1 agent for a PC without the app | Integrations → Agent download + `/api/agent-downloads` (`agent_downloads.py`); KirraNAS embed syncs the same three files; NAS-side panel (29c6d1f) additionally serves the Final Apps 0.3.8 builds with their share hashes |
| KirraNVR | Desktop Agent + Windows BuildKit | Own chat/worker — same standard |
| KirraNAS | Windows sync agent (`windows-agent/`); Windows Backup agent 0.3.8 panel added 30 Dec (29c6d1f, clear-all worker): Setup EXE/MSI/portable EXE/BuildKit ZIP with version+size+SHA256 from Ashi's Final Apps share builds, signed-in endpoint serving from NAS `agent-downloads/` when hosted else the KirraBackup-Sync v0.3.8 release asset, no binaries in git | Settings → Integration + KirraBackup panel — this standard's reference implementation on the NAS side |
| KirraGate | No KirraGate agent (OPNsense wizard; KirraWatch/Wazuh agents are third-party/other-app) | Docs note only (`docs/AGENT-DOWNLOAD.md`); add the section when an agent ships |
| KirraRMM | Planning — no agent/portal/UI | Docs note only; add the section when the agent ships |
| KirraDisk | No agent in repo (installed Linux app) | Docs note only; add the section when a deploy/imaging agent ships |
| KirraRescue | Planning — no ISO/agent | Docs note only; ISO + agent download listed here when it ships and boots on real hardware |

## When a new agent ships (checklist)

1. BuildKit/source in the repo first (Build-All.cmd, pinned
   toolchain, SHA256SUMS.txt produced with the outputs), README
   install section with screenshots.
2. `agent_downloads.py` manifest (names, version, notes, source
   links, steps) + `/api/agent-downloads` endpoints + panel beside
   the token panel, exactly as KirraWatch/KirraBackup do it.
3. Tests: empty folder = nothing downloadable and no hash; placed
   file = real hash/size/URL; allowlist rejects traversal/other
   files; panel present in the page.
4. Build on real Windows, install, tray/service/heartbeat proof —
   only then place the built files in `agent-downloads/` (or
   publish a GitHub release) and update the audit table above.
   Nothing is called ready on a checksum or a VM boot alone.
