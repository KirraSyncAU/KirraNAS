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
        rec, tok = self.store.create("PC1", "kirrabackup-windows", "admin")
        got = self.store.authenticate(tok, "kirrabackup-windows", "10.0.0.5")
        self.assertEqual(got["id"], rec["id"]); self.assertEqual(got["use_count"], 1)
        events = [e["event"] for e in self.store.audit_log()]
        self.assertEqual(events, ["agent_token_created", "agent_token_used"])

    def test_wrong_scope_and_bad_token_fail(self):
        _, tok = self.store.create("PC1", "kirrabackup-windows", "admin")
        self.assertIsNone(self.store.authenticate(tok, "unknown-scope"))
        self.assertIsNone(self.store.authenticate("kba_nope", "kirrabackup-windows"))

    def test_no_kirrawatch_minting_legacy_kwa_fails(self):
        # KirraNAS mints only for agents connecting TO KirraNAS;
        # KirraWatch generates its own token.
        from agent_tokens import AGENT_TYPES
        self.assertNotIn("kirrawatch-windows", AGENT_TYPES)
        with self.assertRaises(ValueError):
            self.store.create("PC1", "kirrawatch-windows", "admin")
        # A legacy kwa_ token already in the store must fail auth
        # under every scope and be ignored safely (still listed so an
        # admin can revoke it).
        import hashlib
        legacy = "kwa_legacy-token-value"
        json.dump({"tokens": [{"id": "legacy1", "name": "Old PC",
                               "agent_type": "kirrawatch-windows",
                               "hash": hashlib.sha256(legacy.encode()).hexdigest(),
                               "created_at": 1, "created_by": "admin",
                               "last_used_at": None, "use_count": 0,
                               "revoked_at": None}], "audit": []},
                  open(self.path, "w"))
        self.assertIsNone(self.store.authenticate(legacy, "kirrawatch-windows"))
        self.assertIsNone(self.store.authenticate(legacy, "kirrabackup-windows"))
        self.assertEqual(self.store.list()[0]["id"], "legacy1")
        self.assertTrue(self.store.revoke("legacy1", "admin"))

    def test_revoke_blocks_auth_and_audits(self):
        rec, tok = self.store.create("PC1", "kirrabackup-windows", "admin")
        self.assertTrue(self.store.revoke(rec["id"], "admin"))
        self.assertIsNone(self.store.authenticate(tok, "kirrabackup-windows"))
        self.assertIn("agent_token_revoked", [e["event"] for e in self.store.audit_log()])

    def test_unknown_type_and_empty_name_rejected(self):
        with self.assertRaises(ValueError): self.store.create("x", "nope", "a")
        with self.assertRaises(ValueError): self.store.create(" ", "kirrabackup-windows", "a")

    def test_reveal_current_and_rotate(self):
        rec, tok = self.store.create("PC1", "kirrabackup-windows", "admin")
        self.assertTrue(rec["revealable"])
        self.assertNotIn("enc", self.store.list()[0])
        got, why = self.store.reveal(rec["id"], "admin")
        self.assertEqual(got, tok)
        rec2, tok2 = self.store.rotate(rec["id"], "admin")
        self.assertNotEqual(tok2, tok)
        self.assertIsNone(self.store.authenticate(tok, "kirrabackup-windows"))
        self.assertIsNotNone(self.store.authenticate(tok2, "kirrabackup-windows"))
        got2, _ = self.store.reveal(rec["id"], "admin")
        self.assertEqual(got2, tok2)
        events = [e["event"] for e in self.store.audit_log()]
        self.assertIn("agent_token_revealed", events)
        self.assertIn("agent_token_rotated", events)
        raw = open(self.path).read()
        self.assertNotIn(tok2, raw)
        self.assertEqual(os.stat(self.path + ".key").st_mode & 0o777, 0o600)

    def test_legacy_hashed_cannot_reveal(self):
        import hashlib
        legacy = "kba_legacy-hashed-only"
        json.dump({"tokens": [{"id": "old1", "name": "Old PC",
                               "agent_type": "kirrabackup-windows",
                               "hash": hashlib.sha256(legacy.encode()).hexdigest(),
                               "created_at": 1, "created_by": "admin",
                               "last_used_at": None, "use_count": 0,
                               "revoked_at": None}], "audit": []},
                  open(self.path, "w"))
        self.assertFalse(self.store.list()[0]["revealable"])
        got, why = self.store.reveal("old1", "admin")
        self.assertIsNone(got); self.assertIn("cannot show", why)
        # rotate enables reveal
        rec, tok = self.store.rotate("old1", "admin")
        self.assertTrue(rec["revealable"])
        self.assertEqual(self.store.reveal("old1", "admin")[0], tok)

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
        self.assertEqual(m["version"], "0.3.8")
        self.assertNotIn("version_note", m)
        for mod in ("engine.py", "dashboard.py", "help_images.py",
                    "kirrabackup_service.py"):
            self.assertIn(mod, m["drop_in"]["replace"])

    def test_embedded_modules_version(self):
        os.environ.setdefault("KIRRABACKUP_HOME", tempfile.mkdtemp())
        import engine, dashboard, help_images, kirrabackup_service
        self.assertEqual(engine.VERSION, "0.3.8")
        self.assertIn("KirraBackup", dashboard.HTML)
        self.assertTrue(help_images.HELP_IMAGES)
        self.assertTrue(hasattr(kirrabackup_service, "Handler"))
        self.assertTrue(hasattr(kirrabackup_service, "scheduler"))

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
            self.assertEqual(kb.CFG["kirranas_embedded"], "0.3.8")
            self.assertEqual(kb.VERSION, "0.3.8")
            self.assertIn("sync_pairs", kb.CFG)
            self.assertIn("servers", kb.CFG)
            self.assertEqual(kb.CFG["jobs"][0]["destination"], "remote:docs")
            self.assertEqual(kb.CFG["jobs"][0]["legacy"]["custom"], 1)
            self.assertEqual(kb.CFG["settings"]["rclone_path"],
                             "/usr/bin/rclone")
            self.assertTrue((Path(td) / "config.json.pre-migration.bak").exists())
            # first-run wizard + own login (username case-insensitive,
            # password case-sensitive), jobs untouched by setup
            self.assertFalse(kb.setup_done())
            self.assertTrue(kb.setup_own_login("Admin", "Correct-Horse-Battery-42!")["ok"])
            self.assertTrue(kb.setup_done())
            self.assertTrue(kb.check_own_login("admin", "Correct-Horse-Battery-42!"))
            self.assertFalse(kb.check_own_login("admin", "correct-horse-battery-42!"))
            self.assertTrue(kb.login_required(""))
            tok = kb.new_session("Admin")
            self.assertFalse(kb.login_required(
                f"kirrabackup_session={tok}"))
            self.assertEqual(len(kb.CFG["jobs"]), 1)
            job = kb.Handler.clean_job({"name": "Docs", "source": "/a",
                                        "destination": "/b", "id": "docs",
                                        "legacy": {"custom": 1}})
            self.assertEqual(job["legacy"]["custom"], 1)
            self.assertEqual(job["id"], "docs")
            # Idempotent: reloading the migrated config changes nothing
            # and does not rewrite the pre-migration backup.
            before = cfg.read_text()
            bak_before = (Path(td) / "config.json.pre-migration.bak").read_text()
            kb.load_config()
            self.assertEqual(cfg.read_text(), before)
            self.assertEqual(
                (Path(td) / "config.json.pre-migration.bak").read_text(),
                bak_before)

    def test_load_kit_config_preserving_servers_pairs_settings(self):
        from pathlib import Path
        kb = self._load_app()
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "config.json"
            cfg.write_text(json.dumps({
                "mode": "standalone", "theme": "purple",
                "servers": [{"id": "s1", "name": "NAS"}],
                "sync_pairs": [{"id": "p1", "name": "Pair", "source": "/a",
                                "destination": "/b"}],
                "shares": [], "jobs": [{"id": "j1", "name": "Job",
                                        "source": "/a", "destination": "/b",
                                        "custom_field": 3}],
                "settings": {"setup_done": True,
                             "rclone_path": "/usr/bin/rclone"}}))
            kb.CFG_PATH = cfg
            kb.STATE_PATH = Path(td) / "state.json"
            kb.load_config()
            self.assertEqual(kb.CFG["servers"][0]["name"], "NAS")
            self.assertEqual(kb.CFG["sync_pairs"][0]["id"], "p1")
            self.assertEqual(kb.CFG["jobs"][0]["custom_field"], 3)
            self.assertTrue(kb.setup_done())
            self.assertEqual(kb.CFG["settings"]["rclone_path"],
                             "/usr/bin/rclone")
            self.assertEqual(kb.CFG["kirranas_embedded"], "0.3.8")
