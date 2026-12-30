#!/usr/bin/env python3
"""Windows Backup agent downloads (Rasel, 30 Dec 2026).

Direct Setup EXE + MSI only buttons (no kit/portable/script) in Settings > Integration and the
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
        for need in ("⬇ Setup EXE", "⬇ MSI", "Setup EXE and MSI only",
                     "Get-FileHash",
                     "Connect to KirraNAS", "Test connection",
                     "SmartScreen"):
            self.assertIn(need, self.html)
        self.assertNotIn("__WIN_BACKUP_AGENT_DL__", self.html)

    def test_allowlist_no_traversal(self):
        for bad in ("../app.py", "..%2fapp.py", "config.json",
                    "KirraBackup-Setup-0.3.8.exe/../x", "",
                    "KirraBackup.exe", "KirraBackup-BuildKit-0.3.8.zip",
                    "SHA256SUMS.txt", "kirrabackup-windows-agent.ps1"):
            entry, local = app.windows_backup_agent_file(bad)
            self.assertIsNone(entry, bad)
            self.assertIsNone(local, bad)

    def test_hosted_on_nas_when_present(self):
        with tempfile.TemporaryDirectory() as td:
            payload = b"fake-agent-bytes-for-test-only"
            (pathlib.Path(td) / "KirraBackup-0.3.8.msi").write_bytes(payload)
            entry0 = app.WINDOWS_BACKUP_AGENT_FILES[1]
            old_entry = (entry0["size"], entry0["sha256"])
            entry0["size"] = len(payload)
            entry0["sha256"] = hashlib.sha256(payload).hexdigest()
            old = os.environ.get("KIRRANAS_AGENT_DOWNLOADS")
            os.environ["KIRRANAS_AGENT_DOWNLOADS"] = td
            try:
                entry, local = app.windows_backup_agent_file(
                    "KirraBackup-0.3.8.msi")
                self.assertIsNotNone(entry)
                self.assertEqual(local.read_bytes(), payload)
                self.assertEqual(
                    hashlib.sha256(local.read_bytes()).hexdigest(),
                    hashlib.sha256(payload).hexdigest())
                dl = {d["file"]: d
                      for d in app.windows_backup_agent_downloads()}
                self.assertTrue(dl["KirraBackup-0.3.8.msi"]["hosted_on_nas"])
                self.assertIn("hosted on this NAS",
                              app.windows_backup_agent_html())
                # Same name, wrong bytes: never hosted/served.
                (pathlib.Path(td) / "KirraBackup-0.3.8.msi").write_bytes(
                    b"x" * len(payload))
                _e, local2 = app.windows_backup_agent_file(
                    "KirraBackup-0.3.8.msi")
                self.assertIsNone(local2)
            finally:
                entry0["size"], entry0["sha256"] = old_entry
                if old is None:
                    os.environ.pop("KIRRANAS_AGENT_DOWNLOADS", None)
                else:
                    os.environ["KIRRANAS_AGENT_DOWNLOADS"] = old

    def test_route_serves_local_else_release_redirect(self):
        for need in ('path.startswith("/download/windows-backup-agent/")',
                     "WINDOWS_BACKUP_AGENT_RELEASE_URL + name",
                     '"X-KirraNAS-SHA256"', '"X-Checksum-Sha256"',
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
        for rel in ("demo/index.html", "docs/demo/index.html"):
            demo = (ROOT / rel).read_text()
            self.assertNotIn("BuildKit ZIP", demo, rel)
            self.assertNotIn("Portable EXE", demo, rel)
        std = (ROOT / "docs/agent-download-standard.md").read_text()
        self.assertIn("Setup EXE and MSI only", std)
        self.assertIn("No BuildKit", std)
        # Embedded KirraBackup panel is the same EXE/MSI-only code.
        emb = (ROOT / "apps/kirrabackup/agent_downloads.py").read_text()
        self.assertIn("KirraBackup-Setup-0.3.8.exe", emb)
        self.assertNotIn("KirraBackup-BuildKit", emb)
        dash = (ROOT / "apps/kirrabackup/dashboard.py").read_text()
        self.assertNotIn("windows-agent.ps1", dash)
        self.assertNotIn("/api/backup/windows-agent.ps1", self.src)


if __name__ == "__main__":
    unittest.main()
