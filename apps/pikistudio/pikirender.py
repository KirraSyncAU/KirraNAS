#!/usr/bin/env python3
"""PikiStudio render engine (v0.6.0) — Python + FFmpeg, stdlib only.

Concept and creation: Arib Mahmud. Developed as a KirraSyncAU project.
MIT licence — see LICENSE / COPYRIGHT.md.

The editor stays HTML/JavaScript. This engine renders a PikiStudio
project (the .pikistudio.json shape) with FFmpeg on a NAS or desktop:
background job, progress/ETA, cancel, result saved to a chosen folder.
No engine = browser export, unchanged (the editor only offers engine
rendering when it detects an authorised engine).

Use:
  Desktop CLI : python3 pikirender.py render project.pikistudio.json \
                    --media-dir ~/Videos --output ~/Videos/out.mp4
  Service     : python3 pikirender.py --serve --host 127.0.0.1 --port 8771 \
                    --token <secret> --root /srv --root /mnt --root /home
  KirraNAS    : imported as a module; KirraNAS passes its own
                permission check (pikistudio_allowed) as validate_path,
                so share/home rules are enforced by KirraNAS, not here.
                Built-in mode needs zero setup (FFmpeg ships with the
                KirraNAS installer); native systemd / Docker modes run
                this file as a loopback service KirraNAS proxies to.

Security model: media paths are only ever taken from (a) a nasPath the
host validated, or (b) a blob the signed-in user uploaded into the
job's private staging folder. remoteUrl values are NEVER fetched by
the server. Jobs are private: only the owner (or an admin) can read,
upload to, start or cancel a job.
"""
import argparse, base64, hashlib, json, math, os, re, secrets, shutil, signal, tempfile
import subprocess, sys, threading, time
from pathlib import Path

VERSION = "0.6.0"
MAX_CLIPS = 200
MAX_DURATION = 2 * 3600          # 2 hours
MAX_HEIGHT = 2160                # engine cap; 8K stays browser export
MAX_STAGED_BYTES = 8_000_000_000  # per job
REVERSE_WARN_SEC = 30
REVERSE_CAP_SEC = 120

ASPECT_RATIOS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1),
                 "4:5": (4, 5), "3:4": (3, 4), "21:9": (21, 9)}

# Same presets as the editor (FILTER_PRESETS in index.html).
FILTER_PRESETS = {
    "none": {}, "vivid": {"saturation": 145, "contrast": 112, "brightness": 105},
    "cinematic": {"contrast": 120, "saturation": 88, "sepia": 15, "brightness": 96},
    "noir": {"saturation": 0, "contrast": 135, "brightness": 95},
    "vintage": {"sepia": 55, "contrast": 105, "brightness": 96, "saturation": 80},
    "cyberpunk": {"hue": 28, "saturation": 165, "contrast": 122},
    "warm": {"sepia": 28, "saturation": 125, "brightness": 106},
    "arctic": {"hue": -18, "saturation": 85, "brightness": 108, "contrast": 108},
    "sunsetgold": {"sepia": 35, "saturation": 150, "brightness": 104, "contrast": 110},
    "matrix": {"hue": 75, "saturation": 155, "contrast": 125, "brightness": 95},
    "pastel": {"saturation": 80, "brightness": 114, "contrast": 92},
    "hdr": {"contrast": 145, "saturation": 130, "brightness": 98},
    "retro90s": {"sepia": 22, "contrast": 95, "saturation": 125, "hue": -8},
    "velvet": {"hue": -42, "saturation": 138, "contrast": 112},
}
SUPPORTED_EFFECTS = {"none", "vignette", "letterbox", "grain", "pixel",
                     "neonframe", "blur-bg"}
SUPPORTED_TRANSITIONS = {"none", "fade", "slide", "wipe", "zoom", "black", "white"}
SUPPORTED_APPEARANCES = {"none", "fade", "slide", "wipe", "zoom", "zoomout",
                         "black", "white"}
SHAPE_GLYPHS = {"star": "★", "heart": "♥", "arrow": "➔", "bolt": "⚡",
                "check": "✔", "burst": "✸", "badge": "", "bubble": ""}


def _f(v, default=0.0):
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _hex_rgb(value, default=(0, 0, 0)):
    m = re.match(r"^#?([0-9a-f]{6})([0-9a-f]{2})?$", str(value or ""), re.I)
    if not m:
        return default
    n = int(m.group(1), 16)
    return (n >> 16) & 255, (n >> 8) & 255, n & 255


def _ffmpeg_color(value, default="black"):
    """Editor colour (#rrggbb / #rrggbbaa / none) -> FFmpeg colour."""
    s = str(value or "").strip()
    if not s or s == "none":
        return default
    m = re.match(r"^#([0-9a-f]{6})([0-9a-f]{2})?$", s, re.I)
    if m:
        alpha = int(m.group(2), 16) / 255 if m.group(2) else 1.0
        return f"0x{m.group(1)}@{alpha:.3f}"
    if re.match(r"^[a-zA-Z]+(@[0-9.]+)?$", s):
        return s
    return default


# ---------------------------------------------------------------- fonts
_FONT_CANDIDATES = [
    ("Inter", ["fonts/Inter-Bold.ttf", "fonts/Inter.ttf",
               "/usr/share/fonts/truetype/inter/Inter-Bold.otf",
               "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
               "/usr/share/fonts/truetype/inter/InterDisplay-Bold.ttf"]),
    ("DejaVu Sans", ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                     "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]),
    ("Liberation Sans", ["/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]),
    ("Noto Sans", ["/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                   "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"]),
]


def probe_font():
    """(name, path) for drawtext/captions. Inter TTF shipped beside this
    file wins (OFL — see LICENSES/inter-OFL.txt); otherwise the first
    system font found. Reported honestly in health/preflight."""
    here = Path(__file__).resolve().parent
    # Inter Bold ships as base64 text (fonts/Inter-Bold.ttf.b64, OFL —
    # LICENSES/inter-OFL.txt) so the repo stays plain UTF-8; decode once
    # to a cache file FFmpeg can open.
    b64_file = here / "fonts" / "Inter-Bold.ttf.b64"
    if b64_file.is_file():
        try:
            raw = base64.b64decode(b64_file.read_text(encoding="ascii"))
            digest = hashlib.sha256(raw).hexdigest()[:12]
            cache = Path(tempfile.gettempdir()) / f"pikistudio-inter-bold-{digest}.ttf"
            if not cache.is_file() or cache.stat().st_size != len(raw):
                cache.write_bytes(raw)
            return "Inter", str(cache)
        except Exception:
            pass
    for name, paths in _FONT_CANDIDATES:
        for p in paths:
            cand = Path(p) if p.startswith("/") else here / p
            if cand.is_file():
                return name, str(cand)
    # Last resort: fontconfig lookup.
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold"],
                             capture_output=True, text=True, timeout=5)
        if out.returncode == 0 and Path(out.stdout.strip()).is_file():
            return "system sans (fontconfig)", out.stdout.strip()
    except Exception:
        pass
    return None, None


def ffmpeg_path():
    return shutil.which("ffmpeg")


def health(benchmark_cache=None):
    ff = ffmpeg_path()
    ver = None
    if ff:
        try:
            out = subprocess.run([ff, "-version"], capture_output=True,
                                 text=True, timeout=10)
            ver = (out.stdout or "").splitlines()[0] if out.stdout else None
        except Exception:
            ver = None
    font_name, font_path = probe_font()
    return {"ok": bool(ff), "engine": "pikirender", "version": VERSION,
            "ffmpeg": ver, "font": font_name, "fontPath": font_path,
            "caps": {"maxClips": MAX_CLIPS, "maxDurationSec": MAX_DURATION,
                     "maxHeight": MAX_HEIGHT, "maxStagedBytes": MAX_STAGED_BYTES},
            "benchmark": benchmark_cache,
            "credit": "Concept and creation: Arib Mahmud"}


# ------------------------------------------------------------- benchmark
_BENCH_LOCK = threading.Lock()
_BENCH_MEM = {}


def benchmark(data_dir=None, force=False):
    """Tiny cached encode probe -> media-seconds rendered per wall-second
    at 720p30. Used only for the preflight estimate range; the live ETA
    comes from FFmpeg's own speed= while rendering."""
    cache_file = Path(data_dir) / "benchmark.json" if data_dir else None
    with _BENCH_LOCK:
        if not force:
            if _BENCH_MEM.get("speed720"):
                return dict(_BENCH_MEM)
            if cache_file and cache_file.is_file():
                try:
                    data = json.loads(cache_file.read_text())
                    if time.time() - data.get("at", 0) < 86400 and data.get("speed720"):
                        _BENCH_MEM.update(data)
                        return dict(data)
                except Exception:
                    pass
        ff = ffmpeg_path()
        if not ff:
            return {"speed720": None}
        cmd = [ff, "-hide_banner", "-loglevel", "error",
               "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=2",
               "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
               "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-f", "null", "-"]
        t0 = time.time()
        try:
            subprocess.run(cmd, capture_output=True, timeout=60)
        except Exception:
            return {"speed720": None}
        wall = max(0.05, time.time() - t0)
        data = {"speed720": round(2.0 / wall, 3), "wallSec": round(wall, 3),
                "at": time.time()}
        _BENCH_MEM.update(data)
        if cache_file:
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(data))
            except Exception:
                pass
        return dict(data)


# --------------------------------------------------------- project model
def normalize_options(project, options):
    o = dict(options or {})
    height = int(_clamp(_f(o.get("height"), 1080), 144, 4320))
    fps = int(_clamp(_f(o.get("fps"), 30), 1, 60))
    fmt = str(o.get("format") or "mp4").lower()
    if fmt not in ("mp4", "webm"):
        fmt = "mp4"
    ar = ASPECT_RATIOS.get(str(project.get("aspectRatio") or "16:9"), (16, 9))
    width = int(round(height * ar[0] / ar[1] / 2) * 2)
    return {"height": height, "width": width, "fps": fps, "format": fmt,
            "bitrateMbps": _clamp(_f(o.get("bitrateMbps"), 12), 0.5, 80),
            "durationSec": _f(o.get("durationSec"), 0) or None}


def project_duration(project, options=None):
    ends = [0.0]
    for c in project.get("clips") or []:
        ends.append(_f(c.get("start")) + _f(c.get("duration")))
    for c in project.get("captions") or []:
        ends.append(_f(c.get("end")))
    dur = max(ends)
    if options and options.get("durationSec"):
        dur = max(dur, float(options["durationSec"]))
    return round(dur, 3)


def media_manifest(project):
    """{mediaId: entry} from project['media'] (editor manifest)."""
    out = {}
    for m in project.get("media") or []:
        if isinstance(m, dict) and m.get("id"):
            out[str(m["id"])] = m
    return out


def clip_speeds(clip):
    s0 = _clamp(_f(clip.get("speedStart", clip.get("speed", 1)), 1) or 1, 0.1, 8)
    s1 = _clamp(_f(clip.get("speedEnd", clip.get("speedStart", clip.get("speed", 1))), s0) or s0, 0.1, 8)
    return s0, s1


def clip_source_dur(clip):
    """Source seconds consumed: integral of the speed ramp."""
    s0, s1 = clip_speeds(clip)
    return (s0 + s1) / 2 * _f(clip.get("duration"))


def _warn(warnings, code, message, clip=None):
    w = {"code": code, "message": message}
    if clip is not None:
        w["clipId"] = clip.get("id")
        w["clipName"] = clip.get("name") or clip.get("kind") or ""
    warnings.append(w)


def preflight(project, options=None, validate_path=None, staged=None,
              data_dir=None, run_benchmark=True, owner=None, role=None):
    """Validate + honest warnings + estimate. Nothing is silently
    dropped: every approximation/skip the engine will make is listed
    here for the user to confirm. validate_path(raw, write=False) ->
    (Path|None, error). staged: {mediaId: Path} already uploaded."""
    staged = staged or {}
    opts = normalize_options(project, options)
    errors, warnings = [], []
    clips = project.get("clips") or []
    if not isinstance(clips, list):
        return {"ok": False, "errors": ["Project clips are missing."], "warnings": []}
    if len(clips) > MAX_CLIPS:
        errors.append(f"Project has {len(clips)} clips; the engine cap is {MAX_CLIPS}. "
                      "Split the project or use browser export.")
    dur = project_duration(project, opts)
    if dur <= 0:
        errors.append("Project is empty — add a clip first.")
    if dur > MAX_DURATION:
        errors.append(f"Project is {dur/3600:.1f} hours; the engine cap is 2 hours.")
    if opts["height"] > MAX_HEIGHT:
        errors.append(f"Engine renders up to {MAX_HEIGHT}p (4K). For "
                      f"{opts['height']}p use browser export, or pick 2160p or lower.")
    if str((options or {}).get("format") or "").lower() == "png":
        errors.append("PNG snapshots stay in the browser export; the engine renders video.")
    manifest = media_manifest(project)
    needs_upload, resolved = [], {}
    for mid, entry in manifest.items():
        if mid in staged and Path(staged[mid]).is_file():
            resolved[mid] = str(staged[mid])
        elif entry.get("nasPath"):
            if validate_path is not None:
                path, err = validate_path(entry["nasPath"], write=False, owner=owner, role=role)
                if err or path is None:
                    errors.append(f"Media '{entry.get('name', mid)}': {err or 'path not allowed'}")
                elif not Path(path).is_file():
                    errors.append(f"Media '{entry.get('name', mid)}' was not found at {entry['nasPath']}.")
                else:
                    resolved[mid] = str(path)
            else:
                resolved[mid] = str(entry["nasPath"])
        else:
            needs_upload.append(mid)
            if entry.get("remoteUrl"):
                _warn(warnings, "remote-media",
                      f"'{entry.get('name', mid)}' came from a URL. The engine never "
                      "fetches URLs — the editor uploads the copy it already has; "
                      "if it cannot, re-import the file.")
    for clip in clips:
        kind = clip.get("kind") or ""
        name = clip.get("name") or kind
        if clip.get("mediaId") and str(clip["mediaId"]) not in manifest \
                and str(clip["mediaId"]) not in staged:
            _warn(warnings, "missing-media",
                  f"Clip '{name}' references media the project file does not list; "
                  "it will render as background only. Re-import it in the editor.", clip)
        if kind in ("synth-music", "synth-sfx"):
            _warn(warnings, "synth-audio",
                  f"Built-in music/SFX '{name}' is synthesised live in the browser "
                  "and is silent in engine renders. Import an audio file to include music.", clip)
        elif kind == "tts-voice":
            _warn(warnings, "tts",
                  f"Text-to-speech '{name}' uses the browser voice and is silent in "
                  "engine renders. Record a voiceover to include narration.", clip)
        elif kind == "greenscreen":
            _warn(warnings, "procedural-greenscreen",
                  f"Animated green-screen '{name}' is drawn live in the browser; the "
                  "engine shows a labelled placeholder instead of the animation.", clip)
        elif kind == "scene":
            _warn(warnings, "procedural-scene",
                  f"Procedural scene '{name}' is approximated as a coloured backdrop "
                  "in engine renders (the browser draws it live).", clip)
        elif kind == "sticker" and not clip.get("isBadge"):
            _warn(warnings, "emoji",
                  f"Emoji sticker '{name}' may render as a monochrome glyph or box "
                  "depending on the NAS/desktop fonts.", clip)
        elif kind == "sticker-shape":
            _warn(warnings, "shape-sticker",
                  f"Shape sticker '{name}' is approximated with a text glyph in engine renders.", clip)
        s0, s1 = clip_speeds(clip)
        if abs(s0 - s1) > 0.001 and kind.startswith("uploaded"):
            _warn(warnings, "speed-ramp",
                  f"Speed ramp on '{name}' ({s0:g}x→{s1:g}x) is approximated at its "
                  f"average {(s0+s1)/2:g}x in engine renders.", clip)
        if clip.get("reversed"):
            src = clip_source_dur(clip)
            if src > REVERSE_CAP_SEC:
                errors.append(f"Reversed clip '{name}' is {src:.0f}s of source; reverse is "
                              f"capped at {REVERSE_CAP_SEC}s (it loads every frame). "
                              "Split it or use browser export.")
            elif src > REVERSE_WARN_SEC:
                _warn(warnings, "reverse-memory",
                      f"Reversed clip '{name}' ({src:.0f}s) loads every frame into "
                      "memory; rendering may be slow on small NAS hardware.", clip)
        anim = clip.get("clipAnim") or "none"
        if anim not in ("none", "zoomin", "zoomout", "shrink", "growpop",
                        "panleft", "panright", "floatup", "floatdown",
                        "kenburns", "pulse"):
            _warn(warnings, "unsupported-animation",
                  f"Animation '{anim}' on '{name}' is not in the engine yet; the clip "
                  "renders without that motion.", clip)
        if (clip.get("motionPath") or "none") != "none" or clip.get("customPath"):
            _warn(warnings, "motion-path",
                  f"Motion path on '{name}' is not in the engine yet; the clip renders "
                  "in its placed position.", clip)
        if _f(clip.get("keyframeZoom"), 1) != 1 and kind.startswith("uploaded"):
            pass  # supported: animated scale
        effect = clip.get("effect") or "none"
        if effect not in SUPPORTED_EFFECTS:
            _warn(warnings, "unsupported-effect",
                  f"Effect '{effect}' on '{name}' is not in the engine yet "
                  "(supported: vignette, letterbox, grain, pixel grid, neon frame, soft focus).", clip)
        trans = clip.get("transition") or "none"
        if trans not in SUPPORTED_TRANSITIONS:
            _warn(warnings, "unsupported-transition",
                  f"Transition '{trans}' on '{name}' is approximated as a fade in engine renders.", clip)
        for key in ("inAppearance", "outAppearance"):
            app = clip.get(key) or "none"
            if app not in SUPPORTED_APPEARANCES:
                _warn(warnings, "unsupported-appearance",
                      f"Appearance '{app}' on '{name}' is approximated as a fade in engine renders.", clip)
        text_anim = clip.get("animation") or "none"
        if kind == "text" and text_anim not in ("none", "fade", "slide"):
            _warn(warnings, "text-animation",
                  f"Text animation '{text_anim}' on '{name}' is approximated "
                  "(fade/slide are exact; pop/typewriter render as fade/static).", clip)
        if clip.get("noiseReduction"):
            pass  # high-pass supported; gate compressor approximated, noted below once
    if any(c.get("noiseReduction") for c in clips):
        _warn(warnings, "noise-reduction",
              "Noise reduction in the engine is the 120 Hz high-pass only "
              "(the browser also adds a dynamics gate).")
    font_name, _ = probe_font()
    if font_name and font_name != "Inter":
        _warn(warnings, "font",
              f"Text/captions will use {font_name} on this machine "
              "(Inter TTF not installed beside the engine).")
    if not ffmpeg_path():
        errors.append("FFmpeg is not installed on this machine, so the engine cannot render. "
                      "Browser export still works.")
    bench = benchmark(data_dir) if (run_benchmark and ffmpeg_path()) else {}
    estimate = estimate_render(dur, opts, len(clips), bench.get("speed720"))
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "durationSec": dur, "width": opts["width"], "height": opts["height"],
            "fps": opts["fps"], "format": opts["format"],
            "needsUpload": needs_upload, "resolvedMedia": resolved,
            "font": font_name, "estimate": estimate, "version": VERSION}


def estimate_render(duration, opts, clip_count=0, speed720=None):
    pixels = opts["width"] * opts["height"]
    size = int((opts["bitrateMbps"] * 1_000_000 + 192_000) / 8 * max(0, duration))
    if not speed720:
        return {"estSec": None, "lowSec": None, "highSec": None,
                "sizeBytes": size, "basis": "benchmark unavailable"}
    # speed720 = media sec per wall sec at 720p30; scale by pixels/fps/load.
    load = 1 + min(1.5, 0.04 * clip_count)
    wall = duration / speed720 * (pixels / (1280 * 720)) * (opts["fps"] / 30) * load
    wall = max(0.5, wall)
    return {"estSec": round(wall, 1), "lowSec": round(wall * 0.7, 1),
            "highSec": round(wall * 1.6, 1), "sizeBytes": size,
            "basis": f"measured {speed720:g}x realtime at 720p30 on this machine"}


# ------------------------------------------------------------ ffprobe
_PROBE_CACHE = {}


def probe_media(path):
    """{duration, hasVideo, hasAudio, width, height} via ffprobe (cached)."""
    p = Path(path)
    try:
        key = (str(p), p.stat().st_mtime, p.stat().st_size)
    except OSError:
        key = (str(p), 0, 0)
    if key in _PROBE_CACHE:
        return _PROBE_CACHE[key]
    info = {"duration": 0.0, "hasVideo": False, "hasAudio": False,
            "width": 0, "height": 0}
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            out = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries",
                 "stream=codec_type,width,height:format=duration",
                 "-of", "json", str(p)],
                capture_output=True, text=True, timeout=30)
            data = json.loads(out.stdout or "{}")
            info["duration"] = _f((data.get("format") or {}).get("duration"))
            for s in data.get("streams") or []:
                if s.get("codec_type") == "video":
                    info["hasVideo"] = True
                    info["width"] = int(s.get("width") or 0)
                    info["height"] = int(s.get("height") or 0)
                elif s.get("codec_type") == "audio":
                    info["hasAudio"] = True
        except Exception:
            pass
    _PROBE_CACHE[key] = info
    return info


# --------------------------------------------------------- filtergraph
def _esc_expr(s):
    return str(s).replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:").replace(",", "\\,")


class _Graph:
    def __init__(self, project, opts, media_paths, workdir):
        self.project = project
        self.opts = opts
        self.W, self.H, self.fps = opts["width"], opts["height"], opts["fps"]
        self.media_paths = media_paths          # mediaId -> Path
        self.workdir = Path(workdir)
        self.inputs = []                        # argv fragments per input
        self.input_index = {}                   # mediaId -> input number
        self.filters = []
        self.text_counter = 0
        self.font_name, font_path = probe_font()
        self.font_file = None
        if font_path:
            try:
                dest = self.workdir / "font.ttf"
                if not dest.exists():
                    shutil.copyfile(font_path, dest)
                self.font_file = "font.ttf"
            except Exception:
                self.font_file = None
        self._split_counts = {}
        self._split_used = {}

    # -- inputs ------------------------------------------------------
    def _media_input(self, media_id, clip):
        if media_id in self.input_index:
            return self.input_index[media_id]
        path = self.media_paths[media_id]
        entry = media_manifest(self.project).get(media_id, {})
        mtype = entry.get("type") or ("audio" if clip.get("track") == "audio" else "video")
        args = []
        if mtype == "image":
            args += ["-loop", "1", "-framerate", str(self.fps)]
        elif mtype == "video":
            # Editor loops a video whose source window runs past its end.
            info = probe_media(path)
            need = 0.0
            for c in self.project.get("clips") or []:
                if str(c.get("mediaId")) == media_id:
                    need = max(need, _f(c.get("sourceOffset")) + clip_source_dur(c))
            if info["duration"] and need > info["duration"] + 0.05:
                args += ["-stream_loop", "-1"]
        args += ["-i", str(path)]
        idx = len(self.inputs)
        self.inputs.append(args)
        self.input_index[media_id] = idx
        return idx

    def _count_uses(self):
        counts = {}
        for clip in self.project.get("clips") or []:
            mid = str(clip.get("mediaId") or "")
            if mid not in self.media_paths:
                continue
            kind = clip.get("kind") or ""
            if kind in ("uploaded-video", "uploaded-image"):
                counts[(mid, "v")] = counts.get((mid, "v"), 0) + 1
                if kind == "uploaded-video" and not clip.get("muted") \
                        and _f(clip.get("volume"), 1) > 0:
                    counts[(mid, "a")] = counts.get((mid, "a"), 0) + 1
            elif kind == "uploaded-audio":
                counts[(mid, "a")] = counts.get((mid, "a"), 0) + 1
        return counts

    def _source_label(self, media_id, stream, clip):
        """Label for one use of a media stream, splitting when reused."""
        key = (media_id, stream)
        total = self._split_counts.get(key, 1)
        idx = self._media_input(media_id, clip)
        base = f"{idx}:{'v' if stream == 'v' else 'a'}"
        if total <= 1:
            return base
        if key not in self._split_used:
            labels = [f"sp{idx}{stream}{i}" for i in range(total)]
            fn = "split" if stream == "v" else "asplit"
            self.filters.append(f"[{base}]{fn}={total}" +
                                "".join(f"[{l}]" for l in labels))
            self._split_used[key] = labels
        return self._split_used[key].pop(0)

    # -- text helpers --------------------------------------------------
    def _textfile(self, text):
        self.text_counter += 1
        name = f"text{self.text_counter}.txt"
        (self.workdir / name).write_text(str(text or ""), encoding="utf-8")
        return name

    def _drawtext(self, text, fontsize, color, x="(w-text_w)/2", y="(h-text_h)/2",
                  box=None, borderw=0, bordercolor="black", alpha=None):
        parts = []
        if self.font_file:
            parts.append(f"fontfile={self.font_file}")
        parts.append(f"textfile={self._textfile(text)}")
        parts.append(f"fontsize={max(8, int(fontsize))}")
        parts.append(f"fontcolor={_ffmpeg_color(color, 'white')}")
        parts.append(f"x={x}")
        parts.append(f"y={y}")
        if borderw:
            parts.append(f"borderw={int(borderw)}")
            parts.append(f"bordercolor={_ffmpeg_color(bordercolor)}")
        if box:
            parts.append("box=1")
            parts.append(f"boxcolor={_ffmpeg_color(box, 'black@0.6')}")
            parts.append(f"boxborderw={max(4, int(fontsize * 0.28))}")
        if alpha:
            parts.append(f"alpha='{alpha}'")
        return "drawtext=" + ":".join(parts)

    # -- per-clip visual chain -----------------------------------------
    def _grade(self, clip):
        preset = FILTER_PRESETS.get(clip.get("filter") or "none", {})
        br = (_f(clip.get("brightness"), 100) / 100) * ((preset.get("brightness", 100)) / 100)
        ct = (_f(clip.get("contrast"), 100) / 100) * ((preset.get("contrast", 100)) / 100)
        sa = (_f(clip.get("saturation"), 100) / 100) * ((preset.get("saturation", 100)) / 100)
        sp = min(100, _f(clip.get("sepia")) + preset.get("sepia", 0)) / 100
        hu = _f(clip.get("hue")) + preset.get("hue", 0)
        bl = _f(clip.get("blur")) + (3 if clip.get("effect") == "blur-bg" else 0)
        out = []
        if abs(br - 1) > 0.001 or abs(ct - 1) > 0.001 or abs(sa - 1) > 0.001:
            out.append(f"eq=brightness={_clamp(br - 1, -1, 1):.3f}"
                       f":contrast={_clamp(ct, 0, 3):.3f}"
                       f":saturation={_clamp(sa, 0, 3):.3f}")
        if abs(hu) > 0.01:
            out.append(f"hue=h={hu:.1f}")
        if sp > 0.001:
            # Interpolate identity -> sepia matrix by amount.
            m = [[0.393, 0.769, 0.189], [0.349, 0.686, 0.168], [0.272, 0.534, 0.131]]
            vals = []
            for i in range(3):
                for j in range(3):
                    ident = 1.0 if i == j else 0.0
                    vals.append(f"{ident + (m[i][j] - ident) * sp:.3f}")
            out.append("colorchannelmixer=" + ":".join(
                f"{k}={v}" for k, v in zip(
                    ["rr", "rg", "rb", "gr", "gg", "gb", "br", "bg", "bb"], vals)))
        if bl > 0.01:
            out.append(f"gblur=sigma={min(50, bl * 2):.1f}")
        return out

    def _effect(self, clip):
        effect = clip.get("effect") or "none"
        W, H = self.W, self.H
        if effect == "vignette":
            return ["vignette=angle=PI/4.2"]
        if effect == "letterbox":
            bar = int(H * 0.11)
            return [f"drawbox=x=0:y=0:w={W}:h={bar}:color=black:t=fill",
                    f"drawbox=x=0:y={H - bar}:w={W}:h={bar}:color=black:t=fill"]
        if effect == "grain":
            return ["noise=alls=14:allf=t"]
        if effect == "pixel":
            step = max(24, W // 24)
            return [f"drawgrid=w={step}:h={step}:t=1:c=white@0.08"]
        if effect == "neonframe":
            lw = max(4, int(H * 0.012))
            return [f"drawbox=x={int(W*0.025)}:y={int(H*0.035)}:w={int(W*0.95)}"
                    f":h={int(H*0.93)}:color=0xfacc15:t={lw}",
                    f"drawbox=x={int(W*0.035)}:y={int(H*0.05)}:w={int(W*0.93)}"
                    f":h={int(H*0.90)}:color=0xa855f7:t={max(2, lw // 2)}"]
        return []

    def _visual_source(self, clip):
        """Filter chain (list) producing a W x H rgba stream at timeline
        timestamps for one visual clip, before transform/appearance."""
        W, H, fps = self.W, self.H, self.fps
        kind = clip.get("kind") or ""
        start, dur = _f(clip.get("start")), max(0.05, _f(clip.get("duration"), 1))
        s0, s1 = clip_speeds(clip)
        speed = (s0 + s1) / 2
        src_off = _f(clip.get("sourceOffset"))
        src_dur = clip_source_dur(clip)
        mid = str(clip.get("mediaId") or "")
        if kind in ("uploaded-video", "uploaded-image") and mid in self.media_paths:
            label = self._source_label(mid, "v", clip)
            chain = []
            if kind == "uploaded-video":
                chain.append(f"trim=start={src_off:.3f}:end={src_off + src_dur:.3f}")
                chain.append("setpts=PTS-STARTPTS")
                if clip.get("reversed"):
                    chain.append("reverse")
                if abs(speed - 1) > 0.001:
                    chain.append(f"setpts=PTS/{speed:.4f}")
            else:
                chain.append(f"trim=duration={dur:.3f}")
                chain.append("setpts=PTS-STARTPTS")
            chain.append(f"fps={fps}")
            chain.append(f"scale={W}:{H}:force_original_aspect_ratio=increase")
            chain.append(f"crop={W}:{H}")
            chain.append("setsar=1")
            if clip.get("chromaEnabled") and clip.get("chromaColor"):
                sim = _clamp(_f(clip.get("chromaSimilarity"), 0.42), 0.01, 1)
                blend = _clamp(_f(clip.get("chromaSmoothness"), 0.12), 0, 1)
                chain.append(f"chromakey=color={_ffmpeg_color(clip['chromaColor'], '0x00ff00')}"
                             f":similarity={sim:.3f}:blend={blend:.3f}")
            chain += self._grade(clip)
            chain += self._effect(clip)
            chain.append("format=rgba")
            chain.append(f"setpts=PTS+{start:.3f}/TB")
            return label, chain
        # Generated sources (title card / scene / sticker / text / placeholder)
        if kind == "title-card":
            bg = _ffmpeg_color(clip.get("cardBg") or clip.get("color"), "0x171127")
            chain = [f"color=c={bg}:s={W}x{H}:r={fps}:d={dur:.3f}", "format=rgba"]
            accent = _ffmpeg_color(clip.get("accentColor"), "0xfacc15")
            chain.append(f"drawbox=x={int(W*0.42)}:y={int(H*0.30)}:w={int(W*0.16)}"
                         f":h={max(4, int(H*0.012))}:color={accent}:t=fill")
            title = str(clip.get("titleText") or clip.get("name") or "")
            chain.append(self._drawtext(
                title, H * 0.11, clip.get("textColor") or "#ffffff",
                y=f"(h-text_h)/2-{int(H*0.03)}"))
            if clip.get("subtitle"):
                chain.append(self._drawtext(
                    clip["subtitle"], H * 0.045, clip.get("textColor") or "#ffffff",
                    y=f"(h-text_h)/2+{int(H*0.09)}"))
            chain += self._effect(clip)
        elif kind == "scene":
            bg = _ffmpeg_color(clip.get("color"), "0x171127")
            chain = [f"color=c={bg}:s={W}x{H}:r={fps}:d={dur:.3f}", "format=rgba",
                     "vignette=angle=PI/4.5"]
            chain += self._grade(clip)
            chain += self._effect(clip)
        elif kind == "greenscreen":
            chain = [f"color=c=black@0.0:s={W}x{H}:r={fps}:d={dur:.3f}", "format=rgba"]
            chain.append(self._drawtext(
                clip.get("name") or "Green screen", H * 0.05, "#bbf7d0",
                y=f"h-text_h-{int(H*0.06)}", box="#052e16cc"))
        elif kind == "sticker":
            chain = [f"color=c=black@0.0:s={W}x{H}:r={fps}:d={dur:.3f}", "format=rgba"]
            if clip.get("isBadge"):
                chain.append(self._drawtext(
                    clip.get("emoji") or "", H * 0.07, "#ffffff",
                    box=clip.get("badgeBg") or "#18181b"))
            else:
                chain.append(self._drawtext(clip.get("emoji") or "", H * 0.18, "#ffffff"))
        elif kind == "sticker-shape":
            chain = [f"color=c=black@0.0:s={W}x{H}:r={fps}:d={dur:.3f}", "format=rgba"]
            glyph = SHAPE_GLYPHS.get(clip.get("shape") or "star", "★")
            text = glyph or str(clip.get("stickerText") or "NEW")
            chain.append(self._drawtext(
                text, H * 0.20, clip.get("stickerColor") or clip.get("color") or "#facc15",
                box=(clip.get("stickerColor") if not glyph else None)))
        elif kind == "text":
            chain = [f"color=c=black@0.0:s={W}x{H}:r={fps}:d={dur:.3f}", "format=rgba"]
            fontsize = max(10, (_f(clip.get("fontSize"), 52) / 720) * H)
            box = clip.get("bg") if clip.get("bg") and clip.get("bg") != "none" else None
            borderw = ((_f(clip.get("strokeWidth")) / 720) * H * 2
                       if clip.get("stroke") and clip.get("stroke") != "none" else 0)
            chain.append(self._drawtext(
                clip.get("text") or "", fontsize, clip.get("color") or "#ffffff",
                box=box, borderw=borderw, bordercolor=clip.get("stroke") or "black"))
        else:
            # Unknown/missing-media visual: transparent (warning already issued).
            chain = [f"color=c=black@0.0:s={W}x{H}:r={fps}:d={dur:.3f}", "format=rgba"]
        chain.append(f"setpts=PTS+{start:.3f}/TB")
        return None, chain

    def _transform(self, clip, chain):
        """Scale/rotate/flip/opacity + appearance/transition/anim.
        Returns (chain, overlay_x_expr, overlay_y_expr)."""
        W, H = self.W, self.H
        start, dur = _f(clip.get("start")), max(0.05, _f(clip.get("duration"), 1))
        end = start + dur
        if clip.get("flipH"):
            chain.append("hflip")
        if clip.get("flipV"):
            chain.append("vflip")
        # Animated scale factor expression in timeline t (or None = static).
        scale = _f(clip.get("scale"), 1) or 1
        if clip.get("kind") == "text":
            scale = 1.0
        kf = _f(clip.get("keyframeZoom"), 1) or 1
        prog = f"clip((t-{start:.3f})/{dur:.3f}\\,0\\,1)"
        factors = []
        if abs(kf - 1) > 0.001:
            factors.append(f"(1+({kf:.3f}-1)*{prog})")
        anim = clip.get("clipAnim") or "none"
        amt = _f(clip.get("animIntensity"), 1) or 1
        if anim == "zoomin":
            factors.append(f"(1+{prog}*{0.45*amt:.3f})")
        elif anim == "zoomout":
            factors.append(f"({1.45:.3f}-{prog}*{0.45*amt:.3f})")
        elif anim == "shrink":
            factors.append(f"max(0.15\\,1-{prog}*{0.72*amt:.3f})")
        elif anim == "growpop":
            factors.append(f"(0.5+sin(min(1\\,{prog}*3)*PI*0.65)*0.55)")
        elif anim == "kenburns":
            factors.append(f"(1+{prog}*{0.25*amt:.3f})")
        elif anim == "pulse":
            factors.append(f"(1+sin((t-{start:.3f})*6)*{0.1*amt:.3f})")
        # Appearance / transition zoom factors.
        def _zoom_factor(kind, dur_a, at_start):
            if kind == "zoom":
                if at_start:
                    return f"(0.25+0.75*clip((t-{start:.3f})/{dur_a:.3f}\\,0\\,1))"
                return f"(1+0.65*clip((t-{end-dur_a:.3f})/{dur_a:.3f}\\,0\\,1))"
            if kind == "zoomout":
                if at_start:
                    return f"(1.65-0.65*clip((t-{start:.3f})/{dur_a:.3f}\\,0\\,1))"
                return f"max(0.15\\,clip(({end:.3f}-t)/{dur_a:.3f}\\,0\\,1))"
            return None
        in_dur = min(_f(clip.get("inDuration"), 0.6), dur * 0.45)
        out_dur = min(_f(clip.get("outDuration"), 0.6), dur * 0.45)
        tr_dur = min(_f(clip.get("transitionDuration"), 0.7), dur * 0.45)
        for kind, d, at_start in ((clip.get("inAppearance"), in_dur, True),
                                  (clip.get("outAppearance"), out_dur, False)):
            f = _zoom_factor(kind or "none", max(0.05, d), at_start)
            if f:
                factors.append(f)
        if (clip.get("transition") or "none") == "zoom" and clip.get("track") == "video":
            factors.append(f"(1.4-0.4*clip((t-{start:.3f})/{max(0.05, tr_dur):.3f}\\,0\\,1))")
        if factors or abs(scale - 1) > 0.001:
            expr = f"{scale:.4f}" + "".join(f"*{f}" for f in factors)
            chain.append(
                f"scale=w='max(2\\,trunc(iw*({expr})/2)*2)'"
                f":h='max(2\\,trunc(ih*({expr})/2)*2)':eval=frame")
        rotation = _f(clip.get("rotation"))
        if abs(rotation) > 0.01:
            rad = rotation * math.pi / 180
            chain.append(f"rotate={rad:.5f}:ow=rotw({rad:.5f}):oh=roth({rad:.5f})"
                         ":fillcolor=black@0")
        opacity = _clamp(_f(clip.get("opacity"), 1), 0, 1)
        if opacity < 0.999:
            chain.append(f"colorchannelmixer=aa={opacity:.3f}")
        # Alpha fades: appearances, transition, text animation.
        def _fade(kind, d, at_start, default_fade=False):
            if kind in ("fade",) or (default_fade and kind not in SUPPORTED_APPEARANCES
                                     and kind not in ("none", "black", "white")):
                if at_start:
                    chain.append(f"fade=t=in:st={start:.3f}:d={max(0.05, d):.3f}:alpha=1")
                else:
                    chain.append(f"fade=t=out:st={end - d:.3f}:d={max(0.05, d):.3f}:alpha=1")
            elif kind in ("zoom", "zoomout", "spin", "flip", "glitch"):
                # Editor also fades these in/out.
                if at_start:
                    chain.append(f"fade=t=in:st={start:.3f}:d={max(0.05, d):.3f}:alpha=1")
                else:
                    chain.append(f"fade=t=out:st={end - d:.3f}:d={max(0.05, d):.3f}:alpha=1")
        _fade(clip.get("inAppearance") or "none", in_dur, True, default_fade=True)
        _fade(clip.get("outAppearance") or "none", out_dur, False, default_fade=True)
        trans = clip.get("transition") or "none"
        if clip.get("track") == "video" and trans in ("fade", "zoom", "spin", "glitch"):
            chain.append(f"fade=t=in:st={start:.3f}:d={max(0.05, tr_dur):.3f}:alpha=1")
        if clip.get("kind") == "text":
            ta = clip.get("animation") or "none"
            if ta in ("fade", "pop", "slide"):
                chain.append(f"fade=t=in:st={start:.3f}:d=0.45:alpha=1")
        # Wipe crop (appearance or transition).
        wipe = None
        if (clip.get("inAppearance") or "") == "wipe":
            wipe = ("in", clip.get("inDirection") or "left", in_dur)
        elif (clip.get("outAppearance") or "") == "wipe":
            wipe = ("out", clip.get("outDirection") or "right", out_dur)
        elif trans == "wipe" and clip.get("track") == "video":
            wipe = ("in", clip.get("transitionDirection") or "left", tr_dur)
        wipe_offset = (0, 0)
        if wipe:
            mode, direction, d = wipe
            d = max(0.05, d)
            if mode == "in":
                p = f"clip((t-{start:.3f})/{d:.3f}\\,0\\,1)"
            else:
                p = f"clip(({end:.3f}-t)/{d:.3f}\\,0\\,1)"
            if direction in ("left", "right"):
                chain.append(f"crop=w='max(2\\,iw*({p}))':h=ih:x=0:y=0")
                if direction == "right":
                    wipe_offset = (f"({W}-overlay_w)", "0")
            else:
                chain.append(f"crop=w=iw:h='max(2\\,ih*({p}))':x=0:y=0")
                if direction == "down":
                    wipe_offset = ("0", f"({H}-overlay_h)")
        # Overlay position: centred + clip x/y (%) + slide/anim offsets.
        dx = _f(clip.get("x")) / 100 * W
        dy = _f(clip.get("y")) / 100 * H
        x_expr = f"({W}-overlay_w)/2+{dx:.1f}"
        y_expr = f"({H}-overlay_h)/2+{dy:.1f}"
        if wipe_offset[0] != 0:
            x_expr = f"({W}-overlay_w)/2+{dx:.1f}+{wipe_offset[0]}-({W}-overlay_w)/2"
            x_expr = f"{wipe_offset[0]}+{dx:.1f}"
        if wipe_offset[1] != 0:
            y_expr = f"{wipe_offset[1]}+{dy:.1f}"
        # Slide appearance/transition offsets.
        def _slide(kind, direction, d, at_start, invert=False):
            nonlocal x_expr, y_expr
            if kind != "slide":
                return
            d = max(0.05, d)
            if at_start:
                rem = f"(1-clip((t-{start:.3f})/{d:.3f}\\,0\\,1))"
            else:
                rem = f"clip((t-{end-d:.3f})/{d:.3f}\\,0\\,1)"
            sign = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
            sx, sy = sign.get(direction or "left", (-1, 0))
            if invert:
                sx, sy = -sx, -sy
            if sx:
                x_expr += f"+{sx}*{rem}*{W}"
            if sy:
                y_expr += f"+{sy}*{rem}*{H}"
        _slide(clip.get("inAppearance") or "none", clip.get("inDirection"), in_dur, True)
        _slide(clip.get("outAppearance") or "none", clip.get("outDirection"), out_dur, False)
        if clip.get("track") == "video":
            _slide(trans, clip.get("transitionDirection"), tr_dur, True, invert=True)
        if anim == "panleft":
            x_expr += f"-({prog}-0.5)*{W*0.36*amt:.1f}"
        elif anim == "panright":
            x_expr += f"+({prog}-0.5)*{W*0.36*amt:.1f}"
        elif anim == "floatup":
            y_expr += f"+(0.5-{prog})*{H*0.32*amt:.1f}"
        elif anim == "floatdown":
            y_expr += f"-(0.5-{prog})*{H*0.32*amt:.1f}"
        elif anim == "kenburns":
            x_expr += f"+({prog}-0.5)*{W*0.12*amt:.1f}"
            y_expr += f"+({prog}-0.5)*{H*0.08*amt:.1f}"
        return chain, x_expr, y_expr

    def _dip(self, clip, base_label, counter):
        """Black/white dip overlays right after the clip (editor order)."""
        W, H, fps = self.W, self.H, self.fps
        start, dur = _f(clip.get("start")), max(0.05, _f(clip.get("duration"), 1))
        end = start + dur
        dips = []
        in_dur = min(_f(clip.get("inDuration"), 0.6), dur * 0.45)
        out_dur = min(_f(clip.get("outDuration"), 0.6), dur * 0.45)
        tr_dur = min(_f(clip.get("transitionDuration"), 0.7), dur * 0.45)
        if clip.get("inAppearance") in ("black", "white"):
            dips.append((clip["inAppearance"], start, in_dur, "out"))
        if clip.get("outAppearance") in ("black", "white"):
            dips.append((clip["outAppearance"], end - out_dur, out_dur, "in"))
        if clip.get("track") == "video" and clip.get("transition") in ("black", "white"):
            dips.append((clip["transition"], start, tr_dur, "out"))
        for colour, st, d, fade_type in dips:
            counter[0] += 1
            lbl, out = f"dip{counter[0]}", f"base{counter[0]}"
            d = max(0.05, d)
            self.filters.append(
                f"color=c={colour}:s={W}x{H}:r={fps}:d={d:.3f},format=rgba,"
                f"fade=t={fade_type}:st=0:d={d:.3f}:alpha=1,"
                f"setpts=PTS+{st:.3f}/TB[{lbl}]")
            self.filters.append(
                f"[{base_label}][{lbl}]overlay=x=0:y=0"
                f":enable='between(t,{st:.3f},{st + d:.3f})':eof_action=pass[{out}]")
            base_label = out
        return base_label

    # -- captions --------------------------------------------------------
    def _ass_file(self):
        captions = [c for c in self.project.get("captions") or []
                    if str(c.get("text") or "").strip()]
        if not captions:
            return None
        style = self.project.get("captionStyle") or {}
        size = max(12, int((_f(style.get("size"), 40) / 720) * self.H))
        colour = _hex_rgb(style.get("color"), (255, 255, 255))
        bg = _hex_rgb(style.get("bg"), (0, 0, 0))
        bg_alpha = int((1 - _clamp(_f(style.get("bgOpacity"), 0.72), 0, 1)) * 255)
        align = {"top": 8, "center": 5}.get(style.get("position"), 2)
        margin_v = int(self.H * 0.06)
        font = self.font_name or "Sans"
        def _ass_colour(rgb, alpha=0):
            return f"&H{alpha:02X}{rgb[2]:02X}{rgb[1]:02X}{rgb[0]:02X}"
        def _ts(sec):
            sec = max(0, sec)
            return (f"{int(sec//3600)}:{int(sec//60)%60:02d}:"
                    f"{int(sec)%60:02d}.{int(round((sec%1)*100)):02d}")
        lines = ["[Script Info]", "ScriptType: v4.00+",
                 f"PlayResX: {self.W}", f"PlayResY: {self.H}", "",
                 "[V4+ Styles]",
                 "Format: Name, Fontname, Fontsize, PrimaryColour, BackColour, "
                 "Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV",
                 f"Style: Default,{font},{size},{_ass_colour(colour)},"
                 f"{_ass_colour(bg, bg_alpha)},-1,3,2,0,{align},"
                 f"{int(self.W*0.06)},{int(self.W*0.06)},{margin_v}", "",
                 "[Events]",
                 "Format: Layer, Start, End, Style, Text"]
        for c in captions:
            text = str(c["text"]).replace("\\", "\\\\").replace("\n", "\\N") \
                                  .replace("{", "(").replace("}", ")")
            lines.append(f"Dialogue: 0,{_ts(_f(c.get('start')))},{_ts(_f(c.get('end')))},"
                         f"Default,{text}")
        path = self.workdir / "captions.ass"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return "captions.ass"

    # -- audio -----------------------------------------------------------
    def _audio_chain(self, clip):
        kind = clip.get("kind") or ""
        mid = str(clip.get("mediaId") or "")
        if kind not in ("uploaded-audio", "uploaded-video") or mid not in self.media_paths:
            return None
        if clip.get("muted") or _f(clip.get("volume"), 1) <= 0:
            return None
        info = probe_media(self.media_paths[mid])
        if kind == "uploaded-video" and not info["hasAudio"]:
            return None
        label = self._source_label(mid, "a", clip)
        start, dur = _f(clip.get("start")), max(0.05, _f(clip.get("duration"), 1))
        s0, s1 = clip_speeds(clip)
        speed = (s0 + s1) / 2
        src_off = _f(clip.get("sourceOffset"))
        src_dur = clip_source_dur(clip)
        chain = [f"atrim=start={src_off:.3f}:end={src_off + src_dur:.3f}",
                 "asetpts=PTS-STARTPTS"]
        if clip.get("reversed"):
            chain.append("areverse")
        # atempo accepts 0.5..100 in modern FFmpeg; chain for safety <0.5.
        remaining = speed
        while remaining < 0.5:
            chain.append("atempo=0.5")
            remaining /= 0.5
        if abs(remaining - 1) > 0.001:
            chain.append(f"atempo={_clamp(remaining, 0.5, 100):.4f}")
        chain.append("aresample=48000")
        chain.append("aformat=sample_fmts=fltp:channel_layouts=stereo")
        if clip.get("noiseReduction"):
            chain.append("highpass=f=120")
        vol = _clamp(_f(clip.get("volume"), 1), 0, 1.5)
        if abs(vol - 1) > 0.001:
            chain.append(f"volume={vol:.3f}")
        chain.append(f"atrim=0:{dur:.3f}")
        chain.append("asetpts=PTS-STARTPTS")
        delay_ms = int(round(start * 1000))
        if delay_ms > 0:
            chain.append(f"adelay={delay_ms}|{delay_ms}")
        return label, chain

    # -- build -------------------------------------------------------------
    def build(self, total):
        self._split_counts = self._count_uses()
        W, H, fps = self.W, self.H, self.fps
        bg = _ffmpeg_color(self.project.get("bgColor"), "0x0a0712")
        self.filters.append(
            f"color=c={bg}:s={W}x{H}:r={fps}:d={total:.3f},format=rgba[base0]")
        base = "base0"
        counter = [0]
        clips = self.project.get("clips") or []
        order = {"video": 0, "overlay": 1, "text": 2}
        visual = [c for c in clips if c.get("track") in order]
        visual.sort(key=lambda c: (order[c["track"]], _f(c.get("start"))))
        for clip in visual:
            counter[0] += 1
            n = counter[0]
            src_label, chain = self._visual_source(clip)
            chain, x_expr, y_expr = self._transform(clip, chain)
            start, dur = _f(clip.get("start")), max(0.05, _f(clip.get("duration"), 1))
            src = f"[{src_label}]" if src_label else ""
            self.filters.append(f"{src}{','.join(chain)}[vc{n}]")
            out = f"base{n}"
            self.filters.append(
                f"[{base}][vc{n}]overlay=x='{x_expr}':y='{y_expr}'"
                f":enable='between(t,{start:.3f},{start + dur:.3f})'"
                f":eof_action=pass[{out}]")
            base = self._dip(clip, out, counter)
        ass = self._ass_file()
        final_v = base
        if ass:
            self.filters.append(
                f"[{base}]subtitles=filename={ass}:fontsdir=. [vsub]".replace(" [", "["))
            final_v = "vsub"
        self.filters.append(f"[{final_v}]fps={fps},format=yuv420p[vout]")
        # Audio: always present (silence base + mix + limiter).
        audio_labels = []
        for clip in clips:
            if clip.get("track") not in ("audio", "video"):
                continue
            got = self._audio_chain(clip)
            if not got:
                continue
            counter[0] += 1
            label, chain = got
            self.filters.append(f"[{label}]{','.join(chain)}[ac{counter[0]}]")
            audio_labels.append(f"ac{counter[0]}")
        self.filters.append(
            f"anullsrc=channel_layout=stereo:sample_rate=48000,"
            f"atrim=0:{total:.3f}[asilence]")
        mix_inputs = ["asilence"] + audio_labels
        if len(mix_inputs) == 1:
            self.filters.append("[asilence]alimiter=limit=0.95[aout]")
        else:
            self.filters.append(
                "".join(f"[{l}]" for l in mix_inputs) +
                f"amix=inputs={len(mix_inputs)}:duration=longest:normalize=0,"
                f"alimiter=limit=0.95,atrim=0:{total:.3f}[aout]")
        return self.filters


_FC_SCRIPT = None


def _filter_complex_args(script):
    global _FC_SCRIPT
    if _FC_SCRIPT is None:
        try:
            out = subprocess.run([ffmpeg_path() or "ffmpeg", "-hide_banner",
                                  "-h", "full"], capture_output=True,
                                 text=True, timeout=15)
            _FC_SCRIPT = "filter_complex_script" in (out.stdout + out.stderr)
        except Exception:
            _FC_SCRIPT = True
    if _FC_SCRIPT:
        return ["-filter_complex_script", str(script)]
    return ["-/filter_complex", str(script)]


def build_command(project, opts, media_paths, workdir, output_path):
    """(argv, filter_script_path). Filtergraph goes in a script file and
    text in textfile= files, so user text never reaches a shell/argv."""
    total = project_duration(project, opts)
    graph = _Graph(project, opts, media_paths, workdir)
    filters = graph.build(total)
    script = Path(workdir) / "filtergraph.txt"
    script.write_text(";\n".join(filters) + "\n", encoding="utf-8")
    argv = [ffmpeg_path() or "ffmpeg", "-hide_banner", "-nostdin", "-y"]
    for args in graph.inputs:
        argv += args
    # FFmpeg < 8: -filter_complex_script file. FFmpeg 9 removed it;
    # -/filter_complex file reads the graph from the same script file.
    argv += _filter_complex_args(script) + [
             "-map", "[vout]", "-map", "[aout]",
             "-t", f"{total:.3f}", "-r", str(opts["fps"])]
    if opts["format"] == "webm":
        argv += ["-c:v", "libvpx-vp9", "-b:v", f"{opts['bitrateMbps']}M",
                 "-deadline", "good", "-cpu-used", "4",
                 "-c:a", "libopus", "-b:a", "160k"]
    else:
        argv += ["-c:v", "libx264", "-preset", "veryfast",
                 "-b:v", f"{opts['bitrateMbps']}M",
                 "-maxrate", f"{opts['bitrateMbps'] * 1.5}M",
                 "-bufsize", f"{opts['bitrateMbps'] * 2}M",
                 "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "192k",
                 "-movflags", "+faststart"]
    argv += ["-progress", "pipe:1", "-nostats", str(output_path)]
    return argv, script, total


# ------------------------------------------------------------ job manager
class RenderError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def _safe_output_name(name, fmt):
    base = Path(str(name or "pikistudio")).name.strip()
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-.") or "pikistudio"
    ext = ".webm" if fmt == "webm" else ".mp4"
    if not base.lower().endswith(ext):
        base = re.sub(r"\.(mp4|webm|mov|mkv)$", "", base, flags=re.I) + ext
    return base


class JobManager:
    """Private, persisted, single-worker FIFO render queue.

    validate_path(raw, write=False) -> (Path|None, error) is injected by
    the host (KirraNAS pikistudio_allowed / desktop roots). audit(action,
    detail) and chown(path, username) and mirror(public_job) are optional
    host callbacks. mirror only ever receives a generic label — never
    owner, project name or paths (KirraNAS's shared task bar is visible
    to every signed-in user)."""

    def __init__(self, data_dir, validate_path, audit=None, chown=None,
                 mirror=None):
        self.data_dir = Path(data_dir)
        self.jobs_dir = self.data_dir / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.validate_path = validate_path
        self.audit = audit or (lambda action, detail="": None)
        self.chown = chown or (lambda path, username: None)
        self.mirror = mirror or (lambda job: None)
        self.jobs = {}
        self.lock = threading.RLock()
        self.queue = []
        self.worker = None
        self._load_existing()

    # -- persistence ---------------------------------------------------
    def _job_dir(self, job_id):
        return self.jobs_dir / job_id

    def _persist(self, job):
        try:
            d = self._job_dir(job["id"])
            d.mkdir(parents=True, exist_ok=True)
            tmp = d / "job.json.tmp"
            tmp.write_text(json.dumps(job, indent=1), encoding="utf-8")
            os.replace(tmp, d / "job.json")
        except Exception:
            pass

    def _load_existing(self):
        for jf in sorted(self.jobs_dir.glob("*/job.json")):
            try:
                job = json.loads(jf.read_text(encoding="utf-8"))
            except Exception:
                continue
            if job.get("status") in ("queued", "rendering", "uploading"):
                job["status"] = "error"
                job["error"] = ("Render was interrupted by a restart. "
                                "Start it again, or use browser export.")
                job["stage"] = "Interrupted"
                self._persist(job)
            if job.get("id"):
                self.jobs[job["id"]] = job

    def _update(self, job, **kw):
        with self.lock:
            job.update(kw)
            job["updatedAt"] = time.time()
            self._persist(job)
            self.mirror(self._public(job, generic=True))

    def _public(self, job, generic=False):
        if generic:
            return {"id": job["id"], "kind": "pikistudio-render",
                    "label": "PikiStudio render", "started": job.get("createdAt"),
                    "pct": job.get("pct", 0), "stage": job.get("stage", ""),
                    "done": job.get("status") in ("done", "error", "cancelled"),
                    "ok": job.get("status") == "done"}
        keys = ("id", "status", "stage", "pct", "etaSec", "elapsedSec",
                "estimate", "warnings", "outputPath", "outputSize",
                "actualSec", "error", "needsUpload", "stagedBytes",
                "width", "height", "fps", "format", "durationSec",
                "createdAt", "font")
        return {k: job.get(k) for k in keys}

    def _owned(self, job_id, owner, role):
        job = self.jobs.get(job_id)
        if not job or (job.get("owner") != owner and role != "admin"):
            return None
        return job

    # -- API -------------------------------------------------------------
    def create(self, owner, role, project, options, output_folder,
               output_name=None):
        if not isinstance(project, dict) or not isinstance(project.get("clips"), list):
            raise RenderError("Project JSON is missing its clips.")
        folder, err = self.validate_path(output_folder or "", write=True, owner=owner, role=role)
        if err or folder is None:
            raise RenderError(err or "Output folder is not allowed.", 403)
        if not Path(folder).is_dir():
            raise RenderError(f"Output folder does not exist: {folder}")
        opts = normalize_options(project, options)
        pf = preflight(project, options, validate_path=self.validate_path,
                       data_dir=self.data_dir, owner=owner, role=role)
        if pf["errors"]:
            raise RenderError(" ".join(pf["errors"]))
        job_id = secrets.token_hex(8)
        job = {"id": job_id, "owner": owner, "role": role,
               "status": "uploading" if pf["needsUpload"] else "ready",
               "stage": "Waiting for media upload" if pf["needsUpload"] else "Ready",
               "pct": 0, "etaSec": None, "elapsedSec": 0,
               "project": project, "options": options or {},
               "outputFolder": str(folder),
               "outputName": _safe_output_name(
                   output_name or project.get("projectName"), opts["format"]),
               "estimate": pf["estimate"], "warnings": pf["warnings"],
               "needsUpload": pf["needsUpload"], "staged": {},
               "stagedBytes": 0, "width": pf["width"], "height": pf["height"],
               "fps": pf["fps"], "format": pf["format"],
               "durationSec": pf["durationSec"], "font": pf["font"],
               "createdAt": time.time(), "updatedAt": time.time(),
               "outputPath": None, "outputSize": None, "actualSec": None,
               "error": None}
        with self.lock:
            self.jobs[job_id] = job
            self._persist(job)
            self.mirror(self._public(job, generic=True))
        self.audit("pikistudio.render.create",
                   f"{owner} job {job_id} -> {folder}")
        return self._public(job)

    def upload_media(self, job_id, owner, role, media_id, stream, length,
                     filename=""):
        job = self._owned(job_id, owner, role)
        if not job:
            raise RenderError("job not found", 404)
        if job["status"] not in ("uploading", "ready"):
            raise RenderError(f"Job is {job['status']}; media upload is closed.")
        manifest = media_manifest(job["project"])
        if media_id not in manifest:
            raise RenderError("Unknown media id for this project.", 400)
        if length is None or length <= 0:
            raise RenderError("Empty upload.", 400)
        if job["stagedBytes"] + length > MAX_STAGED_BYTES:
            raise RenderError("Staged media for one job is capped at 8 GB.", 413)
        entry = manifest[media_id]
        ext = Path(entry.get("name") or filename or "").suffix.lower()
        if not re.match(r"^\.[a-z0-9]{1,5}$", ext):
            ext = ".bin"
        safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", media_id)[:64]
        media_dir = self._job_dir(job_id) / "media"
        media_dir.mkdir(parents=True, exist_ok=True)
        dest = media_dir / f"{safe_id}{ext}"
        tmp = media_dir / f".{safe_id}.tmp"
        written = 0
        with open(tmp, "wb") as fh:
            left = length
            while left > 0:
                chunk = stream.read(min(262144, left))
                if not chunk:
                    break
                fh.write(chunk)
                written += len(chunk)
                left -= len(chunk)
        if written != length:
            tmp.unlink(missing_ok=True)
            raise RenderError("Upload incomplete — try again.", 400)
        os.replace(tmp, dest)
        with self.lock:
            job["staged"][media_id] = str(dest)
            job["stagedBytes"] += written
            remaining = [m for m in job["needsUpload"] if m not in job["staged"]]
            job["needsUpload"] = remaining
            if not remaining and job["status"] == "uploading":
                job["status"] = "ready"
                job["stage"] = "Ready"
            self._persist(job)
        return self._public(job)

    def start(self, job_id, owner, role):
        job = self._owned(job_id, owner, role)
        if not job:
            raise RenderError("job not found", 404)
        if job["status"] not in ("ready", "error", "cancelled"):
            raise RenderError(f"Job is {job['status']}; it cannot be started now.")
        if job["needsUpload"]:
            raise RenderError("Media still needs uploading: " +
                              ", ".join(job["needsUpload"]))
        # Revalidate every path at start (permissions may have changed).
        self._resolve_media(job)
        folder, err = self.validate_path(job["outputFolder"], write=True, owner=job["owner"], role=job.get("role"))
        if err or folder is None or not Path(folder).is_dir():
            raise RenderError(err or "Output folder is no longer available.", 403)
        with self.lock:
            job["status"] = "queued"
            job["stage"] = "Queued"
            job["pct"] = 0
            job["error"] = None
            job["cancelRequested"] = False
            self._persist(job)
            self.queue.append(job_id)
            self.mirror(self._public(job, generic=True))
            if not self.worker or not self.worker.is_alive():
                self.worker = threading.Thread(target=self._work, daemon=True,
                                               name="pikirender-worker")
                self.worker.start()
        self.audit("pikistudio.render.start", f"{owner} job {job_id}")
        return self._public(job)

    def get(self, job_id, owner, role):
        job = self._owned(job_id, owner, role)
        return self._public(job) if job else None

    def cancel(self, job_id, owner, role):
        job = self._owned(job_id, owner, role)
        if not job:
            raise RenderError("job not found", 404)
        with self.lock:
            job["cancelRequested"] = True
            if job["status"] in ("queued", "ready", "uploading"):
                job["status"] = "cancelled"
                job["stage"] = "Cancelled"
                if job_id in self.queue:
                    self.queue.remove(job_id)
            self._persist(job)
            self.mirror(self._public(job, generic=True))
        self.audit("pikistudio.render.cancel", f"{owner} job {job_id}")
        return self._public(job)

    # -- worker ------------------------------------------------------------
    def _resolve_media(self, job):
        """mediaId -> Path, revalidating nasPaths for the job owner."""
        manifest = media_manifest(job["project"])
        paths = {}
        for mid, entry in manifest.items():
            staged = (job.get("staged") or {}).get(mid)
            if staged and Path(staged).is_file():
                paths[mid] = Path(staged)
            elif entry.get("nasPath"):
                path, err = self.validate_path(entry["nasPath"], write=False, owner=job["owner"], role=job.get("role"))
                if err or path is None:
                    raise RenderError(
                        f"Media '{entry.get('name', mid)}': {err or 'not allowed'}", 403)
                if not Path(path).is_file():
                    raise RenderError(
                        f"Media '{entry.get('name', mid)}' not found at {entry['nasPath']}.")
                paths[mid] = Path(path)
            else:
                raise RenderError(
                    f"Media '{entry.get('name', mid)}' has not been uploaded.")
        return paths

    def _work(self):
        while True:
            with self.lock:
                if not self.queue:
                    return
                job_id = self.queue.pop(0)
                job = self.jobs.get(job_id)
            if job and job["status"] == "queued":
                self._render(job)

    def _render(self, job):
        t0 = time.time()
        workdir = self._job_dir(job["id"]) / "work"
        workdir.mkdir(parents=True, exist_ok=True)
        tmp_out = workdir / ("output" + (".webm" if job["format"] == "webm" else ".mp4"))
        try:
            self._update(job, status="rendering", stage="Preparing", pct=0,
                         etaSec=None, elapsedSec=0)
            media_paths = self._resolve_media(job)
            opts = normalize_options(job["project"], job["options"])
            argv, _script, total = build_command(
                job["project"], opts, media_paths, workdir, tmp_out)
            nice = shutil.which("nice")
            if nice:
                argv = [nice, "-n", "10"] + argv
            self._update(job, stage="Rendering")
            proc = subprocess.Popen(argv, cwd=str(workdir),
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True,
                                    start_new_session=True)
            stderr_tail = []
            def _drain():
                try:
                    for line in proc.stderr:
                        stderr_tail.append(line.rstrip())
                        del stderr_tail[:-40]
                except Exception:
                    pass
            threading.Thread(target=_drain, daemon=True).start()
            progress = {}
            cancelled = False
            for line in proc.stdout:
                if job.get("cancelRequested"):
                    cancelled = True
                    self._kill(proc)
                    break
                if "=" in line:
                    k, v = line.strip().split("=", 1)
                    progress[k] = v
                if line.startswith("progress="):
                    out_us = _f(progress.get("out_time_us") or
                                progress.get("out_time_ms"))
                    done_sec = out_us / 1_000_000 if out_us else 0
                    speed = _f(str(progress.get("speed", "")).rstrip("x"))
                    pct = int(_clamp(done_sec / total * 100, 0, 99)) if total else 0
                    eta = ((total - done_sec) / speed
                           if speed > 0.01 and total > done_sec else None)
                    self._update(job, pct=pct,
                                 etaSec=round(eta, 1) if eta is not None else None,
                                 elapsedSec=round(time.time() - t0, 1),
                                 stage="Rendering")
            proc.wait()
            for pipe in (proc.stdout, proc.stderr):
                try:
                    pipe.close()
                except Exception:
                    pass
            if cancelled or job.get("cancelRequested"):
                tmp_out.unlink(missing_ok=True)
                self._update(job, status="cancelled", stage="Cancelled",
                             elapsedSec=round(time.time() - t0, 1))
                self.audit("pikistudio.render.cancelled",
                           f"{job['owner']} job {job['id']}")
                return
            if proc.returncode != 0 or not tmp_out.is_file():
                tail = " ".join(stderr_tail[-3:])[:500]
                raise RenderError(
                    "FFmpeg could not render this project. "
                    + (tail or f"exit {proc.returncode}")
                    + " — browser export is still available.")
            self._update(job, stage="Saving to folder", pct=99)
            folder, err = self.validate_path(job["outputFolder"], write=True, owner=job["owner"], role=job.get("role"))
            if err or folder is None:
                raise RenderError(err or "Output folder is no longer allowed.", 403)
            target = Path(folder) / job["outputName"]
            staging = Path(folder) / f".pikistudio-render-{job['id']}.tmp"
            shutil.copyfile(tmp_out, staging)
            os.replace(staging, target)
            try:
                self.chown(target, job["owner"])
            except Exception:
                pass
            actual = round(time.time() - t0, 2)
            self._update(job, status="done", stage="Done", pct=100, etaSec=0,
                         elapsedSec=actual, actualSec=actual,
                         outputPath=str(target),
                         outputSize=target.stat().st_size)
            self.audit("pikistudio.render.done",
                       f"{job['owner']} -> {target} ({target.stat().st_size} bytes, {actual}s)")
        except Exception as ex:
            self._update(job, status="error", stage="Failed",
                         error=str(ex), elapsedSec=round(time.time() - t0, 1))
            self.audit("pikistudio.render.error",
                       f"{job['owner']} job {job['id']}: {ex}")

    @staticmethod
    def _kill(proc):
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            proc.wait(timeout=5)
        except Exception:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


# ------------------------------------------------------------- HTTP service
def roots_validator(roots):
    """validate_path for desktop/native/Docker service mode."""
    resolved = [Path(r).resolve() for r in roots]

    def validate(raw, write=False, owner=None, role=None):
        if not raw:
            return None, "No path given."
        path = Path(str(raw)).expanduser()
        if not path.is_absolute():
            return None, "Path must be absolute."
        path = path.resolve()
        if resolved and not any(path == r or r in path.parents for r in resolved):
            return None, ("Path is outside the folders this render service "
                          "is allowed to use (" +
                          ", ".join(str(r) for r in resolved) + ").")
        return path, ""
    return validate


def serve(host="127.0.0.1", port=8771, token="", roots=None, data_dir=None):
    """Loopback render service for native systemd / Docker installs.
    KirraNAS proxies to it with the shared token + signed-in owner;
    direct callers must present the token. Never bind beyond loopback
    unless the operator explicitly asks."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    manager = JobManager(data_dir or (Path.home() / ".pikistudio-render"),
                         roots_validator(roots or []))

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _auth(self):
            if token and self.headers.get("X-Piki-Token") != token:
                self._json({"ok": False, "error": "bad render token"}, 401)
                return None
            return (self.headers.get("X-Piki-Owner") or "local",
                    self.headers.get("X-Piki-Role") or "user")

        def _body_json(self):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw or b"{}")

        def do_GET(self):
            who = self._auth()
            if not who:
                return
            if self.path == "/api/pikistudio/render/health":
                return self._json({"ok": True, **health()})
            m = re.match(r"^/api/pikistudio/render/jobs/([a-f0-9]+)$", self.path)
            if m:
                job = manager.get(m.group(1), *who)
                return self._json({"ok": bool(job), "job": job},
                                  200 if job else 404)
            return self._json({"ok": False, "error": "not found"}, 404)

        def do_POST(self):
            who = self._auth()
            if not who:
                return
            try:
                if self.path == "/api/pikistudio/render/preflight":
                    body = self._body_json()
                    pf = preflight(body.get("project") or {},
                                   body.get("options") or {},
                                   validate_path=manager.validate_path,
                                   data_dir=manager.data_dir)
                    return self._json({"ok": pf["ok"], **pf})
                if self.path == "/api/pikistudio/render/jobs":
                    body = self._body_json()
                    job = manager.create(who[0], who[1], body.get("project") or {},
                                         body.get("options") or {},
                                         body.get("outputFolder") or "",
                                         body.get("outputName"))
                    return self._json({"ok": True, "job": job})
                m = re.match(r"^/api/pikistudio/render/jobs/([a-f0-9]+)/media/(.+)$",
                             self.path)
                if m:
                    from urllib.parse import unquote
                    length = int(self.headers.get("Content-Length", 0))
                    job = manager.upload_media(
                        m.group(1), who[0], who[1], unquote(m.group(2)),
                        self.rfile, length)
                    return self._json({"ok": True, "job": job})
                m = re.match(r"^/api/pikistudio/render/jobs/([a-f0-9]+)/(start|cancel)$",
                             self.path)
                if m:
                    length = int(self.headers.get("Content-Length", 0))
                    if length:
                        self.rfile.read(length)
                    fn = manager.start if m.group(2) == "start" else manager.cancel
                    return self._json({"ok": True, "job": fn(m.group(1), *who)})
                return self._json({"ok": False, "error": "not found"}, 404)
            except RenderError as ex:
                return self._json({"ok": False, "error": str(ex)}, ex.code)
            except Exception as ex:
                return self._json({"ok": False, "error": str(ex)}, 500)

    server = ThreadingHTTPServer((host, port), Handler)
    print(f"PikiStudio render engine {VERSION} on http://{host}:{port} "
          f"(ffmpeg: {health()['ffmpeg']})")
    server.serve_forever()


# ------------------------------------------------------------------- CLI
def cli_render(args):
    project = json.loads(Path(args.project).read_text(encoding="utf-8"))
    manifest = media_manifest(project)
    media_paths = {}
    for mid, entry in manifest.items():
        candidates = []
        if entry.get("nasPath"):
            candidates.append(Path(entry["nasPath"]))
        if args.media_dir and entry.get("name"):
            candidates.append(Path(args.media_dir) / entry["name"])
        if entry.get("name"):
            candidates.append(Path(args.project).parent / entry["name"])
        for cand in candidates:
            if cand.is_file():
                media_paths[mid] = cand.resolve()
                break
    options = {"height": args.height, "fps": args.fps, "format": args.format,
               "bitrateMbps": args.bitrate, "durationSec": args.duration}
    staged = {k: str(v) for k, v in media_paths.items()}
    pf = preflight(project, options, staged=staged,
                   data_dir=Path.home() / ".pikistudio-render")
    for w in pf["warnings"]:
        print(f"warning: {w['message']}")
    if pf["errors"]:
        for e in pf["errors"]:
            print(f"error: {e}", file=sys.stderr)
        return 2
    if pf["needsUpload"]:
        names = [manifest[m].get("name", m) for m in pf["needsUpload"]]
        print(f"error: media not found locally: {', '.join(names)} "
              "(use --media-dir)", file=sys.stderr)
        return 2
    est = pf["estimate"]
    if est.get("estSec"):
        print(f"estimate: {est['lowSec']:.0f}–{est['highSec']:.0f}s "
              f"({est['basis']}), ~{est['sizeBytes']/1e6:.1f} MB, font {pf['font']}")
    if pf["warnings"] and not args.yes:
        answer = input("Continue with these approximations? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Cancelled — nothing rendered.")
            return 1
    output = Path(args.output).expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    opts = normalize_options(project, options)
    import tempfile
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="pikirender-") as td:
        argv, _s, total = build_command(project, opts, media_paths, td,
                                        Path(td) / "output.mp4")
        print(f"rendering {pf['width']}x{pf['height']}@{pf['fps']} "
              f"{total:.1f}s -> {output}")
        proc = subprocess.Popen(argv, cwd=td, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        stderr_tail = []
        def _drain():
            for line in proc.stderr:
                stderr_tail.append(line.rstrip())
                del stderr_tail[:-40]
        threading.Thread(target=_drain, daemon=True).start()
        progress = {}
        for line in proc.stdout:
            if "=" in line:
                k, v = line.strip().split("=", 1)
                progress[k] = v
            if line.startswith("progress="):
                done = _f(progress.get("out_time_us")) / 1e6
                speed = progress.get("speed", "?")
                print(f"\r  {done:.1f}/{total:.1f}s  speed {speed}   ",
                      end="", flush=True)
        proc.wait()
        print()
        if proc.returncode != 0:
            print("\n".join(stderr_tail[-10:]), file=sys.stderr)
            return proc.returncode or 1
        shutil.copyfile(Path(td) / "output.mp4", output)
    print(f"done in {time.time()-t0:.2f}s -> {output} "
          f"({output.stat().st_size} bytes)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="PikiStudio render engine (Python + FFmpeg). "
                    "Concept and creation: Arib Mahmud.")
    ap.add_argument("--version", action="version", version=VERSION)
    ap.add_argument("--serve", action="store_true",
                    help="run the loopback render service")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8771)
    ap.add_argument("--token", default=os.environ.get("PIKI_RENDER_TOKEN", ""))
    ap.add_argument("--root", action="append", default=[],
                    help="folder the service may read/write (repeatable)")
    ap.add_argument("--data-dir", default=None)
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("render", help="render a .pikistudio.json project")
    r.add_argument("project")
    r.add_argument("--media-dir", default=None)
    r.add_argument("--output", required=True)
    r.add_argument("--height", type=int, default=1080)
    r.add_argument("--fps", type=int, default=30)
    r.add_argument("--format", default="mp4", choices=["mp4", "webm"])
    r.add_argument("--bitrate", type=float, default=12)
    r.add_argument("--duration", type=float, default=0,
                   help="minimum output seconds (editor sends its project length)")
    r.add_argument("--yes", action="store_true",
                   help="accept preflight approximation warnings")
    sub.add_parser("health", help="print engine health as JSON")
    args = ap.parse_args(argv)
    if args.serve:
        serve(args.host, args.port, args.token, args.root, args.data_dir)
        return 0
    if args.cmd == "health":
        print(json.dumps(health(benchmark(
            args.data_dir or (Path.home() / ".pikistudio-render"))), indent=1))
        return 0
    if args.cmd == "render":
        return cli_render(args)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
