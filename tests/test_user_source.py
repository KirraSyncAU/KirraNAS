#!/usr/bin/env python3
"""User source labelling (Rasel, 30 Dec 2026).

KirraNAS is the IdP: its users are labelled Host-PAM (host Linux/PAM)
vs App-only (portal-only), both editable here; apps display them as
KirraNAS SSO. Run: python3 -m unittest tests.test_user_source -v
"""
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("kirranas_app_src", ROOT / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
app.DEMO = True
SRC = (ROOT / "app.py").read_text()


class TestUserSource(unittest.TestCase):
    def setUp(self):
        app._users_cache.update(at=0, data=None)

    def test_demo_rows_labelled_editable(self):
        users = app.list_users()
        self.assertTrue(users)
        for u in users:
            self.assertEqual(u["source"], "host")  # legacy kept
            self.assertEqual(u["source_key"], "host-pam")
            self.assertEqual(u["source_label"], "Host-PAM")
            self.assertEqual(u["managed_by"], "KirraNAS (host)")
            self.assertTrue(u["editable"])
            self.assertIn("KirraNAS SSO", u["source_note"])

    def test_portal_annotation(self):
        u = app._annotate_user_source({"name": "x", "source": "portal"})
        self.assertEqual(u["source_key"], "app-only")
        self.assertEqual(u["source_label"], "App-only")
        self.assertTrue(u["editable"])
        self.assertIn("portal-only", u["source_note"])

    def test_payload_counts_and_filter(self):
        payload = app.users_payload()
        self.assertEqual(payload["source_counts"],
                         {"host-pam": len(payload["users"]), "app-only": 0})
        self.assertEqual(payload["sources"]["host-pam"]["label"], "Host-PAM")
        self.assertEqual(payload["sources"]["app-only"]["label"], "App-only")
        self.assertEqual(app.users_payload("app-only")["users"], [])
        self.assertEqual(len(app.users_payload("host-pam")["users"]),
                         len(payload["users"]))
        # legacy filter values accepted too
        self.assertEqual(len(app.users_payload("host")["users"]),
                         len(payload["users"]))
        self.assertEqual(app.users_payload("portal")["users"], [])

    def test_ui_badge_filter_counts(self):
        for token in ("userSourceFilter", "userSourceCounts",
                      "user-source-badge", "user-source-${k}",
                      "#b8860b", "#1e7a46", "Show source",
                      "These accounts are the KirraNAS SSO source",
                      "source_label", "source_note"):
            self.assertIn(token, SRC)

    def test_audit_source_field(self):
        self.assertIn('def audit(action,detail="",source=None):', SRC)
        self.assertIn('entry["source"]=source', SRC)
        self.assertIn('"user.create",name,audit_source="host-pam"', SRC)
        self.assertIn("audit_source=_user_source_key(name)", SRC)
        self.assertIn('audit("user.delete",name+" (portal)",source="app-only")',
                      SRC)

    def test_embedded_backup_synced(self):
        embed = (ROOT / "apps/kirrabackup/app.py").read_text()
        self.assertIn("user source labelling standard", embed)
        dash = (ROOT / "apps/kirrabackup/dashboard.py").read_text()
        self.assertIn("source", dash)
        # embedded agent_tokens reveal is newer than standalone: preserved
        tokens = (ROOT / "apps/kirrabackup/agent_tokens.py").read_text()
        self.assertIn("revealable", tokens)
        manifest = (ROOT / "apps/kirrabackup/manifest.json").read_text()
        self.assertIn("kirrabackup-icon", manifest)


if __name__ == "__main__":
    unittest.main()
