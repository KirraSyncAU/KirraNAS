#!/usr/bin/env python3
"""Windows Backup agent downloads (Rasel, 30 Dec 2026).

Direct EXE/MSI/BuildKit buttons in Settings > Integration and the
KirraBackup section, version + size + SHA256 shown. Hashes are
Ashi's KirraBackup & Sync 0.3.8 Final Apps builds, hashed on the
share 30 Dec 2026 (match her SHA256SUMS.txt). No binaries in git:
portal hosts from the NAS agent-downloads folder when present,
else redirects to the GitHub release asset.
Run: python3 -m unittest tests.test_agent_download -v
"""
import hashlib
import importlib.util
import os
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("kirranas_app", ROOT / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
app.DEMO = True

EXPECTED = {
    "KirraBackup-Setup-0.3.8.exe":
        ("0fd2555bc6260d263fd97a91cb60f0a1958dbc8d0a3e29664c7cbbfbe7dbedf0",
         11694857),
    "KirraBackup-0.3.8.msi":
        ("7e2c273bb2818991efe9be50fdd6010177199971bbc62e600c1765916a7a641f",
         9596928),
    "KirraBackup.exe":
        ("e4698f2f3ed9f5e9fdbd2eecb3c21c587f1eebb93c6f28bb5a91a28c4b7b699f",
         9514585),
    "KirraBackup-BuildKit-0.3.8.zip":
        ("4089072157ed4695b12d965bd1e41bf04095f050f2e96a9ec700b2f7df507920",
         1213114),
}


class TestAgentDownload(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = app.page("admin")
        if isinstance(cls.html, bytes):
            cls.html = cls.html.decode()
        cls.src = (ROOT / "app.py").read_text()

    def test_manifest_hashes_and_sizes(self):
        self.assertEqual(app.WINDOWS_BACKUP_AGENT_VERSION, "0.3.8")
        got = {d["file"]: (d["sha256"], d["size"])
               for d in app.windows_backup_agent_downloads()}
        self.assertEqual(got, EXPECTED)
        for d in app.windows_backup_agent_downloads():
            self.assertEqual(d["version"], "0.3.8")
            self.assertEqual(
                d["url"], "/download/windows-backup-agent/" + d["file"])
            self.assertEqual(
                d["release_url"],
                "https://github.com/KirraSyncAU/KirraBackup-Sync/"
                "releases/download/v0.3.8/" + d["file"])

    def test_panel_in_integration_and_backup(self):
        # One shared panel, rendered in both places.
        self.assertEqual(self.html.count("id=winBackupAgentDl"), 2)
        self.assertEqual(
            self.html.count("Download Windows Backup agent 0.3.8"), 2)
        for name, (sha, _size) in EXPECTED.items():
            self.assertIn(f"href='/download/windows-backup-agent/{name}'",
                          self.html)
            self.assertIn(sha, self.html)
        for need in ("⬇ Setup EXE", "⬇ MSI", "⬇ Portable EXE",
                     "⬇ BuildKit ZIP", "Get-FileHash",
                     "Connect to KirraNAS", "Test connection",
                     "SmartScreen"):
            self.assertIn(need, self.html)
        self.assertNotIn("__WIN_BACKUP_AGENT_DL__", self.html)

    def test_allowlist_no_traversal(self):
        for bad in ("../app.py", "..%2fapp.py", "config.json",
                    "KirraBackup-Setup-0.3.8.exe/../x", ""):
            entry, local = app.windows_backup_agent_file(bad)
            self.assertIsNone(entry, bad)
            self.assertIsNone(local, bad)

    def test_hosted_on_nas_when_present(self):
        with tempfile.TemporaryDirectory() as td:
            payload = b"fake-agent-bytes-for-test-only"
            (pathlib.Path(td) / "KirraBackup.exe").write_bytes(payload)
            old = os.environ.get("KIRRANAS_AGENT_DOWNLOADS")
            os.environ["KIRRANAS_AGENT_DOWNLOADS"] = td
            try:
                entry, local = app.windows_backup_agent_file(
                    "KirraBackup.exe")
                self.assertIsNotNone(entry)
                self.assertEqual(local.read_bytes(), payload)
                self.assertEqual(
                    hashlib.sha256(local.read_bytes()).hexdigest(),
                    hashlib.sha256(payload).hexdigest())
                dl = {d["file"]: d
                      for d in app.windows_backup_agent_downloads()}
                self.assertTrue(dl["KirraBackup.exe"]["hosted_on_nas"])
                self.assertIn("hosted on this NAS",
                              app.windows_backup_agent_html())
            finally:
                if old is None:
                    os.environ.pop("KIRRANAS_AGENT_DOWNLOADS", None)
                else:
                    os.environ["KIRRANAS_AGENT_DOWNLOADS"] = old

    def test_route_serves_local_else_release_redirect(self):
        for need in ('path.startswith("/download/windows-backup-agent/")',
                     "WINDOWS_BACKUP_AGENT_RELEASE_URL + name",
                     '"X-KirraNAS-SHA256"',
                     '"/api/integration/windows-backup-agent"',
                     "unknown download"):
            self.assertIn(need, self.src)

    def test_no_binaries_committed(self):
        for name in EXPECTED:
            self.assertFalse((ROOT / name).exists(), name)
            self.assertFalse((ROOT / "agent-downloads" / name).exists(),
                             name)

    def test_demo_and_docs_carry_it(self):
        for rel in ("demo/index.html", "docs/demo/index.html"):
            demo = (ROOT / rel).read_text()
            self.assertIn("Download Windows Backup agent 0.3.8", demo, rel)
            self.assertIn("KirraBackup-Setup-0.3.8.exe", demo, rel)
        sop = (ROOT / "docs/MENU-NAVIGATION-SOP.md").read_text()
        self.assertIn("Windows Backup agent download", sop)
        changelog = (ROOT / "CHANGELOG.md").read_text()
        self.assertIn("Download Windows Backup agent", changelog)


if __name__ == "__main__":
    unittest.main()
