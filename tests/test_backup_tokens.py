import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "kirrabackup"))
from agent_tokens import AgentTokenStore
from migration import migrate_config

MANIFEST = os.path.join(os.path.dirname(__file__), "..", "apps", "kirrabackup", "manifest.json")

class Tokens(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "tokens.json")
        self.store = AgentTokenStore(self.path)

    def test_create_shown_once_stored_hashed(self):
        rec, tok = self.store.create("Office-PC", "kirrabackup-windows", "admin")
        self.assertTrue(tok.startswith("kba_"))
        raw = open(self.path).read()
        self.assertNotIn(tok, raw)
        self.assertNotIn("hash", rec)
        self.assertNotIn("hash", self.store.list()[0])
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_auth_success_updates_last_used_and_audit(self):
        rec, tok = self.store.create("PC1", "kirrawatch-windows", "admin")
        got = self.store.authenticate(tok, "kirrawatch-windows", "10.0.0.5")
        self.assertEqual(got["id"], rec["id"]); self.assertEqual(got["use_count"], 1)
        events = [e["event"] for e in self.store.audit_log()]
        self.assertEqual(events, ["agent_token_created", "agent_token_used"])

    def test_wrong_scope_and_bad_token_fail(self):
        _, tok = self.store.create("PC1", "kirrabackup-windows", "admin")
        self.assertIsNone(self.store.authenticate(tok, "kirrawatch-windows"))
        self.assertIsNone(self.store.authenticate("kba_nope", "kirrabackup-windows"))

    def test_revoke_blocks_auth_and_audits(self):
        rec, tok = self.store.create("PC1", "kirrabackup-windows", "admin")
        self.assertTrue(self.store.revoke(rec["id"], "admin"))
        self.assertIsNone(self.store.authenticate(tok, "kirrabackup-windows"))
        self.assertIn("agent_token_revoked", [e["event"] for e in self.store.audit_log()])

    def test_unknown_type_and_empty_name_rejected(self):
        with self.assertRaises(ValueError): self.store.create("x", "nope", "a")
        with self.assertRaises(ValueError): self.store.create(" ", "kirrabackup-windows", "a")

    def test_rate_limit_lockout(self):
        _, tok = self.store.create("PC1", "kirrabackup-windows", "admin")
        for _ in range(10):
            self.store.authenticate("kba_bad", "kirrabackup-windows", "10.0.0.9")
        self.assertIsNone(self.store.authenticate(tok, "kirrabackup-windows", "10.0.0.9"))
        self.assertIsNotNone(self.store.authenticate(tok, "kirrabackup-windows", "10.0.0.10"))

class Migration(unittest.TestCase):
    OLD = {"jobs": [{"name": "Documents", "type": "folder", "source": "/home/u/Documents",
                     "destination": "remote:backups/documents", "mode": "incremental",
                     "schedule": "daily", "time": "03:00", "exclude": ["*.tmp"],
                     "bwlimit": "10M", "transfers": 4, "custom_old_field": 7},
                    {"name": "Documents", "source": "/a", "destination": "/b"}],
           "rclone_path": "/usr/bin/rclone"}

    def test_old_jobs_preserved(self):
        new = migrate_config(self.OLD)
        self.assertEqual(new["version"], 2)
        j = new["jobs"][0]
        self.assertEqual((j["source"], j["destination"], j["bwlimit"], j["transfers"]),
                         ("/home/u/Documents", "remote:backups/documents", "10M", 4))
        self.assertEqual(j["legacy"]["custom_old_field"], 7)
        self.assertEqual(new["settings"]["rclone_path"], "/usr/bin/rclone")
        self.assertNotEqual(new["jobs"][0]["id"], new["jobs"][1]["id"])

    def test_idempotent(self):
        once = migrate_config(self.OLD)
        self.assertEqual(migrate_config(once), once)

class Manifest(unittest.TestCase):
    def test_default_section_not_default_install(self):
        m = json.load(open(MANIFEST))
        self.assertEqual(m["section"], "default")
        self.assertFalse(m["default_install"])
        self.assertEqual(m["data_dir"], "/srv/kirra-apps/kirrabackup")
        self.assertEqual(set(m["install_modes"]), {"native", "docker", "lxc"})
        self.assertTrue(m["gatekeeper"]["sso"] and m["gatekeeper"]["first_run_wizard"])
        self.assertTrue(m["uninstall"]["keep_data_option"])

if __name__ == "__main__":
    unittest.main()

class KirraBackupAppDropIn(unittest.TestCase):
    """Shipped apps/kirrabackup/app.py: migration + wizard/own login."""
    def _load_app(self):
        import importlib.util
        path = os.path.join(os.path.dirname(__file__), "..",
                            "apps", "kirrabackup", "app.py")
        spec = importlib.util.spec_from_file_location("kb_app_test", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_load_migrates_preserving_jobs_settings_and_original(self):
        from pathlib import Path
        kb = self._load_app()
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config.json"
            cfg.write_text(json.dumps({
                "jobs": [{"name": "Docs", "source": "/home/u",
                          "destination": "remote:docs", "custom": 1}],
                "rclone_path": "/usr/bin/rclone"}))
            kb.CFG_PATH = cfg
            kb.STATE_PATH = Path(td) / "state.json"
            kb.load_config()
            self.assertEqual(kb.CFG["version"], 2)
            self.assertEqual(kb.CFG["jobs"][0]["destination"], "remote:docs")
            self.assertEqual(kb.CFG["jobs"][0]["legacy"]["custom"], 1)
            self.assertEqual(kb.CFG["settings"]["rclone_path"],
                             "/usr/bin/rclone")
            self.assertTrue((Path(td) / "config.json.pre-migration.bak").exists())
            # first-run wizard + own login (username case-insensitive,
            # password case-sensitive), jobs untouched by setup
            self.assertFalse(kb.setup_done())
            self.assertTrue(kb.setup_own_login("Admin", "secret123")["ok"])
            self.assertTrue(kb.setup_done())
            self.assertTrue(kb.check_own_login("admin", "secret123"))
            self.assertFalse(kb.check_own_login("admin", "SECRET123"))
            self.assertTrue(kb.login_required(""))
            tok = kb.new_session("Admin")
            self.assertFalse(kb.login_required(
                f"kirrabackup_session={tok}"))
            self.assertEqual(len(kb.CFG["jobs"]), 1)
            job = kb.Handler.clean_job({"name": "Docs", "source": "/a",
                                        "destination": "/b", "id": "docs",
                                        "legacy": {"custom": 1}})
            self.assertEqual(job["legacy"]["custom"], 1)
