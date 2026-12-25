# PikiStudio render engine (v0.6.0)

Python + FFmpeg background rendering for the PikiStudio editor.
**Concept and creation: Arib Mahmud.** MIT licence.

The editor stays HTML. The engine renders a `.pikistudio.json` project
with FFmpeg: preflight warnings (nothing silently dropped), estimate,
progress/ETA, cancel, result saved to a chosen folder. No engine =
browser export, unchanged.

## Ways to run it

1. **KirraNAS built-in (default, zero setup)** — KirraNAS ships
   `pikirender.py` in `apps/pikistudio/` and FFmpeg in its installer.
   Open PikiStudio on KirraNAS → Export → **KirraNAS engine**.
2. **Native systemd service** — `sudo bash install-native.sh`
   (loopback `127.0.0.1:8771`, token in `/etc/pikistudio-render.env`).
   The script prints the `pikistudio_render` block for KirraNAS
   `config.json` (`"mode": "native"`).
3. **Docker** — `PIKI_RENDER_TOKEN=... docker compose -f
   render-engine/docker-compose.yml up -d --build`, then
   `"mode": "docker"` in KirraNAS `config.json`. Loopback only;
   KirraNAS proxies with the token + signed-in owner.
4. **Desktop CLI** — no service:
   `python3 pikirender.py render project.pikistudio.json --media-dir ~/Videos --output ~/Videos/out.mp4`
   (`--height 1080 --fps 30 --format mp4 --bitrate 12 --yes`).
   `python3 pikirender.py health` prints engine/FFmpeg/font status.

## Honest limits (preflight says these before you confirm)

- Built-in synth music/SFX and browser TTS are silent in engine
  renders (they are synthesised live in the browser).
- Procedural scenes/green-screens are approximated; emoji/shape
  stickers may render as glyphs; some animations/effects/transitions
  are approximated as fade/static. Every one is listed in preflight.
- Speed ramps render at average speed; reverse is capped at 120s of
  source. Engine cap: 200 clips, 2 hours, 2160p, 8 GB staged media.
- Media: NAS files are referenced in place (permissions checked);
  device files upload into the job's private staging. The server
  never fetches URLs. Jobs are private to their owner (admins aside).
