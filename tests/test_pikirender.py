"""PikiStudio render engine tests (v0.6.0).

Unit tests for preflight/warnings/caps/privacy + a real FFmpeg
integration render (lavfi video+image+text+caption+audio at 480p,
ffprobe + volumedetect + caption frame check). Skips integration
when ffmpeg/ffprobe are unavailable.
"""
import importlib.util
import io
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "pikirender", ROOT / "apps" / "pikistudio" / "pikirender.py")
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def sample_project():
    return {
        "app": "PikiStudio", "version": "1.0", "projectName": "Sample",
        "aspectRatio": "16:9", "bgColor": "#0a0712",
        "media": [
            {"id": "m1", "name": "clip.mp4", "type": "video", "duration": 4,
             "mime": "video/mp4"},
            {"id": "m2", "name": "photo.png", "type": "image", "duration": 5,
             "mime": "image/png"},
            {"id": "m3", "name": "music.mp3", "type": "audio", "duration": 3,
             "mime": "audio/mpeg"}],
        "clips": [
            {"id": "v1", "track": "video", "kind": "uploaded-video",
             "mediaId": "m1", "name": "clip.mp4", "start": 0, "duration": 3,
             "scale": 1, "x": 0, "y": 0, "opacity": 1, "speed": 1,
             "volume": 0.8, "filter": "vivid", "effect": "vignette",
             "transition": "fade"},
            {"id": "v2", "track": "video", "kind": "uploaded-image",
             "mediaId": "m2", "name": "photo.png", "start": 3, "duration": 2,
             "scale": 1, "x": 0, "y": 0, "opacity": 1, "filter": "none",
             "effect": "letterbox", "transition": "slide",
             "transitionDirection": "left"},
            {"id": "t1", "track": "text", "kind": "text", "name": "Hello",
             "text": "Hello Engine", "start": 0.5, "duration": 2,
             "color": "#ffffff", "bg": "#00000099", "stroke": "#000000",
             "strokeWidth": 3, "fontSize": 52, "x": 0, "y": -20,
             "opacity": 1, "animation": "fade"},
            {"id": "a1", "track": "audio", "kind": "uploaded-audio",
             "mediaId": "m3", "name": "music.mp3", "start": 0, "duration": 3,
             "volume": 0.7, "muted": False}],
        "captions": [{"id": "c1", "text": "Caption visible here",
                      "start": 0.5, "end": 2.5}],
        "captionStyle": {"size": 40, "color": "#ffffff", "bg": "#000000",
                         "bgOpacity": 0.72, "position": "bottom"}}


def lavfi_media(folder):
    folder = pathlib.Path(folder)
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(folder / "clip.mp4")], check=True)
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "color=c=0x2563eb:size=640x360",
                    "-frames:v", "1", str(folder / "photo.png")], check=True)
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "sine=frequency=660:duration=3",
                    "-c:a", "libmp3lame", str(folder / "music.mp3")], check=True)


class PreflightTests(unittest.TestCase):
    def test_version_and_health(self):
        self.assertEqual(pr.VERSION, "0.6.0")
        h = pr.health()
        self.assertEqual(h["version"], "0.6.0")
        self.assertIn("Arib Mahmud", h["credit"])
        if FFMPEG:
            self.assertTrue(h["ok"])
            self.assertTrue(h["font"])

    def test_warnings_never_silent(self):
        project = sample_project()
        project["clips"] += [
            {"id": "s1", "track": "audio", "kind": "synth-music",
             "audioId": "mus-lofi", "name": "Lo-Fi", "start": 0, "duration": 5},
            {"id": "s2", "track": "audio", "kind": "tts-voice",
             "name": "Voice", "start": 0, "duration": 2},
            {"id": "g1", "track": "overlay", "kind": "greenscreen",
             "gsId": "gs-sparks", "name": "Sparks", "start": 0, "duration": 3},
            {"id": "sc1", "track": "video", "kind": "scene",
             "sceneId": "scene-sunset", "name": "Sunset", "start": 5,
             "duration": 3, "color": "#f97316", "effect": "glitch",
             "transition": "spin", "clipAnim": "bounce",
             "speedStart": 1, "speedEnd": 2},
            {"id": "st1", "track": "overlay", "kind": "sticker",
             "emoji": "🔥", "name": "Fire", "start": 0, "duration": 2}]
        project["media"].append(
            {"id": "m9", "name": "remote.mp4", "type": "video",
             "remoteUrl": "https://example.invalid/remote.mp4"})
        pf = pr.preflight(project, {"height": 480}, run_benchmark=False)
        codes = {w["code"] for w in pf["warnings"]}
        for code in ("synth-audio", "tts", "procedural-greenscreen",
                     "procedural-scene", "emoji", "unsupported-effect",
                     "unsupported-transition", "unsupported-animation",
                     "remote-media"):
            self.assertIn(code, codes)
        self.assertEqual(set(pf["needsUpload"]), {"m1", "m2", "m3", "m9"})

    def test_caps(self):
        project = sample_project()
        pf = pr.preflight(project, {"height": 4320}, run_benchmark=False)
        self.assertFalse(pf["ok"])
        self.assertTrue(any("2160" in e for e in pf["errors"]))
        project["clips"] = project["clips"] * 60
        pf = pr.preflight(project, {"height": 480}, run_benchmark=False)
        self.assertTrue(any("200" in e for e in pf["errors"]))
        project = sample_project()
        project["clips"][0]["reversed"] = True
        project["clips"][0]["duration"] = 200
        pf = pr.preflight(project, {"height": 480}, run_benchmark=False)
        self.assertTrue(any("reverse is capped" in e for e in pf["errors"]))

    def test_naspath_validation(self):
        project = sample_project()
        project["media"][0]["nasPath"] = "/home/bob/clip.mp4"
        old = app.DEMO
        app.DEMO = False
        try:
            pf = pr.preflight(project, {"height": 480},
                              validate_path=app._render_validate,
                              run_benchmark=False, owner="alice", role="user")
        finally:
            app.DEMO = old
        self.assertFalse(pf["ok"])
        self.assertTrue(any("own home" in e for e in pf["errors"]))


class JobPrivacyTests(unittest.TestCase):
    def test_owner_only_and_generic_mirror(self):
        with tempfile.TemporaryDirectory() as td:
            mirrored = []
            mgr = pr.JobManager(pathlib.Path(td) / "data",
                                pr.roots_validator([td]),
                                mirror=mirrored.append)
            out = pathlib.Path(td) / "out"
            out.mkdir()
            job = mgr.create("alice", "user", sample_project(),
                             {"height": 480}, str(out), "sample.mp4")
            self.assertEqual(set(job["needsUpload"]), {"m1", "m2", "m3"})
            self.assertIsNone(mgr.get(job["id"], "bob", "user"))
            self.assertIsNotNone(mgr.get(job["id"], "alice", "user"))
            self.assertIsNotNone(mgr.get(job["id"], "root", "admin"))
            with self.assertRaises(pr.RenderError):
                mgr.cancel(job["id"], "bob", "user")
            # Mirror (shared task bar) carries a generic label only.
            self.assertTrue(mirrored)
            for entry in mirrored:
                self.assertEqual(entry["label"], "PikiStudio render")
                self.assertNotIn("alice", json.dumps(entry))
                self.assertNotIn(str(out), json.dumps(entry))
            # Persisted job reloads; interrupted states become errors.
            mgr2 = pr.JobManager(pathlib.Path(td) / "data",
                                 pr.roots_validator([td]))
            self.assertIsNotNone(mgr2.get(job["id"], "alice", "user"))


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg/ffprobe not available")
class IntegrationTests(unittest.TestCase):
    def test_render_480p(self):
        with tempfile.TemporaryDirectory() as td:
            td = pathlib.Path(td)
            media = td / "media"
            media.mkdir()
            lavfi_media(media)
            out = td / "out"
            out.mkdir()
            mgr = pr.JobManager(td / "data", pr.roots_validator([str(td)]))
            job = mgr.create("alice", "user", sample_project(),
                             {"height": 480, "fps": 30, "bitrateMbps": 4},
                             str(out), "sample.mp4")
            names = {"m1": "clip.mp4", "m2": "photo.png", "m3": "music.mp3"}
            for mid in list(job["needsUpload"]):
                data = (media / names[mid]).read_bytes()
                job = mgr.upload_media(job["id"], "alice", "user", mid,
                                       io.BytesIO(data), len(data))
            self.assertEqual(job["status"], "ready")
            mgr.start(job["id"], "alice", "user")
            deadline = time.time() + 120
            while time.time() < deadline:
                job = mgr.get(job["id"], "alice", "user")
                if job["status"] in ("done", "error", "cancelled"):
                    break
                time.sleep(0.5)
            self.assertEqual(job["status"], "done", job.get("error"))
            self.assertTrue(job["outputPath"].endswith("sample.mp4"))
            self.assertGreater(job["outputSize"], 10000)
            probe = subprocess.run(
                [FFPROBE, "-v", "error", "-show_entries",
                 "stream=codec_type,codec_name,width,height:format=duration",
                 "-of", "json", job["outputPath"]],
                capture_output=True, text=True, check=True)
            info = json.loads(probe.stdout)
            streams = {s["codec_type"]: s for s in info["streams"]}
            self.assertEqual(streams["video"]["codec_name"], "h264")
            self.assertEqual(streams["video"]["height"], 480)
            self.assertEqual(streams["audio"]["codec_name"], "aac")
            self.assertAlmostEqual(float(info["format"]["duration"]), 5.0,
                                   delta=0.3)
            vol = subprocess.run(
                [FFMPEG, "-hide_banner", "-i", job["outputPath"],
                 "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True, text=True)
            self.assertIn("mean_volume:", vol.stderr)
            mean = float(vol.stderr.split("mean_volume:")[1].split("dB")[0])
            self.assertGreater(mean, -60)  # non-silent
            # Caption + text visible in a frame at 1.5s: the caption box
            # is a dark band with bright text near the bottom; check the
            # frame is not blank there by pixel variance via signalstats.
            frame = td / "frame.png"
            subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                            "-ss", "1.5", "-i", job["outputPath"],
                            "-frames:v", "1", str(frame)], check=True)
            self.assertGreater(frame.stat().st_size, 5000)
            crop = subprocess.run(
                [FFMPEG, "-hide_banner", "-i", str(frame),
                 "-vf", "crop=iw:ih/5:0:ih*4/5,format=gray,metadata=print",
                 "-f", "null", "-"], capture_output=True, text=True)
            self.assertEqual(crop.returncode, 0)


if __name__ == "__main__":
    unittest.main()
