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

## Integration tokens + replacement status (30 Dec 2026)

Windows Backup PCs and the KirraWatch Windows app connect with scoped,
revocable agent tokens from KirraNAS **Settings → Integration**
(admin only, shown once, hash-only storage, audit + rate-limit) —
never an admin password. Check-in: `POST /api/integration/agent/checkin`
(Bearer token). Full detail: [INTEGRATION-AGENT-TOKENS.md](INTEGRATION-AGENT-TOKENS.md).

KirraBackup & Sync is a Default-section app, **not installed by
default**; installing is the user's choice. Gatekeeper (Continue with
KirraNAS SSO front door or the app's own login from its first-run
wizard), HTTPS 8478, native or Docker, data under
`/srv/kirra-apps/kirrabackup`, status/progress, uninstall keep/remove
data. Existing jobs/settings migrate losslessly to config format v2.

Blocked: the finalised 0.3.8 build is share-only and was not
accessible to this worker, so it is not embedded and nothing is
labelled 0.3.8. The shipped folder is the drop-in slot — replace
`apps/kirrabackup/` app code/modules, preserve config v2 + token
store, verify, then label. KirraBackup repo push still needs Rasel's
explicit yes (not done).

Concept, idea and project management — Rasel Mahmud (founder).
Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com.
