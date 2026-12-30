# Kirra menu & navigation standard (SOP)

Standard for every Kirra app, directed by Rasel Mahmud on 30 Dec 2026 from
the KirraWatch and KirraBackup & Sync Integrations screens, which are the
reference examples. **Correction (Rasel, 30 Dec 2026, later the same day):**
in KirraNAS the **left icon rail is the main menu** — see "Navigation
correction" at the end, which supersedes the KirraNAS portal parts below.
Standalone Kirra apps (KirraWatch, KirraBackup & Sync) keep their own
whole structure, top tabs included.

## Layout

1. **Header** — app icon + name, one-line subtitle, right side: status/clock,
   user, Logout, and a Theme selector.
2. **Top main-menu tab bar** — Overview, Dashboard, the app's own sections,
   Integrations, ⭐ Agent Actions, Help ?, Settings. The active tab is
   highlighted (gold/purple accent per app) with `aria-current="page"`.
   **Expand all / Collapse all** sit at the right where sections collapse.
   The tab bar scrolls sideways on small screens; it never wraps into a
   full-screen panel.
3. **Left submenu panel** — for the selected section. First item is always
   the starred **⭐ &lt;App/Section&gt; — main settings**, highlighted.
   Then the section's submenu items; added/connected items (for example
   added KirraNAS servers in KirraBackup & Sync) list below under their
   own heading. One submenu panel at a time; the panel scrolls.
4. **Main content panel** — starred main-settings heading first, a plain
   status line, then tables/cards. Agent-token sections show the existing
   token flow: show / copy / hide / generate-new, with plain warnings
   (for example: installing another agent uses the existing token —
   generating a new one stops already-installed agents reporting).
5. **Floating bottom-right dock** — ☰ Menu / ⚠ Action [count] / ↑ Top.
   Action Needed is first in the menu with a live badge, greyed at zero,
   refreshed from one source. Esc and outside-click close transient
   panels and return focus to the opener.
6. **Bottom task/job bar** — the task bar standard below: KirraNAS
   button left, open window tabs, latest-task pill bottom-right
   expanding the Tasks list. Long work (backup, install, shell) shows
   progress with minimise/close; closing the window does not stop the job.
   No browser popups: confirmations and notifications are in-app.

## Rules

- Dark theme, rounded panels, gold or purple accent per app; theme choice
  is remembered.
- Mobile: navigation is a menu, not a full-screen panel — top tabs scroll,
  the submenu overlays as a scrollable column and closes on selection,
  Esc, or outside tap. Touch targets stay at least 42px.
- Active tab and submenu item are highlighted and carry `aria-current`.
- Logo/app name goes home. Every long operation shows progress.
- Normal-user defaults: no setup pain, plain English, honest status.

## KirraNAS

KirraNAS portal: header with subtitle, clock, profile, Logout and
Theme; the **left icon rail is the main menu** (grouped, with Expand
all / Collapse all in the rail) — **no duplicate portal top-tab bar**;
each module opens full in the right column with a left submenu of
only its own sections (starred main settings first); the floating
dock remains; the bottom task bar is the job bar. KirraWatch and
KirraBackup & Sync are the reference examples other Kirra apps follow.


## Hybrid in KirraNAS (Rasel approved, 30 Dec 2026)

KirraNAS keeps its left icon rail, bottom taskbar and window system —
that is the NAS desktop identity and multitasking. Inside each module
window opened from the rail: header, left submenu with starred main
settings first (only that page's sections), content, floating
Menu/Action/Top dock, bottom job bar — no duplicate in-window top
tabs and no generic Integrations/Agent Actions/Help/Settings filler.
The Backup window alone uses the whole KirraBackup & Sync structure
(Overview / Backup / Sync / Cloud & Shares / KirraNAS Servers /
Integrations / ⭐ Agent Actions / Help ? / Settings). The portal is
not converted to a single tab app, so windows are never lost. Home/
dashboard keeps the desktop with overview widgets and Action Needed.
Mobile: the rail collapses to a menu and the submenu becomes a
horizontal scrollable row — never a full-screen panel. Rasel: "this
way user will feel familiar and home when using other Kirra app."

## Bottom task bar standard (Rasel, 30 Dec 2026)

Rasel, on the KirraNAS task bar screenshot: "i like how you have done
task bar at the bottom this should be our standard as well." Every
Kirra app with windows or long-running jobs follows this bottom task
bar; a single-window app keeps at least the latest-task status pill
and its expanding Tasks list (its bottom job bar).

1. **KirraNAS button, bottom-left** — always visible, never scrolled
   away. It is a real button home to the Desktop (in another Kirra
   app, the app's own home button in the same place).
2. **Open app window tabs** — one tab per open window, next to the
   KirraNAS button. The active window's tab is highlighted; clicking
   a tab focuses/restores its window, clicking the active tab
   minimises it. Tabs scroll sideways in their own strip when there
   are many — they never push the status pill off the bar. Minimised
   windows keep their tab; closed windows lose it.
3. **Clear all open tabs 🧹** — icon button after the window tab
   strip, tooltip/aria-label "Clear all open tabs". Visible and
   enabled only while at least one window is open (hidden/disabled
   with none). With more than one window open it asks first with
   the in-app dialog (kirraDialog — never the browser confirm);
   a single window closes straight away. It closes windows/tabs
   only, through each window's own close button: running jobs and
   tasks are never stopped and stay in the status pill and Tasks
   list. Afterwards no tab stays active, the left menu's active
   highlight clears and the Desktop shows. Fixed-size button, so
   on mobile the tabs still scroll between the KirraNAS button
   and the status pill.
4. **Latest-task status pill, bottom-right** — always visible, shows
   the newest task as `time · label · ✅ done` (⏳ running with %,
   ❌ error), with a ▲/▼ expand arrow and `aria-expanded`. Long
   labels ellipsise; the pill never leaves the bar.
5. **Tasks panel** — clicking the pill expands the Tasks list above
   the task bar: **Time / Task / Status / Stage** columns, newest
   first, ✅ tick for done, ❌ for error. Clicking a row (or Enter/
   Space on it) expands its output under the row, with an "Open
   progress window" button; clicking again collapses it. The list
   keeps refreshing while a row is expanded — expanded output never
   freezes the list or itself.
6. **Progress for running tasks** — a running task shows ⏳, its %
   and a progress bar in its Tasks row and % in the pill, refreshed
   by polling; stage text says what is happening now. No silent
   long operation, ever.
7. **Closing a window does not stop the job** — jobs run on the
   server, not in the window. Closing/minimising a progress window
   only closes the view; the job keeps running and stays visible in
   the task bar pill and Tasks list, and its progress window can be
   reopened from the expanded row. Progress windows say this in
   plain words. Concurrent jobs each get their own progress window
   and tab; one job never hijacks another's window.
8. Mobile: same bar — KirraNAS button and pill stay put, window
   tabs scroll between them, the Tasks panel scrolls above the bar.

## Default open: full right column (Rasel, 30 Dec 2026)

Rasel, on the System Tools window floating small over the dashboard:
"don't make the submenu floating on top, make it open on the side
right column fully!"

1. **Apps/modules open fully in the right content column by default** —
   maximised/docked beside the left icon rail, filling the available
   width and height above the bottom task bar. Never a small floating
   window over the dashboard on open. This applies to System Tools and
   every app/module opened from the side rail.
2. **Floating is the user's explicit choice only** — the restore
   button (▢) un-maximises to a draggable floating window; maximise
   returns it to the full right column; minimise goes to the task
   bar and its tab restores it. Dialogs/confirmations may float.
3. Inside the full column: header, left submenu (only that page's
   sections, starred main settings first), content, floating
   Menu/Action/Top dock, bottom job bar. Backup keeps its whole
   KirraBackup & Sync structure including its top tabs.
4. Mobile: the app opens as a full-width panel above the task bar;
   minimise/maximise behave the same.

## Navigation correction (Rasel, 30 Dec 2026)

Rasel corrected the first hybrid build: the left side menu is the main
menu, and each opened module's submenu contains **only its relevant
section breakdown** — clicking a submenu item shows/scrolls to that
section only. Implemented in the portal:

1. **Left icon rail = main menu.** The duplicate portal top-tab bar
   (Overview/Dashboard/Files/Storage/Apps/Integrations/Agent Actions/
   Help/Settings) and the duplicate portal submenu panel are removed.
   Expand all / Collapse all moved into the rail. Header (subtitle,
   clock, Theme, profile, Logout), floating Menu/Action/Top dock and
   the bottom task bar standard are unchanged.
2. **No duplicate in-window top tabs, no generic filler.** Modules no
   longer carry Integrations / ⭐ Agent Actions / Help ? / Settings
   tabs or submenu items pointing at other modules. Backup keeps the
   whole KirraBackup & Sync structure, tabs included.
3. **Submenu = that page's sections only**, starred main settings
   first, in page order. Clicking scrolls to that section only; the
   active section is highlighted (`aria-current`), follows scrolling
   (scroll-spy), and is remembered per module
   (`kirraModuleSection:<id>`) and restored on reopen. Mobile: the
   submenu is a horizontal scrollable row above the content.
4. **Section lists as built** (audited against each template):
   - Storage & Disks: ⭐ main settings · Pools & filesystems ·
     Import existing pool · ZFS Manager · btrfs Manager ·
     Filesystem Manager · Create a pool · Disk Manager ·
     SMART & health · Volumes/Datasets.
   - Files: ⭐ main · Search, sort & view · Browse files.
   - Network: ⭐ main · Interfaces · Hostname · Static IP/DHCP.
   - Services: ⭐ main · All services. Scheduler: ⭐ main ·
     Scheduled tasks · Add scheduled task · Run now.
   - Logs: ⭐ main · View logs · Log output. Audit: ⭐ main.
   - Shell: ⭐ main · Terminal · Run command.
   - Settings: ⭐ main · Integration — agent tokens · SSH access ·
     Printers · Remote Access · About KirraNAS.
   - Shares: ⭐ main · Add a share. Users: ⭐ main · User list ·
     Create user · ACL setup.
   - Directory: ⭐ main · Set up AD · Domain users · Groups & OUs ·
     Computers · Password policy · DNS records · Join a computer.
   - App Store: ⭐ main · Other apps · Zero-config bundles ·
     All other apps · Custom Docker App.
   - KirraNVR: ⭐ main · Cameras · Add a camera · Playback ·
     Alerts · Recording & storage.
   - KirraVault: ⭐ main · Unlock/entries · Add entry · Entries.
   - System Tools: ⭐ main · All tools. Help: ⭐ main ·
     Search topics · Topics · Topic. Docker: ⭐ main ·
     Containers · Output. My Profile: ⭐ main · Profile ·
     Change password · Two-factor · Passkey.
   - KirraBackup & Sync: whole structure (tabs above) with submenu
     ⭐ main · Cloud remotes · Connect a network share · Backup
     jobs · Windows agent · Sync job.
   - KirraPhotos is a Gatekeeper bundle app (own window/tab), not a
     portal module, so it has no portal submenu; its own navigation
     lives in the KirraPhotos app.
5. **Tokens:** KirraNAS mints tokens only for agents connecting **to**
   KirraNAS (Windows Backup agent, `kba_`). KirraWatch mints its own
   agent tokens (`kwa_`) inside KirraWatch; KirraNAS shows link/status
   only and never mints or validates `kwa_`. Legacy `kwa_` tokens are
   auto-revoked on first list with a migration note and audit entry,
   and never authenticate again. Show current token (admin password+TOTP,
   auto-hide 60s, audited; encrypted at rest, legacy hashed-only
   labelled cannot-show) and Generate NEW rotate are standard, with
   settings details (hostname/IP/port/agent URL/status). See `docs/INTEGRATION-AGENT-TOKENS.md`.


5a. **Token panel standard (all Kirra apps, Rasel 30 Dec 2026):**
   whenever an app needs an agent token, use the KirraWatch structure,
   **always visible** (even before the first token exists — controls
   disabled with a plain "create the first token above" message):
   agent section heading + plain description; **Agent URL filled**
   (plus check-in endpoint); "**Installing another agent?** Use the
   **existing** token below. Do **not** generate a new one, or agents
   already installed will stop reporting until you update every one.";
   **Admin password to reveal token** field (+ 6-digit code if 2FA) with
   **Show existing agent token**, **Copy token** and **Hide** buttons;
   "Existing token stays hidden until an admin reveals it"; auto-hide
   60 seconds, reveal audited, never-share warning; **Generate NEW
   agent token (replaces existing)** with the old-stops warning;
   settings details (hostname/IP/port/status/last used, LAN-only).
   KirraWatch is the reference; KirraNAS Integration, KirraBackup &
   Sync and KirraNVR Desktop Agent follow it. **Each app mints its own
   token** — no app mints another app's token.

5b. **Windows Backup agent download (Rasel, 30 Dec 2026):** Settings →
   Integration **and** the KirraBackup section both carry the same
   "⬇️ Download Windows Backup agent" panel — direct buttons for
   **Setup EXE and MSI only** (no kit, portable or script download
   anywhere in KirraNAS, server or agent), each with version, size
   and SHA256 shown, plain install → create token → Connect to
   KirraNAS → Test connection steps, and the `Get-FileHash` check.
   Buttons hit `/download/windows-backup-agent/<file>` (signed-in
   only, allow-listed Setup EXE/MSI names): the portal serves the
   file from this NAS (`/srv/kirra-apps/kirrabackup/data/agent-downloads/`,
   or `KIRRANAS_AGENT_DOWNLOADS`) only when the placed file's size
   and SHA256 match the panel, otherwise it redirects to the
   same-named GitHub release asset (KirraBackup-Sync `v<version>`).
   Download responses carry `X-KirraNAS-SHA256` and
   `X-Checksum-Sha256`. No agent binaries are committed to git;
   standard in `docs/agent-download-standard.md`.

6. **Collapsible tool bars:** dense toolbars (File Manager) use a slim
   show/hide bar like the bottom task button — key actions/search stay
   visible, full toolbar expands below, remembered per browser,
   keyboard accessible (`aria-expanded`), mobile friendly. Selection
   bars still appear when items are ticked.
7. **Share cards:** every share has Edit, Edit permissions and Delete.
   Delete removes share configuration only, never folder/files.

## Docs & GitHub standard (Rasel, 30 Dec 2026)

Every Kirra app's README, GitHub page and in-app Help follow the same
pattern, so a normal user sees the same shape everywhere and can
follow the pictures without reading long text first. KirraWatch and
KirraNAS are the reference examples.

### Screenshots as much as possible

1. **Show, don't just tell** — every main screen, wizard step and
   install step gets a screenshot. A feature described without a
   picture is unfinished documentation; add the capture when the
   feature lands, and refresh it when the screen changes.
2. **Real demo captures only** — screenshots come from the real app
   (demo instance / demo data), never mock-ups, stock images or
   another product's screens. Captions say in plain English what the
   user is looking at and what to click next.
3. **No credentials or private data, ever** — no real tokens,
   passwords, 2FA codes, IP addresses of private machines, hostnames,
   usernames, email addresses, camera feeds, file names or personal
   data in any screenshot. Token fields are shown hidden/blank or
   with an obviously fake demo value; blur or re-capture anything
   else before publishing. Check every image before it is pushed.
4. Keep screenshots readable: full window, not cropped fragments
   (unless zooming one control), consistent size, alt text naming the
   screen. Store them in the repo (for example `docs/screenshots/`)
   so README, Help and release notes share the same images.

### No big logo hero — small icon header

1. **No big app-logo hero image** at the top of a README or docs
   page. A giant logo tells the user nothing about the app.
2. Instead, the KirraWatch/KirraNAS header pattern: a **centred app
   icon at width 96**, the **app title** under it, a one-line plain
   description, then a **real screenshot (or screenshot banner) of
   the app** straight away — the first thing the user sees is the
   product itself.
3. The same small icon is used in the app header, App Store card,
   tray/taskbar and docs, so the app is recognisable everywhere.
   Version/build stays small in the header/footer (clicking opens
   Help → About), never a hero banner.

### Same installation pattern for every app, including Windows

Every app documents installation the same way, in the same order,
with screenshots at each step — a user who installed one Kirra app
can install the next without relearning anything.

1. **Install-type table first** — one table at the top of the
   Install section listing every supported way to install, so the
   user picks their row and follows only that path:

   | Install type | For | What you run |
   |---|---|---|
   | Native (Linux) | A Linux machine/VM | The app's install command/script |
   | Docker | A Docker host / KirraNAS | The compose file / App Store install |
   | LXC | Proxmox / LXC host | The LXC template / create steps |
   | Windows EXE | A Windows PC (setup wizard) | `…-Setup.exe` |
   | Windows MSI | A Windows PC (managed/silent) | `… .msi` |

   Only list rows the app genuinely supports; never promise an
   install type that is not built and tested. Each row links to its
   own step-by-step section below.
2. **Steps + screenshots for each install type** — numbered steps in
   plain English, a screenshot of each screen the user must act on
   (download, run, wizard page, first open), and the exact command
   in a copyable block where a command is needed. Say what success
   looks like ("you should now see …") with a screenshot of it.
3. **First-run wizard** — every install ends in the same first-run
   wizard shape: create/confirm the admin account (or Gatekeeper/SSO
   sign-in inside KirraNAS), then the app's own essentials, with
   progress shown and no dead ends. Document the wizard screens in
   order, with screenshots.
4. **Token step, where the app needs an agent** — the token panel
   standard above (always visible, Agent URL filled, "installing
   another agent? use the existing token" warning, admin-password
   reveal + Show existing/Copy/Hide, auto-hide 60s, Generate NEW
   replaces existing, settings details). The install guide shows
   where the token is copied from and where it is pasted in the
   agent installer, with screenshots of both ends — token hidden.
   Each app mints its own token.
5. **Update and uninstall, documented the same way** — how to update
   (in-app update / re-run command / new EXE/MSI over the top), what
   is kept, and how to uninstall with the keep-data / remove-data
   choice, each with screenshots. Windows: uninstall from Windows
   Settings/Programs as well as any in-app option; say plainly what
   folders/settings remain if data is kept.
6. **Troubleshooting after install** — the common first-run problems
   for that app (port in use, token rejected, agent not reporting)
   with the fix and, where it helps, a screenshot of the error and
   the corrected screen.

## User management & KirraNAS SSO standard (Rasel, 30 Dec 2026)

Every Kirra app has **user management**: an admin-only **Users** section
(create / edit role / disable / delete, password reset, audit trail) for
the app's own-login users, with roles **admin** (everything),
**operator** (day-to-day actions) and **viewer** (read-only, enforced
server-side — not just hidden buttons). Usernames are case-insensitive
(canonical lower-case), passwords case-sensitive. Last-admin and
self-delete/demote are protected.

When the app is installed/accessed via **KirraNAS SSO/Gatekeeper/OIDC,
the KirraNAS user applies automatically**: identity, role (KirraNAS
admin → app admin, operator group → operator, otherwise viewer) and
per-app ACL (allow/deny set in KirraNAS; deny is refused — KirraNAS
enforces it at OIDC authorize, and the app honours a deny claim too).
SSO users are listed in the app's Users section as **KirraNAS-managed**:
their password/role/access are changed in KirraNAS, never locally.
Own-login users keep working when SSO is not used (Gatekeeper choice:
Continue with KirraNAS SSO, or the app's own login / first-run wizard).
Non-admin sessions must not receive admin-only data (tokens, audit,
user list) from app APIs.

Reference implementation: KirraNVR 0.3.1 (Settings → 👥 Users).

### User source labelling (Rasel, 30 Dec 2026)
"We should be able to know which user is SSO and which is app only."
Every Kirra app's Users list labels each row by **Source** with a
badge: **KirraNAS SSO** (identity/password/role/per-app ACL managed
in KirraNAS — shown in the app, never editable there), **App-only**
(the app's own login — editable in that app) and **Host-PAM** (host
Linux/PAM account — managed on the host; only where the app has PAM
sign-in, e.g. KirraNVR; KirraWatch/KirraBackup keep the label/filter
with zero rows). Per-source counts + a Show-source filter; the same
username may appear once per source so SSO vs app-only is never
ambiguous. SSO users are recorded in the app on first SSO sign-in
(last-seen shown). Denied local edits of SSO/Host-PAM users are
audit-logged; app-only changes audit with their source. KirraNAS
itself labels its users Host-PAM vs App-only (portal-only) — those
accounts are the SSO source the apps display. Reference:
KirraNVR da7476f, KirraWatch 863a3ce, KirraBackup & Sync 30b9c5b.

Credit: concept, idea, product vision, founder and project management —
Rasel Mahmud. Developers: Ashi and Arizrah, on Rasel's team.
Copyright contact: KirraSyncAU@gmail.com.

## Password health standard (Rasel, 30 Dec 2026)

Wherever a password is **set or changed** in any Kirra app — first-run /
setup wizard, create/edit user, password reset, directory/AD user,
installer admin, app admin / own profile — the same password health
experience applies:

1. **Live strength meter as they type** (and after Enter): bar plus
   score label **Weak / Fair / Strong / Excellent**, character count,
   and plain issues covering length, character mix, common/weak
   passwords, username match/containment, and repeated/sequence
   patterns (abcd, 1234, qwerty).
2. **Essential Eight tips** with the meter: long passphrase (14+
   recommended), unique — never reuse, MFA/passkey on, password
   manager, never share.
3. **Confirm-match indicator** wherever a repeat/confirm field exists
   (✓ match / ✗ do not match yet), and the **show/hide eye** on every
   password field.
4. **Very weak is blocked, client and server**, with a plain reason:
   under 8 characters, a common/weak password (including with digits/
   symbols tacked on), equal to the username, all the same character,
   or scoring Weak overall. **Fair is warned but allowed** — no extra
   approval friction. Server rules are the authority; the meter
   mirrors them exactly.
5. **Local only, always:** strength checking happens in the page (and
   on the app's own server for enforcement). The password is never
   sent to any third party for checking, never logged, and never
   stored in plaintext. Login, current-password and token-reveal
   fields get **no** meter — only set/change fields
   (`autocomplete=new-password` / `data-pw-health` marking).

Reference implementation: KirraNAS portal + setup wizard + installer
(`password_health()` / `_password_error(pw, required, username)` and
the shared `PASSWORD_HEALTH_JS` meter in `app.py`;
`tests/test_password_health.py`). Every Kirra app adopts the same
scoring, labels, tips and block rules so users learn it once.


## Default apps and left menu (Rasel, 30 Dec 2026)

- **KirraBackup & Sync is default-installed** with KirraNAS and has a
  left-menu entry: backup is a core NAS function. Native install by
  default (works on 32-bit NAS-only too); an existing Docker install
  and all jobs/settings/data are preserved. Uninstalling it is
  respected — it does not reinstall itself.
- **KirraNVR is not default-installed and has no left-menu entry.**
  It stays in the App Store Default section, installed only if the
  user chooses, and is then reached from Installed Apps / App Store.
- Default-installed set: KirraCloud, KirraOffice, KirraPhotos,
  KirraBackup & Sync. Everything else is chosen-only.
