# PikiStudio parity & roadmap checklist

Status key: ✅ included (v0.6.0 unless noted) · 🔜 deferred (planned) · ⛔ out of scope

## First run & install
- ✅ Runs in browser on phone and computer, no account, no install required
- ✅ Installable PWA (manifest + service worker + icon)
- ✅ Fully offline first load (v0.4.0: Tailwind 3.4.17, Lucide 0.460.0 and
  the Inter variable font vendored in `vendor/` with licences in
  `LICENSES/`; zero external requests on load; service worker precaches
  the app shell + vendored assets, old caches cleaned up on activate)
- ✅ Live web app readiness (v0.4.0: relative paths everywhere, relative
  manifest `start_url`/`scope`, `.nojekyll`; expected GitHub Pages URL
  https://kirrasyncau.github.io/PikiStudio/ — enabling Pages is a
  one-time repo Settings → Pages step, see README, because the push
  connector cannot change Pages settings)

## Projects
- ✅ New Project from home page
- ✅ Existing Projects library (browser-local storage)
- ✅ Durable project + media saving in IndexedDB (v0.2.0: autosave of
  project state and imported media blobs, restore on reload, survives
  localStorage clears, visible save-status/quota errors, localStorage
  projects migrate in)
- 🔜 Project export/import as a single file for backup and moving devices

## Editing core
- ✅ Multi-track timeline: overlay/green screen, text, video, audio
- ✅ Drag, trim, split, duplicate, snap, timeline zoom
- ✅ Import video, image and audio; media never leaves the device
- ✅ Filters, colour grading, effects, transitions
- ✅ Chroma key (green-screen removal) + built-in animated overlays
- ✅ Text overlays / captions, Ken Burns keyframe zoom
- ✅ Built-in royalty-free music loops and sound effects
- ✅ Undo/redo history verified end-to-end (v0.4.0: add/delete/move/trim/
  split/text/caption/template/speed/freeze/reverse/beat markers, plus
  keyboard shortcuts Ctrl/Cmd+Z, Ctrl/Cmd+Shift+Z / Ctrl+Y, Space, S, F,
  R, Delete, arrows/Home/End, documented in the in-app help)
- ✅ Imported-media audio routed into the export mix (v0.4.0: uploaded
  audio, voiceovers and uploaded-video audio via Web Audio into preview
  + export, honouring timing/volume/mute/speed/noise reduction;
  cross-origin URL imports without CORS play in preview only — stated
  in the README)
- ✅ Auto-captions / speech-to-text (v0.3.0: caption track with
  add/edit/delete cues, style size/colour/position/background, timeline
  lane, burned into preview + export, SRT + WebVTT import/export, manual
  captions everywhere; voice captions via browser SpeechRecognition where
  supported — Chrome/Edge best, may use the vendor's online service, not
  guaranteed offline, iOS Safari limited, honest unsupported message)
- ✅ Templates and sticker/overlay packs (v0.3.0: aspect presets incl.
  9:16/1:1/16:9 with preview-only safe-zone guides, editable
  intro/outro/title cards, one-tap looks for selected/all video clips,
  built-in drawn shape/badge stickers with editable position/scale/colour)
- ✅ Speed control + ramp, freeze frames, reverse (v0.4.0: per-clip
  start-to-end speed for video and imported audio, timeline length fixed,
  pitch shifts like tape; freeze inserts a 3s still at the playhead;
  reverse is frame-seeked, smoothest on short clips)
- ✅ Voiceover recording (v0.4.0: getUserMedia + MediaRecorder to audio
  clip at the playhead, saved in IndexedDB, mixed into exports, honest
  permission/unsupported messages)
- ✅ Beat detection + noise reduction (v0.4.0: simple local energy-onset
  beat markers on the ruler; per-clip noise reduction = 120 Hz high-pass
  + dynamics gate-style compressor in preview and export)
- 🔜 Background removal beyond chroma key — deferred honestly: quality
  in-browser matting needs a large ML model download, which conflicts
  with the zero-external-requests offline design; chroma key stays the
  built-in tool until a small local model is practical. Planned home
  for this is the optional Python render engine (v0.8 below), where the
  model lives on the NAS/desktop, not in the editor download

## Export & sharing
- ✅ WebM export (up to 8K UHD settings), PNG snapshot
- ✅ Platform share presets / native share sheet, no stored login tokens
- ✅ MP4 (H.264) export (v0.2.0: native browser encoder; honest WebM
  fallback with visible note where MP4 encoding is unsupported — file is
  never a renamed WebM; audio AAC or Opus depending on browser)
- ✅ Export progress bar with cancel (v0.2.0)
- ✅ Live export estimates (v0.5.2): dialog panel with project length,
  output dims/fps/format (honest MP4→WebM fallback), frame count,
  estimated render time (about realtime, range adjusted by
  resolution/fps/effects/clip load + a per-device factor learned from
  past exports in localStorage) and file size ((bitrate + ~192 kbps
  audio) × length; PNG rough from dimensions), updating on any
  setting/destination/ratio change; elapsed + time-left during
  export; actual time/size vs estimate afterwards (Device, share
  presets and KirraNAS)

## KirraNAS integration (v0.5.0)
- ✅ Built-in KirraNAS app: App Store card + Installed Apps, zero-setup
  (no Docker/native install), served by KirraNAS at
  `/apps/pikistudio/` behind the KirraNAS login; gate page
  `/gate/pikistudio` offers Continue with KirraNAS, direct access
  redirects to the KirraNAS login and back; identity (username/role)
  shown in the editor, no separate PikiStudio account
- ✅ NAS media picker: browse home/pools/mounts/shares via KirraNAS
  file APIs (permission-respecting: own home only for normal users,
  share read/write rules honoured), import video/image/audio with
  progress into the timeline + IndexedDB project
- ✅ Save project (`.pikistudio.json`) and export video/PNG to a
  chosen NAS folder via picker, upload progress + exact saved path
  shown; failures say so and keep the Device export path available
- ✅ Standalone (Pages/local/offline) hides NAS controls, makes zero
  NAS requests, offline precache unchanged (service worker v5 never
  caches `/api/` calls)

## Python render engine (hybrid architecture — v0.6.0 shipped)

Decision (25 Dec 2026): PikiStudio will **not** be rewritten in Python.
The editor stays HTML/JavaScript; an **optional Python render engine**
(`pikirender.py`, stdlib + FFmpeg) sits behind it for KirraNAS and
desktop. v0.6.0 shipped the engine MVP below; v0.7/v0.8 remain planned.

### Why the editor stays HTML
- One app on phone and computer: any browser, installable PWA, fully
  offline, zero setup, no app store, no installer, no account.
- Python on phones means packaging, signing and store rules per
  platform, and would throw away a working editor (timeline, captions,
  templates, MP4 export, autosave, KirraNAS integration).
- Local-first promise: media never leaves the device in standalone use.

### Why a Python engine behind it
- FFmpeg rendering on the NAS/desktop: background jobs, true 4K,
  exact codecs/containers, hardware acceleration where available —
  the phone edits, the NAS renders.
- Batch export and proxy generation for large files, which browsers
  handle poorly.
- A home for the honestly deferred AI features (below): models run
  locally on the user's own hardware, not in the editor download and
  not in a cloud.
- Fits KirraNAS direction: installable **native or Docker** where the
  app is capable, behind the KirraNAS login, permissions respected.

### Fallback rule (non-negotiable)
- No engine = today's browser export, unchanged. Standalone, GitHub
  Pages and offline use are unaffected; the editor only offers engine
  rendering when it detects an engine it is authorised to use.
- Engine failure mid-job falls back to a clear error + the browser
  export path; a project is never lost because an engine is absent.

### Planned phases
- ✅ **v0.6.0 — Engine MVP**: small Python service (native systemd or
  Docker on KirraNAS; optional desktop run) exposing a render-job API
  behind KirraNAS login/permissions. Editor sends the project JSON
  (`.pikistudio.json`) + media references; engine renders with FFmpeg,
  reports progress/stage/ETA back into the editor's export window,
  supports cancel, and saves the result to a chosen NAS folder with
  the exact path shown. Media stays on the user's NAS/device.
  *Verified when:* a demo project rendered by the engine matches the
  browser export (ffprobe codec/resolution/duration, captions/text
  visible in extracted frames, audio non-silent), progress + cancel
  work in the editor, an unauthorised user cannot submit or read jobs,
  and removing the engine leaves browser export working.
- 🔜 **v0.7 — Proxies + batch**: automatic low-res proxies for smooth
  editing of 4K/large clips (originals untouched, render uses
  originals), batch export queue (multiple projects/presets, per-job
  progress, retry), render presets with exact codec/bitrate control.
  *Verified when:* a 4K clip edits via proxy and exports from the
  original, a 3-job batch completes with one deliberate failure
  reported without blocking the others, and queue state survives an
  engine restart.
- 🔜 **v0.8 — Local AI features**: on-device/NAS auto-captions
  (offline speech-to-text, replacing reliance on browser vendor
  services), background removal beyond chroma key, and scene/shot
  detection for auto-splitting — the deferred items above. Models are
  optional downloads with size + licence shown before install; nothing
  is sent to a cloud.
  *Verified when:* captions generate offline from a sample clip with
  editable cues, background removal passes a visual check on sample
  footage, and the editor still works fully with no models installed.

### Open questions / risks (honest)
- Hardware acceleration varies wildly (Intel/AMD/NVIDIA/ARM/none);
  the engine must detect, fall back to CPU, and say which it used —
  render speed promises are per-machine, never blanket.
- 32-bit KirraNAS: FFmpeg exists, but AI models and 4K rendering may
  be impractical; engine features must degrade honestly by capability,
  not fail silently.
- Model sizes and licences: caption/matting models range from tens of
  MB to GBs with differing licences; each needs a licence check and a
  clear opt-in download, keeping the base install small.
- Project-format contract: the editor's project JSON becomes an API —
  it needs versioning so older editors/engines fail with a clear
  message instead of a wrong render.
- Security surface: a render service runs FFmpeg on user media; it
  must run least-privilege, respect KirraNAS share permissions, and
  never expose jobs or media to other users.

## Accounts, cloud, monetisation
- ⛔ Accounts / cloud storage — local-first by design (KirraNAS mode
  uses your existing KirraNAS login and your own NAS storage)
- ⛔ Subscriptions, watermarks, ads — free and open source

## Verification notes (v0.4.0)
- Fresh-profile headless Chromium with external requests blocked by
  request interception (any non-localhost request aborted and counted):
  app renders styled with vendored Tailwind, Lucide icons render as SVG,
  Inter font loads from the local bundle, zero external requests
  attempted. Service worker precache verified, then offline reload
  (network set offline) renders the editor from cache.
- Undo/redo sequence exercised across add/delete/move/trim/split/text/
  caption/template/speed/freeze/reverse/beat-marker operations, plus
  keyboard shortcuts (undo/redo incl. Shift redo, Space, S, Delete,
  arrow nudge). Speed ramp, freeze and reverse applied and confirmed
  persisted in IndexedDB after reload.
- Voiceover recorded with Chromium's fake media device and landed as an
  audio clip on the timeline; unsupported/denied paths show honest
  messages.
- Export with an imported audio tone: MP4 (H.264) with an audio stream
  that ffprobe/volumedetect shows as non-silent, proving imported audio
  is in the export mix. Captions/templates regression from v0.3.0
  re-checked. Zero app console/page errors.
- Not yet verified: real phone (Android/iOS Safari) offline/PWA install,
  real microphone voiceover quality, GitHub Pages live URL (needs the
  one-time Settings → Pages enable step in the README).

## Verification notes (v0.3.0)
- Fresh-profile headless Chromium, served locally (CDN requests stubbed
  empty in the harness, as this sandbox cannot reach the CDNs): created a
  project, added a scene, added/edited/deleted caption cues (text, timing,
  size/colour style), confirmed captions + style in IndexedDB, reloaded
  and reopened with captions restored, exported SRT, deleted a cue,
  re-imported the SRT (cue count/text/timing preserved), exported WebVTT
  and parsed it back, applied 9:16 + safe-zone guides, inserted a title
  card, applied a look to all video clips, added a shape sticker, and
  exported 480p MP4 — ffprobe: H.264, 270x480, ~8s; an extracted frame
  shows the title card, star sticker and the edited caption burned in.
  Intro (shifts scene to 2s) / outro (at 8s) and 1:1 / 16:9 presets also
  checked. Zero app console/page errors (this also caught and fixed the
  service worker returning index.html for cross-origin CDN scripts).
- Speech recognition itself cannot be fully tested headless (no
  microphone/vendor service): start/stop/result handling is stub-tested
  (a fake recogniser's final result became a timed cue) and the
  unsupported-browser message path is checked with manual captions still
  working; real voice captioning needs Chrome/Edge on a real device.
- Not yet verified: real phone (Android/iOS Safari) captions/templates/
  export, real microphone voice captions.

## Verification notes (v0.2.0)
- Fresh-profile headless Chromium test: created project, imported an MP4
  clip, confirmed project + media blob in IndexedDB, reloaded, cleared
  localStorage, reloaded again, reopened the project with media restored,
  added a text clip, exported 480p MP4 and verified with ffprobe
  (H.264 video in an MP4 container). MP4-unsupported fallback selection
  unit-checked by stubbing encoder support (returns WebM/.webm).
- Not yet verified: real phone (Android/iOS Safari) export and restore,
  4K/8K MP4 encode performance, imported-media audio mixed into export
  (synth music/SFX are included; uploaded audio tracks are not yet routed
  into the export mix).

## Verification notes (v0.1.0 import)
- Imported from Arib's original PikiSpace/PikiCut source, cleaned of
  injected third-party canvas scripts and rebranded to PikiStudio.
- Local serve + title/branding + JS syntax checks done at import time;
  full click-through editing/export test on phone and desktop still to do.
