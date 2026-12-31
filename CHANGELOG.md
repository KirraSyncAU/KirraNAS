# KirraNAS OS changelog

## Unreleased — 30 Dec 2026 (Rasel)

- 📹 **KirraNVR amd64 ISO support in the base builder (31 Dec
  2026):** the portal now consumes `/etc/kirranas/iso-overlay.json` —
  on an app ISO the `--default-app` is default-installed once
  (native where available), visible in the left menu/dashboard,
  opens via Gatekeeper SSO or its own login, and brands
  login/manifest/`/app-icon`; uninstall/opt-out respected. Plain
  KirraNAS is unchanged (KirraNVR chosen-only, no left menu there).
  KirraNVR server **0.3.15 is embedded** (`apps/kirranvr/`,
  version-stamped, camera icon) so native install works offline,
  with `ffmpeg` in the app-ISO package list. Windows agent download
  stays **Setup EXE + MSI only** (0.3.7, sizes/SHA256 pinned): real
  installers are hash-verified and baked to
  `/opt/kirranvr/downloads/` only if present at build time,
  otherwise KirraNVR plainly says not hosted yet + placement path —
  no fake binaries, no build kit. Build:
  `sudo bash ./build-iso.sh --arch=amd64 --version=0.3.15 --app-name=KirraNVR --app-slug=kirranvr --app-icon=assets/kirranvr-icon.svg --default-app=kirranvr --app-port=8770`
  → `kirranvr-0.3.15-amd64.iso`. No release published.

- 🏠 **KirraNAS is the primary panel — product-name audit
  (Rasel, 30 Dec 2026):** README, Help, feature checklist, install
  guide/illustration and App Store cards no longer headline optional
  upstream panels/apps as default/recommended or describe KirraNAS
  features by another product's name. KirraNAS own System Tools,
  Directory and ZFS Manager are described as KirraNAS's own design;
  CasaOS/Webmin remain a legacy `--with-panels` opt-in only (not
  installed by default), and PhotoPrism/Jellyfin/Nextcloud/OnlyOffice
  and other upstream apps keep their factual names, identifiers,
  ports and install paths, credited and never forked/rebranded.

- 🔐 **KirraBackup Gatekeeper fixed — real SSO, centred, no
  duplicate tabs (Rasel CT104 screenshot, 30 Dec 2026):**
  Continue with KirraNAS is now real OIDC SSO for KirraBackup
  & Sync (`/oidc/login` → KirraNAS authorize → `/oidc/callback`,
  env provisioned on native + Docker install, first SSO sign-in
  lands straight in the dashboard; own login/setup unchanged
  for standalone) — the gate no longer says Backup does not
  support SSO. Embedded Backup opens full in the right column
  with its own structure only: portal duplicate tabs/submenu
  removed, slim header, agent download collapsed, iframe fills
  the column so the Gatekeeper card centres; windows/submenu/
  content are opaque (no overlay bleed from windows behind).
  Curl update auto-refreshes the embedded Backup bundle
  (code fingerprint) preserving jobs/settings/data.

- ⬇️ **Download Windows Backup agent 0.3.8 — Setup EXE + MSI
  only (Rasel, 30 Dec 2026):** Settings → Integration and the
  KirraBackup section both show direct download buttons for the
  Setup EXE and MSI only — no kit, portable or script download
  anywhere in KirraNAS (server or agent; no Windows server
  installer is offered today) — with version, size and SHA256
  for each (Ashi's Final Apps builds, hashed on the share),
  plain install → token → Connect to KirraNAS → Test steps and
  the PowerShell `Get-FileHash` check. Signed-in
  `/download/windows-backup-agent/<file>` serves the file from
  this NAS (`/srv/kirra-apps/kirrabackup/data/agent-downloads/`)
  only when its size/SHA256 match the panel (hash headers
  `X-KirraNAS-SHA256` + `X-Checksum-Sha256`), otherwise redirects
  to the KirraBackup-Sync v0.3.8 GitHub release asset; manifest
  JSON at `/api/integration/windows-backup-agent`. The embedded
  KirraBackup app carries the same EXE/MSI-only panel
  (`apps/kirrabackup/agent_downloads.py`). No binaries in git.
  Standard in `docs/agent-download-standard.md`;
  `tests/test_agent_download.py`.
- 🧹 **Clear all open tabs:** the bottom task bar gains a 🧹 icon
  button after the open-window tabs (tooltip/aria "Clear all open
  tabs"), visible/enabled only while windows are open. More than
  one window asks first in the in-app dialog (never the browser
  confirm); it closes windows/tabs only — running jobs/tasks keep
  running and stay in Tasks — then clears the active tab/menu
  highlight and shows the Desktop. Mobile: fixed-size button, tabs
  keep scrolling. Standard in `docs/MENU-NAVIGATION-SOP.md`;
  `tests/test_taskbar_clear.py`.
- KirraBackup & Sync is now **default-installed** with KirraNAS and
  stays in the left menu (backup is a core NAS function; native
  install, incl. 32-bit; existing installs/jobs preserved;
  uninstall respected). Existing systems receive it once via the
  v3 default-apps attempt.
- KirraNVR is **not** default and removed from the left menu and
  always-on dashboard card; App Store Default section, chosen-only
  install, then reached from Installed Apps.

## Unreleased
- 🏷️ **User source labelling (Rasel, 30 Dec 2026):** Users list now
  badges every account by source — **Host-PAM** (host Linux/PAM
  account) vs **App-only** (KirraNAS portal-only login) — with a
  note under each badge, per-source counts and a Show-source filter.
  Both are editable here: KirraNAS is the identity provider, and
  these accounts are the KirraNAS SSO source the apps display as
  "KirraNAS SSO" (SSO users in other apps are managed here).
  `/api/users` returns `{users, source_counts, sources}` and accepts
  `?source=host-pam|app-only`; user create/edit/delete audit entries
  carry a `source` field. Embedded KirraBackup & Sync synced from
  kirrabackup 30b9c5b (same labelling in its Users panel; embedded
  agent-token reveal + manifest icon preserved, newer than
  standalone). Standard in `docs/MENU-NAVIGATION-SOP.md`;
  `tests/test_user_source.py`.
- 🖱️ **Menu fix (Rasel, 30 Dec 2026):** after refresh no menu opened
  — an extra `]` left in the Settings module sections by the
  Help → About move made the whole main page script a SyntaxError,
  so `openModule`/`toggleMenu` were never defined. Bracket removed;
  the Help → About Copy-system-info `join('\n')` escaping fixed too.
  New `tests/test_menu_js.py` renders the demo page, syntax-checks
  every script block with node, and asserts every onclick handler
  is defined, so a dead-menu page cannot ship again.
- 👤 **Edit user loading fix (Rasel, 30 Dec 2026):** Edit user no
  longer sticks on "Loading…" — window ids fixed, form renders
  immediately into the shell content column from cached list data
  with the password-reset field first, details refresh async with
  8s timeout, progress, plain error + Retry; save shows progress.
  list_users now single group/shadow scan + 5s cache.
- 🔐 **Password health everywhere a password is set/changed (Rasel,
  30 Dec 2026):** setup wizard, create/edit user, AD provision/create/
  reset, installer admin and My Profile now share one live local
  strength meter (bar + Weak/Fair/Strong/Excellent, length, character
  mix, common/weak list, username match, repeated/sequence checks),
  Essential Eight tips (14+ passphrase, unique/never reuse, MFA/passkey,
  password manager, never share), confirm-match indicator (setup,
  profile, installer) and the existing show/hide eye. Very weak
  passwords are blocked client + server with a plain reason (min 8,
  common, = username, all same character, Weak score); Fair is warned
  but allowed. Checking is local only — never sent anywhere, never
  logged/stored in plaintext; login/current-password/token-reveal
  fields get no meter. Standard documented in
  `docs/MENU-NAVIGATION-SOP.md` for all Kirra apps;
  `tests/test_password_health.py`.
- ❓ **Help → About for embedded/wrapper apps (Rasel, 30 Dec 2026):** KirraPhotos 0.2.5 and KirraEncode 0.1.0 gain Help → ⭐ About (no separate About tab; version/build, repository + organisation, releases/updates, changelog, issue link, credit, MIT, KirraSyncAU@gmail.com, Copy system info with no secrets; small header/footer version clicks to About). KirraCloud/KirraOffice App Store cards gain a Help → ⭐ About section crediting upstream Nextcloud/OnlyOffice (unmodified, not forked) with the same links/credit.
- ℹ️ **Help → About standard (Rasel, 30 Dec 2026):** About moved out of
  Settings into Help → About KirraNAS (no separate About section):
  version/build from VERSION file (was stale hardcoded 0.3.0), GitHub
  repo + KirraSyncAU org, releases/updates, changelog, credit Rasel
  Mahmud founder/concept/project management + Ashi/Arizrah developers,
  MIT, KirraSyncAU@gmail.com, issue link, Copy system info (no
  passwords/tokens/secrets). Small version in the task bar clicks
  straight to Help → About.
- 🔑 **Token panel standard (Rasel, 30 Dec 2026):** KirraNAS
  Integration now uses the KirraWatch token structure **always
  visible** — Agent URL/check-in filled, "Installing another agent?
  Use the existing token…" warning, admin-password reveal field with
  Show existing agent token / Copy token / Hide, hidden placeholder,
  auto-hide 60s, Generate NEW agent token (replaces existing);
  disabled with plain message before the first token. Documented as
  the standard for all Kirra apps needing a token (SOP §5a); each
  app mints its own token.
- 🔄 **One Backup app (Rasel/Ashi, 30 Dec 2026):** KirraBackup &
  Sync 0.3.8 Overview (cards, Connected servers & shares,
  Essential Eight, embedded Gatekeeper app) is the main Backup
  window; Ashi already covered Duplicati/UrBackup in 0.3.8;
  old KirraNAS backup page removed, Ashi's kit icon used everywhere.
- 🔑 **Integration tokens, File tools bar, Shares edit/delete (Rasel,
  30 Dec 2026):** Settings → Integration now KirraWatch-style —
  settings details (hostname, LAN IP, portal/agent URL, port 8768,
  check-in endpoint, status/last used, LAN-only), **Show current
  token** per PC (admin password + TOTP if enabled, copy/hide,
  auto-hide 60s, audited; new tokens encrypted at rest with separate
  0600 key, legacy hashed-only labelled cannot-show), **Generate
  NEW token** rotate with old-stops warning. File Manager toolbar is
  a collapsible **🧰 File tools** show/hide bar like the bottom task
  button (search/upload stay in slim bar, remembered, keyboard/mobile,
  selection bar unchanged). Share cards gain **✏️ Edit** and
  **🗑️ Delete** beside Edit permissions; delete removes share config
  only, never folder/files, with confirmation/audit/progress.
- 💾 **KirraBackup & Sync 0.3.8 embedded in KirraNAS (Rasel approved,
  30 Dec 2026):** the finalised 0.3.8 kit (zip SHA256 verified) now
  ships in `apps/kirrabackup/` — kit `engine.py` / `dashboard.py` /
  `help_images.py` / `kirrabackup_service.py` (credit header added,
  code otherwise intact) behind a KirraNAS wrapper `app.py`
  (`--config/--port/--demo`, data dir = config parent under
  `/srv/kirra-apps/kirrabackup`, plain HTTP LAN-only behind the
  Gatekeeper HTTPS gate on 8478, first-run wizard + own login,
  `/api/status` + `/health` reporting version 0.3.8). 0.3.8
  features: selectable rclone option flags per job/sync pair,
  UTF-8-safe shell output (Windows charmap crash gone), edit
  jobs/sync pairs in place (same id/history), left-panel remote
  tree. Existing jobs/settings migrate losslessly (original kept
  once as `config.json.pre-migration.bak`, idempotent); demo writes
  nothing. Docker compose volumes, native install script and the
  bundle-refresh extra-files list copy/mount the new modules;
  Default-section user-choice install unchanged. Integration
  tokens: KirraNAS now mints **only** for agents connecting TO
  KirraNAS (`kirrabackup-windows`); KirraWatch generates its own
  agent token (KirraNAS only links/status) and legacy
  `kirrawatch-windows` tokens no longer authenticate. Manifest
  version 0.3.8. The standalone kirrabackup repo was not pushed.
  Concept, idea and project management — Rasel Mahmud (founder);
  developers Ashi and Arizrah; copyright contact
  KirraSyncAU@gmail.com.
- 🧭 **Navigation correction (Rasel, 30 Dec 2026):** the left icon
  rail is the main menu. Removed the duplicate portal top-tab bar and
  portal submenu, the duplicate in-window top tabs, and the generic
  Integrations/Agent Actions/Help/Settings submenu filler from every
  module. Each module opens full in the right column; its submenu is
  now only that page's own section breakdown (starred main settings
  first, page order — e.g. Storage: Pools & filesystems, Import
  existing pool, ZFS Manager, btrfs Manager, Filesystem Manager,
  Create a pool, Disk Manager, SMART & health, Volumes/Datasets).
  Clicking a section scrolls to that section only, highlights it
  (scroll-spy + `aria-current`) and remembers it per module. Backup
  keeps the whole KirraBackup & Sync structure. Header/theme/logout,
  floating Menu/Action/Top dock and the bottom task bar standard are
  unchanged; Expand/Collapse all moved into the rail. Mobile submenu
  is a horizontal scrollable row.
- 🔌 **Agent-token scope (Rasel, 30 Dec 2026):** KirraNAS mints tokens
  only for agents connecting **to** KirraNAS (Windows Backup agent,
  `kba_`). KirraWatch mints its own agent tokens (`kwa_`) inside
  KirraWatch; KirraNAS no longer mints or validates them (link/status
  only in Settings → Integration). Legacy `kwa_` tokens are
  auto-revoked on first admin list with a migration note + audit
  entry and never authenticate again. Hashed/shown-once/revoke/audit
  unchanged.
- 🖥️ **Apps open full in the right column (Rasel, 30 Dec 2026):**
  "don't make the submenu floating on top, make it open on the side
  right column fully!" — every app/module opened from the side rail,
  submenu or top tabs now opens maximised in the right content
  column beside the rail + submenu, above the task bar, instead of
  a small floating window over the dashboard (System Tools was the
  example). Floating/draggable only when the user explicitly
  restores; maximise returns to the full column; minimise goes to
  the task bar. Mobile opens full-width. Also fixed the app-shell
  subtitle showing a raw comma list (duplicate `sub` key — subtitle
  and submenu collided). Standard documented in
  `docs/MENU-NAVIGATION-SOP.md`.
- 📌 **Bottom task bar standard (Rasel, 30 Dec 2026):** "i like how you
  have done task bar at the bottom this should be our standard as
  well" — now documented for KirraNAS/all Kirra apps in
  `docs/MENU-NAVIGATION-SOP.md` and gaps fixed in the portal: the
  KirraNAS label is a real home button (bottom-left); open-window
  tabs scroll in their own strip with honest active state and never
  push the latest-task pill (bottom-right, ▲/▼, aria-expanded) off
  the bar; the Tasks panel (Time/Task/Status/Stage, ✅ done) shows
  running % + progress bar, rows expand output by click or Enter/
  Space, and the list/output keep refreshing while a row is expanded
  (previously frozen); concurrent jobs get separate progress windows
  and closing a progress window plainly does not stop the job — it
  stays in the task bar. Credit: founder, concept, idea and project
  management — Rasel Mahmud; developers Ashi + Arizrah; copyright
  contact KirraSyncAU@gmail.com.
- 🏠 **Hybrid menu standard (Rasel approved, 30 Dec 2026):** KirraNAS
  keeps its left icon rail, taskbar and windows; inside each app
  window the full KirraBackup/KirraWatch structure applies — header,
  top main-menu tabs, left submenu with starred main settings first,
  content, bottom job bar. Backup window carries the whole
  KirraBackup & Sync tabs (Overview/Backup/Sync/Cloud & Shares/
  KirraNAS Servers/Integrations/⭐ Agent Actions/Help ?/Settings);
  other side-panel apps follow the same pattern. Mobile: rail
  collapses, tabs scroll, submenu becomes a horizontal row.
- 🧭 **Kirra menu/submenu standard (Rasel screenshots, 30 Dec 2026):**
  KirraNAS portal now follows the KirraWatch / KirraBackup & Sync
  reference layout — header with subtitle, clock, profile, Logout and
  Theme selector; top main-menu tabs (Overview, Dashboard, Files,
  Storage, Apps, Integrations, ⭐ Agent Actions, Help ?, Settings)
  with Expand all / Collapse all; left submenu per section with the
  starred "— main settings" first; floating ☰ Menu / ⚠ Action / ↑ Top
  dock and bottom task/job bar kept. Mobile: tabs scroll sideways,
  submenu overlays as a scrollable column (never full-screen), closes
  on selection/Esc/outside tap. Standard documented for all Kirra apps
  in `docs/MENU-NAVIGATION-SOP.md`. Credit: founder, concept, idea
  and project management — Rasel Mahmud; developers Ashi + Arizrah;
  copyright contact KirraSyncAU@gmail.com.
- 📁 **File Browser parity (Rasel 30 Dec):** show/hide hidden files
  (remembered, server-enforced — hidden excluded by default), sort by
  name/size/date/type asc/desc (remembered), in-folder search, copy /
  cut / paste / move, duplicate, new text file, properties + permissions
  view, expiring revocable single-file share links, back/forward/up/
  refresh, select all / invert, keyboard shortcuts and empty-folder
  actions — on top of the existing thumbnails, list + S/M/L, compress/
  extract, print, KirraOffice/KirraPhotos, tick-⋯-bottom bar and
  drag-drop upload with progress. Nothing overwrites without an in-app
  confirmation; roots and names are path-guarded and mutating actions
  audited. Checklist: `docs/FILE-BROWSER-PARITY.md` (36 included,
  10 deferred, 2 out of scope). Credit: founder, concept, idea and
  project management — Rasel Mahmud; developers Ashi + Arizrah.
- ⚡ **LXC install fast path (Rasel 30 Dec):** container detection,
  slim core packages in LXC (heavy Samba/NFS/AD/CUPS/storage set only
  with KIRRA_FULL_PACKAGES=1), fresh apt lists reused (no second
  update), Docker from Debian packages in one transaction, step
  elapsed-time + apt progress instead of silent -qq. Portal first;
  default apps install in background with portal progress.
- 🔌 **Settings → Integration agent tokens + KirraBackup & Sync
  structure (Rasel, 30 Dec 2026):** scoped, revocable, shown-once
  tokens (hash-only storage, audit, rate-limit) so the Windows Backup
  app (`kba_…`) connects TO KirraNAS without an admin password
  (KirraWatch generates its own agent token); admin-only
  create/list/revoke UI with plain
  step-by-step instructions and `POST /api/integration/agent/checkin`.
  KirraBackup & Sync: Default section, not default-install (user's
  choice), Gatekeeper SSO front door + own-login first-run wizard,
  native or Docker, data `/srv/kirra-apps/kirrabackup`, HTTPS 8478,
  status/progress, uninstall keep/remove data, lossless jobs/settings
  migration to config v2 (0.3.8 embed: see entry above). Concept,
  idea and project management —
  Rasel Mahmud (founder); developers Ashi and Arizrah; copyright
  contact KirraSyncAU@gmail.com.
- 🌐 **ISO DHCP enablement verified, not assumed (Rasel 30 Dec 2026):**
  installed system still booted with no network after the boot-menu
  fix. Installer now enables systemd-networkd/resolved/wait-online in
  the target with `systemctl --root` and verifies the enablement
  symlinks, failing loudly instead of silently; image + installer +
  curl repair ship `/etc/systemd/system-preset/10-kirranas.preset` so
  the first-boot preset pass (machine-id deleted by installer) cannot
  disable wait-online and race the DHCP address; build hook fails if
  networkd or its enablement is missing from the image; ifupdown
  fallback now sources interfaces.d and warns honestly when neither
  stack exists; curl repair also fixes config-present-but-disabled.
  Release hold stands until hardware install + reboot + DHCP proof.
- 🧭 **Menu/navigation SOP (Rasel, 30 Dec):** floating bottom-right dock
  (☰ Menu / ⚠ Action [count] / ↑ Top) over the existing grouped menu.
  Action Needed is the first menu item; its live badge (greyed at zero)
  and the dock badge share one source — failed background jobs from
  `/api/jobs`, refreshed every 30 seconds — and tapping an item opens
  that task's progress window. One panel at a time (Menu or Action
  Needed; one submenu group open, remembered), Esc/outside click
  closes with focus return, `aria-current`/`aria-expanded` throughout,
  logo = home (Desktop), no browser popups. A menu maximised from its
  own header stays maximised. Concept, idea and project management —
  Rasel Mahmud; development Ashi and Arizrah.
- 🔧 **ISO build DNS fix (29 Dec):** pre-install `dctrl-tools` in the
  main package list. systemd-resolved's postinst symlinks
  `/etc/resolv.conf` to the stub resolver (absent inside the build
  chroot), so live-build's later live-pass apt fetch failed DNS and
  the 0.3.5.7 i386 build stopped at rc=100. Same for the live pass
  (live-boot/live-config/locales fetch), so those are pre-installed
  in the main list too — every later apt pass fetches nothing.
  Hook writes resolv.conf as a regular stub file, not a symlink
  (live-build remove stage fails through the dangling symlink).
  librsvg2-bin pre-installed too (binary syslinux stage fetch).
  Isolinux kernel path fix: live-build ships versioned
  vmlinuz-<ver> only, live.cfg pointed at /live/vmlinuz — menu
  looped (QEMU 29 Dec). Build now adds unversioned copies.
- 🛡 **KirraWatch optional, not default — 404 fix (Rasel 29 Dec):**
  KirraWatch stays optional (not in DEFAULT_INSTALLED_BUNDLES, never
  auto-installed; card says "Optional — not installed by default").
  Opening it before install no longer redirects to the HTTPS proxy
  (8479 -> 8767) which answered 404/refused; the gate now shows a
  friendly "Optional app — not installed yet" page with an App Store
  install link. Installed/running KirraWatch opens as before.
- 🌐 **ISO DHCP fix (Rasel 28 Dec, 32-bit NAS got no IP):** the ISO now
  bakes `20-kirranas-dhcp.network` into the image and enables
  systemd-networkd + systemd-resolved, so live and installed systems
  get a DHCP address on boot (manual `dhclient` was not permanent).
  trixie ships systemd-networkd inside the `systemd` package (no
  separate package — verified 29 Dec, apt cannot locate it). Isolinux live.cfg now uses concrete `/live/vmlinuz` +
  `/live/initrd.img` instead of unsubstituted `@KERNEL@` placeholders
  that caused the boot-menu loop on both arches.
- Fix KirraNAS Agent MSI WiX WIX0021: StartupFolder (perMachine).
- 🪟 **KirraNAS Agent for Windows sample merged (Rasel 28 Dec):**
  multi-NAS tabs, sync schedule per NAS, safe one-way PC→NAS sync
  (never deletes on NAS, conflict copies, SHA-256 verified, dry-run),
  tray icon, themes, plain-English Agent Actions log, EXE/MSI build
  kit — `windows-agent/`. Live demo (real layout, sample data):
  https://kirrasyncau.github.io/KirraNAS/agent-demo/ — two-way sync,
  VSS, bandwidth limit and DPAPI credential store planned.
- 🪟 **Windows install guide (Rasel 28 Dec):** Hyper-V VM route
  (External switch, ISO, VHDX data disks, DHCP reservation,
  auto-start, checkpoints ≠ backups) and WSL2 trial-only limits —
  `docs/WINDOWS-HYPERV-WSL.md`, linked from README + INSTALL.
  KirraNAS on Windows = Hyper-V, never WSL for storage pools.
- 🧪 **Demo Installed Apps shows the Kirra apps (Rasel 28 Dec):**
  DEMO mode now seeds KirraWatch, KirraBackup, KirraEncode,
  KirraPhotos, KirraPlay Suite, KirraNVR, KirraCloud and KirraTeam
  Vault as installed + running (sample data), and the demo's sample
  container list matches.
- 🧪 **KirraNAS exact-portal live demo (Rasel 28 Dec):** the GitHub
  Pages demo at https://kirrasyncau.github.io/KirraNAS/demo/ is now
  the real portal layout/windows with sample data only (DEMO banner,
  documentation IPs, demo names, actions change nothing real),
  generated by `tools/build_demo.py` from the portal's own DEMO mode —
  rebuild it after any portal change (Kirra demo standard). README and
  landing page link it.
- 🔤 **Case-insensitive username, case-sensitive password (Rasel
  28 Dec):** "Rasel", "rasel" and "RASEL" now sign in as the same
  account everywhere — portal login, Gatekeeper/SSO (OIDC
  sub/preferred_username), passkeys and TOTP. One canonical identity
  across the PAM host account, session, lockout counter (case variants
  share one bucket), audit log, share ACLs and app provisioning, so
  mixed-case typing can never create duplicate accounts or split
  lockout/audit trails. Creating a user that differs only by case from
  an existing account is rejected; new names are created in canonical
  lowercase form (display name keeps chosen casing); existing accounts,
  home folders and app data are untouched. Passwords are never folded.
- 🛠️ **ISO builder patches from 27 Dec now in build-iso.sh:** efiboot
  image 8MB → 16MB (BOOTX64.EFI alone is ~9.4MB, UEFI step failed
  "Disk full"), and live-build proc/sysfs/selinuxfs unmounts get a
  lazy-unmount fallback so ISO builds inside an LXC no longer abort
  on chroot/sys "target is busy" (idempotent, .bak kept).
- 🐳 **All apps Docker + LXC (Rasel 27 Dec):** verified every App
  Store app has a Docker install route — all 19 non-built-in
  bundles produce a Compose definition and all 32 catalog apps
  name an image (PikiStudio is built in, no container needed).
  Regression test added so a future app cannot ship without a
  Docker route. Docs: DOCKER.md/LXC.md now state the full App
  Store works inside a Proxmox LXC (creator enables
  nesting=1,keyctl=1; Docker installed inside by default).
- 🐳 **Docker install instructions (Rasel 27 Dec):** new Way E —
  run the portal in Docker (`docker compose up -d --build`) — in
  README (five ways), docs/INSTALL.md and full docs/DOCKER.md guide
  (quick start, volumes, updating, honest limits vs a real NAS
  install). Dockerfile now includes OpenSSL (HTTPS certificate on
  first start) and catalog.json; compose mounts config.json + ./srv
  so data survives rebuilds.
- 🛍️ **App Store opens maximised (Rasel 27 Dec):** both App Store
  buttons (dock + Installed Apps) open the store window in maximum
  view; the ▢ button still restores it smaller.
- 🗑️ **App uninstall + complete remove data (Rasel 27 Dec):** installed
  App Store cards (Kirra bundles, catalog and custom apps) now have
  **🗑️ Uninstall** (admin only, progress window + task bar). **Keep
  data** (default) removes containers/native service only — folder,
  config and data stay, reinstall picks up where it left off.
  **Completely remove data** needs typed `REMOVE <app-id>` and deletes
  the app folder under `/srv/kirra-apps`, Docker named volumes, the
  SSO client and any custom-app definition. Pools, shares, home
  folders and mounted media are never deleted; Docker images/OS
  packages stay (shared). Default apps do not auto-reinstall after
  uninstall; PikiStudio is built in and cannot be uninstalled.
- 📥 **MeTube fetch fix (hub12, Rasel 27 Dec):** `/add` returned HTTP 500
  on hub12 while browse/history worked. Docker install now pins
  `DOWNLOAD_DIR/STATE_DIR/TEMP_DIR=/downloads` + `PUID/PGID=1000`,
  pre-creates and chowns the downloads/state folders, and reinstall
  pulls the latest image + force-recreates (stale yt-dlp no longer
  survives a reinstall). Native spec fixed too: installs
  `yt-dlp[default,curl-cffi,deno]` + `watchfiles` (upstream dropped
  requirements.txt) and builds the UI with pnpm. Downloads:
  `/srv/kirra-apps/metube/downloads`.
- 🗄️ **Pools automount at startup (Rasel 27 Dec, hub5 btrfs):** registered
  pools that are not mounted after reboot are mounted by the portal
  (btrfs device scan first, mount by UUID/LABEL with zstd compression,
  fstab persisted by UUID with `nofail`; ZFS import+mount). Root and
  already-mounted pools are untouched; failures are audit-logged.
  Manual pool Mount does the same and persists fstab.
- 📦 **App folders under /srv (Rasel 27 Dec):** installed apps now live
  in `/srv/kirra-apps/<app>` — visible in File Manager (new shortcut)
  and Nextcloud, on pool storage and backed up with /srv, instead of
  hidden in `/opt/kirranas/apps`. Existing installed folders are copied
  over once in the background (legacy kept as backup, state paths
  updated); shipped Kirra app code stays in the install folder.
  `KIRRANAS_APPS_DIR` overrides.
- 🛠️ **System Tools is KirraNAS own — CasaOS, Webmin and Cosmos removed
  (Rasel 27 Dec):** System Tools now opens KirraNAS built-in Network,
  Storage, Services, Scheduler, Logs, Audit, Shell, Users, Shares,
  Docker, Backup and Settings. The CasaOS/Webmin/Cosmos cards, gate
  panels, Cosmos bundle and Settings panel URLs are gone, and the
  installer no longer installs CasaOS/Webmin by default
  (`--with-panels` remains a legacy opt-in; existing installs are
  untouched, nothing is uninstalled).
- 🌐 **Static IP without NetworkManager fixed (Rasel 27 Dec):** Network →
  Static IP / DHCP now checks NetworkManager is actually running and
  managing the interface (and uses its real connection name) instead of
  trusting the `nmcli` binary — ISO/LXC installs fall back to
  systemd-networkd automatically, including when nmcli refuses.
  ISO build fixes from the builder LXC: `systemd-networkd` is not a
  Debian package (it ships inside `systemd`) and broke the ISO package
  install; `lb clean --all` config-stamp and zsync fetch failures fixed.
- 🖥️ **Native install for Other apps (Rasel 27 Dec):** catalog apps
  now offer **Install native (OS)** beside Docker, like Kirra apps —
  MeTube (native Python + yt-dlp/ffmpeg systemd service, downloads
  to its data folder), File Browser, Syncthing, qBittorrent, Gitea,
  Uptime Kuma, Vaultwarden, Grafana, PhotoPrism, Jellyfin,
  Nextcloud and AdGuard. Progress window + task bar, Start/Stop
  controls the systemd unit, switching modes keeps data, and native
  catalog apps also show/install in 32-bit NAS-only mode where the
  upstream ships a 32-bit build. Multi-service apps (Immich etc.)
  stay honestly Docker-only/planned on their cards.
- 🐍 **Python 3.11 crash-loop fix (Rasel 27 Dec):** the portal would
  not start at all on Debian 12 (Proxmox LXC and the 32-bit ISO) —
  `SyntaxError` in the KirraCloud compose generator, which used
  nested f-strings reusing the same triple quotes (Python 3.12+
  only; Debian 12 ships 3.11). The conditional blocks are now
  precomputed, the generated compose is unchanged, every repo
  Python file was audited for 3.12-only syntax (that was the only
  spot), and a regression test guards it. If your LXC/ISO portal
  is crash-looping, re-run the curl installer to pick this up.
- 🧱 **LXC creator picks the right-architecture template:** it now
  filters Debian templates by host architecture (`x86_64` → amd64,
  `aarch64` → arm64) instead of taking the newest of any arch —
  on an x86_64 Proxmox host it previously chose the arm64 template
  and container creation failed.
- 🌐 **First-boot DHCP fix (Rasel 27 Dec):** 32-bit and 64-bit ISO
  installs completed but booted with "waiting for network/DHCP" and
  no portal. Live mode gets its address from live-config in the
  overlay only; the installed system had no network configuration at
  all. The installer now writes a systemd-networkd DHCP config for
  wired interfaces into the installed system (installing
  networkd/resolved into the target if missing, ifupdown DHCP stanza
  as fallback), and the ISO includes both packages. Portal Network
  static/DHCP settings also work on ISO installs now (networkd
  fallback when there is no NetworkManager/nmcli). Already-installed
  systems: log in on the console and run `sudo dhcpcd` for an
  immediate address, then re-run the curl installer to make it
  permanent — no reinstall needed.
- 🗜️📦 File Manager compress + extract (Rasel 26 Dec): tick items
  (or ⋯ on one) → **Compress to ZIP** with an in-app name/format
  dialog (ZIP or TAR.GZ), created beside the selection, originals
  untouched, never overwriting (auto-unique `name (2).zip`).
  Archives (`.zip`/`.tar`/`.tar.gz`/`.tgz`) get **Extract here**
  (refuses any overwrite) and **Extract to folder** (new folder
  named after the archive, unique if taken) in the ⋯ menu and
  selection bar. Safe by default: zip-slip/absolute paths and link
  entries refuse the whole archive before anything is written,
  corrupt/password-protected/`.7z`/`.rar` get plain messages, and
  a failed extract leaves nothing behind. Stdlib only — works in
  32-bit NAS-only mode too.
- 🖼️☰ File Manager view options: **Thumbnails / List** toggle in the
  toolbar (list rows keep a small thumbnail, name, size and date;
  tick-box, ⋯ menu and bottom selection bar work in both), plus
  **S / M / L** thumbnail sizes. Choice remembered per browser.
- 📜 FreeSSL (optional): Settings → Remote Access → FreeSSL —
  generate a CSR on the NAS (private key stays on the NAS, never
  shown), paste it into FreeSSL (e.g. Spaceship FreeSSL), then paste
  the issued certificate back to install it (validated against the
  CSR key; portal restarts; ~90-day renewal by repeating). Optional:
  one-click self-signed SSL keeps working without it.
- 🛠️ Grouped System menu (Rasel 26 Dec): the left panel is now
  grouped — **Kirra System** (Desktop, System Tools, Network,
  Storage, Services, Scheduler, Logs, Audit, Shell, Settings),
  **Files & Sharing**, **Kirra Apps** (App Store, KirraBackup,
  KirraVault, KirraNVR, Docker) and **Help**. Group headers show in
  the maximised menu, collapse/expand per group (remembered), and
  become dividers in the icon-only menu.
- 🔐 One-click self-signed SSL issue/renew (Rasel 26 Dec):
  Settings → Remote Access → **Issue / renew self-signed SSL**
  re-issues the leaf from the same KirraNAS CA (trusted devices stay
  trusted) covering current IP, hostname, hostname.local and saved
  domain; previous cert backed up and restored on failure; a real
  certificate is never overwritten. Status shows days left with a
  renew-soon / IP-not-covered warning. Portal restarts after renew.
- ☁️📘📷 Default installs (Rasel 26 Dec): **KirraCloud, KirraOffice
  and KirraPhotos are installed by default** on 64-bit systems (once,
  background, task-bar progress; never live/demo/32-bit NAS-only;
  admin opt-out `default_apps_install: false`). KirraOffice comes
  inside KirraCloud — one shared OnlyOffice document server on port
  8082; if standalone KirraOffice already owns 8082, KirraCloud
  reuses it instead of starting a second one. Existing systems get
  the new default set once after updating (new attempted flag).
  KirraPlay Suite (fixes in upcoming releases), KirraNVR, PikiStudio,
  KirraEncode, KirraBackup and KirraWatch stay in the App Store
  Default section, installed only if chosen. App Store badges,
  descriptions, README/Help/Pages updated.
- 🖨️ Network printers (Rasel 26 Dec): Settings → Printers discovers
  LAN printers (mDNS IPP/AirPrint) and adds them driverless via CUPS
  (IPP Everywhere; manual IP for other subnets), test page/default/
  remove (admin only). Print from File Browser ⋯ menu / selection bar
  (printer + copies picker; PDF/image/text direct, office via
  LibreOffice when present). KirraCloud/Nextcloud gets a
  "🖨️ KirraPrint (drop files to print)" folder — copy a file in and
  it prints to the default printer, then moves to Printed/ (Failed/
  + error note). install.sh adds cups/avahi; existing installs
  install CUPS on first printer add/print.
- Bundle update backend + yt-dlp verification (Rasel hub12 26 Dec:
  curl updated KirraPlay UI, old backend kept answering YouTube
  fetch with 404 "Not found"): embedded-bundle fingerprint (v3)
  now hashes shipped code AND the compose-template/native-spec
  bootstrap (yt-dlp/deno/ffmpeg), so template-only updates refresh
  installed bundles on portal startup; a running KirraPlay backend
  that is not the shipped version (or predates yt-dlp reporting)
  forces refresh even when the fingerprint matches. Docker/native
  (re)installs verify the shipped backend answers /api/status and
  report yt-dlp + deno/node state plainly — failure is not marked
  current, so auto-refresh retries; yt-dlp missing (offline) is a
  clear warning, local media unaffected.
- Installer BIOS/GPT fix (Rasel legacy-BIOS install 26 Dec, failed
  85%): `grub-install: warning: this GPT partition label contains no
  BIOS Boot Partition; embedding won't be possible`. The ef02 BIOS
  boot partition was created last, the root size was rounded up to
  whole MiB and ate the space reserved for it, and `|| true` hid the
  sgdisk failure. Now: ESP → 4MiB BIOS boot (ef02, mandatory, verified
  before formatting/copying) → root/data/swap, sizes floored to MiB,
  8MiB GPT/alignment overhead reserved in both the wizard plan and
  the installer script. Also restores the grub-into-target install
  step that a later snapshot had dropped from the GitHub copy.
- File Browser thumbnails + no floating doc choice (Rasel 26 Dec):
  photo/video cards now show real cached thumbnails (ffmpeg scale /
  ~1s video poster with ▶ badge, lazy-loaded, icon fallback,
  originals untouched) via `/api/files/thumb`; clicking an office
  document goes straight to KirraOffice in the remembered mode
  (default browser tab) — the floating tab-vs-window choice window
  is gone, and explicit ⋯/bottom-bar picks update the remembered mode.
- KirraPlay bundle deps + icons fix (Rasel hub12 26 Dec: YouTube
  fetch failed, suite/3-app icons missing): embedded engine synced
  to KirraPlaySuite 0.7.1 (yt-dlp JS-runtime/EJS args); Docker
  bundle bootstraps ffmpeg + yt-dlp + deno (persisted in
  data/tools, never blocks start offline), native apt adds
  yt-dlp + nodejs and installs deno best-effort (32-bit: nodejs
  fallback, no deno build). Icons ship as SVG text
  (icon-play/media/cast/suite.svg) — PNGs never reached the
  embedded copy, so hub12 showed broken icons.
- App Store status icons per card: every bundle and catalog card
  now shows 🟢 Running / 🟠 Installed · stopped / ⚪ Not installed
  with a matching status dot (bundle cards previously had none).
- KirraPlay bundle refresh v0.6.0: embedded engine synced to
  KirraPlaySuite 0.6.0 (YouTube watch & download — quality presets,
  size estimates, download queue into library folders, shell v9).
  Separate KirraPlay/KirraMedia/KirraCast + Suite bundles share the
  refreshed engine; auto-refresh on update preserves data/OIDC.
- KirraEncode/KirraBackup/KirraWatch install fix (Rasel 26 Dec):
  they were catalog entries running `python3 app.py` in a bare
  python image with no code mounted, so install always failed.
  Now real Default-section bundles with app.py shipped inside
  KirraNAS (apps/kirraencode|kirrabackup|kirrawatch), Docker or
  native (ffmpeg/rclone included), Gatekeeper + HTTPS
  8477/8478/8479, data preserved, auto-refresh on update.
  KirraEncode 0.1.0: x265 queue, browse-and-select folders,
  originals untouched. Separate KirraPlay/KirraMedia/KirraCast
  + Suite confirmed visible in Default (previous entry).
- KirraPlay bundle refresh v0.5.0 + separate default apps (Rasel
  26 Dec): embedded engine synced to KirraPlaySuite 0.5.0 (video,
  KirraMedia poster-wall library, TV casting, standalone modes);
  App Store Default now lists KirraPlay (8773/8484), KirraMedia
  (8774/8485), KirraCast (8775/8486) as separate apps and
  KirraPlay Suite (all three, 8772/8482) as the fourth — each
  Docker/native, Gatekeeper SSO with its own OIDC client and data
  folder, never installed by default, auto-refresh on update.
- SSH toggle + hardening in Settings (admin only): live status
  (on/off, at boot, port, root/password login from sshd -T),
  Turn SSH on/off (installs openssh-server if missing, persists
  at boot), hardening drop-in 60-kirranas.conf (PermitRootLogin,
  PasswordAuthentication, MaxAuthTries 3) validated with sshd -t
  and rolled back on failure; key-only warns first. Settings and
  Services changes are now admin-gated server-side too.
- File Browser ⋯/tick-box/bottom bar (Rasel): every file/folder card
  has a tick-box and ⋯ menu (right-click too) — Open in KirraNAS,
  Open in new tab, Download, KirraPhotos/KirraOffice, Rename, Select,
  Delete. Selecting shows a bottom bar (count, Open in KirraNAS, Open
  in new tab, Download/Rename for one, Delete, Clear); per-item
  button rows removed, same as KirraPhotos.
- KirraOffice in KirraNAS window fixed: DocsAPI now embeds directly
  in the window (flex fill) instead of a nested iframe of the editor
  page, which broke in-window while the new tab worked.
- KirraOffice docx refused-to-connect fix (hub12, Rasel): File Manager
  documents now open directly in KirraOffice/OnlyOffice (portal-hosted
  editor page, browser tab or KirraNAS window) — never through
  KirraCloud/Nextcloud, which stays optional and opens as itself.
  Signed token file/callback endpoints save edits back to the NAS
  file; plain error if the document server is not answering.
- KirraCloud cannot-write-config fix (hub12): Nextcloud bind mount
  pre-created and chowned to www-data (33:33) on install, in
  configure (with one retry after permission fix), and on every
  portal-start self-heal — which now also checks config is actually
  writable by www-data, not just status.php installed. Native mode
  chowns /var/www/nextcloud config/data/apps to www-data.
- KirraPhotos 0.2.5: profile icon + Profile page, locked-password
  change/reset (KirraNAS admin or owner; already-locked photos still
  need the old password), share album with other KirraNAS users
  (read-only Shared with me, unshare/remove).
- KirraPhotos 0.2.4: album selection + ⋯/right-click Archive/Lock
  for whole albums (Rasel); tick-box per album, bulk bar for selected
  albums, server resolves items by root+folder. Auto-refresh updates
  installs. (0.2.3: in-app toast/modal notifications.)
- KirraPhotos 0.2.2: ⋯ menu / tick-box select / List-S-M-L view fixed
  (page script syntax error killed all three); tick-box always visible
  on each card; menu no longer clipped. Auto-refresh updates installs.
- KirraCloud login error diagnosed (hub5): Nextcloud answered
  installed:false — auto-configure never completed, so no login could
  work. Compose now carries NEXTCLOUD_ADMIN_USER/PASSWORD so the image
  self-installs, configure clears maintenance mode and audits install
  failures, and portal startup self-heals an installed-but-unconfigured
  KirraCloud in the background.
- KirraOffice removed from the dashboard (Rasel, 26 Dec): it is a
  background document service only — no Installed Apps card. Office
  documents open from File Manager; KirraOffice stays default-installed
  and in the App Store Default section.
- KirraOffice is the default, not KirraCloud (Rasel, 26 Dec): new
  standalone KirraOffice bundle (OnlyOffice document server only, port
  8082, gate + HTTPS 8483) is first in the Default section and the one
  default-installed app. KirraCloud (Nextcloud + KirraOffice) is
  optional, never auto-installed; systems already running KirraCloud
  (hub5) keep it — KirraOffice already runs there and the standalone
  bundle is not duplicated onto port 8082. File Manager document
  opening still uses the KirraCloud editor UI (honest message if absent).
- KirraPlay stuck loading rooms (hub12): rooms now poll speakers in
  parallel with a 2s timeout (was sequential 6s SOAP per device, so a
  few stale speakers exceeded the browser timeout); offline rooms cache
  15s; SSDP description fetch parallel/2s; shell v4. Auto-refresh no
  longer marks a bundle current when the reinstall job merely starts —
  only on success, so a failed refresh retries; mark key versioned so
  hub12 (marked by the old logic, still shell v2) refreshes once more
  on the next curl update.
- KirraPhotos 0.2.1 thumbnail previews (Rasel, 26 Dec: "Photos worked.
  No thumbnail preview. Video thumbs missing."): Timeline/Albums/
  Search/Favourites/Folders grids now load small cached JPEG previews
  instead of full-size originals, and videos get a poster-frame
  thumbnail. Cache keyed by path+mtime+size in the app home, originals
  untouched, original fallback if a thumb cannot be made. Bundle
  installs the engine: Docker first start installs ffmpeg + Pillow
  (never blocks start offline), native apt gains ffmpeg + python3-pil.
  HEIC/HEIF/TIFF photos now appear, viewer via large cached JPEG.
  Cards decluttered: Archive/Lock hidden in top-corner ⋯ / right-click
  menu, ☑ Select mode with bulk actions; view options ☰ List and
  ▦ Small/Medium/Large grid (remembered).
- Embedded bundles auto-refresh after a KirraNAS update (Rasel hub12, 26 Dec): a curl update overlays new KirraPlay/KirraPhotos code on disk, but the installed bundle kept running the old code until a manual App Store reinstall (hub12 stayed on shell v2, stuck loading rooms). On portal startup, installed embedded bundles whose shipped code changed since the last refresh (fingerprint in config; no fingerprint = refresh once) are now reinstalled once in the background with task-bar progress — Docker pull + force-recreate or native recopy + restart — preserving the data folder and the existing OIDC client secret, so library/config/SSO survive and no manual step is needed. Manual App Store installs record the fingerprint so startup never redoes them. Never in demo/live mode; not-installed bundles are never auto-installed by this check.
- KirraPlay bundle update path fixed (Rasel hub12, 26 Dec): reinstall/update of embedded-code bundles (KirraPlay Suite, KirraPhotos) now pulls images (best-effort offline) and force-recreates containers so new code actually runs — plain `compose up -d` kept the pre-fix shell v2 container alive (stuck loading rooms). Embedded KirraPlay static synced to shell v3. Native update syncs static/ atomically (stale files removed, full GitHub fallback incl. static) and restarts the systemd service (enable --now did not restart a running service). Data folder and OIDC client secret preserved across updates.
- KirraPhotos 0.2.0: Continue with KirraNAS now real OIDC SSO straight
  into the auto-found gallery (home/pools Pictures/Photos) — no own
  setup/login. Timeline/Albums/Search/Favourites/Folders/Places,
  scan progress, metadata edit, viewer slideshow/fullscreen.

## Unreleased — Graphical live installer + ISO console fix + app setup wizards (25 Dec 2026)
- App Store defaults (Rasel, 26 Dec 2026): the **Default section shows only Kirra apps** — KirraCloud first, then KirraPhotos, KirraPlay Suite, KirraNVR, KirraTeam Vault, PikiStudio and the Kirra built-ins (KirraEncode/KirraBackup/KirraWatch). **KirraOffice is installed by default**: it ships inside KirraCloud, so on an installed 64-bit system the portal installs that one bundle once in the background with task-bar progress (never live/demo/32-bit NAS-only; admin opt-out `kirraoffice_default_install: false`; a failed attempt is not retried on every restart). **All other apps are normal apps** in the Other apps section — Immich (no longer a default), PhotoPrism/Jellyfin alternatives, AdGuard, Dockhand, Duplicati, UrBackup, Cosmos, the catalog and custom Docker apps — credited upstream and installed only if chosen. "Install KirraOffice (default)" replaces "Install default apps"; KirraCloud card carries a ⭐ Default installed badge. Help/README updated.
- KirraPlay Suite bundle integrated as the **default media bundle** (Rasel 25 Dec): KirraPlay player + KirraMedia library + KirraCast casting (Sonos via local UPnP/DLNA) replaces Jellyfin as default — Jellyfin kept as "Jellyfin (alternative media)", same id/data. App Store card with Docker (host networking so speaker discovery works) + native systemd choice (recommended for discovery, works on 32-bit), gatekeeper front door, KirraNAS OIDC SSO prewired via env (KIRRAPLAY_OIDC_* + CA file, redirect on HTTPS proxy 8482; own login/setup wizard always available), pools/homes/mounts in the folder picker (KIRRAPLAY_BROWSE_ROOTS=/srv:/home:/mnt), HTTPS proxy 8482 → backend 8772 (8771 is KirraPhotos; suite standalone default 8771 overridden by KIRRAPLAY_PORT). app.py + static/ v0.1.0 ship inside KirraNAS (apps/kirraplaysuite/, synced copy of KirraSyncAU/KirraPlaySuite; PNG icons not embedded) so installs work offline/on the ISO. Not installed by default.
- KirraPhotos viewer from File Manager (Rasel, 25 Dec): clicking a photo/video (or its 📷 tile button) opens the **KirraPhotos viewer** window over every photo/video in that folder — big **‹ › arrows**, Prev/Next buttons, **←/→/Home/End/Esc keyboard**, **touch swipe** on phone, counter (3 / 24), download, browser-tab and **KirraPhotos app ↗** (gatekeeper) buttons, neighbour preloading. KirraPhotos itself (embedded + standalone, now 0.1.1) gained the same lightbox: click any card for full-screen viewer with arrows/keyboard/swipe.
- Rename (Rasel, 25 Dec): the Nextcloud + OnlyOffice bundle is now **KirraCloud**; **KirraOffice** is the OnlyOffice document-editor integration inside it. Bundle id/data unchanged, existing installs keep working.
- KirraOffice documents from File Manager (Rasel, 25 Dec): clicking a Word/Excel/PowerPoint/OpenDocument file (or its 📘 tile button, PDFs included) offers **Open in browser tab** (recommended, remembered default) or **Open in KirraNAS window**, plus Download. Backend maps the NAS path to its KirraCloud external-storage mount (/srv → KirraNAS Storage, own /home → Home (<user>), /mnt → KirraNAS Mounts — /mnt now mounted into the bundle), resolves the Nextcloud file id in the container when possible, and deep-links through the OIDC SSO login (`redirectUrl`) straight into the OnlyOffice editor as the signed-in user; edits save to the real NAS file. Fallback lands in KirraCloud Files at the file (scrollto) if the id cannot resolve; another user's home and not-installed bundle refuse with plain guidance. Existing KirraCloud installs should recreate the bundle once for the /mnt mount. **Native and Docker both open from File Manager:** Docker via HTTPS 8443 + container file-id lookup; native via http 8080 Apache vhost + local occ/PHP file-id lookup, with native auto-configure (SSO, home/pool/mount external storage, KirraOffice app; OnlyOffice document server expected on 8082 — health check says plainly if absent).
- Installer `grub-install: not found` fix (Rasel's real 32-bit NAS, 25 Dec): the ISO package list had `grub-common` only (amd64 also got the `-bin` module packages), so neither `grub-install` nor `update-grub` existed and the install died at the bootloader step after copying. ISO now includes `grub-pc`, `grub-pc-bin`, `grub2-common` and `initramfs-tools` on both arches (amd64: `grub-efi-amd64` too). The installer preflights the bootloader tools before partitioning, auto-installs them into the live system if missing (network), and fails with the disk untouched otherwise. It also no longer bind-mounts the live `/run` into the target chroot, which made `update-initramfs` refuse as a live system. Live patch for the 0.3.5.1 USB: `sudo apt-get update && sudo apt-get install -y grub-pc grub2-common`, then Back to summary & retry (docs/INSTALL.md troubleshooting). Needs ISO rebuild to reach the live image.
- Storage/disk parity audit for all filesystems (Rasel 25 Dec): new docs/STORAGE.md matrix (included/deferred/out-of-scope with reasons) + Filesystem Manager in Storage listing every disk/partition/pool/RAID/LVM/LUKS/swap with capacity, inode use and 80/90%-full, SMART-failed and hot-disk warnings; safe per-filesystem actions — label (ext/xfs/btrfs/ntfs/exfat/vfat/f2fs/swap), read-only offline check, TRIM, grow-only resize, defrag; Disk Manager gains GPT/MBR partition table, format ext3/ext2/exfat/f2fs/swap, typed confirmations, system/mounted/pool-member refusals, fstab-by-UUID mounts, SMART attributes/NVMe wear + short/long tests + schedule, disk rescan, spin-down; pool wizard gains xfs/ntfs/exfat single-disk pools and RAIDZ2/RAID6, ZFS RAID10 is now true striped mirror pairs (even disks enforced), ext4 mirror no longer silently uses one disk; ZFS dataset rename/destroy/zvols + readonly/sync/copies/checksum/dedup/refquota/reservation + autotrim/autoexpand/clear-errors; Btrfs balance-convert/grow/scrub-cancel/readonly/stats-reset; discovered ext4/xfs/ntfs/exfat pools under /srv//mnt; storage APIs admin-gated in the backend; installer + ISO include exfatprogs/f2fs-tools/hdparm/mdadm/lvm2/cryptsetup-bin/nvme-cli/quota. Repair/shrink/secure-erase and RAID/LVM/LUKS creation stay roadmap on purpose (docs/STORAGE.md).
- Import/export existing pools (Rasel 25 Dec): Storage detects unmanaged ZFS (`zpool import` scan) and btrfs (`btrfs filesystem show`, unmounted) pools on attached disks and offers 📥 Import (typed pool-name confirmation, never formats, mounts /srv/<name>, btrfs fstab by UUID; ZFS force only with typed FORCE + corruption warning). Pool cards gain 📤 Export (typed confirmation, refuses while busy, data untouched, unregisters; btrfs fstab entry removed). Server re-scans before acting and never trusts client device lists; name/non-empty-mount clashes refused. Docs: HELP.md import/export section.
- Installer bootloader fix + choice (Rasel's real 32-bit NAS, 25 Dec): graphical install failed at `kirranas-install: line 231: u: unbound variable` — `$u` inside the chroot double-quoted command was expanded by the outer `set -u` shell before chroot ran. Escaped; bootloader is now selectable Both UEFI+BIOS / BIOS-legacy only (ignore UEFI) / UEFI only in wizard Step 2 + summary, console prompt, and `KIRRANAS_BOOTLOADER` env; i386 defaults to BIOS only. Selected-mode grub failure now fails loudly instead of being ignored. Needs ISO rebuild, or live-patch the script on the booted USB (see docs/INSTALL.md troubleshooting).
- Way C documented with shell-output screenshot (Rasel 25 Dec): docs/install-wayc-shell.svg shows the existing-Debian curl install stages, `Portal answering` proof and `KirraNAS installed.` summary (illustration, sample address); added to docs/INSTALL.md, README, docs/HELP.md (now all ways) and GitHub Pages.
- Ventoy/USB live-media selectable bug fixed (Rasel's real 32-bit NAS screenshot, 25 Dec): the Ventoy USB (/dev/sdf) appeared selectable in wizard Step 1 because Ventoy boots the ISO as a file via a loop device, so the live source had no parent disk. Live-medium detection now follows loop backing files, scans live mounts, and blocks Ventoy-labelled, live-backing and USB disks in both the graphical wizard (greyed out with badge, server-side refusal) and the console installer. INSTALL.md/HELP.md/README/Pages now use Rasel's real screenshots for the live portal, Step 1 and Step 2 (disk serials blacked out), with every graphical step pictured (Steps 3–5 labelled illustrations until real screenshots replace them) and the missing Step 3 figure added to Pages. Needs ISO rebuild to reach the live image.
- Install documented both ways (Rasel 25 Dec): new docs/INSTALL.md illustrated guide — Way A graphical installer in the live portal (boot Live → gold banner → all 5 wizard steps pictured: choose disk, partitioning, hostname/admin, summary + typed ERASE, progress) and Way B direct install from the boot menu (console prompts), plus Way C curl on existing Debian/Ubuntu, after-install checklist and install troubleshooting. 8 labelled illustration SVGs (sample data) in docs/install-*.svg; README, in-portal Help + docs/HELP.md, docs/ISO.md and the GitHub Pages site (docs/index.html) updated to match.
- KirraPhotos own app integrated (Phase 1, Rasel approved 25 Dec): App Store bundle card (Docker + native choice, gatekeeper, HTTPS proxy 8481 → 8771), viewer/archive/encrypted locked folder, first-run /setup wizard (own admin + library folder). Built 64-bit first; ⚠️ 32-bit limited mode viewer + archive only with warning/disclaimer on the card, in-app and in Help — locked folder and later features 64-bit only. app.py v0.1.0 ships inside KirraNAS (apps/kirraphotos-app/, synced copy of the KirraPhotos repo) so native install works offline/on the ISO; PhotoPrism bundle kept as the alternative (renamed card, same id/data). Standalone KirraPhotos repo push pending Rasel creating KirraSyncAU/KirraPhotos.
- Console installer silent-exit fix (Rasel's real 32-bit NAS, 25 Dec): kirranas-install died with no message after typing /dev/sda — the live-medium check's unguarded `lsblk -no PKNAME` assignment failed under set -e + pipefail with stderr suppressed. Live-disk detection is now fully guarded, unexpected failures print an ERROR with retry instructions (ERR trap), invalid/live disk entries re-prompt instead of exiting, `sda` shorthand is accepted for the disk and the ERASE confirmation, and EOF/Ctrl-D cancels cleanly. Needs ISO rebuild to reach the live image.
- Graphical step-by-step installer in the live portal (Rasel): LIVE MODE banner → wizard (choose disk with visual current-layout bars, guided whole-disk or manual system/data/swap sizes with proposed-layout preview, hostname + admin account, summary with typed ERASE <disk>, progress bar + live log, remove-media/reboot prompt). Live-medium disk never selectable, admin-only, installed systems never see it; kirranas-install.sh gained non-interactive mode + partition sizes + PROGRESS markers (console flow unchanged, same safety checks)
- ISO boot fix (Rasel's 32-bit NAS stuck after graphical.target, no login/menu): isolinux now loads vesamenu so Live/Install menu is visible; installer service no longer Conflicts=getty@tty1 (systemd stopped the getty before checking the install condition, killing the live login prompt) — getty stands aside only in install mode via drop-in; default target multi-user; banner shows live console login user/live
- Install-success messages (Docker + native) now explain first sign-in: Continue with KirraNAS skips setup, or run the Kirra app's setup wizard (/setup) to create your own app admin — SSO optional (Rasel). Help (in-portal + docs/HELP.md) gatekeeper/App Store topics updated. KirraNVR 0.2.7, KirraDisk 0.1.1, KirraBackup/KirraWatch own-admin wizards shipped in their repos.

## 0.3.5 — All Kirra apps native + Docker choice (25 Dec 2026)
- Native systemd installers for KirraPhotos, KirraOffice, KirraTeam Vault, Jellyfin, AdGuard, Duplicati, UrBackup beside KirraNVR native and PikiStudio builtin; honest arch check where upstream has no 32-bit build
- IP-change host repair, CasaOS gateway port repair, share permissions, KirraBackup browse/visuals, PhotoPrism SSO admin fix

## 0.3.4 — PikiStudio v0.5.1 + user guide (25 Dec 2026)
- Built-in PikiStudio synced to v0.5.1: About shows the version and
  links the new User Guide with screenshots, served from the app
  itself at `/apps/pikistudio/docs/USER-GUIDE.md` behind the
  KirraNAS login (no separate account, works offline on the NAS)
- Service-worker cache bumped (pikistudio-v6) so browsers pick up
  the new editor shell automatically

## 0.3.3 — PikiStudio built-in video editor (25 Dec 2026)
- PikiStudio v0.5.0 (concept and creation: Arib Mahmud) is a built-in
  KirraNAS app: App Store card + Installed Apps, zero-setup install
  (no Docker/native service, works in 32-bit NAS-only mode), served
  by the portal at `/apps/pikistudio/` behind the KirraNAS login;
  `/gate/pikistudio` offers Continue with KirraNAS and direct access
  redirects to the KirraNAS login and back — no separate account
- NAS media picker in the editor: browse home/pools/mounts/shares via
  permission-respecting `/api/pikistudio/*` endpoints (own home only
  for normal users, share read/write rules honoured), import media
  with progress; save project (`.pikistudio.json`) and exported
  video/PNG to a chosen NAS folder with progress + saved path shown;
  uploads are atomic and owned by the signed-in user

## 0.3.2 — gatekeeper, remote access, help (24 Dec 2026)
- Gatekeeper landing page for every app: Continue with KirraNAS
  (OIDC SSO, NAS home/pools/shares visible) or Continue with app
  login (app-only account, NAS mounts not visible)
- Vaultwarden redirect fix (redirect Content-Length/Connection,
  no-store cache headers — no more manual cache clear)
- Nextcloud 504 fix (proxy timeouts 300s, APCu memcache)
- CasaOS is the default/recommended alternative panel; Cosmos
  advanced/optional
- Remote Access wizard + docs/REMOTE-ACCESS.md: Tailscale,
  Cloudflare Tunnel, real SSL (Let's Encrypt DNS-01 / BYO cert),
  DDNS/port-forward warning, SSO issuer change guidance;
  admin-gated actions, readable by all users
- In-portal Help: 31 searchable topics with screenshots,
  contextual help buttons, docs/HELP.md mirror
- Zero-config KirraNAS SSO extended: Grafana, Gitea,
  Paperless-ngx, Open WebUI (plus Nextcloud, Vaultwarden,
  PhotoPrism, Jellyfin, Dockhand)
- Professional KirraSyncAU credit, new banner, refreshed
  feature screenshots in README
- build-iso.sh: UEFI host tools (xorriso, grub-efi, isolinux,
  mtools, dosfstools) now required — fails loudly instead of
  silently shipping BIOS-only

## 0.3.0 — first public release (24 Dec 2026)
- Web desktop: dashboard widget wizard, themes, PWA mobile install
- Storage wizard + Disk Manager (partitions, SMART, format, wipe,
  btrfs/ZFS pools with compression, ZFS encryption option, scrub/balance)
- File Manager: drag-drop upload, viewer/editor for text/PDF/media
- Shares + ACLs, host/PAM users with SMB sync, share connect wizard
- KirraOffice bundle: Nextcloud + OnlyOffice auto-configured, HTTPS,
  external storage, home folders, PDF viewer
- Single sign-on: KirraNAS OIDC provider (RS256), admin role maps to
  app admin, SSO client auto-created for App Store apps
- Security: TOTP 2FA, passkeys, login lockout, session expiry,
  automatic security updates, SMB signing/encryption, audit log
  (Essential Eight aligned)
- KirraBackup & Sync: rclone GUI, cloud remotes, scheduled sync
- App Store + custom Docker (form/YAML), Docker manager, Web Shell
- Alternative panels: Webmin, CasaOS (:3868), Dockhand, Cosmos
- KirraPhotos (PhotoPrism) and Jellyfin bundles
- Self-signed HTTPS portal on :8768, curl installer, ISO builder
