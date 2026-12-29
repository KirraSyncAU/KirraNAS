# KirraNAS File Browser — parity checklist

Audit and implementation pass, 30 Dec 2026 (Rasel's direction: show/hide
hidden files plus the full standard file-browser feature set).
Reference products were used as a feature checklist only; no reference
name, code or branding is used in the interface or this product.

Credit: founder, concept, idea and project management — Rasel Mahmud.
Developers: Ashi + Arizrah. Copyright contact: KirraSyncAU@gmail.com only.

Status key: **Included** = in the File Manager now. **Deferred** = wanted,
not in this pass, with the reason. **Out of scope** = not planned here.

## Included (36)

### Already present before this pass, retained (16)

| # | Feature | Notes |
|---|---------|-------|
| 1 | Browse pools / mounts / homes | `/srv`, `/mnt`, `/home` roots only, server-enforced |
| 2 | Photo/video thumbnails | Cached, lazy-loaded, play badge on video |
| 3 | List view | Beside thumbnail view |
| 4 | Thumbnail sizes S / M / L | Remembered per browser |
| 5 | Upload files and whole folders, with progress | Per-file progress window, error log, refresh |
| 6 | Drag-and-drop upload | Files or folders, structure kept |
| 7 | Download a file | From ⋯ menu and bottom bar |
| 8 | Open / preview, photo viewer, office editor, print | Existing KirraPhotos / KirraOffice / print paths kept |
| 9 | Tick-box selection, ⋯ menu, right-click menu, bottom action bar | Same selection model everywhere |
| 10 | Rename | Inline, in place |
| 11 | Delete with in-app confirmation | Permanent; see Deferred for trash |
| 12 | New folder | In the current folder |
| 13 | Compress to ZIP / TAR.GZ | Never overwrites, originals untouched |
| 14 | Extract ZIP / TAR / TAR.GZ / TGZ | Zip-slip and link entries refused, no overwrite |
| 15 | Breadcrumb navigation | Click any path segment |
| 16 | Up one folder | Toolbar button |

### Added in this pass (20)

| # | Feature | Notes |
|---|---------|-------|
| 17 | Show / hide hidden files | Toggle remembered per browser; server excludes dot-files by default and only returns them when asked |
| 18 | Sort by name / size / date / type, ascending or descending | Remembered per browser; folders stay first; server sorts |
| 19 | In-folder search / filter | Server filters the current folder by name; clear button; not recursive (see Deferred) |
| 20 | Copy | Tick or ⋯ → Copy, then Paste in any folder |
| 21 | Cut / move | Tick or ⋯ → Cut, then Paste; moving a folder into itself is refused |
| 22 | Paste with clipboard status | Toolbar shows what is on the clipboard; Paste disabled when empty |
| 23 | Duplicate | "name copy", "name copy 2", … beside the original, never overwriting |
| 24 | New text file | Named in a dialog, created empty, never overwriting; opens in the editor |
| 25 | Properties / details | Type, size (folder totals + item counts), path, created / modified / accessed times |
| 26 | Permissions view | Owner, group, mode (e.g. `rwxr-x---`, `750`) and read/write/execute per owner/group/other; view only (see Deferred) |
| 27 | Share link (single file) | Expiring (1 hour / 24 hours / 7 days), revocable, token stored hashed, download-only, audited; folders cannot be shared this way |
| 28 | Back | In-window history, not the browser's |
| 29 | Forward | After Back |
| 30 | Refresh | Reloads the current folder keeping view, sort, search and hidden setting |
| 31 | Select all | Everything currently shown (respects search + hidden setting) |
| 32 | Invert selection | Shown items flip selected/unselected |
| 33 | Keyboard shortcuts | Ctrl/Cmd+A select all, C copy, X cut, V paste, D duplicate, F search, H hidden files, N new folder, Shift+N new text file, F2 rename, Delete, Alt+←/→ back/forward, Alt+↑ up, F5 refresh, Esc clear selection |
| 34 | No overwrite without confirmation | Copy/move/rename/new-file conflicts are reported first; replacing needs an explicit in-app confirmation, then the server re-checks |
| 35 | Path guards + audit | Every action re-checks the `/srv` `/mnt` `/home` roots, rejects `..`/absolute/slash names, refuses to delete/move/rename a root itself, skips symlinks when copying, and audits copy/move/duplicate/delete/rename/create/share/revoke |
| 36 | Empty-folder actions | An empty (or fully filtered) folder offers New folder / New text file instead of a dead end |

## Deferred (10)

| # | Feature | Reason |
|---|---------|--------|
| 37 | Change permissions (chmod) / ACL editing in Properties | View only in this pass; share ACLs already have their own manager, and chmod needs an owner/admin policy decision first |
| 38 | Recursive / whole-NAS search | In-folder filter only; whole-NAS search needs an index so it stays fast on large pools |
| 39 | Share link for a folder (zip-on-download) | Single-file links only for safety; folder sharing belongs with shares/KirraCloud |
| 40 | Trash / recycle bin with restore | Delete is permanent after confirmation today; trash needs a per-pool store and retention policy |
| 41 | Version history | Needs snapshot/backup integration, not a file-browser-only feature |
| 42 | Favourites / pinned folders and tags | Wanted; needs per-user stored state design |
| 43 | Dual-pane view | Single window with clipboard covers copy/move; dual-pane is a layout project of its own |
| 44 | 7z / RAR extraction | Not in the Python standard library; ZIP/TAR family covered, message explains the workaround |
| 45 | Create symlink / shortcut | Deliberately not offered: links can point outside the file roots |
| 46 | Checksum (SHA-256) tool in Properties | Easy add later; left out to keep this pass to the directed set |

## Out of scope (2)

| # | Feature | Reason |
|---|---------|--------|
| 47 | Reference/competitor branding or naming in the UI | Reference products are a checklist only, per Rasel's standing rule |
| 48 | Editing binary/office formats inside the file browser itself | Office documents open in KirraOffice, photos in KirraPhotos; the browser stays a browser |

## Counts

- Included: **36** (16 retained + 20 added this pass)
- Deferred: **10**
- Out of scope: **2**
- Total audited: **48**
