# PikiStudio (built into KirraNAS)

Free open-source video editor. **Concept and creation: Arib Mahmud.**
MIT licence — see LICENSE and COPYRIGHT.md in this folder; vendored
dependencies keep their own licences (LICENSES/, vendor/README.md).

This copy is the PikiStudio v0.6.0 web app, served by KirraNAS at
`/apps/pikistudio/` behind the KirraNAS login. Source project:
https://github.com/KirraSyncAU/PikiStudio — update this folder from
that repo on each PikiStudio release (keep index.html, sw.js,
manifest.json, icon.svg, assets/*.svg, vendor/, pikirender.py,
fonts/, render-engine/ and docs/ — user guide + screenshots, linked
from the editor's About — in sync; PNG binaries stay out, the
snapshot push is UTF-8 only).

## Python render engine (v0.6.0)

`pikirender.py` (stdlib + FFmpeg) renders projects on the NAS:
Export → **KirraNAS engine**, preflight warnings + estimate to
confirm, progress/ETA/cancel, result saved to a chosen folder.
Built-in by default — FFmpeg ships with the KirraNAS installer, zero
setup, works in NAS-only mode. Jobs are private (owner/admin only),
persisted under `data/render/` in this folder (never served over
HTTP), media paths are checked with `pikistudio_allowed`, device
media uploads into the job's private staging, and remote URLs are
never fetched by the server.

Optional native systemd / Docker service instead of built-in: see
`render-engine/README.md`, then set in KirraNAS `config.json`:
`"pikistudio_render": {"mode": "native"|"docker", "url":
"http://127.0.0.1:8771", "token": "..."}` (`"mode": "off"` disables
the engine; browser export always stays available).
