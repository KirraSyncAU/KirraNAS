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
6. **Bottom job/shell bar** — long work (backup, install, shell) shows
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
