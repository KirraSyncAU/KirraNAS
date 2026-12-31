"""KirraNVR amd64 ISO overlay (Rasel, 31 Dec 2026).

Plain KirraNAS: KirraNVR chosen-only, no left menu, not default.
KirraNVR ISO (iso-overlay.json default_app=kirranvr): default-installed
native/offline, left menu + dashboard visible, branded login/icon,
uninstall/opt-out respected. Agent download EXE+MSI only, not hosted
plainly until real files are placed in /opt/kirranvr/downloads/.
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app

ROOT = Path(__file__).resolve().parent.parent
OVERLAY = {"app_name": "KirraNVR", "app_slug": "kirranvr",
           "default_app": "kirranvr", "default_app_version": "0.3.15",
           "app_port": 8770, "base": "kirranas",
           "version": "0.3.15", "arch": "amd64"}


class OverlayCase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.manifest = Path(self.td.name) / "iso-overlay.json"
        self.manifest.write_text(json.dumps(OVERLAY))
        self.env = mock.patch.dict(
            os.environ, {"KIRRANAS_ISO_OVERLAY": str(self.manifest)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()


class PlainKirraNasUnchangedTests(unittest.TestCase):
    def test_no_overlay_no_default_no_left_menu(self):
        with mock.patch.dict(os.environ, {"KIRRANAS_ISO_OVERLAY": "/nonexistent/x.json"}):
            # ROOT/iso-overlay.json must not exist in the repo either
            self.assertFalse((ROOT / "iso-overlay.json").exists())
            self.assertEqual(app.overlay_default_app_id(), "")
            self.assertNotIn("kirranvr", app.effective_default_installed_bundles())
            self.assertEqual(app.left_menu_app_ids(), ("kirrabackup",))
            self.assertEqual(app.overlay_dock_html(), "")
            self.assertNotIn("kirranvr", app._default_install_plan({}))
            self.assertTrue(app.optional_bundle_not_installed("kirranvr")
                            or app.DEMO)


class KirraNvrIsoOverlayTests(OverlayCase):
    def test_overlay_consumed(self):
        self.assertEqual(app.overlay_default_app_id(), "kirranvr")
        self.assertEqual(app.overlay_app_name(), "KirraNVR")
        self.assertIn("kirranvr", app.effective_default_installed_bundles())
        self.assertIn("kirranvr", app.left_menu_app_ids())
        dock = app.overlay_dock_html()
        self.assertIn("data-win=overlay-app", dock)
        self.assertIn("/gate/kirranvr", dock)
        self.assertIn("/app-icon", dock)
        self.assertFalse(app.optional_bundle_not_installed("kirranvr"))

    def test_plan_native_and_dashboard_visible(self):
        plan = app._default_install_plan({})
        self.assertEqual(plan[-1], "kirranvr")
        self.assertEqual(app._default_install_mode("kirranvr"), "native")
        with tempfile.TemporaryDirectory() as td:
            cards = app.dashboard_bundle_apps(
                {}, {}, apps_dir=td, port_open=lambda p: False)
            self.assertIn("kirranvr", [c["id"] for c in cards])

    def test_icon_is_kirranvr_camera_icon(self):
        icon = app.overlay_icon_file()
        self.assertIsNotNone(icon)
        self.assertIn("kirranvr", str(icon))
        self.assertTrue((ROOT / "assets/kirranvr-icon.svg").is_file())

    def test_ensure_installs_overlay_once_and_respects_optout(self):
        cfg = {}
        started = []

        def fake_start(bid, mode="docker"):
            started.append((bid, mode))
            return {"ok": True, "job": "j"}

        with mock.patch.object(app, "config", lambda: cfg), \
             mock.patch.object(app, "save_json", lambda p, d: None), \
             mock.patch.object(app, "is_live_mode", lambda: False), \
             mock.patch.object(app, "start_bundle_install", fake_start), \
             mock.patch.object(app, "_default_install_plan",
                               lambda apps=None: ["kirranvr"]):
            self.assertTrue(app.ensure_default_apps())
            self.assertEqual(started, [("kirranvr", "native")])
            self.assertTrue(cfg["overlay_default_app_attempted_kirranvr"])
            # second boot: attempted (e.g. after uninstall) -> no reinstall
            started.clear()
            self.assertFalse(app.ensure_default_apps())
            self.assertEqual(started, [])
        # explicit opt-out
        cfg2 = {"overlay_default_app_install": False}
        started.clear()
        with mock.patch.object(app, "config", lambda: cfg2), \
             mock.patch.object(app, "save_json", lambda p, d: None), \
             mock.patch.object(app, "is_live_mode", lambda: False), \
             mock.patch.object(app, "start_bundle_install", fake_start):
            app.ensure_default_apps()
            self.assertNotIn(("kirranvr", "native"), started)


class EmbeddedKirraNvrTests(unittest.TestCase):
    def test_embedded_server_version_stamped(self):
        self.assertEqual((ROOT / "apps/kirranvr/VERSION").read_text().strip(),
                         "0.3.15")
        src = (ROOT / "apps/kirranvr/app.py").read_text()
        self.assertIn('VERSION = "0.3.15"', src)
        # EXE/MSI only agent panel, real hashes, no build-kit download
        self.assertIn("KirraNVRAgent-Setup-0.3.7.exe", src)
        self.assertIn("KirraNVRAgent-0.3.7.msi", src)
        self.assertIn("8d24045473342fcdc6ebcdc8dd368ff7a347c2ed9a558c15652105ea27d323b9", src)
        self.assertIn("98fecf4d28fde3ab30ffe49617472aed33f436ce345e8166aac697c4d3ba1aef", src)
        self.assertIn("not hosted on this KirraNVR yet", src)
        self.assertNotIn("/api/agent/buildkit", src)
        # no fake installers shipped
        dl = ROOT / "apps/kirranvr/downloads"
        self.assertEqual([p.name for p in dl.iterdir()], ["README.md"])
        self.assertIn("/opt/kirranvr/downloads",
                      (dl / "README.md").read_text())

    def test_native_install_offline_embedded_first(self):
        import inspect
        src = inspect.getsource(app.install_bundle_native)
        self.assertLess(src.index("embedded"), src.index("raw.githubusercontent"))
        self.assertIn("already present (python3, ffmpeg)", src)
        unit = app._kirranvr_native_unit("/srv/x/data", "192.168.1.2",
                                         {"client_id": "c", "client_secret": "s"})
        self.assertIn("KIRRANVR_DOWNLOADS_DIR=/opt/kirranvr/downloads", unit)
        self.assertIn("KIRRANVR_OIDC_ISSUER=https://192.168.1.2:8768", unit)

    def test_build_iso_kirranvr_overlay(self):
        script = (ROOT / "build-iso.sh").read_text()
        for frag in ("apps/kirranvr", "ffmpeg", "avahi-utils",
                     "KirraNVRAgent-Setup-0.3.7.exe",
                     "8d24045473342fcdc6ebcdc8dd368ff7a347c2ed9a558c15652105ea27d323b9",
                     "98fecf4d28fde3ab30ffe49617472aed33f436ce345e8166aac697c4d3ba1aef",
                     "/opt/kirranvr/downloads", "kirranvr-icon.svg",
                     "default_app_version", "refusing to bake"):
            self.assertIn(frag, script)
        out = subprocess.run(
            ["bash", "build-iso.sh", "--dry-run", "--arch=amd64",
             "--version=0.3.15", "--app-name=KirraNVR",
             "--app-slug=kirranvr", "--app-icon=assets/kirranvr-icon.svg",
             "--default-app=kirranvr", "--app-port=8770"],
            cwd=ROOT, capture_output=True, text=True, timeout=60).stdout
        self.assertIn("kirranvr-0.3.15-amd64.iso", out)
        self.assertIn("VERSION 0.3.15", out)
        self.assertIn("ffmpeg", out)
        self.assertIn("agent EXE: absent", out)
        self.assertIn("/opt/kirranvr/downloads/", out)


if __name__ == "__main__":
    unittest.main()
