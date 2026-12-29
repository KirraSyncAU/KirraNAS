# Integration — Windows agent tokens (KirraNAS portal)

Concept, idea and project management — Rasel Mahmud (founder).
Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com.

## What this is
Settings → **Integration** (admin only) issues scoped, revocable agent
tokens so companion Windows apps connect to KirraNAS **without an admin
password ever being shared or stored in the Windows app**.

**Token scope rule (Rasel, 30 Dec 2026): KirraNAS mints tokens only for
agents connecting TO KirraNAS.** Each Kirra app mints its own agent
tokens: KirraWatch agent tokens (`kwa_`) are created inside KirraWatch,
never in KirraNAS — KirraNAS shows link/status only for KirraWatch.

| Agent type | Minted by | Connects | Token prefix |
|---|---|---|---|
| `kirrabackup-windows` | KirraNAS (Settings → Integration) | Windows Backup app → KirraNAS / KirraBackup & Sync | `kba_` |
| `kirrawatch-windows` | **KirraWatch itself** | KirraWatch Windows app → KirraWatch | `kwa_` |

Migration: legacy `kwa_` tokens minted by KirraNAS before this rule are
auto-revoked the first time an admin lists tokens (audited as
`agent_token.legacy_revoked`, migration note shown in the UI) and never
authenticate at KirraNAS again. Create the replacement inside
KirraWatch. Revoke/audit unchanged; see reveal/rotate below.

## Portal behaviour (wired into app.py, 30 Dec 2026)
- Admin-only: create (name + agent type), list, reveal, rotate, revoke.
  Non-admins get 403.
- Settings details panel (KirraWatch main-settings style): running ·
  LAN only, hostname, LAN IP, portal HTTPS URL/port (8768), agent URL,
  check-in endpoint, receiver/service table, active token count.
- **Show current token** per PC: admin re-enters password (+ TOTP code
  if 2FA enabled), token shown with Copy/Hide, auto-hides after 60
  seconds, reveal audited. New/rotated tokens are stored encrypted at
  rest (encrypt-then-MAC; key in separate 0600 file beside the store,
  never in GitHub/logs) plus sha256 hash for authentication. Legacy
  hashed-only tokens are labelled "cannot show — generate new to
  enable show"; no fake reveal.
- **Generate NEW token** rotates in place: old token stops working
  immediately, plain warning shown, update that PC with the new token.

- **Token panel always visible (KirraWatch structure, Rasel 30 Dec):**
  even with no token yet, the panel shows Agent URL + check-in
  endpoint filled, "Installing another agent? Use the existing token
  below. Do not generate a new one…", PC/token selector, **Admin
  password to reveal token** field (+ 2FA code), **Show existing
  agent token / Copy token / Hide**, hidden-token placeholder,
  auto-hide 60s, and **Generate NEW agent token (replaces existing)**.
  With no token, controls are disabled with "create the first token
  above". This is the standard for every Kirra app needing a token
  (see MENU-NAVIGATION-SOP.md §5a); each app mints its own token.
- List shows name, agent type, created by/at, last used, use count,
  revoked, revealable or cannot-show.
- Audit log entries: `agent_token_created`, `agent_token_used`,
  `agent_token_auth_failed`, `agent_token_revoked`,
  `agent_token_revealed`, `agent_token_rotated` (no values logged).
- Failed auth is generic (no existence/scope leak), rate-limited:
  10 failures from one source in 5 minutes locks that source out.
- Step-by-step in-portal instructions (show beside the create form):
  1. Install the Windows app on the PC.
  2. In KirraNAS: Settings → Integration → Create token, pick the agent
     type, name it after the PC (e.g. "Office-PC backup").
  3. Copy the token (show it again later with your admin password).
  4. In the Windows app choose "Connect to KirraNAS", enter
     `https://<kirranas-host>:8768` and paste the token.
  5. Press Test connection — the token's "last used" here updates.
  6. Lost PC or changed mind? Revoke the token here; that PC stops
     connecting immediately. Create a fresh token to reconnect.

## Agent check-in endpoint (wired into app.py, 30 Dec 2026)
`POST /api/integration/agent/checkin`
Headers: `Authorization: Bearer <token>`
Body: `{"agent_type": "kirrabackup-windows", "hostname": "...", "version": "..."}`
- 200 `{"ok": true, "agent_type": ..., "name": ...}` on valid token.
- 401 `{"ok": false}` for missing/invalid/revoked/wrong-scope token.
- KirraWatch note: this endpoint accepts only `kirrabackup-windows`.
  A `kirrawatch-windows` check-in (or create request) is rejected —
  KirraWatch mints and validates its own agent tokens.

## KirraBackup & Sync 0.3.8 embedded (30 Dec 2026)
- KirraBackup & Sync **0.3.8 is embedded** in KirraNAS
  (`apps/kirrabackup/`: wrapper `app.py` + kit `engine.py`,
  `dashboard.py`, `help_images.py`, `kirrabackup_service.py`, plus
  `agent_tokens.py`, `migration.py`, `manifest.json` version 0.3.8),
  Rasel-approved. Features: selectable rclone option flags per
  job/sync pair, UTF-8-safe shell output, edit jobs/sync pairs in
  place, left-panel remote tree. Docker compose volumes, the native
  install script and the bundle-refresh extra-files list all
  copy/mount the new modules beside `app.py`.
- Built here: token store/auth/audit/rate-limit (`agent_tokens.py`,
  `kirrabackup-windows` scope only), Settings → Integration UI +
  admin-only create/list/revoke API and the Bearer check-in endpoint
  wired into the portal (`app.py`), lossless old-config migration
  (`migration.py`, applied on KirraBackup load with the original
  kept once as `config.json.pre-migration.bak`, idempotent),
  first-run wizard + own login gating the 0.3.8 dashboard, app
  manifest (Default section only, **not** default-install,
  Gatekeeper SSO front door + own-login first-run wizard,
  native/Docker/LXC, data `/srv/kirra-apps/kirrabackup`, HTTPS 8478,
  status icon, `/api/status` + `/health`, job stage/progress,
  uninstall keep/remove data), tests. Token store:
  `data/agent-tokens.json` under the app folder (keep-data uninstall
  preserves it, remove-data deletes it).
- The standalone kirrabackup repo was **not** pushed as part of this
  embed.
