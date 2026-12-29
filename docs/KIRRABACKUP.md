# KirraBackup & Sync — design

Home repo: https://github.com/KirraSyncAU/kirrabackup (architecture mirrored there as docs/ARCHITECTURE.md). This file is the KirraNAS integration copy.

KirraNAS OS is a KirraSyncAU product, conceived and led by Rasel Mahmud
(Founder — concept, vision, project direction) and developed by the
KirraSyncAU engineering team (Ashi and Arizrah, AI development assistants).

## Unique combination (not a fork of any of them)

| Engine | Upstream | Licence | Role in KirraBackup |
|---|---|---|---|
| rclone | rclone.org | MIT | Transport: sync/copy/mount to 70+ clouds, crypt encryption remote, Windows agent |
| Duplicati | duplicati.com | MIT core (proprietary modules excluded) | Encrypted, deduplicated, compressed, versioned backup with retention |
| UrBackup | urbackup.org | AGPL-3.0 | Client/server file + whole-disk image backup for Windows/Linux/macOS PCs |

All upstream, credited, bundled as-is — never forked or rebranded.
KirraNAS adds the unique layer: one unified job model, gatekeeper login
(Continue with KirraNAS front door; Duplicati/UrBackup keep their own admin
login — neither offers OIDC), Essential Eight backup mapping, 3-2-1 checks,
and a generated Windows rclone agent.

## Phase 1 (shipped in portal)
- Unified jobs: name, source, destination (pool/share/home or `remote:path`),
  engine (rclone versioned/sync, Duplicati, UrBackup), encryption flag
  (requires rclone `crypt` remote), retention days, schedule; Run and
  Verify/restore-test actions; admin-only changes, audit-logged.
- rclone versioned copy uses `--backup-dir <dest>/.kirra-versions/<date>` so
  overwritten/deleted files keep dated versions.
- Duplicati + UrBackup zero-config bundle cards (App Store / backup module),
  pools/home mounted, opened via Installed Apps gate.
- Windows agent: downloadable PowerShell script — winget installs rclone,
  prompts for KirraNAS credentials (never stored in the script), creates an
  SMB remote, versioned copy, daily Scheduled Task; optional `rclone mount`
  as drive K: with WinFsp.
- Essential Eight checklist in the module: regular, scheduled,
  versioned/encrypted, off-site, restore-tested.

## Essential Eight — regular backups mapping
Back up important data, software and settings regularly; keep versioned and
offline/immutable copies that ransomware cannot reach (cloud versioning,
crypt remote, rotated USB, UrBackup image on separate pool); test restores
(Verify button) and record results in the audit log. 3-2-1: 3 copies,
2 media, 1 off-site.

## Roadmap
- Phase 2: Duplicati job export/import + passphrase vaulting in KirraVault,
  UrBackup client auto-enrolment + status in portal, immutable S3 Object Lock
  / B2 versioning presets, restore wizard (point-in-time file restore).
- Phase 3: Windows agent tray app + VSS snapshots, macOS/Linux agents,
  backup health alerts (email/push), ransomware canary + anomaly report.

## Integration tokens + 0.3.8 embedded (30 Dec 2026)

KirraBackup & Sync **0.3.8 is embedded** in KirraNAS at
`apps/kirrabackup/` (Rasel approved processing the 0.3.8 kit and
embedding it; kit zip SHA256 verified before extraction). The kit
modules ship beside the KirraNAS entry point and are copied/mounted
by every install path (Docker compose volumes, native install
script, bundle-refresh extra-files list):

- `app.py` — KirraNAS wrapper: `--config/--port/--demo`, data dir =
  config parent (`KIRRABACKUP_HOME`, `/srv/kirra-apps/kirrabackup`),
  binds 0.0.0.0 plain HTTP LAN-only behind the Gatekeeper HTTPS gate
  on 8478 (never port-forward the plain port), first-run wizard +
  own login gating the dashboard, `/api/status` + `/health` JSON
  `{ok, version: "0.3.8"}`.
- `engine.py`, `dashboard.py`, `help_images.py`,
  `kirrabackup_service.py` — the 0.3.8 kit (dashboard/service
  Handler + scheduler served by the wrapper), credit header added,
  kit code otherwise intact.
- `agent_tokens.py`, `migration.py`, `manifest.json` (version
  0.3.8) — Integration tokens, lossless migration, manifest.

0.3.8 features: selectable rclone option flags per job/sync pair
(grouped plain-English checkboxes + validated custom extra flags),
UTF-8-safe shell output (the Windows charmap crash on Unicode
filenames is gone), edit jobs & sync pairs in place (same id,
history kept), and the left-panel remote tree (each saved remote a
parent item with its shares as submenu children, Test/Browse/
Configure/Edit/Delete actions).

Existing jobs/settings migrate losslessly on load: old v1/v2 jobs
(id/name/source/destination/mode/schedule/time/enabled/legacy/
custom fields) and settings (auth/setup_done/rclone_path) are
preserved into the kit config, which gains `settings`, `version: 2`
and `kirranas_embedded: "0.3.8"`; the original is kept once as
`config.json.pre-migration.bak` and migration is idempotent. Demo
mode writes nothing (sample jobs in memory/temp).

Windows Backup PCs connect with a scoped, revocable agent token
from KirraNAS **Settings → Integration** (admin only, shown once,
hash-only storage, audit + rate-limit) — never an admin password.
KirraNAS mints tokens **only for agents connecting TO KirraNAS**
(`kirrabackup-windows`, `kba_…`). KirraWatch generates its own agent
token inside KirraWatch; KirraNAS only links to / reports KirraWatch
status and never mints KirraWatch tokens — legacy
`kirrawatch-windows` (`kwa_…`) tokens no longer authenticate.
Check-in: `POST /api/integration/agent/checkin`
(Bearer token). Full detail: [INTEGRATION-AGENT-TOKENS.md](INTEGRATION-AGENT-TOKENS.md).

KirraBackup & Sync is a Default-section app, **not installed by
default**; installing is the user's choice. Gatekeeper (Continue
with KirraNAS SSO front door or the app's own login from its
first-run wizard), HTTPS 8478, native or Docker, data under
`/srv/kirra-apps/kirrabackup`, status/progress, uninstall keep/remove
data.

The standalone kirrabackup repo was **not** pushed as part of this
embed.

Concept, idea and project management — Rasel Mahmud (founder).
Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com.
