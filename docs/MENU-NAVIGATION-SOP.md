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
3. **Latest-task status pill, bottom-right** — always visible, shows
   the newest task as `time · label · ✅ done` (⏳ running with %,
   ❌ error), with a ▲/▼ expand arrow and `aria-expanded`. Long
   labels ellipsise; the pill never leaves the bar.
4. **Tasks panel** — clicking the pill expands the Tasks list above
   the task bar: **Time / Task / Status / Stage** columns, newest
   first, ✅ tick for done, ❌ for error. Clicking a row (or Enter/
   Space on it) expands its output under the row, with an "Open
   progress window" button; clicking again collapses it. The list
   keeps refreshing while a row is expanded — expanded output never
   freezes the list or itself.
5. **Progress for running tasks** — a running task shows ⏳, its %
   and a progress bar in its Tasks row and % in the pill, refreshed
   by polling; stage text says what is happening now. No silent
   long operation, ever.
6. **Closing a window does not stop the job** — jobs run on the
   server, not in the window. Closing/minimising a progress window
   only closes the view; the job keeps running and stays visible in
   the task bar pill and Tasks list, and its progress window can be
   reopened from the expanded row. Progress windows say this in
   plain words. Concurrent jobs each get their own progress window
   and tab; one job never hijacks another's window.
7. Mobile: same bar — KirraNAS button and pill stay put, window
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

6. **Collapsible tool bars:** dense toolbars (File Manager) use a slim
   show/hide bar like the bottom task button — key actions/search stay
   visible, full toolbar expands below, remembered per browser,
   keyboard accessible (`aria-expanded`), mobile friendly. Selection
   bars still appear when items are ticked.
7. **Share cards:** every share has Edit, Edit permissions and Delete.
   Delete removes share configuration only, never folder/files.

Credit: concept, idea, product vision, founder and project management —
Rasel Mahmud. Developers: Ashi and Arizrah, on Rasel's team.
Copyright contact: KirraSyncAU@gmail.com.
