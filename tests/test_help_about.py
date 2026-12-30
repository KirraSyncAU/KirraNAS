#!/usr/bin/env python3
"""Help->About standard (Rasel, 30 Dec 2026) — KirraNAS.
No separate About tab/section; About lives under Help with version/build,
GitHub repo+org, releases/updates, changelog, credit, MIT, contact,
issue link, copy system info (no secrets); version in taskbar clicks to it.
Run: python3 -m unittest tests.test_help_about -v
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = (ROOT / "app.py").read_text()


def load():
    spec = importlib.util.spec_from_file_location("kirranas_app", ROOT / "app.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TestHelpAbout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load()
        cls.help = cls.m.help_html()

    def test_version_from_version_file(self):
        self.assertEqual(self.m.KIRRANAS_VERSION,
                         (ROOT / "VERSION").read_text().strip())

    def test_about_under_help_with_all_standard_items(self):
        h = self.help
        self.assertIn("id=helpAbout", h)
        self.assertIn("About KirraNAS OS", h)
        for s in ["Version", "Build", "Rasel Mahmud", "founder",
                  "Ashi and Arizrah", "MIT", "KirraSyncAU@gmail.com",
                  "github.com/KirraSyncAU/KirraNAS",
                  "github.com/KirraSyncAU/KirraNAS/releases",
                  "CHANGELOG.md", "KirraNAS/issues",
                  "Copy system info", "no passwords, tokens or secrets"]:
            self.assertIn(s, h, s)

    def test_no_separate_about_section_in_settings(self):
        self.assertNotIn("['ℹ️ About KirraNAS','h:About KirraNAS']", SRC)
        self.assertIn("['ℹ️ About KirraNAS','#helpAbout']", SRC)
        self.assertNotIn("Version <b>0.3.0</b>", SRC)  # stale hardcoded

    def test_version_click_opens_about(self):
        self.assertIn('id=kirraVersion', SRC)
        self.assertIn('onclick="openAbout()"', SRC)
        self.assertIn("function openAbout()", SRC)


if __name__ == "__main__":
    unittest.main()
