#!/usr/bin/env python3
"""Clear all open tabs (Rasel, 30 Dec 2026): bottom task bar 🧹.

The button is visible/enabled only while windows are open, confirms
in-app (kirraDialog via kirraConfirm, never the browser dialog)
only when more than one window would close, and closes
windows/tabs only — running jobs/tasks are never touched.
Run: python3 -m unittest tests.test_taskbar_clear -v
"""
import importlib.util
import json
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


class TestTaskbarClear(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = app.page("admin")
        if isinstance(cls.html, bytes):
            cls.html = cls.html.decode()
        m = re.search(r"let clearAllBusy=false;.*?^}", cls.html,
                      re.S | re.M)
        cls.clear_js = m.group(0) if m else ""

    def test_button_markup(self):
        self.assertIn(
            '<button id=clearTabsBtn type=button hidden disabled '
            'onclick="clearAllTabs()" title="Clear all open tabs" '
            'aria-label="Clear all open tabs">🧹</button>', self.html)
        # In the task bar, after the open-window tab strip.
        bar = self.html.split('<div id=taskbar>', 1)[1].split(
            '</div>', 1)[0]
        self.assertLess(bar.index('id=tasks'),
                        bar.index('id=clearTabsBtn'))
        self.assertLess(bar.index('id=clearTabsBtn'),
                        bar.index('id=tasklog'))

    def test_button_css_and_mobile_fit(self):
        self.assertIn("#clearTabsBtn{flex:0 0 auto;width:40px", self.html)
        self.assertIn("#clearTabsBtn[hidden]{display:none}", self.html)
        self.assertIn("#clearTabsBtn:focus-visible", self.html)
        mobile = self.html.split("@media(max-width:760px){", 1)[1]
        self.assertIn("#taskbar{gap:6px;padding:6px 8px}", mobile)
        self.assertIn("#clearTabsBtn{width:38px;height:38px", mobile)
        # Status pill can shrink instead of pushing the button off.
        self.assertIn("#tasklog{flex:0 1 auto;min-width:0", self.html)

    def test_render_tasks_syncs_visibility_and_dock(self):
        self.assertIn("const clearBtn=document.getElementById("
                      "'clearTabsBtn');", self.html)
        self.assertIn("clearBtn.hidden=!ids.length;"
                      "clearBtn.disabled=!ids.length;", self.html)
        # No active window -> no stale active dock button.
        self.assertIn("if(activeWin&&!wins[activeWin])activeWin=null;",
                      self.html)
        self.assertIn("document.querySelectorAll('.dockbtn.active')",
                      self.html)

    def test_clear_uses_in_app_confirm_only(self):
        self.assertTrue(self.clear_js, "clearAllTabs not found")
        self.assertIn("if(ids.length>1)", self.clear_js)
        self.assertIn("await kirraConfirm('Clear all open tabs'",
                      self.clear_js)
        self.assertIn("running jobs and tasks keep running",
                      self.clear_js)
        # Never the browser dialog, never the jobs API: windows only.
        self.assertIsNone(re.search(r"(?<!kirra)\bconfirm\s*\(",
                                    self.clear_js))
        self.assertNotIn("fetch(", self.clear_js)
        self.assertNotIn("post(", self.clear_js)
        self.assertNotIn("/api/jobs", self.clear_js)
        # Each window's own close button runs (timers/dialogs clean up).
        self.assertIn("w.querySelector('.winbtn.close')", self.clear_js)
        self.assertIn("close.click()", self.clear_js)
        self.assertIn("showDesktop()", self.clear_js)
        self.assertIn("renderTasks()", self.clear_js)

    def test_clear_behaviour_in_node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        harness = """
let wins={}, activeWin=null, confirms=0, confirmAnswer=true;
let desktop=0, renders=0, focused=[];
function renderTasks(){renders++;}
function showDesktop(){desktop++;activeWin=null;}
function focusWin(id){focused.push(id);activeWin=id;}
async function kirraConfirm(){confirms++;return confirmAnswer;}
function mkWin(id){const w={style:{display:'flex'},
  querySelector:()=>({click:()=>{delete wins[id];}}),
  remove:()=>{delete wins[id];}};wins[id]=w;return w;}
""" + self.clear_js + """
(async()=>{
 const out={};
 // No windows: no-op, no confirm.
 await clearAllTabs();
 out.zero={confirms,desktop,left:Object.keys(wins).length};
 // One window: closes with no confirm, lands on Desktop.
 mkWin('a');activeWin='a';
 await clearAllTabs();
 out.one={confirms,desktop,left:Object.keys(wins).length,activeWin};
 // Many windows, cancel: nothing closes, focus restored.
 mkWin('a');mkWin('b');mkWin('c');activeWin='c';
 confirmAnswer=false;
 await clearAllTabs();
 out.cancel={confirms,left:Object.keys(wins).length,focused};
 // Many windows, confirm: all close, Desktop shown.
 confirmAnswer=true;
 await clearAllTabs();
 out.all={confirms,desktop,left:Object.keys(wins).length,activeWin};
 console.log(JSON.stringify(out));
})();
"""
        with tempfile.NamedTemporaryFile(
                "w", suffix=".js", delete=False) as f:
            f.write(harness)
            path = f.name
        r = subprocess.run([node, path], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout.strip())
        self.assertEqual(out["zero"],
                         {"confirms": 0, "desktop": 0, "left": 0})
        self.assertEqual(out["one"]["confirms"], 0)
        self.assertEqual(out["one"]["left"], 0)
        self.assertEqual(out["one"]["desktop"], 1)
        self.assertIsNone(out["one"]["activeWin"])
        self.assertEqual(out["cancel"]["confirms"], 1)
        self.assertEqual(out["cancel"]["left"], 3)
        self.assertEqual(out["cancel"]["focused"], ["c"])
        self.assertEqual(out["all"]["confirms"], 2)
        self.assertEqual(out["all"]["left"], 0)
        self.assertEqual(out["all"]["desktop"], 2)
        self.assertIsNone(out["all"]["activeWin"])

    def test_demo_and_docs_carry_it(self):
        for rel in ("demo/index.html", "docs/demo/index.html"):
            demo = (ROOT / rel).read_text()
            self.assertIn('id=clearTabsBtn', demo, rel)
            self.assertIn('aria-label="Clear all open tabs"', demo, rel)
        sop = (ROOT / "docs/MENU-NAVIGATION-SOP.md").read_text()
        self.assertIn("Clear all open tabs", sop)
        changelog = (ROOT / "CHANGELOG.md").read_text()
        self.assertIn("Clear all open tabs", changelog)


if __name__ == "__main__":
    unittest.main()
