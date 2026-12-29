# Kirra menu & navigation standard (SOP)

Standard for every Kirra app, directed by Rasel Mahmud on 30 Dec 2026 from
the KirraWatch and KirraBackup & Sync Integrations screens, which are the
reference examples.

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

KirraNAS portal implements this standard: header with subtitle, clock,
profile, Logout and Theme; top tabs Overview / Dashboard / Files /
Storage / Apps / Integrations / ⭐ Agent Actions / Help ? / Settings with
Expand all / Collapse all; left submenu per section with starred main
settings first; the grouped icon menu and floating dock remain; the
bottom task bar is the job bar. KirraWatch and KirraBackup & Sync are
the reference examples other Kirra apps follow.

Credit: concept, idea, product vision, founder and project management —
Rasel Mahmud. Developers: Ashi and Arizrah, on Rasel's team.
Copyright contact: KirraSyncAU@gmail.com.

## Hybrid in KirraNAS (Rasel approved, 30 Dec 2026)

KirraNAS keeps its left icon rail, bottom taskbar and window system —
that is the NAS desktop identity and multitasking. Inside each app
window opened from the side panel, the app uses the whole Kirra
structure above: header, top main-menu tabs, left submenu with starred
main settings first, content, floating Menu/Action/Top dock, bottom
job bar. The Backup window uses the whole KirraBackup & Sync structure
(Overview / Backup / Sync / Cloud & Shares / KirraNAS Servers /
Integrations / ⭐ Agent Actions / Help ? / Settings). The portal is
not converted to a single tab app, so windows are never lost. Home/
dashboard keeps the desktop with overview widgets and Action Needed.
Mobile: the rail collapses to a menu, app tabs scroll sideways, and
the submenu becomes a horizontal scrollable row — never a full-screen
panel. Rasel: "this way user will feel familiar and home when using
other Kirra app."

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
   maximised/docked beside the left icon rail and submenu column,
   filling the available width and height above the bottom task bar.
   Never a small floating window over the dashboard on open. This
   applies to System Tools and every app/module opened from the side
   rail, submenu, or top tabs.
2. **Floating is the user's explicit choice only** — the restore
   button (▢) un-maximises to a draggable floating window; maximise
   returns it to the full right column; minimise goes to the task
   bar and its tab restores it. Dialogs/confirmations may float.
3. The in-window hybrid structure is unchanged inside the full
   column: header, top tabs, left submenu with starred main settings
   first, content, floating Menu/Action/Top dock, bottom job bar.
4. Mobile: the app opens as a full-width panel above the task bar;
   minimise/maximise behave the same.
