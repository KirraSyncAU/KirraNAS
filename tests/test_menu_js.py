#!/usr/bin/env python3
"""Menu regression (Rasel, 30 Dec 2026): after refresh no menu opened.

Root cause: an extra ']' in the settings module sections list
(Help->About move) made the whole main <script> a SyntaxError, so
openModule/toggleMenu/etc. were never defined and every menu click
did nothing. The Help->About copy-info script also rendered a
literal newline inside join('...'), breaking that script block.

These tests render the demo page, syntax-check every script block
with node (when available), and assert every onclick handler name
used in the page is defined in the page scripts.
Run: python3 -m unittest tests.test_menu_js -v
"""
import importlib.util
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("kirranas_app", ROOT / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
app.DEMO = True


class TestMenuJs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = app.page("admin")
        if isinstance(cls.html, bytes):
            cls.html = cls.html.decode()
        cls.scripts = re.findall(r"<script[^>]*>(.*?)</script>", cls.html, re.S)

    def test_page_has_scripts_and_menus(self):
        self.assertGreaterEqual(len(self.scripts), 2)
        for name in ("openModule", "toggleMenu", "showDesktop", "setMenu"):
            self.assertIn(f"onclick=\"{name}(", self.html)
            self.assertRegex("\n".join(self.scripts),
                             rf"function {name}\s*\(")

    def test_no_extra_bracket_in_settings_sections(self):
        self.assertNotIn("'h:🌐 Remote Access']]]}", self.html)
        self.assertIn("'h:🌐 Remote Access']]},", self.html)

    def test_copy_sysinfo_join_escaped(self):
        self.assertIn(r"].join('\n');const done", self.html)

    def test_every_script_block_parses(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available for JS syntax check")
        for i, script in enumerate(self.scripts):
            with tempfile.NamedTemporaryFile(
                    "w", suffix=".js", delete=False) as f:
                f.write(script)
                path = f.name
            r = subprocess.run([node, "--check", path],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0,
                             f"script block {i} syntax error:\n{r.stderr}")

    def test_onclick_handlers_defined(self):
        js = "\n".join(self.scripts)
        handlers = set(re.findall(r'onclick="([A-Za-z_$][\w$]*)\(', self.html))
        self.assertTrue(handlers)
        missing = [h for h in sorted(handlers)
                   if not re.search(rf"(function {h}\s*\(|"
                                    rf"(?:var|let|const) {h}\s*=|"
                                    rf"window\.{h}\s*=)", js)]
        self.assertEqual(missing, [],
                         f"onclick handlers not defined: {missing}")


if __name__ == "__main__":
    unittest.main()
