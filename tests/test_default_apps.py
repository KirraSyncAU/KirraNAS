"""KirraBackup default, KirraNVR not (Rasel, 30 Dec 2026)."""
import unittest
from pathlib import Path
import app

class DefaultAppsTests(unittest.TestCase):
    def test_backup_default_nvr_not(self):
        self.assertIn("kirrabackup", app.DEFAULT_INSTALLED_BUNDLES)
        self.assertNotIn("kirranvr", app.DEFAULT_INSTALLED_BUNDLES)
        self.assertIn("kirrabackup", app.KIRRA_BUNDLE_IDS)
        self.assertIn("kirranvr", app.KIRRA_BUNDLE_IDS)
        kb = next(b for b in app.BUNDLES if b["id"] == "kirrabackup")
        self.assertIn("Default installed", kb["description"])
        self.assertNotIn("not installed by default", kb["description"])

    def test_left_menu_backup_in_nvr_out(self):
        src = Path(app.__file__).read_text()
        self.assertIn("data-win=backup", src)
        self.assertNotIn("data-win=nvr", src)
        self.assertEqual(app.LEFT_MENU_APP_IDS, ("kirrabackup",))
        self.assertNotIn("kirranvr", app.DASHBOARD_ALWAYS_BUNDLES)

    def test_plan_and_modes(self):
        self.assertEqual(app._default_install_plan({}),
                         ["nextcloud-onlyoffice", "kirraphotos-app",
                          "kirrabackup"])
        self.assertEqual(app._default_install_mode("kirrabackup"), "native")
        self.assertEqual(app._default_install_mode("kirraphotos-app"), "docker")
        # existing backup install preserved: not in plan again
        plan = app._default_install_plan(
            {"kirrabackup": {"installed": True}})
        self.assertNotIn("kirrabackup", plan)

    def test_plan_nas_only_backup_only(self):
        old = app.NAS_ONLY
        try:
            app.NAS_ONLY = True
            self.assertEqual(app._default_install_plan({}), ["kirrabackup"])
        finally:
            app.NAS_ONLY = old

    def test_dashboard_nvr_only_when_installed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            cards = app.dashboard_bundle_apps(
                {}, {}, apps_dir=td, port_open=lambda p: False)
            self.assertNotIn("kirranvr", [c["id"] for c in cards])

if __name__ == "__main__":
    unittest.main()
