"""Password health standard (Rasel, 30 Dec 2026).

Wherever a password is set/changed: live local strength meter, very
weak blocked client + server with a plain reason, Fair warned but
allowed, Essential Eight tips, confirm-match, show/hide eye kept.
Checking is local only — never sent anywhere, never logged/stored.
"""
import importlib.util
import json
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("kirranas_app", ROOT / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
SRC = (ROOT / "app.py").read_text()


def form(**kw):
    return {k: [v] for k, v in kw.items()}


class TestServerRules(unittest.TestCase):
    def err(self, pw, user="alice"):
        return app._password_error(pw, required=True, username=user)

    def test_blocked_very_weak(self):
        self.assertIn("at least 8", self.err("short"))
        self.assertIn("common/weak", self.err("password123"))
        self.assertIn("common/weak", self.err("Password1!"))
        self.assertIn("common/weak", self.err("KirraNAS2026!"))
        self.assertIn("common/weak", self.err("Sunshine2024!"))
        self.assertIn("same as the username", self.err("Alice", "alice"))
        self.assertIn("all the same character", self.err("aaaaaaaa"))
        self.assertIn("required", self.err(""))
        self.assertIsNone(app._password_error("", username="alice"))

    def test_fair_warned_but_allowed(self):
        health = app.password_health("longenough1", "admin")
        self.assertEqual(health["label"], "Fair")
        self.assertIsNone(self.err("longenough1", "admin"))

    def test_strong_and_excellent(self):
        self.assertIn(app.password_health(
            "correct horse battery staple", "rasel")["label"],
            ("Strong", "Excellent"))
        self.assertEqual(app.password_health("Tr7!kQ9#mZ2$xW", "rasel")["label"],
                         "Excellent")
        self.assertIsNone(self.err("Tr7!kQ9#mZ2$xW", "rasel"))

    def test_issues_cover_mix_username_repeat_sequence(self):
        issues = " ".join(app.password_health("alicealice", "alice")["issues"])
        self.assertIn("username", issues)
        issues = " ".join(app.password_health("abcd1234!x", "bob")["issues"])
        self.assertIn("sequences", issues)
        issues = " ".join(app.password_health("aaaBBB111", "bob")["issues"])
        self.assertIn("repeated", issues)

    def test_callers_enforce(self):
        app.DEMO = True
        r = app.user_action(form(action="create", name="newuser",
                                 password="password123", role="user"))
        self.assertFalse(r["ok"]); self.assertIn("common/weak", r["error"])
        r = app.user_action(form(action="edit", name="rasel",
                                 password="aaaaaaaa"))
        self.assertFalse(r["ok"])
        r = app.directory_action(form(action="user-create", name="bob",
                                      password="bob"), role="admin")
        self.assertFalse(r["ok"])
        r = app.directory_action(form(action="user-password", name="bob",
                                      password="qwerty123"), role="admin")
        self.assertFalse(r["ok"])
        plan, err = app.live_install_plan(
            form(disk="sdb", admin_user="admin", password="admin123",
                 password2="admin123", confirm="ERASE /dev/sdb"),
            require_password=True)
        self.assertIsNone(plan); self.assertIn("common/weak", err)

    def test_profile_change_enforces_and_confirm(self):
        # change_password is not demo-gated past DEMO check; use source
        # assertions for wiring plus unit rules above.
        self.assertIn('_password_error(new, required=True', SRC)
        self.assertIn('"New passwords do not match."', SRC)
        self.assertIn('_password_error(pw,required=True,username=user)', SRC)


class TestMeterUi(unittest.TestCase):
    def test_shared_js_once_in_portal(self):
        app.DEMO = True
        page = app.page("rasel")
        self.assertEqual(page.count("window.kirraPwHealth=function"), 1)
        self.assertNotIn("__PWHEALTH_JS__", page)
        for needle in ("Password strength:", "Weak", "Fair", "Strong",
                       "Excellent", "Essential Eight password tips",
                       "14+ characters recommended", "never reuse",
                       "MFA / passkey", "password manager", "Never share",
                       "Passwords match", "do not match yet",
                       "kirraPwHealthError"):
            self.assertIn(needle, page)

    def test_set_change_fields_marked_login_excluded(self):
        # Marked: AD provision/create/reset, create user, profile new,
        # edit user, installer admin.
        self.assertGreaterEqual(SRC.count("data-pw-health"), 8)
        self.assertIn('data-pw-username="Administrator"', SRC)
        self.assertIn('id=liPw autocomplete=new-password data-pw-health', SRC)
        self.assertIn('data-pw-confirm-for="liPw"', SRC)
        self.assertIn('data-pw-confirm-for="profileNewPw"', SRC)
        # Excluded: current password + token reveal stay unmarked.
        self.assertIn('name=current type=password required '
                      'autocomplete=current-password', SRC)
        self.assertIn('id=integrationRevealPassword type=password size=32 '
                      'placeholder="Admin password to reveal token" '
                      'autocomplete=current-password', SRC)
        # Show/hide eye kept.
        self.assertIn("function pwEyes", SRC)
        self.assertIn("function liEye", SRC)

    def test_local_only_no_network_in_meter(self):
        js = app.PASSWORD_HEALTH_JS
        for banned in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket"):
            self.assertNotIn(banned, js)

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_js_mirror_matches_python(self):
        cases = [("password123", "rasel"), ("longenough1", "admin"),
                 ("correct horse battery staple", "rasel"),
                 ("Tr7!kQ9#mZ2$xW", "rasel"), ("aaaaaaaa", "bob"),
                 ("abcd1234!x", "bob"), ("Alice", "alice")]
        stub = ("global.window=global;global.document={head:{appendChild(){}},"
                "documentElement:{},addEventListener(){},createElement:()=>({style:{},setAttribute(){}}),"
                "querySelectorAll:()=>[],readyState:'complete'};"
                "global.MutationObserver=class{observe(){}};\n")
        script = stub + app.PASSWORD_HEALTH_JS + "\nconsole.log(JSON.stringify(" \
            + json.dumps(cases) + ".map(c=>[kirraPwHealth(c[0],c[1]).score," \
            "kirraPwHealth(c[0],c[1]).label,!!kirraPwHealthError(c[0],c[1])])));"
        out = subprocess.run(["node", "-e", script], capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        for (pw, user), (score, label, blocked) in zip(
                cases, json.loads(out.stdout)):
            health = app.password_health(pw, user)
            self.assertEqual((score, label), (health["score"], health["label"]), pw)
            self.assertEqual(blocked, bool(app._password_error(
                pw, required=True, username=user)), pw)


if __name__ == "__main__":
    unittest.main()
