# PikiStudio User Guide

**PikiStudio** is a free, open-source video editor that runs in your
browser on phone and computer. No subscriptions, no watermarks, no
account — your media stays on your device (or on your own KirraNAS).

**Concept and creation: Arib Mahmud.** PikiStudio began as Arib's
PikiSpace / PikiCut project and is developed as a
[KirraSyncAU](https://github.com/KirraSyncAU) project. Licence: MIT.

> Screenshots in this guide are the real current app (v0.6.0) captured
> in a desktop/phone-width browser using the built-in demo project and
> sample file names only — no personal media. The KirraNAS picker
> screenshot uses a sample listing with a `demo` user so no real NAS,
> address or files are shown.

## Contents

- [Getting started](#getting-started)
- [Install as an app (PWA)](#install-as-an-app-pwa)
- [Projects: new, open, save, restore](#projects-new-open-save-restore)
- [Import media](#import-media)
- [Timeline editing](#timeline-editing)
- [Captions and auto-captions](#captions-and-auto-captions)
- [Templates, stickers, aspect presets, safe zones](#templates-stickers-aspect-presets-safe-zones)
- [Export MP4 / WebM / PNG](#export-mp4--webm--png)
- [Offline use](#offline-use)
- [Using PikiStudio on KirraNAS](#using-pikistudio-on-kirranas)
- [Privacy: local-first](#privacy-local-first)
- [Limits — read this honestly](#limits--read-this-honestly)
- [Troubleshooting / FAQ](#troubleshooting--faq)
- [Keyboard shortcuts](#keyboard-shortcuts)

---

## Getting started

You need a modern browser: Chrome, Edge, Safari or Firefox on Windows,
macOS, Linux, ChromeOS, Android or iOS. Nothing to install to try it.

**Ways to open PikiStudio**

1. **Live web app:** <https://kirrasyncau.github.io/PikiStudio/>
   > ⚠️ **Status at v0.6.0: GitHub Pages is not enabled yet**, so that
   > link may not load until a maintainer does the one-time step below.
   > Until then use KirraNAS (below), a local copy, or the standalone
   > download from inside the app.
   >
   > **Maintainer — enable it once:** in the GitHub repository go to
   > **Settings → Pages → Build and deployment → Source: Deploy from a
   > branch → Branch: `main`, folder: `/ (root)` → Save**. GitHub then
   > publishes the link above within a minute or two. (`.nojekyll` is
   > included so files are served exactly as committed, and all asset
   > paths are relative.)
2. **On KirraNAS:** open your NAS portal and choose
   **Installed Apps → PikiStudio** (see
   [Using PikiStudio on KirraNAS](#using-pikistudio-on-kirranas)).
3. **Local copy / self-host:** download or clone this repository and
   either open `index.html`, or serve the folder:
   ```bash
   python3 -m http.server 8080
   # then open http://localhost:8080
   ```
   The same folder works on any static host.
4. **Standalone file:** inside the app, **Download App** (home page)
   can save a single self-contained `pikistudio.html` you can
   double-click on a computer.

### Home page

![PikiStudio home page on desktop: New Project, Try Demo, start-ratio pills and Existing Projects](screenshots/home-desktop.svg)

*Home / library (desktop). Pick a start ratio, tap **New Project** —
or **Try Demo** to explore with a ready-made sample project. Your
saved projects appear under **Existing Projects**.*

![PikiStudio home page at phone width](screenshots/home-phone.svg)

*The same home page at phone width. Everything is touch-sized;
**New Project** and **Try Demo** stack vertically.*

1. Choose a **start ratio** if you know where the video is going
   (16:9 YouTube, 9:16 Reels/TikTok, 1:1 Square, 4:5 Social,
   3:4 Portrait). You can change it later in the editor top bar.
2. Tap **New Project** — or **Try Demo** for a sample timeline with
   scenes, text, music and a chroma overlay already in place.
3. Your earlier work is under **Existing Projects**; tap a card to
   reopen it.

## Install as an app (PWA)

Serve/host PikiStudio over HTTP(S) (live link, KirraNAS, or a local
server), open it in your browser, then:

- **Windows / macOS / ChromeOS (Chrome/Edge):** click the **Install**
  icon in the address bar, or menu → **Install PikiStudio**.
- **Android (Chrome):** tap `⋮` → **Install app / Add to Home screen**.
- **iPhone / iPad (Safari):** tap **Share** → **Add to Home Screen**.

It then opens full-screen like a normal app and works offline (below).
On KirraNAS you can also add the KirraNAS portal itself to your home
screen and open PikiStudio from Installed Apps.

## Projects: new, open, save, restore

- **New:** home page → **New Project**. Name it in the top bar
  (tap the project name).
- **Open existing:** home page → **Existing Projects** card, or the
  folder-open button in the editor top bar to open a saved
  `.json` / `.pikistudio` project file.
- **Autosave:** projects **and imported media** autosave on the device
  in IndexedDB. The top bar shows the save status (e.g. “Saved on this
  device ✓”); if storage fails (for example a full disk) it says so
  instead of pretending. Work survives reloads and cache/localStorage
  clears.
- **Save a project file:** **Save** in the top bar downloads a project
  `.json` — handy for backup or moving to another device. On KirraNAS
  you can also **Save project to NAS** (`.pikistudio.json` in a folder
  you pick).
- **Restore:** just reopen the project from Existing Projects; media
  comes back with it. Deleting a project from the library asks for
  confirmation first.

> Autosave is per browser/device. Clearing site data / IndexedDB, or
> using a private/incognito window, can remove local projects — keep a
> project file or a NAS copy of anything important.

## Import media

![PikiStudio editor on desktop with the demo project: media library, preview, inspector and multi-track timeline](screenshots/editor-desktop.svg)

*The editor (desktop, demo project). Left: tool rail + Media Library.
Centre: preview. Right: inspector for the selected clip. Bottom:
multi-track timeline (Overlay, Text, Video, Audio, Captions).*

In the **Media** tab:

- **Choose Files** or drag & drop video, photo or audio files onto the
  editor. Common formats are accepted (MP4, WebM, MOV, MKV, PNG, JPG,
  GIF, WebP, MP3, WAV, OGG, M4A and more — what plays depends on your
  browser's codecs).
- **Import from URL:** paste a direct media link and tap **Add**, or
  press **Ctrl/Cmd+V** to paste a copied image. Note: media imported
  from a cross-origin URL without CORS plays in preview but cannot be
  captured into the export mix — download the file and import it
  instead if that happens.
- **Built-in scenes:** free procedural scenes (e.g. Sunset Drive,
  Neon Grid) — tap **+ Add**.
- **Audio tab:** built-in royalty-free music loops and sound effects,
  generated locally; safe for commercial use.
- **On KirraNAS:** **Import from NAS** browses your home folder,
  pools and shares (see KirraNAS section).

Imported files are copied into the project on your device — originals
are never modified or uploaded.

![PikiStudio editor at phone width with the demo timeline](screenshots/editor-phone.svg)

*Editor at phone width: same tools and timeline; the inspector opens
with the sliders button in the top bar.*

## Timeline editing

Tracks, top to bottom: **Overlay** (green-screen/chroma), **Text**,
**Video**, **Audio**, **Captions**. The yellow line is the playhead;
press **Space** or the play button to preview.

- **Select** a clip to edit it in the inspector (right panel; on phone,
  the sliders button).
- **Move:** drag a clip along its track. **Snap** (toolbar) makes
  clips snap to neighbours and the playhead.
- **Trim:** drag a clip's left/right edge handles.
- **Split:** put the playhead where you want the cut, select the clip,
  tap **Split** (or press **S**).
- **Duplicate / Delete:** toolbar **Dup** / **Delete** (or Delete key).
- **Zoom:** the slider at the right of the timeline toolbar.
- **Transform:** inspector sliders for scale, position, rotation,
  opacity, flip; drag the dashed box on the preview to move/resize/
  rotate directly.
- **Filters & colour:** **Effects** tab — one-tap looks (Vivid,
  Cinematic, B&W Noir, Vintage…) plus grading controls in the
  inspector.
- **Transitions:** **Trans.** tab — cross dissolve, slide push, wipe
  and more between clips; **Appear** controls how a clip enters/leaves
  (fade, slide, zoom, dip to black…).
- **Chroma key (green screen):** **Chroma** tab — remove a green (or
  chosen colour) background in real time, plus built-in animated
  green-screen overlays. Put the subject on the Overlay track over
  your background clip.
- **Text:** **Text** tab or toolbar **+ Text** — editable overlays with
  font size, colour and position; drag them on the preview.
- **Audio:** music/SFX from the **Audio** tab, imported audio tracks,
  and the sound inside imported videos all mix into preview and
  export, honouring clip timing, volume, mute and speed. Per-clip
  **noise reduction** (high-pass + gate-style compressor) and
  **beat detection** markers on the ruler help cut on the beat.
- **Voiceover:** toolbar **Voiceover** (or press **R**) records from
  your microphone as an audio clip at the playhead, saved on-device
  and mixed into exports. The browser will ask for microphone
  permission; if it is denied or unsupported, the app says so.
- **Speed:** inspector **Speed start / Speed end (ramp)** per video or
  imported-audio clip. The timeline slot stays the same length, so
  speed changes how much source plays inside it — and pitch shifts
  like tape.
- **Freeze frame:** toolbar **Freeze** (or **F**) inserts a 3-second
  still of the current frame at the playhead.
- **Reverse:** inspector **Reverse clip** plays the clip backwards
  (frame-seeked; smoothest on short clips).
- **Undo/redo:** top-bar arrows or **Ctrl/Cmd+Z** /
  **Ctrl/Cmd+Shift+Z** (or Ctrl+Y). Covers add, delete, move, trim,
  split, text, captions, templates, speed, freeze, reverse and beat
  markers.
- **Ken Burns / animation:** **Animate** tab for keyframe zoom/pan and
  motion paths.

Full shortcut list: [Keyboard shortcuts](#keyboard-shortcuts) and the
keyboard button in the editor top bar.

## Captions and auto-captions

![Captions tab: voice auto-captions, manual caption entry and caption style](screenshots/captions-desktop.svg)

*Captions tab (desktop). Voice captions, manual cues and styling;
captions appear on the preview, on their own timeline lane, and are
burned into exports.*

Open the **Captions** tab:

- **Add manually:** type the caption text, set **Start (s)** and
  **End (s)**, tap **+ Add caption cue**. Edit or delete cues in the
  list; cues show on the Captions timeline lane.
- **Style:** size, colour, position and background — applied in
  preview and export.
- **Voice auto-captions:** choose a language and tap
  **Start voice captions**, then play your video / speak. Captions are
  timed from the playhead.
  > This uses your **browser's speech recognition**. It works best in
  > Chrome/Edge, **may use the browser vendor's online service, is not
  > guaranteed offline, and iOS Safari support is limited**. Where it
  > is unsupported the app says so plainly — manual captions and
  > SRT/WebVTT always work. Always proof-read auto-captions.
- **SRT / WebVTT:** import an existing `.srt` or `.vtt` subtitle file,
  or export your caption track as SRT/WebVTT to use elsewhere (for
  example uploading subtitles to YouTube instead of burning them in).

## Templates, stickers, aspect presets, safe zones

![Templates tab: aspect presets, safe-zone toggle and intro/outro/title cards](screenshots/templates-desktop.svg)

*Templates tab (desktop): aspect presets, safe-zone guides and
editable intro/outro/title cards; one-tap looks are below.*

Open the **Templates** tab:

- **Aspect presets:** 16:9, 9:16, 1:1, 4:5, 3:4, 21:9 — also in the
  editor top bar. Changing ratio reframes the canvas; check text and
  stickers still sit well.
- **Safe-zone guides:** toggle dashed guides on the preview so titles
  and captions stay clear of platform UI (buttons, captions bars).
  Guides are **preview-only — never burned into exports**.
- **Intro / outro / title cards:** enter title/subtitle, duration and
  colours, then **+ Intro**, **+ Title at playhead** or **+ Outro**.
  Intro shifts existing clips and captions later. Select the card
  afterwards to edit it in the inspector.
- **One-tap looks:** apply a colour look to the selected clip or all
  video clips.
- **Stickers:** **Stickers** tab — built-in drawn shapes/badges (star,
  heart, arrow, bolt, check, burst, badge, speech bubble) with
  editable position, scale and colour, rendered in preview and export.

## Export MP4 / WebM / PNG

![Export dialog: destination presets, resolution, frame rate, format and bitrate](screenshots/export-desktop.svg)

*Export dialog (desktop). Destination presets, resolution up to 8K,
frame rate, MP4/WebM/PNG format and target bitrate — no watermark,
no fee.*

Tap **Export** in the top bar:

1. **Destination:** **Device** saves the file. **YouTube, Shorts,
   TikTok, Instagram, Facebook, X / Post** presets set a
   platform-friendly ratio/resolution/frame rate, export, copy your
   caption text and open the platform's official upload page (or the
   device share sheet for **Any App**). No login tokens are stored —
   you sign in on the platform's own page. On KirraNAS a **KirraNAS**
   destination also appears (below).
2. **Resolution:** 480p, 720p, 1080p (default), 1440p, 2160p 4K,
   4320p 8K UHD. Higher is slower and heavier — 4K/8K depends on your
   device's GPU/RAM.
3. **Frame rate:** 24 / 30 / 60 fps.
4. **Format:**
   - **MP4 (.mp4 H.264)** — recommended; plays on phones, TVs and
     upload platforms. Uses your browser's native encoder (current
     Chrome, Edge and Safari). Audio inside the MP4 is AAC where the
     browser supports it, otherwise Opus.
   - **WebM (.webm VP9/VP8)** — smaller/open format, great for web.
   - **PNG** — full-resolution still of the current frame.
   > **Honest fallback:** if your browser cannot encode MP4,
   > PikiStudio says so in the export dialog and saves an
   > honestly-named `.webm` file instead — never a WebM renamed to
   > `.mp4`. If you specifically need MP4, export in Chrome/Edge/
   > Safari, or convert the WebM afterwards.
5. **Target bitrate:** higher = better quality, bigger file.
6. **Estimated export** panel (v0.5.2): before you start, PikiStudio
   estimates the render time and file size from your settings and
   updates live as you change destination, ratio, resolution, frame
   rate, format or bitrate. It shows project length, output
   dimensions/fps/format (if your browser cannot encode MP4 it says
   the file will be WebM), frame count, estimated time and size.
   Browser export records in realtime, so the time estimate is about
   the length of the video, shown as a range — heavy effects or high
   resolution may drop frames on slower devices. File size is
   (video bitrate + ~192 kbps audio) × length; for PNG it is a rough
   guess from the dimensions. PikiStudio also learns your device's
   speed from past exports (stored only on that device) to refine
   later estimates. Example: a 60-second 1080p30 video at 12 Mbps
   estimates about 1 minute and about 91 MB.
7. **Start Export** — progress bar with **Cancel**, elapsed time and
   time left. Rendering happens 100% locally in your browser; keep
   the tab open and the device awake until it finishes. When it
   finishes, the dialog and a message show the actual time and file
   size next to the estimate (also when saving to KirraNAS).

Captions, text, stickers, chroma, transitions and the full audio mix
(imported audio, voiceover, video sound, music/SFX) are included in
the exported file.

## Offline use

After the first load, PikiStudio works **fully offline**: the editor,
styles, icons and font are bundled in this repository (no CDN), first
load makes zero external requests, and a service worker precaches the
app shell. Install it as a PWA (above) for an app icon, then edit and
export with no connection — on a plane, at a cabin, anywhere.

Exceptions that need a network by nature: importing media from a URL,
platform upload pages, and possibly voice auto-captions (browser
vendor service). KirraNAS mode needs your NAS reachable (LAN or
Tailscale/VPN).

## Using PikiStudio on KirraNAS

PikiStudio is a **built-in KirraNAS app** — no Docker, no extra
install, no separate account.

### Open it

1. Open your KirraNAS portal in a browser, for example
   `https://<your-nas>:8768/` on your home network, or your
   Tailscale address / MagicDNS name when away from home
   (e.g. `https://<your-nas>.<your-tailnet>.ts.net:8768/`).
   Accept the self-signed certificate warning once if your NAS uses
   one, as with the rest of the portal.
2. Sign in with your **KirraNAS username and password**.
3. Go to **Installed Apps → PikiStudio** (or its App Store card) and
   choose **Continue with KirraNAS**. The editor opens at
   `https://<your-nas>:8768/apps/pikistudio/`, signed in as you —
   the top bar shows a **NAS · &lt;username&gt;** button.
4. Opening `https://<your-nas>:8768/apps/pikistudio/` directly also
   works: it asks for your KirraNAS login first (via the
   `/gate/pikistudio` sign-in page) and returns you to the editor.
   There is no PikiStudio password.

> A screenshot of the KirraNAS portal itself is deliberately not
> included here — it would show a real NAS address and account. The
> picker below is the real editor UI with a sample listing.

### Import from NAS, save and export to NAS

![KirraNAS picker in PikiStudio with a sample folder listing and Import buttons](screenshots/nas-picker-desktop.svg)

*Import media from KirraNAS (sample listing, `demo` user). Shortcuts
to My home, Pools (`/srv`) and Mounts & shares (`/mnt`); tap a video,
photo or audio file to import it.*

- **Import from NAS:** **NAS** button in the top bar, or **Media tab →
  Import from NAS**. Browse your home folder, pools (`/srv`), mounts
  and shares (`/mnt`) using the shortcut pills, **↑ Up** and folder
  rows. Tap a video/photo/audio file to import it into the project
  (progress shown); it then lives in the project like any imported
  media.
- **Save project to NAS:** Media tab → **Save project to NAS**, or in
  the picker **Save project here**. Writes
  `<project>.pikistudio.json` to the folder you pick.
- **Export to NAS:** **Export → KirraNAS** destination → pick a NAS
  folder → export as usual. The rendered MP4/WebM/PNG is saved to that
  folder with upload progress, and the export window shows the exact
  saved path. If the NAS save fails it says so, and you can switch the
  destination to **Device** and export again — your render settings
  are kept.
- **Permissions:** you only see what your KirraNAS account may access:
  your own home folder (normal users cannot browse other users'
  homes), and pools/shares according to their read/write rules.
  Saving/exporting needs write permission on the chosen folder; if
  KirraNAS refuses, the picker/export window shows the reason. Ask
  your NAS admin if a folder you expect is missing.
- **Standalone stays standalone:** PikiStudio opened from the live
  link, a local server or a file hides all NAS controls and makes no
  NAS requests.

### Render on the NAS: Python engine (v0.6.0)

![Export dialog on KirraNAS with Browser export / KirraNAS engine render method choice](screenshots/render-engine-desktop.svg)

*Export on KirraNAS: choose Browser export (realtime, on your device)
or KirraNAS engine (FFmpeg on the NAS, background). The engine option
only appears when KirraNAS reports a healthy engine.*

On KirraNAS, Export shows a **Render method** choice. **KirraNAS
engine** renders with FFmpeg on the NAS (built in, zero setup) instead
of realtime capture in your browser — handy for long/4K projects and
phones: the NAS does the work, your device just sends the project.

1. Pick **KirraNAS engine**, resolution (up to 2160p), frame rate,
   MP4/WebM and bitrate, then **Start Export** and choose the NAS
   folder to save into.
2. **Preflight — please confirm:** the engine lists its estimate
   (measured on your NAS) and every approximation before anything
   renders. Built-in synth music/SFX and browser text-to-speech are
   silent in engine renders; procedural scenes/green-screens, emoji/
   shape stickers and some animations/effects/transitions are
   approximated; speed ramps use average speed. Nothing is silently
   dropped — **Continue** or **Cancel**.
3. Media already on the NAS is used in place (your permissions are
   checked); media from your device uploads into your job's private
   staging with progress. The NAS never fetches URLs.
4. Progress, stage, elapsed and time-left update while it renders;
   **Cancel engine render** stops it. When done, the exact saved path
   and actual time vs estimate are shown. If the engine fails, your
   project is untouched and **Export in browser instead** is offered.

Caps: 200 clips, 2 hours, 2160p, 8 GB of uploaded media per job.
Jobs are private — only you (or a KirraNAS admin) can see or cancel
yours. Desktop users can run the same engine without KirraNAS:
`python3 pikirender.py render project.pikistudio.json --media-dir
~/Videos --output ~/Videos/out.mp4` (see `render-engine/README.md`
for native systemd / Docker service installs).

## Privacy: local-first

- Editing, preview and export happen **on your device**. Media is not
  uploaded to PikiStudio, KirraSyncAU or any cloud.
- No account, no tracking, no ads, no watermark, no subscription.
- Projects/media are stored in your browser's IndexedDB on that
  device; on KirraNAS, files you explicitly import/save/export go
  between your browser and **your own NAS** over your session.
- The only optional network uses are ones you trigger: importing from
  a URL, opening a platform upload page, browser speech recognition
  for auto-captions (may use the browser vendor's service), and
  KirraNAS file access.

## Limits — read this honestly

- **Real-phone testing is still limited.** The layout is responsive
  and phone-width tested in a browser, but full editing/export on
  real Android and iOS Safari devices (especially long/4K exports and
  PWA install quirks) is not yet verified on hardware. If something
  breaks on your phone, a desktop browser is the reliable fallback —
  and please report it.
- **Speech auto-captions depend on the browser** (Chrome/Edge best;
  may use an online vendor service; iOS Safari limited). Manual
  captions and SRT/WebVTT always work.
- **Background removal beyond chroma key is deferred.** Doing it well
  in-browser needs a large ML model download, which would break the
  zero-external-requests offline promise. Green-screen chroma key is
  the built-in tool.
- **MP4 encoding depends on the browser** (honest WebM fallback,
  above); MP4 audio codec varies (AAC or Opus).
- **Reverse** is frame-seeked (smoothest on short clips); **speed**
  changes pitch; **beat detection** is a simple onset guide, not a
  metronome.
- **8K/4K export** needs a capable device and patience; export runs
  in real time or slower and the tab must stay open.
- Browser storage quotas apply to autosave — very large media
  libraries can fill them; the save status will tell you. Keep project
  files / NAS copies of important work.

## Troubleshooting / FAQ

**The live link doesn't load.**
GitHub Pages may not be enabled yet (see Getting started), or the
first publish is still building. Use KirraNAS, a local copy, or the
standalone file meanwhile.

**My project disappeared.**
Projects live in that browser's IndexedDB. A different browser,
device, private window, or cleared site data means a different (empty)
library. Reopen from a saved project file, or from your NAS copy if
you saved one. On KirraNAS, remember the editor project is still
browser-local until you **Save project to NAS**.

**Export saved a `.webm` when I chose MP4.**
Your browser can't encode MP4, so PikiStudio saved an honestly-named
WebM and said so in the dialog. Use Chrome/Edge/Safari for MP4, or
convert the WebM.

**Export is slow / the tab froze at 4K or 8K.**
Lower the resolution (1080p is plenty for most platforms), shorten
the project, close other heavy tabs, and keep the device plugged in
and awake. Export is local rendering — device speed is the limit.

**Imported video has no sound in the export.**
If it was imported from a cross-origin URL without CORS, its audio
can't be captured. Download the file and import it from disk/NAS.
Also check the clip isn't muted and its volume isn't zero.

**Voice captions / voiceover don't work.**
Allow microphone permission, use Chrome/Edge for speech recognition,
and check you're on HTTPS or localhost (browsers block mic access on
plain HTTP except localhost). On KirraNAS with a self-signed
certificate, accept the certificate first. Manual captions always
work.

**I don't see NAS buttons.**
NAS controls only appear when PikiStudio is served by KirraNAS at
`/apps/pikistudio/` and signed in. Open it from Installed Apps. If the
button shows **NAS ⚠**, your KirraNAS session/API had a problem —
reload and sign in again.

**A NAS folder is missing or save is refused.**
Permissions: normal users see their own home plus pools/shares they
may access, and saving needs write access. Ask your NAS admin to
check share permissions / create your home folder.

**Text or captions are cut off on TikTok/Reels.**
Switch to 9:16 early, turn on **safe-zone guides** in Templates, and
keep text inside the inner dashed box.

**Is it really free?**
Yes — MIT open source, no watermark, no subscription, including
commercial use. Built-in music/SFX/scenes are royalty-free.

## Keyboard shortcuts

| Action | Shortcut |
|---|---|
| Play / pause | Space |
| Undo | Ctrl/Cmd+Z |
| Redo | Ctrl/Cmd+Shift+Z or Ctrl+Y |
| Split at playhead | S |
| Freeze frame | F |
| Record voiceover | R |
| Delete selected clip | Delete |
| Nudge playhead | ← / → (Shift = 1s) |
| Jump to start / end | Home / End |
| Paste copied image | Ctrl/Cmd+V |

Shortcuts pause while you type in a text field. The keyboard button in
the editor top bar shows this list in-app.

---

![About PikiStudio dialog with version, credit and User Guide link](screenshots/about-desktop.svg)

*About (tap the PikiStudio logo in the editor): version, licence,
credit — **Concept and creation: Arib Mahmud** — and a link back to
this guide.*

*Coming later (planned, not in the app yet): an optional render engine
for KirraNAS/desktop for faster background exports and local AI
features — the editor and browser export you use today stay as they
are. See the [roadmap](ROADMAP.md).*

*PikiStudio — concept and creation by **Arib Mahmud**; a KirraSyncAU
project. Free and open source (MIT). See also the
[roadmap](ROADMAP.md) and [documentation index](README.md).*
