"""KirraNAS test suite — stdlib unittest only, no dependencies.

Run from the repo root:  python3 -m unittest discover -s tests -v
"""
import sys, json, tempfile
import pathlib, unittest
from pathlib import Path
import os, tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402


def form(**kw):
    return {k: [v] for k, v in kw.items()}


class CatalogTests(unittest.TestCase):
    def test_catalog_loads(self):
        self.assertGreaterEqual(len(app.CATALOG), 30)

    def test_catalog_ids_unique(self):
        ids = [a["id"] for a in app.CATALOG]
        self.assertEqual(len(ids), len(set(ids)))

    def test_catalog_ports_unique(self):
        ports = [a["port"] for a in app.CATALOG]
        self.assertEqual(len(ports), len(set(ports)))

    def test_catalog_entries_complete(self):
        for a in app.CATALOG:
            for key in ("id", "name", "category", "port", "image", "description"):
                self.assertTrue(a.get(key), f"{a.get('id')} missing {key}")


class ComposeTests(unittest.TestCase):
    def test_compose_for_basic_app(self):
        entry = {"id": "jellyfin", "name": "Jellyfin", "port": 8096,
                 "container_port": 8096, "image": "jellyfin/jellyfin:latest",
                 "volumes": ["./config:/config"]}
        text = app.compose_for(entry)
        self.assertIn("image: jellyfin/jellyfin:latest", text)
        self.assertIn('"8096:8096"', text)
        self.assertIn("restart: unless-stopped", text)

    def test_compose_for_every_catalog_app(self):
        for a in app.CATALOG:
            text = app.compose_for(a)
            self.assertIn(f"image: {a['image']}", text, a["id"])


class Python311CompatTests(unittest.TestCase):
    """Debian 12 (LXC + 32-bit ISO) ships Python 3.11. Nested
    f-strings reusing the same quotes inside an f-string expression
    are 3.12+ only (PEP 701) and crash-looped the portal on the
    Debian 12 LXC (27 Dec, bundle_compose nextcloud-onlyoffice).
    Guard every repo .py file, not just app.py."""

    def _py_files(self):
        root = Path(__file__).resolve().parent.parent
        return sorted(p for p in root.rglob("*.py")
                      if ".git" not in p.parts
                      and "__pycache__" not in p.parts)

    def test_no_python312_only_syntax(self):
        import ast, io, tokenize
        for path in self._py_files():
            src = path.read_bytes()
            # grammar-level 3.12+ (type statements, generic defs)
            ast.parse(src.decode("utf-8"), filename=str(path),
                      feature_version=(3, 11))
            if not hasattr(tokenize, "FSTRING_START"):
                continue  # <3.12: importing app above already proves it
            stack = []  # [quote, expr_brace_depth, start_line]
            toks = tokenize.tokenize(io.BytesIO(src).readline)
            for tok in toks:
                name = tokenize.tok_name[tok.type]
                if name == "FSTRING_START":
                    quote = tok.string.lstrip("rRbBfFuU")[0]
                    if stack and stack[-1][1] > 0:
                        self.assertNotEqual(
                            quote, stack[-1][0],
                            f"{path}:{tok.start[0]} nested f-string "
                            f"reuses quote of f-string at line "
                            f"{stack[-1][2]} (SyntaxError on 3.11)")
                    stack.append([quote, 0, tok.start[0]])
                elif name == "FSTRING_END":
                    stack.pop()
                elif stack and name == "OP" and tok.string == "{":
                    stack[-1][1] += 1
                elif stack and name == "OP" and tok.string == "}":
                    stack[-1][1] = max(0, stack[-1][1] - 1)
                elif stack and stack[-1][1] > 0 and name == "STRING":
                    quote = tok.string.lstrip("rRbBfFuU")[0]
                    self.assertNotEqual(
                        quote, stack[-1][0],
                        f"{path}:{tok.start[0]} string reuses quote "
                        f"of f-string at line {stack[-1][2]} "
                        f"(SyntaxError on 3.11)")
                elif stack and stack[-1][1] > 0 and name == "COMMENT":
                    self.fail(f"{path}:{tok.start[0]} comment inside "
                              f"f-string expression (3.12+ only)")

    def test_kirracloud_compose_both_office_branches(self):
        import tempfile
        for standalone in (False, True):
            tmp = Path(tempfile.mkdtemp())
            if standalone:
                (tmp / "kirraoffice").mkdir()
                (tmp / "kirraoffice" / "docker-compose.yml").write_text("x")
            old = app.APPS_DIR; app.APPS_DIR = tmp
            try:
                cloud = app.bundle_compose("nextcloud-onlyoffice")
            finally:
                app.APPS_DIR = old
            self.assertIn("nextcloud:", cloud)
            self.assertIn("kirracloud-https:", cloud)
            if standalone:
                self.assertNotIn("depends_on: [onlyoffice]", cloud)
                self.assertNotIn("\n  onlyoffice:", cloud)
                self.assertIn("reused from standalone KirraOffice", cloud)
            else:
                self.assertIn("depends_on: [onlyoffice]", cloud)
                self.assertIn("\n  onlyoffice:", cloud)
                self.assertIn("onlyoffice/documentserver", cloud)

    def test_lxc_creator_filters_template_by_host_arch(self):
        # pveam lists every arch; unfiltered sort -V picked the
        # debian-13 arm64 template on an x86_64 host (27 Dec).
        root = Path(__file__).resolve().parent.parent
        script = (root / "scripts" / "kirranas-lxc-create.sh").read_text()
        for tok in ("uname -m", 'x86_64|amd64)   HOST_ARCH="amd64"',
                    'aarch64|arm64)  HOST_ARCH="arm64"',
                    'index($2, "_" arch ".tar")'):
            self.assertIn(tok, script, tok)
        template_line = next(l for l in script.splitlines()
                             if l.startswith("TEMPLATE="))
        self.assertIn("HOST_ARCH", template_line)


class PasswordTests(unittest.TestCase):
    def test_hash_and_check(self):
        rec = app.hash_pw("correct horse battery staple")
        self.assertTrue(app.check_pw("correct horse battery staple", rec))
        self.assertFalse(app.check_pw("wrong password", rec))

    def test_salts_differ(self):
        self.assertNotEqual(app.hash_pw("pw")["salt"], app.hash_pw("pw")["salt"])


class PoolPlanTests(unittest.TestCase):
    def test_valid_btrfs_mirror(self):
        steps, display, err = app.pool_plan(
            form(pool="tank", fs="btrfs", raid="mirror", disks="sdb,sdc"))
        self.assertIsNone(err)
        self.assertEqual(steps[0][:2], ["mkfs.btrfs", "-f"])
        self.assertIn("/dev/sdb", steps[0])
        self.assertIn("/srv/tank", display)

    def test_valid_zfs_raidz1(self):
        steps, _display, err = app.pool_plan(
            form(pool="data", fs="zfs", raid="raidz1",
                 disks="sdb,sdc,sdd", mountpoint="/srv/data"))
        self.assertIsNone(err)
        self.assertEqual(steps[0][:3], ["zpool", "create", "-f"])
        self.assertIn("compression=lz4", steps[0])
        self.assertIn("raidz1", steps[0])

    def test_valid_ext4_single_nvme(self):
        steps, _display, err = app.pool_plan(
            form(pool="fast", fs="ext4", raid="single", disks="nvme0n1"))
        self.assertIsNone(err)
        self.assertEqual(steps[0][0], "mkfs.ext4")

    def test_injection_in_pool_name_rejected(self):
        for bad in ("tank; rm -rf /", "tank && reboot", "$(reboot)",
                    "tank`reboot`", "tank|nc x 1", "-rf", "a" * 40):
            _steps, _display, err = app.pool_plan(
                form(pool=bad, fs="btrfs", raid="single", disks="sdb"))
            self.assertIsNotNone(err, bad)

    def test_injection_in_disks_rejected(self):
        for bad in ("sdb;reboot", "/dev/sdb", "../sdb", "sdb sdc",
                    "sdb,$(reboot)", "sda1"):
            _steps, _display, err = app.pool_plan(
                form(pool="tank", fs="btrfs", raid="single", disks=bad))
            self.assertIsNotNone(err, bad)

    def test_injection_in_mountpoint_rejected(self):
        for bad in ("/srv/tank;reboot", "relative/path", "/srv/../etc",
                    "/srv/tank $(reboot)"):
            _steps, _display, err = app.pool_plan(
                form(pool="tank", fs="btrfs", raid="single", disks="sdb",
                     mountpoint=bad))
            self.assertIsNotNone(err, bad)

    def test_unknown_fs_and_raid_rejected(self):
        _s, _d, err = app.pool_plan(
            form(pool="tank", fs="xfs;reboot", raid="single", disks="sdb"))
        self.assertIsNotNone(err)
        _s, _d, err = app.pool_plan(
            form(pool="tank", fs="btrfs", raid="raid0;reboot", disks="sdb"))
        self.assertIsNotNone(err)

    def test_raid_disk_counts(self):
        _s, _d, err = app.pool_plan(
            form(pool="tank", fs="btrfs", raid="mirror", disks="sdb"))
        self.assertIsNotNone(err)
        _s, _d, err = app.pool_plan(
            form(pool="tank", fs="zfs", raid="raidz1", disks="sdb,sdc"))
        self.assertIsNotNone(err)

    def test_duplicate_disks_rejected(self):
        _s, _d, err = app.pool_plan(
            form(pool="tank", fs="btrfs", raid="mirror", disks="sdb,sdb"))
        self.assertIsNotNone(err)

    def test_create_pool_requires_confirmation(self):
        app.DEMO = True
        try:
            result = app.create_pool(form(pool="tank", fs="btrfs",
                                          raid="single", disks="sdb"))
            self.assertFalse(result["ok"])
            result = app.create_pool(form(pool="tank", fs="btrfs",
                                          raid="single", disks="sdb",
                                          confirm="tank"))
            self.assertTrue(result["ok"])
            self.assertIn("DEMO simulated", result["message"])
        finally:
            app.DEMO = False


    def test_file_manager_photo_viewer_arrows_keyboard_swipe(self):
        # Rasel 25 Dec: photos from File Manager open in KirraPhotos
        # viewer with prev/next arrows, keyboard and swipe.
        src=(Path(__file__).parent.parent/"app.py").read_text()
        for needle in ("openPhotoViewer","pvArrowL","pvArrowR","ArrowLeft",
                       "ArrowRight","touchstart","touchend","mediaList",
                       "data-a=photo","/gate/kirraphotos-app","KirraPhotos viewer"):
            self.assertIn(needle,src,needle)
        # images no longer fall through to the plain iframe viewer
        self.assertIn("['pdf','mp3']",src)
        embedded=(Path(__file__).parent.parent/"apps/kirraphotos-app/app.py").read_text()
        for needle in ("kpViewer","kpPrev","kpNext","ArrowLeft","touchend","openViewer"):
            self.assertIn(needle,embedded,needle)

if __name__ == "__main__":
    unittest.main()

class StorageParityTests(unittest.TestCase):
    """All-filesystem storage audit: safe actions + refusal rules."""

    def setUp(self):
        app.DEMO = True

    def tearDown(self):
        app.DEMO = False

    def test_storage_overview_demo_all_layers(self):
        ov = app.storage_overview()
        fstypes = {f["fstype"] for f in ov["filesystems"]}
        self.assertTrue({"ext4", "btrfs", "exfat", "xfs", "crypto_LUKS",
                         "LVM2_member"} <= fstypes)
        self.assertTrue(ov["raid"]["arrays"])
        self.assertTrue(ov["lvm"]["vgs"])
        self.assertTrue(ov["luks"])
        self.assertTrue(ov["swap"])
        self.assertTrue(all(ov["tools"].values()))

    def test_pool_plan_zfs_raid10_is_striped_mirrors(self):
        steps, _d, err = app.pool_plan(form(
            pool="tank", fs="zfs", raid="raid10", disks="sdb,sdc,sdd,sde"))
        self.assertIsNone(err)
        self.assertEqual(steps[0].count("mirror"), 2)
        _s, _d, err = app.pool_plan(form(
            pool="tank", fs="zfs", raid="raid10", disks="sdb,sdc,sdd"))
        self.assertIsNotNone(err)  # odd count refused

    def test_pool_plan_raidz2_and_single_disk_filesystems(self):
        steps, _d, err = app.pool_plan(form(
            pool="tank", fs="zfs", raid="raidz2", disks="sdb,sdc,sdd,sde"))
        self.assertIsNone(err)
        self.assertIn("raidz2", steps[0])
        steps, _d, err = app.pool_plan(form(
            pool="media", fs="exfat", raid="single", disks="sdb"))
        self.assertIsNone(err)
        self.assertEqual(steps[0][0], "mkfs.exfat")
        _s, _d, err = app.pool_plan(form(
            pool="media", fs="ext4", raid="mirror", disks="sdb,sdc"))
        self.assertIsNotNone(err)  # ext4 mirror must not silently use 1 disk

    def test_format_requires_typed_confirm_and_refuses_members(self):
        r = app.disk_action(form(action="format", partition="sdd1", fs="ext4"))
        self.assertFalse(r["ok"])
        self.assertIn("Type sdd1", r["error"])
        r = app.disk_action(form(action="format", partition="sdb",
                                 fs="ext4", confirm="sdb"))
        self.assertFalse(r["ok"])  # btrfs pool member / mounted
        r = app.disk_action(form(action="format", partition="sdd1",
                                 fs="exfat", label="BACKUP", confirm="sdd1"))
        self.assertTrue(r["ok"], r)
        self.assertIn("mkfs.exfat", r["message"])

    def test_label_check_trim_resize_safety(self):
        self.assertTrue(app._label_error("xfs", "a" * 13))
        self.assertEqual(app._label_error("ext4", "backup-1"), "")
        r = app.disk_action(form(action="check", partition="sda2"))
        self.assertFalse(r["ok"])  # mounted system filesystem
        r = app.disk_action(form(action="check", partition="sdd1"))
        self.assertTrue(r["ok"], r)
        self.assertIn("fsck.exfat -n", r["message"])
        r = app.disk_action(form(action="trim", partition="sdd1"))
        self.assertFalse(r["ok"])  # not mounted
        r = app.disk_action(form(action="resize-grow", partition="sdd1"))
        self.assertFalse(r["ok"])  # typed confirm required

    def test_smart_test_and_schedule_demo(self):
        r = app.disk_action(form(action="smart-test", disk="sdb", kind="short"))
        self.assertTrue(r["ok"], r)
        self.assertIn("smartctl -t short", r["message"])
        r = app.disk_action(form(action="smart-schedule", disk="sdb",
                                 schedule="weekly"))
        self.assertTrue(r["ok"], r)
        detail = app.smart_detail("sdb")
        self.assertTrue(detail["attributes"])

    def test_zfs_btrfs_new_actions_validation(self):
        r = app.zfs_action(form(action="dataset-destroy", dataset="tank/photos"))
        self.assertFalse(r["ok"])  # typed confirm
        r = app.zfs_action(form(action="zvol-create", dataset="tank/vm",
                                size="100G"))
        self.assertTrue(r["ok"], r)
        r = app.zfs_action(form(action="pool-props", pool="tank",
                                autotrim="on", autoexpand="on"))
        self.assertTrue(r["ok"], r)
        r = app.btrfs_action(form(action="balance-convert", pool="tank",
                                  profile="raid1"))
        self.assertFalse(r["ok"])  # typed pool confirm
        r = app.btrfs_action(form(action="resize-max", pool="tank"))
        self.assertTrue(r["ok"], r)

    def test_storage_help_topic_and_admin_gate_present(self):
        html = app.help_html()
        self.assertIn("Storage &amp; filesystems", html)
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        self.assertIn("Storage changes are admin only", src)
        self.assertIn('"/api/storage"', src)
        self.assertIn("Filesystem Manager — every filesystem", src)


class RemoteAccessTests(unittest.TestCase):
    def test_status_shape(self):
        st = app.remote_access_status()
        for k in ("tailscale","cloudflare","cert","sso_issuer","guidance"): self.assertIn(k, st)
    def test_bad_token_rejected(self):
        app.DEMO=False
        r=app.remote_access_action({"action":["cloudflare-token"],"token":["short"],"hostname":[""]})
        self.assertFalse(r["ok"])
    def test_bad_domain_rejected(self):
        r=app.remote_access_action({"action":["domain"],"domain":["https://bad"]})
        self.assertFalse(r["ok"])
    def test_bad_cert_rejected(self):
        r=app.remote_access_action({"action":["byo-cert"],"cert":["x"],"key":["y"],"domain":[""]})
        self.assertFalse(r["ok"])

    def test_user_reads_status_but_cannot_change(self):
        st=app.remote_access_status("user")
        self.assertFalse(st["can_manage"]); self.assertIn("REMOTE-ACCESS.md",st["docs_url"])
        app.DEMO=False
        r=app.remote_access_action({"action":["tailscale-install"]},"user")
        self.assertFalse(r["ok"]); self.assertIn("admin only",r["error"])

class HelpTests(unittest.TestCase):
    def test_help_topics_complete_and_unique(self):
        ids=[t[0] for t in app.HELP_TOPICS]
        self.assertEqual(len(ids),len(set(ids))); self.assertGreaterEqual(len(ids),30)
        for need in ("getting-started","pools","shares","backup","remote-access","trouble-sso"):
            self.assertIn(need,ids)
    def test_help_html_searchable(self):
        h=app.help_html()
        self.assertIn("helpSearch",h); self.assertIn("Creating a storage pool",h)

class KirraBackupTests(unittest.TestCase):
    def test_validate_and_command(self):
        job={"name":"Photos","source":"/srv/tank/photos","dest":"gdrive:Backups","engine":"rclone-versioned","retention_days":30}
        self.assertIsNone(app.backup_job_validate(job))
        self.assertIn("--backup-dir",app.backup_job_command(job,"2026-12-24"))
        self.assertIn("check",app.backup_verify_command(job))
    def test_encryption_requires_crypt(self):
        job={"name":"x","source":"/srv/a","dest":"gdrive:B","engine":"rclone-versioned","retention_days":30,"encryption":"1"}
        self.assertIn("crypt",app.backup_job_validate(job))
    def test_windows_agent_and_e8(self):
        # Setup EXE + MSI only (Rasel 30 Dec): no script download.
        self.assertFalse(hasattr(app,"windows_agent_script"))
        self.assertEqual([d["file"] for d in app.windows_backup_agent_downloads()],
                         ["KirraBackup-Setup-0.3.8.exe","KirraBackup-0.3.8.msi"])
        e8=app.backup_e8_checklist([{"schedule":"0 2 * * *","engine":"duplicati","dest":"gdrive:B","last_verify_ok":True}])
        self.assertTrue(all(e8[k] for k in ("regular_backups","scheduled","versioned_or_encrypted","offsite_cloud","restore_tested")))

    def test_backup_visual(self):
        j=app.backup_job_visual({"name":"x","source":"/tmp","dest":"gdrive:B","retention_days":"90","runs":4,"successes":3})
        self.assertEqual(j["success_pct"],75); self.assertEqual(j["retention_days"],90)
        self.assertGreater(j["src_cap"]["total"],0); self.assertEqual(j["dst_cap"]["kind"],"remote")
        html=app.page_html() if hasattr(app,"page_html") else open(app.__file__).read()
        for need in ("Retention timeline","Backup health","capSide","E8 ready"): self.assertIn(need,html)

    def test_bundles_gate(self):
        ids=[b["id"] for b in app.BUNDLES]
        self.assertIn("duplicati",ids); self.assertIn("urbackup",ids)
        self.assertIsNotNone(app.gate_app("duplicati")); self.assertIn("duplicati/duplicati",app.bundle_compose("duplicati"))
        self.assertIn("urbackup-server",app.bundle_compose("urbackup"))


class BtrfsTests(unittest.TestCase):
    def test_btrfs_demo_overview(self):
        app.DEMO = True
        ov = app.btrfs_overview()
        self.assertTrue(ov["pools"]); self.assertTrue(ov["subvolumes"])
    def test_btrfs_path_validation(self):
        self.assertIsNone(app._btrfs_path("/etc/passwd"))
        self.assertIsNone(app._btrfs_path("/srv/tank/../etc"))
        r = app.btrfs_action(form(action="props", path="/etc", compression="zstd:3"))
        self.assertFalse(r["ok"])
    def test_btrfs_delete_needs_confirm(self):
        r = app.btrfs_action(form(action="subvolume-delete", path="/srv/tank/photos", confirm="no"))
        self.assertFalse(r["ok"])


class AppActionJobTests(unittest.TestCase):
    def test_start_returns_progress_job(self):
        app.DEMO = True
        r = app.app_action("jellyfin", "start")
        self.assertTrue(r["ok"]); self.assertIn("job", r)
        import time
        for _ in range(50):
            if app.JOBS[r["job"]]["done"]: break
            time.sleep(0.2)
        self.assertTrue(app.JOBS[r["job"]]["ok"])
    def test_unknown_action_rejected(self):
        self.assertFalse(app.app_action("jellyfin", "explode")["ok"])
    def test_panel_status_systemd_not_docker(self):
        app.DEMO = True
        for pid, port in (("webmin", 10000), ("casaos", 3868)):
            st = app.panel_status(pid)
            self.assertTrue(st["installed"]); self.assertTrue(st["running"])
            self.assertEqual(st["port"], port)
            self.assertTrue(all(x["state"] == "running" for x in st["services"]))
    def test_service_health_icons(self):
        self.assertEqual(app.service_health("active", "running"), "green")
        self.assertEqual(app.service_health("active", "exited"), "green")
        self.assertEqual(app.service_health("activating", "start"), "amber")
        self.assertEqual(app.service_health("active", "auto-restart"), "amber")
        self.assertEqual(app.service_health("inactive", "dead"), "red")
        self.assertEqual(app.service_health("failed", "failed"), "red")
    def test_service_action_job_and_tasklog(self):
        app.DEMO = True
        import time
        r = app.service_action({"name": ["webmin"], "action": ["restart"]})
        self.assertTrue(r["ok"], r); self.assertIn("job", r)
        for _ in range(50):
            if app.JOBS[r["job"]]["done"]: break
            time.sleep(0.2)
        job = app.JOBS[r["job"]]
        self.assertTrue(job["ok"], job); self.assertTrue(job["log"])
        self.assertEqual(job["containers"][0]["health"], "green")
        rows = app.jobs_list()
        self.assertTrue(any(x["id"] == r["job"] and x["status"] == "done"
                            and x["started"] for x in rows))
    def test_service_action_protects_kirranas(self):
        r = app.service_action({"name": ["kirranas"], "action": ["stop"]})
        self.assertFalse(r["ok"])
    def test_services_list_demo_icons(self):
        app.DEMO = True
        rows = app.services_list()
        self.assertTrue(rows)
        self.assertTrue(all(x["health"] in ("green", "amber", "red") for x in rows))
    def test_casaos_gateway_port_repair(self):
        # Rasel Mint VM 25 Dec: services active, 3868 silent — installer had
        # written HttpPort (ignored); real key is port= under [gateway].
        ini = "[common]\nruntimepath=/var/run/casaos\n\n[gateway]\nport=80\nHttpPort = 3868\n"
        self.assertEqual(app.casaos_gateway_port(ini), 80)
        fixed = app.fix_casaos_gateway_ini(ini)
        self.assertEqual(app.casaos_gateway_port(fixed), 3868)
        self.assertNotIn("HttpPort", fixed)
        self.assertIn("runtimepath=/var/run/casaos", fixed)
        # missing port / missing section both repaired
        self.assertEqual(app.casaos_gateway_port(
            app.fix_casaos_gateway_ini("[gateway]\nlogpath=/var/log/casaos\n")), 3868)
        self.assertEqual(app.casaos_gateway_port(
            app.fix_casaos_gateway_ini("[common]\nruntimepath=/var/run/casaos\n")), 3868)
        self.assertIsNone(app.casaos_gateway_port("[gateway]\nport=\n"))
    def test_panel_start_stop_progress_job(self):
        app.DEMO = True
        import time
        for pid, action in (("webmin", "start"), ("casaos", "stop")):
            r = app.app_action(pid, action)
            self.assertTrue(r["ok"], r); self.assertIn("job", r)
            for _ in range(50):
                if app.JOBS[r["job"]]["done"]: break
                time.sleep(0.2)
            job = app.JOBS[r["job"]]
            self.assertTrue(job["ok"], job)
            self.assertTrue(job["log"])  # popup never empty
            self.assertTrue(job["containers"])  # systemd services listed

class KirraNVRTests(unittest.TestCase):
    def test_suggest_hikvision(self):
        s = app.nvr_suggest(app.NVR_DEMO[0])
        self.assertEqual(s[0]["brand"], "Hikvision")
        self.assertIn("Streaming/Channels/101", s[0]["main_rtsp"])
    def test_demo_discover(self):
        old = app.DEMO; app.DEMO = True
        try:
            r = app.nvr_discover()
            self.assertEqual(len(r["devices"]), 3)
            self.assertTrue(all(d["suggestions"] for d in r["devices"]))
        finally:
            app.DEMO = old
    def test_demo_test_returns_live_preview(self):
        old=app.DEMO; app.DEMO=True
        try:
            r=app.nvr_action({"action":["test"],"url":["rtsp://192.168.22.240:554/stream1"],
                "username":["u"],"password":["p"],"sub_rtsp":["rtsp://192.168.22.240:554/stream2"]})
            self.assertTrue(r["ok"]); self.assertIn("/api/nvr/preview/",r["preview_url"])
            cam=app.nvr_preview_cam(r["preview_url"].split("/")[4])
            self.assertEqual(cam["username"],"u")
            body,ctype=app.nvr_snapshot(cam); self.assertTrue(body)
            self.assertTrue(r["preview_snapshot_url"].endswith("/snapshot"))
        finally: app.DEMO=old
    def test_bundle_and_gate(self):
        self.assertTrue(any(b["id"]=="kirranvr" and b["port"]==8770 for b in app.BUNDLES))
        self.assertEqual(app.gate_app("kirranvr")["sso_path"], "/oidc/login")
        compose = app.bundle_compose("kirranvr")
        self.assertIn("KirraNVR", compose); self.assertIn("network_mode: host", compose)
        self.assertIn("/etc/localtime:/etc/localtime:ro", compose)
    def test_kirraphotos_own_app_bundle(self):
        # Rasel 25 Dec: KirraPhotos Phase 1 own app integrated; 64-bit
        # full, 32-bit limited viewer+archive with warning. PhotoPrism
        # bundle kept as optional upstream app (same id/data, renamed card).
        b=next(x for x in app.BUNDLES if x["id"]=="kirraphotos-app")
        self.assertEqual((b["name"],b["port"]),("KirraPhotos",8771))
        self.assertIn("32-bit limited",b["description"])
        self.assertIn("locked folder",b["description"])
        alt=next(x for x in app.BUNDLES if x["id"]=="kirraphotos")
        self.assertIn("PhotoPrism",alt["name"]); self.assertIn("upstream",alt["name"])
        gate=app.gate_app("kirraphotos-app")
        self.assertEqual((gate["port"],gate["scheme"],gate["backend_port"]),(8481,"https",8771))
        self.assertEqual(gate["icon"],"image")
        self.assertTrue(app.gate_url(gate,"nas","app").startswith("https://nas:8481"))
        self.assertEqual(app.https_proxy_registry(cfg={})["kirraphotos-app"]["backends"],[8771])
        modes=app.install_modes("kirraphotos-app")
        self.assertTrue(modes["docker"]); self.assertEqual(modes["native"],"available")
        self.assertIn("32-bit limited",modes["note"])
        spec=app.NATIVE_SPECS["kirraphotos-app"]
        self.assertEqual(spec["port"],8771)
        for arch in ("x86_64","aarch64","i386","i686"):
            self.assertIn(arch,spec["arches"],arch)  # native works 32-bit (limited)
        compose=app.bundle_compose("kirraphotos-app")
        self.assertIn("8771:8771",compose)
        self.assertIn("./app.py:/opt/kirraphotos/app.py:ro",compose)
        self.assertIn("/srv:/srv",compose); self.assertIn("/home:/home",compose)
        shipped=Path(app.__file__).parent/"apps"/"kirraphotos-app"/"app.py"
        self.assertTrue(shipped.exists())
        self.assertIn("32-bit limited mode",shipped.read_text())
        self.assertEqual(gate["sso_path"],"/oidc/login")
        self.assertEqual(app.gate_url(gate,"nas","sso"),"https://nas:8481/oidc/login")
        self.assertEqual(app.gate_url(gate,"nas","app"),"https://nas:8481/login")
        self.assertEqual(app.OIDC_CALLBACK_PATHS["kirraphotos-app"],"/oidc/callback")
        self.assertIn("KIRRAPHOTOS_OIDC_ISSUER",compose)
        self.assertIn("KIRRAPHOTOS_OIDC_REDIRECT_URI",compose)
        self.assertIn("kirranas-ca.pem",compose)
        self.assertIn("KIRRAPHOTOS_OIDC_ISSUER",spec["env"])
        unit=app._generic_native_unit("kirraphotos-app",spec,"/tmp/kp-home","nas")
        self.assertIn("KIRRAPHOTOS_OIDC_CLIENT_ID=kirranas-kirraphotos-app",unit)
        for needle in ("auto_provision_sso","Timeline","Albums","/folders","/places","/api/scan"):
            self.assertIn(needle,shipped.read_text(),needle)
        self.assertEqual((shipped.parent/"VERSION").read_text().strip(),"0.2.5")
        # Rasel 26 Dec: thumbnail previews incl. video posters
        self.assertIn("thumbnail",b["description"])
        self.assertIn("ffmpeg",compose)          # Docker thumb engine
        self.assertIn("pillow",compose)
        self.assertIn("ffmpeg",spec["apt"])      # native thumb engine
        self.assertIn("python3-pil",spec["apt"])
        for needle in ("/thumb-r/","make_thumbnail","serve_thumb","item_thumb","kpToggleSelect","kpSetView","class=corner","/bulk","kpAlbumAction","/bulk-albums","Archive album","Lock album","kpAvatar","/profile","/share-album","Shared with me","reset_lock_password"):
            self.assertIn(needle,shipped.read_text(),needle)
    def test_kirraplaysuite_bundle_default_media(self):
        # Rasel 25 Dec: KirraPlay Suite is the default media bundle,
        # Jellyfin kept as optional upstream app (same id/data).
        ids=[x["id"] for x in app.BUNDLES]
        self.assertLess(ids.index("kirraplaysuite"),ids.index("jellyfin"))
        b=next(x for x in app.BUNDLES if x["id"]=="kirraplaysuite")
        self.assertEqual(b["port"],8772)  # 8771 is KirraPhotos
        self.assertIn("all three",b["name"])
        for tok in ("KirraPlay","KirraMedia","KirraCast","8482"):
            self.assertIn(tok,b["description"])
        alt=next(x for x in app.BUNDLES if x["id"]=="jellyfin")
        self.assertIn("upstream",alt["name"])
        gate=app.gate_app("kirraplaysuite")
        self.assertEqual((gate["port"],gate["scheme"],gate["backend_port"]),(8482,"https",8772))
        self.assertEqual(gate["sso_path"],"/auth/oidc/login")
        self.assertTrue(app.gate_url(gate,"nas","sso").startswith("https://nas:8482/auth/oidc/login"))
        self.assertEqual(app.https_proxy_registry(cfg={})["kirraplaysuite"]["backends"],[8772])
        modes=app.install_modes("kirraplaysuite")
        self.assertTrue(modes["docker"]); self.assertEqual(modes["native"],"available")
        spec=app.NATIVE_SPECS["kirraplaysuite"]
        self.assertEqual(spec["port"],8772)
        for arch in ("x86_64","aarch64","i386","i686"):
            self.assertIn(arch,spec["arches"],arch)
        unit=app._generic_native_unit("kirraplaysuite",spec,"/tmp/kp-data","192.168.1.9")
        for tok in ("KIRRAPLAY_PORT=8772","KIRRAPLAY_OIDC_ISSUER=https://192.168.1.9:8768",
                    "KIRRAPLAY_OIDC_CLIENT_ID=kirranas-kirraplaysuite",
                    "KIRRAPLAY_OIDC_CLIENT_SECRET=",
                    "KIRRAPLAY_OIDC_REDIRECT_URI=https://192.168.1.9:8482/auth/oidc/callback",
                    "KIRRAPLAY_BROWSE_ROOTS=/srv:/home:/mnt"):
            self.assertIn(tok,unit)
        compose=app.bundle_compose("kirraplaysuite")
        for tok in ("network_mode: host","KIRRAPLAY_PORT=8772",
                    "KIRRAPLAY_OIDC_ISSUER=https://","KIRRAPLAY_OIDC_CLIENT_ID=kirranas-kirraplaysuite",
                    "/auth/oidc/callback","./app.py:/opt/kirraplaysuite/app.py:ro",
                    "./static:/opt/kirraplaysuite/static:ro","/srv:/srv","/home:/home","/mnt:/mnt"):
            self.assertIn(tok,compose)
        shipped=Path(app.__file__).parent/"apps"/"kirraplaysuite"
        self.assertTrue((shipped/"app.py").exists())
        self.assertTrue((shipped/"static"/"index.html").exists())
        self.assertEqual((shipped/"VERSION").read_text().strip(),"0.7.7")
    def test_kirraplay_bundle_update_path(self):
        # Rasel hub12 26 Dec: reinstall kept pre-fix shell v2 running.
        # Embedded-code bundles pull + force-recreate; data/OIDC kept.
        for bid in ("kirraplaysuite","kirraphotos-app"):
            self.assertIn("--force-recreate",app._bundle_up_cmd(bid,"/tmp/c.yml"))
            self.assertEqual(app._bundle_pull_cmd(bid,"/tmp/c.yml")[-1],"pull")
        self.assertNotIn("--force-recreate",app._bundle_up_cmd("jellyfin","/tmp/c.yml"))
        self.assertIn("--build",app._bundle_up_cmd("kirranvr","/tmp/c.yml"))
        spec=app.NATIVE_SPECS["kirraplaysuite"]
        for tok in ("rm -rf /opt/kirraplaysuite/static","static/$f",
                    "index.html app.js style.css sw.js manifest.webmanifest icon-play.svg"):
            self.assertIn(tok,spec["script"])
        src=Path(app.__file__).read_text()
        self.assertIn("systemctl enable {bundle_id} && systemctl restart {bundle_id}",src)
        shipped=Path(app.__file__).parent/"apps"/"kirraplaysuite"/"static"/"sw.js"
        self.assertIn("kirraplay-suite-shell-v18",shipped.read_text())
        compose=app.bundle_compose("kirraplaysuite")
        self.assertIn("./data:/opt/kirraplaysuite-data",compose)
        # hub12 stuck loading rooms: parallel poll, short timeout
        embedded=(Path(app.__file__).parent/"apps"/"kirraplaysuite"/"app.py").read_text()
        for tok in ("def poll_rooms","poll_rooms(known_devices())",
                    "def poll_room(dev, timeout=2)"):
            self.assertIn(tok,embedded)
    def test_embedded_bundle_auto_refresh_after_curl_update(self):
        # Rasel hub12 26 Dec: curl update overlays new embedded code
        # but installed KirraPlay kept running shell v2. Portal
        # startup now refreshes installed embedded bundles once when
        # shipped code changed (or no fingerprint recorded yet),
        # preserving data/OIDC via the normal reinstall path.
        import tempfile
        old=(app.DEMO,app.CONFIG_PATH,app.STATE_PATH,app.APPS_DIR,
             app.start_bundle_install,app.is_live_mode,app.audit)
        calls=[]
        with tempfile.TemporaryDirectory() as td:
            td=pathlib.Path(td)
            app.DEMO=False
            app.CONFIG_PATH=td/"config.json"
            app.STATE_PATH=td/"state.json"
            app.APPS_DIR=td/"apps"; app.EMBEDDED_APPS_DIR=td/"apps"
            app.is_live_mode=lambda: False
            app.audit=lambda *a,**k: None
            def _fake_install(bid,mode="docker"):
                calls.append((bid,mode))
                # success path records fingerprint (start alone must not)
                app._mark_embedded_bundle_current(bid)
                return {"ok":True,"message":"job"}
            app.start_bundle_install=_fake_install
            shipped=app.APPS_DIR/"kirraplaysuite"/"static"
            shipped.mkdir(parents=True)
            (app.APPS_DIR/"kirraplaysuite"/"app.py").write_text("# v3")
            (shipped/"sw.js").write_text("kirraplay-suite-shell-v3")
            data=app.APPS_DIR/"kirraplaysuite"/"data"
            data.mkdir(); (data/"library.json").write_text("{}")
            app.STATE_PATH.write_text(json.dumps({"apps":{
                "kirraplaysuite":{"installed":True,"mode":"native"}}}))
            app.CONFIG_PATH.write_text(json.dumps(
                {"oidc_clients":{"kirraplaysuite":{"secret":"keep-me"}}}))
            try:
                # no fingerprint yet (pre-feature install): refresh once
                self.assertEqual(app.ensure_embedded_bundles_current(),
                                 ["kirraplaysuite"])
                self.assertEqual(calls,[("kirraplaysuite","native")])
                cfg=json.loads(app.CONFIG_PATH.read_text())
                self.assertEqual(
                    cfg["oidc_clients"]["kirraplaysuite"]["secret"],"keep-me")
                self.assertTrue((data/"library.json").exists())
                # current now: no second refresh on next startup
                self.assertEqual(app.ensure_embedded_bundles_current(),[])
                self.assertEqual(len(calls),1)
                # shipped code changes again: refresh again
                (shipped/"sw.js").write_text("kirraplay-suite-shell-v4")
                self.assertEqual(app.ensure_embedded_bundles_current(),
                                 ["kirraplaysuite"])
                # not installed: never auto-installed by refresh
                app.STATE_PATH.write_text(json.dumps({"apps":{}}))
                (app.APPS_DIR/"kirraplaysuite"/"docker-compose.yml").unlink(
                    missing_ok=True)
                (shipped/"sw.js").write_text("kirraplay-suite-shell-v5")
                self.assertEqual(app.ensure_embedded_bundles_current(),[])
            finally:
                (app.DEMO,app.CONFIG_PATH,app.STATE_PATH,app.APPS_DIR,
                 app.start_bundle_install,app.is_live_mode,app.audit)=old; app.EMBEDDED_APPS_DIR=app.ROOT/"apps"
        src=Path(app.__file__).read_text()
        self.assertIn("ensure_embedded_bundles_current()",src)
    def test_bundle_update_backend_ytdlp_verify(self):
        # Rasel hub12 26 Dec: curl updated KirraPlay UI on disk but
        # the old backend kept answering (YouTube 404 "Not found");
        # fingerprint matched so no refresh fired, and install
        # success never verified backend version / yt-dlp.
        import tempfile
        old=(app.DEMO,app.CONFIG_PATH,app.STATE_PATH,app.APPS_DIR,
             app.start_bundle_install,app.is_live_mode,app.audit,
             app._kirraplay_backend_status)
        calls=[]
        with tempfile.TemporaryDirectory() as td:
            td=pathlib.Path(td)
            app.DEMO=False; app.is_live_mode=lambda: False
            app.audit=lambda *a,**k: None
            app.CONFIG_PATH=td/"config.json"
            app.STATE_PATH=td/"state.json"
            app.APPS_DIR=td/"apps"; app.EMBEDDED_APPS_DIR=td/"apps"
            shipped=app.APPS_DIR/"kirraplaysuite"
            (shipped/"static").mkdir(parents=True)
            (shipped/"app.py").write_text("# engine")
            (shipped/"VERSION").write_text("0.7.7")
            (app.APPS_DIR/"kirraplay").mkdir(parents=True)
            (app.APPS_DIR/"kirraplay"/"docker-compose.yml").write_text("x")
            app.STATE_PATH.write_text(json.dumps({"apps":{
                "kirraplay":{"installed":True,"mode":"docker"}}}))
            def _fake_install(bid,mode="docker"):
                calls.append((bid,mode))
                app._mark_embedded_bundle_current(bid)
                return {"ok":True,"message":"job"}
            app.start_bundle_install=_fake_install
            try:
                fp=app._embedded_bundle_fingerprint("kirraplay")
                self.assertTrue(fp)
                # template-only change must change fingerprint
                real_compose=app.bundle_compose
                try:
                    app.bundle_compose=lambda bid: "yt-dlp bootstrap v2"
                    self.assertNotEqual(
                        app._embedded_bundle_fingerprint("kirraplay"),fp)
                finally:
                    app.bundle_compose=real_compose
                # fingerprint current + old backend answering (no
                # yt_dlp field) -> refresh anyway
                app.CONFIG_PATH.write_text(json.dumps(
                    {"embedded_bundle_code_hash_v3":{"kirraplay":fp}}))
                app._kirraplay_backend_status=lambda bid,timeout=2: {
                    "version":"0.5.0"}
                self.assertEqual(app.ensure_embedded_bundles_current(),
                                 ["kirraplay"])
                # current backend -> no refresh
                app._kirraplay_backend_status=lambda bid,timeout=2: {
                    "version":"0.7.7","yt_dlp":True,"js_runtime":"deno"}
                self.assertEqual(app.ensure_embedded_bundles_current(),[])
                # stopped backend -> left alone
                app._kirraplay_backend_status=lambda bid,timeout=2: {}
                self.assertEqual(app.ensure_embedded_bundles_current(),[])
                # verify: old then new backend, yt-dlp reported
                seq=[{"version":"0.5.0"},
                     {"version":"0.7.7","yt_dlp":True,
                      "js_runtime":"deno"}]
                app._kirraplay_backend_status=lambda bid,timeout=2: (
                    seq.pop(0) if len(seq)>1 else seq[0])
                ok,msg=app._verify_kirraplay_backend(
                    "kirraplay",wait=5,poll=0.01)
                self.assertTrue(ok,msg)
                self.assertIn("yt-dlp installed",msg)
                self.assertIn("deno",msg)
                # verify: yt-dlp missing is a plain warning, not fail
                app._kirraplay_backend_status=lambda bid,timeout=2: {
                    "version":"0.7.7","yt_dlp":False,"js_runtime":""}
                ok,msg=app._verify_kirraplay_backend(
                    "kirraplay",wait=1,poll=0.01)
                self.assertTrue(ok,msg)
                self.assertIn("yt-dlp is not installed",msg)
                # verify: old backend never replaced -> failure, so
                # fingerprint is not marked and refresh retries
                app._kirraplay_backend_status=lambda bid,timeout=2: {
                    "version":"0.5.0"}
                ok,msg=app._verify_kirraplay_backend(
                    "kirraplay",wait=0.05,poll=0.01)
                self.assertFalse(ok)
                self.assertIn("backend verification failed",msg)
            finally:
                (app.DEMO,app.CONFIG_PATH,app.STATE_PATH,app.APPS_DIR,
                 app.start_bundle_install,app.is_live_mode,app.audit,
                 app._kirraplay_backend_status)=old
        # shipped engine reports yt-dlp state in /api/status
        engine=(Path(app.__file__).parent/"apps"/"kirraplaysuite"/
                "app.py").read_text()
        self.assertIn('"yt_dlp": bool(ytdlp_path())',engine)
        self.assertIn('"js_runtime"',engine)
        src=Path(app.__file__).read_text()
        self.assertIn("_verify_kirraplay_backend(bundle_id,upd=upd,wait=300)",src)
        self.assertIn("_verify_kirraplay_backend(bundle_id,upd=upd,wait=120)",src)
        self.assertIn("embedded_bundle_code_hash_v3",src)
    def test_kirraencode_backup_watch_real_bundles(self):
        # Rasel 26 Dec: install failed — catalog ran python3 app.py
        # with no code mounted. Now embedded bundles, not catalog.
        default,_other=app.app_store_bundle_sections()
        ids=[b["id"] for b in default]
        for bid,port,https in (("kirraencode",8765,8477),
                               ("kirrabackup",8766,8478),
                               ("kirrawatch",8767,8479)):
            self.assertIn(bid,ids)
            self.assertNotIn(bid,[a["id"] for a in app.CATALOG])
            c=app.bundle_compose(bid)
            self.assertIn(f"./app.py:/opt/{bid}/app.py:ro",c)
            self.assertIn(f'"{port}:{port}"',c)
            self.assertTrue(app.native_available(bid))
            self.assertIn(bid,app.NATIVE_SPECS)
            self.assertIn(bid,app.EMBEDDED_CODE_BUNDLES)
            gate=app.gate_app(bid)
            self.assertEqual((gate["port"],gate["scheme"]),(https,"https"))
            import os
            shipped=os.path.join(os.path.dirname(app.__file__),
                                 "apps",bid,"app.py")
            self.assertTrue(os.path.isfile(shipped),shipped)
        # KirraWatch optional, NOT default-installed; opening it before
        # install shows friendly optional page, never proxy 404.
        self.assertNotIn("kirrawatch", app.DEFAULT_INSTALLED_BUNDLES)
        kw = next(b for b in app.BUNDLES if b["id"] == "kirrawatch")
        self.assertIn("Optional — not installed by default", kw["description"])
        _demo, _apps = app.DEMO, app.APPS_DIR
        try:
            app.DEMO = False
            with tempfile.TemporaryDirectory() as td:
                app.APPS_DIR = Path(td)
                self.assertTrue(app.optional_bundle_not_installed("kirrawatch"))
        finally:
            app.DEMO, app.APPS_DIR = _demo, _apps
        src = Path(app.__file__).read_text()
        self.assertIn("optional_bundle_not_installed(app_id)", src)
        self.assertIn("Optional app — not installed by default", src)
        # separate Play apps + Suite visible in Default, in order
        play=[i for i in ids if i.startswith("kirraplay") or
              i in ("kirramedia","kirracast")]
        self.assertEqual(play,["kirraplay","kirramedia","kirracast",
                               "kirraplaysuite"])
    def test_app_store_default_only_kirra_apps(self):
        # Rasel 26+30 Dec: Default section only Kirra apps; others
        # are normal apps. KirraCloud + KirraOffice + KirraPhotos +
        # KirraBackup are default-installed; KirraPlay Suite/NVR/
        # PikiStudio/Encode/Watch stay in Default, chosen only.
        default, other = app.app_store_bundle_sections()
        self.assertEqual([b["id"] for b in default],
                         list(app.KIRRA_BUNDLE_IDS))
        self.assertEqual(default[0]["id"], "kirraoffice")
        self.assertIn("KirraOffice", default[0]["name"])
        self.assertEqual(default[1]["id"], "nextcloud-onlyoffice")
        for bid in ("immich", "jellyfin", "kirraphotos", "adguard",
                    "dockhand", "duplicati", "urbackup"):
            self.assertIn(bid, [b["id"] for b in other], bid)
            self.assertFalse(app.is_kirra_app(
                next(b for b in app.BUNDLES if b["id"] == bid)), bid)
        self.assertEqual(app.DEFAULT_INSTALLED_BUNDLES,
                         ("nextcloud-onlyoffice", "kirraoffice",
                          "kirraphotos-app", "kirrabackup"))
        # standalone KirraOffice compose: OnlyOffice only, no Nextcloud
        office = app.bundle_compose("kirraoffice")
        self.assertIn("onlyoffice/documentserver", office)
        self.assertIn('"8082:80"', office)
        self.assertNotIn("nextcloud:", office)
        self.assertEqual(app.app_https_endpoint(
            next(b for b in app.BUNDLES if b["id"] == "kirraoffice")),
            (8483, "https"))
        # catalog Kirra built-ins are Kirra apps; custom apps are normal
        for a in app.CATALOG:
            self.assertEqual(app.is_kirra_app(a),
                             a["category"].startswith("Kirra"), a["id"])
        self.assertFalse(app.is_kirra_app(
            {"id": "kirrabackup", "category": "Kirra Built-in",
             "custom": True}))
        src = open(app.__file__).read()
        for tok in ("Default — Kirra apps", "__DEFAULT_BUNDLES__",
                    "__OTHER_BUNDLES__", "__KIRRA_APPS__",
                    "Install default apps (KirraCloud, KirraOffice, KirraPhotos, KirraBackup)",
                    "⭐ Default installed",
                    "ensure_default_apps()"):
            self.assertIn(tok, src)
        # default install plan: KirraCloud (includes KirraOffice)
        # + KirraPhotos; standalone KirraOffice never beside Cloud;
        # nothing else auto-installed
        self.assertEqual(app._default_install_plan({}),
                         ["nextcloud-onlyoffice", "kirraphotos-app",
                          "kirrabackup"])
        self.assertEqual(app._default_install_plan(
            {"nextcloud-onlyoffice": {"installed": True},
             "kirraphotos-app": {"installed": True},
             "kirrabackup": {"installed": True}}), [])
        for bid in ("kirraplaysuite", "kirranvr", "pikistudio",
                    "kirraencode", "kirrawatch"):
            self.assertIn(bid, app.KIRRA_BUNDLE_IDS)
            self.assertNotIn(bid, app.DEFAULT_INSTALLED_BUNDLES)
        # KirraCloud compose reuses standalone KirraOffice on 8082
        import tempfile, pathlib as _pl
        _tmp = _pl.Path(tempfile.mkdtemp())
        (_tmp / "kirraoffice").mkdir()
        (_tmp / "kirraoffice" / "docker-compose.yml").write_text("x")
        _old = app.APPS_DIR; app.APPS_DIR = _tmp
        try:
            cloud = app.bundle_compose("nextcloud-onlyoffice")
        finally:
            app.APPS_DIR = _old
        self.assertNotIn("\n  onlyoffice:", cloud)
        self.assertIn("reused from standalone KirraOffice", cloud)
        # auto-install guards: never demo/live, opt-out honoured
        import inspect
        guard = inspect.getsource(app.ensure_default_apps)
        for tok in ("DEMO", "NAS_ONLY", "is_live_mode()",
                    "default_apps_install",
                    "default_apps_attempted_v3"):
            self.assertIn(tok, guard)
    def test_record_quality_ui(self):
        for tok in ("nvrQual-","Original copy (best quality)","H.265 compressed","Web 720p","GB/day","record_quality"):
            self.assertIn(tok, app.PAGE if hasattr(app,"PAGE") else open(app.__file__).read())
    def test_gate_icons_relevant_not_letter(self):
        # Rasel 25 Dec: gatekeeper shows relevant app icon, not letter K
        expect={"kirranvr":"cctv","kirraoffice":"briefcase","nextcloud-onlyoffice":"cloud",
                "kirraphotos":"image","jellyfin":"film",
                "kirrateam-vault":"key"}
        for app_id,icon in expect.items():
            gate=app.gate_app(app_id)
            self.assertEqual(gate["icon"],icon,app_id)
            self.assertIn("<svg",gate["icon_svg"],app_id)
        for a in app.CATALOG:
            self.assertIn("<svg",app.app_icon_svg(a["id"],a["name"],a["category"]))
    def test_panels_removed_system_tools_own(self):
        # Rasel 27 Dec: System Tools is KirraNAS own; Casa/Webmin/Cosmos gone.
        self.assertEqual(app.GATE_PANELS, [])
        for pid in ("casaos", "webmin", "cosmos"):
            self.assertIsNone(app.gate_app(pid), pid)
            self.assertNotIn(pid, [b["id"] for b in app.BUNDLES], pid)
        src = open(app.__file__).read()
        self.assertIn("KirraNAS own system tools", src)
        self.assertNotIn("CasaOS ★ Recommended", src)
        # Product-name audit (Rasel 30 Dec): KirraNAS primary/own design;
        # upstream names only factual (installed app/panel, port, install).
        for bad in ("Zentyal", "WebZFS", "Jellyfin-like", "Webmin-style",
                    "PhotoPrism (alternative", "Jellyfin (alternative"):
            self.assertNotIn(bad, src, bad)
        base = Path(app.__file__).parent
        for rel in ("README.md", "docs/HELP.md", "docs/FEATURE-PARITY.md",
                    "docs/INSTALL.md", "docs/DIRECTORY.md",
                    "docs/install-wayc-shell.svg"):
            doc = (base / rel).read_text()
            for bad in ("CasaOS ★ Recommended", "default alternative panel",
                        "CasaOS (default/recommended)", "Zentyal-style",
                        "WebZFS-inspired", "Installing alternative panels by default"):
                self.assertNotIn(bad, doc, f"{rel}: {bad}")
        self.assertIn("KirraNAS is the primary panel",
                      (base / "README.md").read_text())

    def test_https_all_apps_gate_and_proxy(self):
        # Rasel 25 Dec 2026: everything HTTPS, especially Kirra apps.
        expect={"kirranvr":8448,"immich":8449,"jellyfin":8450,
                "dockhand":8451,"adguard":8452,"duplicati":8453,
                "urbackup":8454,"grafana":8472,"gitea":8469,
                "paperless":8460,"openwebui":8475,"kirrabackup":8478,
                "nextcloud":8480,"photoprism":8446,"vaultwarden":8445,
                "nextcloud-onlyoffice":8443,"kirraphotos":8446,
                "kirrateam-vault":8445}
        for app_id,port in expect.items():
            gate=app.gate_app(app_id)
            self.assertIsNotNone(gate,app_id)
            self.assertEqual((gate["port"],gate["scheme"]),(port,"https"),app_id)
            self.assertTrue(app.gate_url(gate,"nas","app").startswith(
                f"https://nas:{port}"),app_id)
        # every catalog/bundle web app is https; non-web excluded
        for a in app.CATALOG+app.BUNDLES:
            if a["id"] in app.NON_WEB_APPS or a.get("builtin"): continue
            self.assertEqual(app.app_https_endpoint(a)[1],"https",a["id"])
        for app_id in app.NON_WEB_APPS:
            self.assertEqual(app.gate_app(app_id)["scheme"],"http",app_id)
        # registry: unique https ports except catalog/bundle twins
        reg=app.https_proxy_registry(cfg={"custom_apps":[
            {"id":"custom-x","name":"X","port":9999,"custom":True}]})
        self.assertEqual(reg["kirranvr"]["backends"],[8770])
        self.assertEqual(reg["custom-x"]["https_port"],8500)
        self.assertEqual(reg["custom-x"]["backends"],[9999])
        ports=[v["https_port"] for v in reg.values()]
        self.assertEqual(len(ports),len(set(ports)))
        # proxy rewrite: backend redirect + cookie -> https proxy
        req,up=app._rewrite_proxy_request(
            b"GET /login HTTP/1.1\r\nHost: nas:8448\r\nConnection: keep-alive",
            "10.0.0.5",8770)
        self.assertIn(b"Host: 127.0.0.1:8770",req)
        resp=app._rewrite_proxy_response(
            b"HTTP/1.1 302 Found\r\nLocation: http://nas:8770/login\r\nSet-Cookie: a=b",
            [8770],8448)
        self.assertIn(b"Location: https://nas:8448/login",resp)
        self.assertIn(b"Secure",resp)
        # KirraNVR compose/native redirect is https 8448
        self.assertIn("https://",app.bundle_compose("kirranvr"))
        src=open(app.__file__).read()
        self.assertNotIn("http://{host}:8770/oidc/callback",src)
        self.assertNotIn("http://{lan_ip()}:8770/oidc/callback",src)
        # IP repair knows https proxy ports
        self.assertTrue({8448,8450,8472,8500} <= app._nas_url_ports())
        app.DEMO=True
        self.assertIsNone(app.start_https_proxies())
    def test_help_topic(self):
        self.assertTrue(any(t[0]=="kirranvr" for t in app.HELP_TOPICS))
    def test_dashboard_hides_kirranvr_before_install(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            # Rasel 30 Dec: NVR not default, no left menu, no card
            # before install — App Store chosen-only.
            cards = app.dashboard_bundle_apps({}, {}, apps_dir=td, port_open=lambda p: False)
            nvr = [c for c in cards if c["id"]=="kirranvr"]
            self.assertEqual(len(nvr), 0)
            # camera added in module, bundle not installed: configured card
            cfg = {"nvr": {"cameras": [{"name": "Front"}]}}
            nvr = [c for c in app.dashboard_bundle_apps({}, cfg, apps_dir=td, port_open=lambda p: False)
                   if c["id"]=="kirranvr"][0]
            self.assertTrue(nvr["_configured"]); self.assertFalse(nvr["_installed"])
            # port 8770 listening: installed + running even without state
            nvr = [c for c in app.dashboard_bundle_apps({}, {}, apps_dir=td,
                   port_open=lambda p: p==8770) if c["id"]=="kirranvr"][0]
            self.assertTrue(nvr["_installed"]); self.assertTrue(nvr["_running"])
            # compose present but stopped: installed, not running
            d = Path(td)/"kirranvr"; d.mkdir(); (d/"docker-compose.yml").write_text("services: {}")
            nvr = [c for c in app.dashboard_bundle_apps({}, {}, apps_dir=td, port_open=lambda p: False)
                   if c["id"]=="kirranvr"][0]
            self.assertTrue(nvr["_installed"]); self.assertFalse(nvr["_running"])
            # KirraOffice: background document service, never a dashboard
            # card (Rasel, 26 Dec) — even installed + port listening.
            cards = app.dashboard_bundle_apps(
                {"kirraoffice": {"installed": True, "running": True}}, {},
                apps_dir=td, port_open=lambda p: p == 8082)
            self.assertNotIn("kirraoffice", [c["id"] for c in cards])
            self.assertIn("kirraoffice", app.DASHBOARD_HIDDEN_BUNDLES)
            # ...but it stays default-installed + in the App Store.
            self.assertEqual(app.DEFAULT_INSTALLED_BUNDLES,
                         ("nextcloud-onlyoffice", "kirraoffice",
                          "kirraphotos-app", "kirrabackup"))
            self.assertEqual(app.app_store_bundle_sections()[0][0]["id"],
                             "kirraoffice")


class AppUninstallTests(unittest.TestCase):
    """Uninstall + complete remove data (Rasel 27 Dec 2026)."""
    def setUp(self):
        import tempfile
        from unittest import mock
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._saved = (app.APPS_DIR, app.STATE_PATH, app.CONFIG_PATH, app.DEMO)
        app.APPS_DIR = base / "kirra-apps"
        app.STATE_PATH = base / "state.json"
        app.CONFIG_PATH = base / "config.json"
        app.DEMO = False
        self._which = mock.patch.object(app.shutil, "which", lambda x: None)
        self._which.start()
        folder = app.APPS_DIR / "metube"
        (folder / "downloads").mkdir(parents=True)
        (folder / "docker-compose.yml").write_text("services: {metube: {image: x}}\n")
        (folder / "downloads" / "video.mp4").write_text("data")
        app.save_json(app.STATE_PATH, {"apps": {"metube": {
            "installed": True, "running": True,
            "compose": str(folder / "docker-compose.yml")}}})
        app.save_json(app.CONFIG_PATH, {"oidc_clients": {"metube": {"client_id": "x"}}})
    def tearDown(self):
        self._which.stop()
        app.APPS_DIR, app.STATE_PATH, app.CONFIG_PATH, app.DEMO = self._saved
        self._tmp.cleanup()
    def _wait(self, r):
        import time
        self.assertTrue(r["ok"], r)
        for _ in range(100):
            if app.JOBS[r["job"]]["done"]: break
            time.sleep(0.05)
        job = app.JOBS[r["job"]]
        self.assertTrue(job["done"], job)
        return job
    def test_admin_only_and_typed_confirm_and_builtin(self):
        self.assertFalse(app.uninstall_app("metube", role="user")["ok"])
        self.assertFalse(app.uninstall_app(
            "metube", remove_data=True, confirm="yes", role="admin")["ok"])
        r = app.uninstall_app("pikistudio", role="admin")
        self.assertFalse(r["ok"]); self.assertIn("built into", r["error"])
        self.assertTrue((app.APPS_DIR / "metube" / "downloads" / "video.mp4").exists())
    def test_keep_data_then_complete_remove(self):
        folder = app.APPS_DIR / "metube"
        job = self._wait(app.uninstall_app("metube", role="admin"))
        self.assertTrue(job["ok"], job)
        # data kept, but app reads as uninstalled everywhere
        self.assertTrue((folder / "downloads" / "video.mp4").exists())
        self.assertFalse((folder / "docker-compose.yml").exists())
        self.assertTrue((folder / "docker-compose.yml.uninstalled").exists())
        self.assertNotIn("metube", app.state().get("apps", {}))
        self.assertFalse(app._bundle_present("metube"))
        # reinstall state, then complete removal
        (folder / "docker-compose.yml").write_text("services: {metube: {image: x}}\n")
        app.save_json(app.STATE_PATH, {"apps": {"metube": {"installed": True}}})
        job = self._wait(app.uninstall_app(
            "metube", remove_data=True, confirm="REMOVE metube", role="admin"))
        self.assertTrue(job["ok"], job)
        self.assertFalse(folder.exists())
        self.assertNotIn("metube", app.config().get("oidc_clients", {}))
        self.assertNotIn("metube", app.state().get("apps", {}))
    def test_uninstall_ui_and_routes_wired(self):
        import inspect
        src = inspect.getsource(app.page)
        self.assertIn("uninstallApp", src)
        self.assertIn("Completely remove data", src)
        self.assertIn("Keep data (recommended)", src)
        whole = Path(app.__file__).read_text()
        self.assertIn('action == "uninstall"', whole)
        self.assertIn('parts[3]=="uninstall"', whole)

class BundleInstallJobTest(unittest.TestCase):
    def test_install_is_background_job_with_progress(self):
        import time as _t
        old_demo, old_dir = app.DEMO, app.APPS_DIR
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            app.DEMO = True; app.APPS_DIR = Path(td)
            try:
                r = app.start_bundle_install("kirranvr")
                self.assertTrue(r["ok"]); self.assertIn("job", r)
                for _ in range(50):
                    j = app.JOBS[r["job"]]
                    if j["done"]: break
                    _t.sleep(0.1)
                self.assertTrue(j["done"]); self.assertTrue(j["ok"])
                self.assertEqual(j["pct"], 100)
                self.assertEqual(j["kind"], "bundle.install")
                self.assertIn("KirraNVR", j["label"])
                # bottom task bar lists it
                self.assertTrue(any(x["id"] == r["job"] and x["status"] == "done"
                                    for x in app.jobs_list()))
                self.assertTrue((Path(td)/"kirranvr"/"docker-compose.yml").exists())
            finally:
                app.DEMO, app.APPS_DIR = old_demo, old_dir
    def test_unknown_bundle_no_job(self):
        r = app.start_bundle_install("nope")
        self.assertFalse(r["ok"]); self.assertNotIn("job", r)
    def test_install_popup_renders_immediately(self):
        # Regression (Rasel, Mint/Hyper-V): bundle() used esc() which was
        # only defined inside other functions -> ReferenceError after the
        # window opened, leaving a completely empty install popup.
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        global_esc = src.index("\nfunction esc(t){")
        self.assertLess(global_esc, src.index("async function bundle(id,mode)"))
        self.assertLess(global_esc, src.index("function showJobPopup"))
        # immediate stage/bar/log shell + immediate first poll (not only
        # after the 700ms interval), and a visible missing-job error
        self.assertIn("function jobShell(title,logText)", src)
        self.assertIn("jobShell('Installing '+id", src)
        self.assertIn("tickJob();win._jobTimer=setInterval(tickJob,700)", src)
        self.assertIn("Install job not found on KirraNAS", src)
        self.assertIn("did not return a job id", src)
        # backend job carries stage+log from the very first poll
        self.assertIn("Install requested for {name}", src)


class TlsTests(unittest.TestCase):
    """ISO installs strip certs; first boot must come up HTTPS, and a
    partial generation (ca.pem only) must self-heal, not stay HTTP."""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self._root, self._demo = app.ROOT, app.DEMO
        app.ROOT = Path(self._tmp.name)
        app.DEMO = False

    def tearDown(self):
        app.ROOT, app.DEMO = self._root, self._demo
        self._tmp.cleanup()

    def test_fresh_install_generates_https_pair(self):
        app.ensure_tls()
        self.assertTrue(app._tls_pair_ok())
        self.assertTrue((app.ROOT / "ca.pem").exists())

    def test_ca_only_partial_state_self_heals(self):
        app.ensure_tls()
        (app.ROOT / "cert.pem").unlink()
        (app.ROOT / "key.pem").unlink()
        self.assertFalse(app._tls_pair_ok())
        app.ensure_tls()
        self.assertTrue(app._tls_pair_ok())

    def test_banner_and_installer_say_https(self):
        root = Path(__file__).resolve().parent.parent
        banner = (root / "scripts/kirranas-banner.sh").read_text()
        self.assertIn("$SCHEME://$ip:8768", banner)
        self.assertNotIn("http://$ip:8768", banner)
        install = (root / "install.sh").read_text()
        self.assertIn("https://$IP:$PORT", install)
        self.assertNotIn("http://$IP:$PORT", install)

    def test_installer_panels_removed_by_default(self):
        # Rasel Mint 25 Dec: panels were only enabled if present, never
        # installed, so a fresh machine showed "not installed (skipped)".
        install = (Path(__file__).resolve().parent.parent / "install.sh").read_text()
        # Rasel 27 Dec: System Tools own; Casa/Webmin/Cosmos removed.
        self.assertIn('WITH_PANELS="0"', install)
        self.assertIn("--with-panels", install)  # legacy opt-in only
        self.assertIn("webmin-setup-repo.sh", install)
        self.assertIn("apt-get install -y --install-recommends webmin", install)
        self.assertIn("https://get.casaos.io", install)
        self.assertIn("port=3868", install)
        self.assertNotIn("HttpPort = 3868", install)  # wrong key CasaOS ignores
        self.assertIn("systemctl enable --now webmin", install)
        self.assertNotIn("not installed (skipped)", install)


class UserDirectoryTests(unittest.TestCase):
    def setUp(self):
        self._demo = app.DEMO; app.DEMO = True
    def tearDown(self):
        app.DEMO = self._demo
    def test_password_newline_rejected(self):
        r = app.user_action(form(action="create", name="alice", password="bad\nroot:x", role="user"))
        self.assertFalse(r["ok"])
    def test_short_password_and_reserved_rejected(self):
        self.assertFalse(app.user_action(form(action="create", name="alice", password="short", role="user"))["ok"])
        self.assertFalse(app.user_action(form(action="delete", name="root", confirm="root"))["ok"])
    def test_directory_admin_only_and_validation(self):
        self.assertFalse(app.directory_action(form(action="user-create", name="alice", password="Str0ng!Pass"), role="user")["ok"])
        self.assertIn("avoid .local", app._ad_domain_error("ad.example.local"))
        self.assertIsNone(app._ad_domain_error("ad.example.com"))
        r = app.directory_action(form(action="provision", domain="ad.example.com", netbios="KIRRA",
                                      password="Str0ng!Passw0rd", confirm="ad.example.com"), role="admin")
        self.assertTrue(r["ok"], r)
    def test_directory_available_in_nas_only_32bit(self):
        # Rasel 25 Dec: 32-bit NAS-only must include AD functions.
        root = Path(__file__).resolve().parent.parent
        src = (root / "app.py").read_text()
        self.assertIn("data-win=directory", src)  # dock unconditional
        self.assertIn("Directory & Domain", app.NAS_ONLY_MSG)
        for f in ("install.sh", "build-iso.sh"):
            s = (root / f).read_text()
            for pkg in ("samba-ad-dc", "krb5-user", "winbind", "ldb-tools"):
                self.assertIn(pkg, s, f"{pkg} missing in {f}")
        # directory_action itself is not NAS-only gated
        import inspect
        self.assertNotIn("nas_only", inspect.getsource(app.directory_action))
    def test_directory_demo_status(self):
        st = app.directory_status()
        self.assertTrue(st["provisioned"]); self.assertIn("Administrator", st["users"])


class DialogWindowTests(unittest.TestCase):
    """Rasel 25 Dec: no browser prompt/confirm/alert — floating app windows."""
    def test_no_browser_dialogs_in_portal(self):
        import re
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        self.assertEqual(re.findall(r"\b(?:prompt|confirm|alert)\s*\(", src), [])
    def test_dialog_engine_present(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        for need in ("function kirraDialog", "kirraConfirm", "kirraAlert",
                     "kirraLoginDialog", "dlgwin", "Type the full snapshot name"):
            self.assertIn(need, src)


class FolderUploadTests(unittest.TestCase):
    """Rasel 25 Dec: dragging a folder must upload folder + contents."""
    def test_safe_relpath_keeps_structure(self):
        self.assertEqual(str(app.safe_relpath("Photos/2026/a.jpg")),
                         "Photos/2026/a.jpg")
        self.assertEqual(str(app.safe_relpath("a\\b\\c.txt")), "a/b/c.txt")
    def test_safe_relpath_rejects_traversal(self):
        for bad in ("../etc/passwd", "/abs/x", "a/../../b", "", ".."):
            self.assertIsNone(app.safe_relpath(bad), bad)
    def test_folder_drag_engine_present(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        for need in ("webkitGetAsEntry", "createReader", "readEntries",
                     "webkitdirectory", "webkitRelativePath",
                     "fm-upload", "relpath", "Upload folder"):
            self.assertIn(need, src)


class PhotosScanTests(unittest.TestCase):
    """Rasel 25 Dec: KirraPhotos empty, no scan option visible."""
    def test_scan_ui_and_endpoint_present(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        for need in ("scanPhotos", "🔍 Scan / Index photos",
                     "/api/photos/index", "/api/photos/status",
                     "\"photoprism\",\"index\"", "no add-folder step",
                     "PHOTOPRISM_INDEX_SCHEDULE=@every 3h",
                     "auto-index on install"):
            self.assertIn(need, src)
        # Rasel 25 Dec: no Scan button on dashboard Installed Apps;
        # manual scan stays on the App Store KirraPhotos card only.
        self.assertNotIn('">🔍 Scan photos</button>', src)
        self.assertEqual(src.count('onclick=\\"scanPhotos()\\">🔍 Scan'), 1)
    def test_index_admin_only(self):
        if app.DEMO:
            self.skipTest("demo")
        r = app.start_photos_index(role="user")
        self.assertFalse(r["ok"]); self.assertIn("admin only", r["error"])
    def test_photoprism_sso_autologin_and_roles(self):
        a = app.gate_app("kirraphotos")
        self.assertTrue(app.gate_url(a, "nas", "sso").endswith("/api/v1/oidc/login"))
        self.assertTrue(app.gate_url(a, "nas", "app").endswith("/library/login"))
        src = pathlib.Path(app.__file__).read_text()
        self.assertIn("PHOTOPRISM_OIDC_REDIRECT=true", src)
        self.assertIn("promote_photoprism_sso_users", src)
    def test_photos_status_shape(self):
        st = app.photos_status()
        for k in ("running", "pools", "homes", "pool_photos", "home_photos", "guidance"):
            self.assertIn(k, st)


class RcloneRemoteTests(unittest.TestCase):
    """Rasel 25 Dec: remote added but not showing in KirraBackup.
    Portal runs as root; user-added remotes live in their own config."""
    def test_parse_user_config_names_types_only(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "rclone.conf"
            cfg.write_text("[gdrive]\ntype = drive\ntoken = SECRET\n"
                           "[nas-backup]\ntype = sftp\npass = SECRET2\n")
            ds = app._parse_rclone_config(cfg, "netadmin")
            self.assertEqual([(d["name"], d["type"], d["owner"]) for d in ds],
                             [("gdrive", "drive", "netadmin"),
                              ("nas-backup", "sftp", "netadmin")])
            self.assertNotIn("SECRET", str(ds))
    def test_config_for_user_remote_and_cmd(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "rclone.conf"
            cfg.write_text("[gdrive]\ntype = drive\n")
            orig = app._rclone_config_paths
            app._rclone_config_paths = lambda: [(str(cfg), "netadmin")]
            try:
                self.assertEqual(app.rclone_config_for("gdrive:Backups"), str(cfg))
                cmd = app.rclone_cmd(["copy", "/srv/x", "gdrive:Backups"],
                                     "gdrive:Backups")
                self.assertEqual(cmd[:3], ["rclone", "--config", str(cfg)])
                self.assertEqual(app.rclone_remotes()["remotes"], ["gdrive:"])
            finally:
                app._rclone_config_paths = orig
    def test_refresh_button_present(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        for need in ("bkRefreshRemotes", "Refresh remotes", "loadRemotes",
                     "_rclone_config_paths", "/home"):
            self.assertIn(need, src)
    def test_backup_browse_picker(self):
        # Ashi 0.3.8 is the standard backup UI (browse in its dashboard);
        # KirraNAS keeps the browse API behind it.
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        dash = (Path(__file__).resolve().parent.parent /
                "apps/kirrabackup/dashboard.py").read_text()
        self.assertIn("/api/backup/browse", src)
        for need in ("openBrowse('jsrc')", "openBrowse('jdst')", "Browse…"):
            self.assertIn(need, dash)
        orig = app.DEMO; app.DEMO = True
        try:
            root = app.backup_browse("")
            self.assertTrue(root["ok"]); self.assertTrue(root["shortcuts"]); self.assertTrue(root["remotes"])
            local = app.backup_browse("/srv")
            self.assertEqual(local["path"], "/srv"); self.assertTrue(local["entries"])
            remote = app.backup_browse("gdrive:")
            self.assertIn("gdrive:Backups", [e["path"] for e in remote["entries"]])
            self.assertFalse(app.backup_browse("nope:")["ok"])
            self.assertFalse(app.backup_browse("gdrive:../etc")["ok"])
        finally:
            app.DEMO = orig

class TestNvrPlayback(unittest.TestCase):
    def test_recordings_list_cleanup_and_player(self):
        import tempfile, os, time
        src=(Path(__file__).resolve().parent.parent/"app.py").read_text()
        for need in ("nvrPlayer","nvrPbCam","nvrPbDate","/api/nvr/recordings","nvrPlay"):
            self.assertIn(need,src)
        orig_demo,orig_cfg=app.DEMO,app.config
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"Pargola"; folder.mkdir()
            empty=folder/"2026-12-24_15-10-14.mp4"; empty.write_bytes(b"")
            old=time.time()-3600; os.utime(empty,(old,old))
            good=folder/"2026-12-24_15-20-00.mp4"; good.write_bytes(b"x"*5000)
            app.DEMO=False
            app.config=lambda: {"nvr":{"storage_path":d,"cameras":[]}}
            try:
                r=app.nvr_recordings()
                self.assertEqual([x["file"] for x in r["recordings"]],["2026-12-24_15-20-00.mp4"])
                self.assertFalse(empty.exists())
                self.assertIsNotNone(app.nvr_recording_file("Pargola","2026-12-24_15-20-00.mp4"))
                self.assertIsNone(app.nvr_recording_file("..","config.json"))
            finally:
                app.DEMO,app.config=orig_demo,orig_cfg


class SharePermissionTests(unittest.TestCase):
    def test_smb_snippet_permissions_and_guest(self):
        share = {"name": "Photos", "path": "/srv/photos", "protocol": "smb",
                 "readonly": False, "guest": False,
                 "permissions": {"users": {"rasel": "rw", "guest1": "deny"},
                                 "groups": {"family": "ro"}}}
        text = app.smb_snippet(share)
        self.assertIn("valid users = rasel @family", text)
        self.assertIn("write list = rasel", text)
        self.assertIn("read list = @family", text)
        self.assertIn("invalid users = guest1", text)
        self.assertIn("guest ok = no", text)
        share["guest"] = True
        self.assertIn("guest ok = yes", app.smb_snippet(share))

    def test_nfs_snippet_clients_and_readonly(self):
        share = {"name": "Media", "path": "/srv/media", "protocol": "nfs",
                 "readonly": True,
                 "nfs_clients": [{"client": "192.168.22.0/24", "mode": "rw"},
                                 {"client": "192.168.11.50", "mode": "ro"}]}
        text = app.nfs_snippet(share)
        self.assertIn("/srv/media 192.168.22.0/24(ro,", text)
        self.assertIn("/srv/media 192.168.11.50(ro,", text)

    def test_edit_share_demo_and_validation(self):
        import json as _json
        orig = app.DEMO; app.DEMO = True
        try:
            data = app.shares_data()
            self.assertEqual([x["name"] for x in data["shares"]], ["Photos", "Media"])
            self.assertTrue(data["users"]); self.assertTrue(data["groups"])
            r = app.share_action(form(
                action="edit", original_name="Photos", original_protocol="smb",
                name="Photos", path="/srv/photos", protocol="smb", readonly="0",
                guest="0", apply_acl="1",
                permissions=_json.dumps({"users": {"rasel": "rw"},
                                         "groups": {"family": "deny"}}),
                nfs_clients="[]"), role="admin")
            self.assertTrue(r["ok"], r)
            self.assertIn("ACLs simulated", r["message"])
            bad = app.share_action(form(
                action="edit", original_name="Media", original_protocol="nfs",
                name="Media", path="/srv/media", protocol="nfs",
                permissions="{}", nfs_clients='[{"client":"bad;rm","mode":"rw"}]'),
                role="admin")
            self.assertFalse(bad["ok"])
            self.assertFalse(app.share_action(form(action="delete",
                original_name="Photos", original_protocol="smb"), role="user")["ok"]
                if not app.DEMO else False)
        finally:
            app.DEMO = orig

    def test_share_editor_ui_present(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        for need in ("editShare", "Edit permissions", "/api/shares",
                     "NFS clients", "Apply folder ACLs", "Guest access"):
            self.assertIn(need, src)


class OidcHealTests(unittest.TestCase):
    """Rasel 25 Dec 2026: KirraNVR on fresh Mint VM dead-ended at
    {"error":"invalid_client"} — client registration missing/mismatched.
    Bundle install, gate and authorize must self-heal registration and
    redirect URI (host change), adopting the compose secret."""

    def setUp(self):
        import tempfile
        self._td = tempfile.TemporaryDirectory()
        td = Path(self._td.name)
        self._orig = (app.CONFIG_PATH, app.APPS_DIR, app.DEMO, app.lan_ip)
        app.CONFIG_PATH = td / "config.json"      # fresh install: no file
        app.APPS_DIR = td / "apps"
        app.APPS_DIR.mkdir()
        app.DEMO = False
        app.lan_ip = lambda: "192.168.11.50"

    def tearDown(self):
        app.CONFIG_PATH, app.APPS_DIR, app.DEMO, app.lan_ip = self._orig
        self._td.cleanup()

    def _saved_clients(self):
        import json as _json
        return _json.loads(app.CONFIG_PATH.read_text())["oidc_clients"]

    def test_fresh_config_bundle_compose_registers_client(self):
        compose = app.bundle_compose("kirranvr")
        self.assertIn("KIRRANVR_OIDC_CLIENT_ID=kirranas-kirranvr", compose)
        clients = self._saved_clients()
        self.assertIn("kirranvr", clients)
        self.assertEqual(clients["kirranvr"]["redirect_uris"],
                         ["https://192.168.11.50:8448/oidc/callback"])
        # secret in compose is the registered secret, and stable
        self.assertIn(clients["kirranvr"]["client_secret"], compose)
        again = app.ensure_oidc_client("kirranvr")
        self.assertEqual(again["client_secret"],
                         clients["kirranvr"]["client_secret"])

    def test_oidc_clients_never_wipes_existing(self):
        import json as _json
        app.CONFIG_PATH.write_text(_json.dumps({"oidc_clients": {
            "kirranvr": {"client_id": "kirranas-kirranvr",
                         "client_secret": "keepme"}}}))
        clients = app.oidc_clients()  # seeds nextcloud/immich
        self.assertEqual(clients["kirranvr"]["client_secret"], "keepme")
        self.assertEqual(self._saved_clients()["kirranvr"]["client_secret"],
                         "keepme")

    def test_heal_adopts_compose_secret(self):
        folder = app.APPS_DIR / "kirranvr"; folder.mkdir(parents=True)
        (folder / "docker-compose.yml").write_text(
            "services:\n  kirranvr:\n    environment:\n"
            "      - KIRRANVR_OIDC_CLIENT_ID=kirranas-kirranvr\n"
            "      - KIRRANVR_OIDC_CLIENT_SECRET=compose-secret-123\n")
        # config lost the client entirely (fresh/restored config)
        entry, err = app.oidc_authorize_client(
            "kirranas-kirranvr",
            "http://192.168.11.50:8770/oidc/callback", "192.168.11.50")
        self.assertIsNone(err)
        self.assertEqual(entry["client_secret"], "compose-secret-123")
        self.assertEqual(self._saved_clients()["kirranvr"]["client_secret"],
                         "compose-secret-123")

    def test_gate_heal_updates_redirect_on_host_change(self):
        app.ensure_oidc_client(
            "kirranvr",
            redirect_uri="http://192.168.11.50:8770/oidc/callback")
        app.gate_oidc_heal(app.gate_app("kirranvr"), "192.168.11.99")
        # HTTPS upgrade: http callback superseded by https://host:8448
        self.assertEqual(self._saved_clients()["kirranvr"]["redirect_uris"],
                         ["https://192.168.11.99:8448/oidc/callback"])

    def test_authorize_rejects_unknown_and_foreign(self):
        entry, err = app.oidc_authorize_client(
            "kirranas-nope", "http://192.168.11.50:8770/oidc/callback",
            "192.168.11.50")
        self.assertIsNone(entry); self.assertEqual(err, "invalid_client")
        app.ensure_oidc_client(
            "kirranvr",
            redirect_uri="http://192.168.11.50:8770/oidc/callback")
        entry, err = app.oidc_authorize_client(
            "kirranas-kirranvr", "https://evil.example/oidc/callback",
            "192.168.11.50")
        self.assertIsNone(entry); self.assertEqual(err, "invalid_client")
        # same NAS, new address: accepted and registration updated
        entry, err = app.oidc_authorize_client(
            "kirranas-kirranvr",
            "http://192.168.11.99:8770/oidc/callback", "192.168.11.99")
        self.assertIsNone(err)
        self.assertEqual(entry["redirect_uris"],
                         ["http://192.168.11.99:8770/oidc/callback"])

    def test_save_json_atomic_no_tmp_left(self):
        import json as _json
        target = app.CONFIG_PATH
        app.save_json(target, {"a": 1})
        self.assertEqual(_json.loads(target.read_text()), {"a": 1})
        self.assertEqual(list(target.parent.glob("*.tmp*")), [])

class HostChangeRepairTests(unittest.TestCase):
    """Rasel 25 Dec 2026: changing the Mint VM IP broke KirraNVR and
    the landing/gate flow — redirects pointed at the old IP baked
    into compose env at install time. Startup + gate must rewrite
    stored hosts to the current address and recreate affected apps."""

    def setUp(self):
        import tempfile
        self._td = tempfile.TemporaryDirectory()
        td = Path(self._td.name)
        self._orig = (app.CONFIG_PATH, app.APPS_DIR, app.DEMO,
                      app.lan_ip, app.ROOT)
        app.CONFIG_PATH = td / "config.json"
        app.APPS_DIR = td / "apps"; app.APPS_DIR.mkdir()
        app.ROOT = td
        app.DEMO = False
        app.lan_ip = lambda: "192.168.11.99"  # new address
        old = "192.168.11.50"
        def put(rel, text):
            p = app.APPS_DIR / rel; p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text); return p
        put("kirranvr/docker-compose.yml",
            "services:\n  kirranvr:\n    environment:\n"
            f"      - KIRRANVR_OIDC_ISSUER=https://{old}:8768\n"
            "      - CAMERA=rtsp://192.168.22.6:554/stream1\n")
        put("kirraphotos/docker-compose.yml",
            f"      - PHOTOPRISM_OIDC_URI=https://{old}:8768\n"
            f"      - PHOTOPRISM_SITE_URL=https://{old}:8446/\n")
        put("kirrateam-vault/docker-compose.yml",
            f"      - DOMAIN=https://{old}:8445\n"
            f"      - SSO_AUTHORITY=https://{old}:8768\n")
        put("grafana/docker-compose.yml",
            f'      - "GF_AUTH_GENERIC_OAUTH_AUTH_URL=https://{old}:8768/oidc/authorize"\n')
        put("kirranvr/native/kirranvr.service",
            f"Environment=KIRRANVR_OIDC_ISSUER=https://{old}:8768\n")
        put("jellyfin/config/plugins/configurations/SSO-Auth.xml",
            f"<OidEndpoint>https://{old}:8768/.well-known/openid-configuration</OidEndpoint>\n")
        app.CONFIG_PATH.write_text(json.dumps({
            "last_known_host": old,
            "oidc_clients": {"kirranvr": {
                "client_id": "kirranas-kirranvr", "client_secret": "keepme",
                "redirect_uris": [f"http://{old}:8770/oidc/callback"]}},
            "system_links": {"casaos": f"https://{old}:8447",
                             "webmin": "https://{host}:10000"}}))

    def tearDown(self):
        (app.CONFIG_PATH, app.APPS_DIR, app.DEMO,
         app.lan_ip, app.ROOT) = self._orig
        self._td.cleanup()

    def test_repair_rewrites_stored_old_ip_everywhere(self):
        rep = app.repair_host_change("192.168.11.99", restart=False,
                                     unit_paths=[])
        self.assertEqual(rep["old_hosts"], ["192.168.11.50"])
        self.assertEqual(rep["new_host"], "192.168.11.99")
        for rel in ("kirranvr/docker-compose.yml",
                    "kirraphotos/docker-compose.yml",
                    "kirrateam-vault/docker-compose.yml",
                    "grafana/docker-compose.yml",
                    "kirranvr/native/kirranvr.service",
                    "jellyfin/config/plugins/configurations/SSO-Auth.xml"):
            text = (app.APPS_DIR / rel).read_text()
            self.assertNotIn("192.168.11.50", text, rel)
            self.assertIn("192.168.11.99", text, rel)
        # camera IP in the same file is not a NAS address: untouched
        self.assertIn("rtsp://192.168.22.6:554",
                      (app.APPS_DIR / "kirranvr/docker-compose.yml").read_text())
        cfg = json.loads(app.CONFIG_PATH.read_text())
        self.assertEqual(cfg["last_known_host"], "192.168.11.99")
        self.assertEqual(cfg["oidc_clients"]["kirranvr"]["redirect_uris"],
                         ["http://192.168.11.99:8770/oidc/callback"])
        self.assertEqual(cfg["oidc_clients"]["kirranvr"]["client_secret"],
                         "keepme")
        self.assertEqual(cfg["system_links"]["casaos"],
                         "https://192.168.11.99:8447")
        self.assertEqual(cfg["system_links"]["webmin"],
                         "https://{host}:10000")
        # gate/landing now points at the new address
        self.assertEqual(
            app.gate_url(app.gate_app("kirranvr"), "192.168.11.99", "sso"),
            "https://192.168.11.99:8448/oidc/login")
        # idempotent: second run changes nothing
        rep2 = app.repair_host_change("192.168.11.99", restart=False,
                                      unit_paths=[])
        self.assertEqual(rep2["old_hosts"], [])
        self.assertEqual(rep2["changed_files"], [])

    def test_repair_uses_lan_ip_when_request_host_is_name(self):
        rep = app.repair_host_change("kirranas.local", restart=False,
                                     unit_paths=[])
        self.assertEqual(rep["new_host"], "192.168.11.99")
        self.assertIn("https://192.168.11.99:8768",
                      (app.APPS_DIR / "kirranvr/docker-compose.yml").read_text())

    def test_cert_reissued_when_ip_changes(self):
        app.lan_ip = lambda: "192.168.11.50"
        app.ensure_tls()
        self.assertTrue(app._tls_pair_ok())
        ca_before = (app.ROOT / "ca.pem").read_bytes()
        app.lan_ip = lambda: "192.168.11.99"
        self.assertFalse(app._cert_covers_current_ip())
        app.ensure_tls()
        self.assertTrue(app._tls_pair_ok())
        self.assertTrue(app._cert_covers_current_ip())
        # same CA, so apps' trust anchor does not change
        self.assertEqual((app.ROOT / "ca.pem").read_bytes(), ca_before)

    def test_startup_and_gate_wire_repair(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        self.assertIn("repair_host_change_async()", src)
        self.assertIn("repair_host_change(host, app_id=app_id)", src)

    def test_repair_covers_native_units_env_catalog_and_bare_hosts(self):
        """Audit 25 Dec 2026 (all apps): native units for every
        bundle, .env files, catalog-only ports, bare trusted-domain
        values and custom-app env must repair too — detected even
        with no last_known_host remembered."""
        old = "192.168.11.50"
        def put(rel, text):
            q = app.APPS_DIR / rel; q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text(text); return q
        # catalog-only app: old host only in a WordPress-style URL
        put("wordpress/docker-compose.yml",
            f'      - "WORDPRESS_SITEURL=http://{old}:8086"\n')
        # native units (KirraPhotos/KirraTeam Vault carry SSO env)
        put("kirraphotos/native/kirraphotos.service",
            f"Environment=PHOTOPRISM_OIDC_URI=https://{old}:8768\n"
            f"Environment=PHOTOPRISM_SITE_URL=https://{old}:8446/\n")
        put("kirrateam-vault/native/kirrateam-vault.service",
            f"Environment=DOMAIN=http://{old}:8222\n"
            f"Environment=SSO_AUTHORITY=https://{old}:8768\n")
        put("jellyfin/native/jellyfin.service",
            f"Environment=KIRRANAS_ISSUER=https://{old}:8768\n")
        # .env + bare trusted domain in Nextcloud config.php
        put("duplicati/.env", f"KIRRANAS_URL=https://{old}:8768\n")
        put("nextcloud-onlyoffice/config/config.php",
            f"<?php $CONFIG=['trusted_domains'=>['localhost','{old}'],"
            f"'overwrite.cli.url'=>'https://{old}:8443/'];\n")
        # Tailscale address must never be rewritten to the LAN IP
        put("grafana/docker-compose.yml",
            '      - "GF_AUTH_GENERIC_OAUTH_AUTH_URL=https://100.95.1.2:8768/oidc/authorize"\n')
        cfg = json.loads(app.CONFIG_PATH.read_text())
        cfg.pop("last_known_host", None)  # detection from files alone
        cfg["custom_apps"] = [{"id": "custom-x", "name": "X", "port": 9999,
                               "env": [f"CALLBACK=https://{old}:8768/hook"]}]
        app.CONFIG_PATH.write_text(json.dumps(cfg))
        rep = app.repair_host_change("192.168.11.99", restart=False,
                                     unit_paths=[])
        self.assertEqual(rep["old_hosts"], [old])
        for rel in ("wordpress/docker-compose.yml",
                    "kirraphotos/native/kirraphotos.service",
                    "kirrateam-vault/native/kirrateam-vault.service",
                    "jellyfin/native/jellyfin.service",
                    "duplicati/.env",
                    "nextcloud-onlyoffice/config/config.php"):
            text = (app.APPS_DIR / rel).read_text()
            self.assertNotIn(old, text, rel)
            self.assertIn("192.168.11.99", text, rel)
        self.assertIn("100.95.1.2",
                      (app.APPS_DIR / "grafana/docker-compose.yml").read_text())
        cfg = json.loads(app.CONFIG_PATH.read_text())
        self.assertEqual(cfg["custom_apps"][0]["env"],
                         ["CALLBACK=https://192.168.11.99:8768/hook"])

    def test_gate_repair_synchronous_and_ensures_stale_container(self):
        """Rasel 25 Dec 2026, Mint VM .174 -> .12: gate at the new IP
        still bounced to the old-IP authorize URL. Two causes: gate
        repair was non-blocking (skipped while startup repair held
        the lock) and a container whose compose file was already
        rewritten but never recreated kept the old issuer forever
        (no old host left to detect). Gate must repair synchronously
        and force-recreate a stale running container."""
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        self.assertNotIn("acquire(blocking=False)", src)
        self.assertIn("repair_host_change(host, app_id=app_id)", src)
        self.assertIn("ensure_app_host_current(app_id, host)", src)
        # Simulate: compose already fixed to .99, container env stale.
        compose = app.APPS_DIR / "kirranvr" / "docker-compose.yml"
        compose.write_text(
            "services:\n  kirranvr:\n    environment:\n"
            "      - KIRRANVR_OIDC_ISSUER=https://192.168.11.99:8768\n")
        calls = []
        class R:
            def __init__(self, stdout="", returncode=0):
                self.stdout, self.stderr, self.returncode = stdout, "", returncode
        def fake_run(cmd, **kw):
            calls.append(cmd)
            if cmd[:2] == ["docker", "compose"] and "ps" in cmd:
                return R("abc123\n")
            if cmd[:2] == ["docker", "inspect"]:
                return R(json.dumps([
                    "KIRRANVR_OIDC_ISSUER=https://192.168.11.174:8768",
                    "CAMERA=rtsp://192.168.22.6:554/stream1"]))
            return R()
        orig_run, orig_which = app.subprocess.run, app.shutil.which
        app.subprocess.run = fake_run
        app.shutil.which = lambda name: "/usr/bin/docker"
        try:
            rep = app.ensure_app_host_current("kirranvr", "192.168.11.99")
        finally:
            app.subprocess.run, app.shutil.which = orig_run, orig_which
        self.assertEqual(rep["stale_hosts"], ["192.168.11.174"])
        self.assertEqual(rep["recreated"], ["kirranvr"])
        ups = [c for c in calls if "up" in c]
        self.assertEqual(len(ups), 1)
        self.assertIn("--force-recreate", ups[0])

    def test_ensure_no_recreate_when_container_current(self):
        compose = app.APPS_DIR / "kirranvr" / "docker-compose.yml"
        compose.write_text(
            "      - KIRRANVR_OIDC_ISSUER=https://192.168.11.99:8768\n")
        calls = []
        class R:
            stdout, stderr, returncode = "", "", 0
            def __init__(self, stdout=""):
                self.stdout = stdout
        def fake_run(cmd, **kw):
            calls.append(cmd)
            if "ps" in cmd:
                return R("abc123\n")
            if cmd[:2] == ["docker", "inspect"]:
                return R(json.dumps([
                    "KIRRANVR_OIDC_ISSUER=https://192.168.11.99:8768"]))
            return R()
        orig_run, orig_which = app.subprocess.run, app.shutil.which
        app.subprocess.run = fake_run
        app.shutil.which = lambda name: "/usr/bin/docker"
        try:
            rep = app.ensure_app_host_current("kirranvr", "192.168.11.99")
        finally:
            app.subprocess.run, app.shutil.which = orig_run, orig_which
        self.assertEqual(rep["stale_hosts"], [])
        self.assertEqual(rep["recreated"], [])
        self.assertFalse(any("up" in c for c in calls))

    def test_repair_and_ensure_cover_persisted_app_config(self):
        """Rasel 25 Dec 2026 exact URL: authorize host .174 with
        redirect_uri http://127.0.0.1:8770/oidc/callback. Cause:
        KirraNVR data/config.json persisted the .174 issuer and won
        over the repaired compose env; repair never targeted it."""
        old="192.168.11.174"
        data=app.APPS_DIR/"kirranvr"/"data"; data.mkdir(parents=True,exist_ok=True)
        (data/"config.json").write_text(json.dumps({
            "cameras":[{"main_rtsp":"rtsp://192.168.22.6:554/stream1"}],
            "oidc":{"issuer":f"https://{old}:8768","client_secret":"keep"}}))
        rep=app.repair_host_change("192.168.11.12",restart=False,unit_paths=[])
        self.assertIn(old,rep["old_hosts"])
        text=(data/"config.json").read_text()
        self.assertIn("https://192.168.11.12:8768",text)
        self.assertNotIn(old,text)
        self.assertIn("rtsp://192.168.22.6:554",text)  # camera untouched
        self.assertIn("keep",text)
        # ensure: env current but persisted config stale again -> recreate
        (data/"config.json").write_text(json.dumps(
            {"oidc":{"issuer":f"https://{old}:8768"}}))
        compose=app.APPS_DIR/"kirranvr"/"docker-compose.yml"
        compose.write_text("      - KIRRANVR_OIDC_ISSUER=https://192.168.11.12:8768\n")
        calls=[]
        class R:
            def __init__(self,stdout="",returncode=0):
                self.stdout,self.stderr,self.returncode=stdout,"",returncode
        def fake_run(cmd,**kw):
            calls.append(cmd)
            if "ps" in cmd: return R("abc123\n")
            if cmd[:2]==["docker","inspect"]:
                return R(json.dumps(["KIRRANVR_OIDC_ISSUER=https://192.168.11.12:8768"]))
            return R()
        orig_run,orig_which=app.subprocess.run,app.shutil.which
        app.subprocess.run=fake_run; app.shutil.which=lambda n:"/usr/bin/docker"
        try:
            rep=app.ensure_app_host_current("kirranvr","192.168.11.12")
        finally:
            app.subprocess.run,app.shutil.which=orig_run,orig_which
        self.assertEqual(rep["stale_hosts"],[old])
        self.assertEqual(rep["recreated"],["kirranvr"])
        self.assertNotIn(old,(data/"config.json").read_text())

    def test_pikistudio_has_no_stored_host_to_repair(self):
        # Built-in app: relative URL behind the portal session, so an
        # IP change cannot break it and repair must not rewrite its
        # shipped static files.
        self.assertEqual(
            app.gate_url(app.gate_app("pikistudio"), "192.168.11.99", "sso"),
            "/apps/pikistudio/")
        targets = [str(t) for t in app._repair_target_files(app.APPS_DIR, [])]
        self.assertFalse(any("pikistudio" in t for t in targets))


class KirraNVRDaySummaryTests(unittest.TestCase):
    def test_coverage_gaps(self):
        cov=app.nvr_day_coverage([{"time":"08:00:00"},{"time":"08:10:00"},{"time":"09:00:00"}])
        self.assertEqual(cov["segments"],3)
        self.assertEqual(cov["gaps"],[{"from":"08:20","to":"09:00","minutes":40}])
    def test_summary_safety_and_ui(self):
        old=app.DEMO; app.DEMO=False
        try:
            self.assertFalse(app.nvr_generate_summary("","2026-12-25",300)["ok"])
            self.assertFalse(app.nvr_generate_summary("../etc","2026-12-25",300)["ok"])
            self.assertIsNone(app.nvr_summary_file("Pargola","2026-12-25-999x.mp4"))
        finally: app.DEMO=old
        src=open(app.__file__).read()
        for tok in ("Play full day","Quick summary","nvrMakeSummary","Export summary","nvrClock","nvr-playhead","summary_status"):
            self.assertIn(tok,src)

class NvrModuleBundleSyncTests(unittest.TestCase):
    """Module <-> bundle config sync (quality dropdown missing, 25 Dec 2026)."""
    def setUp(self):
        import tempfile, json as _json
        self._json=_json
        self.td=tempfile.TemporaryDirectory()
        self.old_apps=app.APPS_DIR; self.old_demo=app.DEMO
        self.old_oidc=app.oidc_client_for; self.old_ip=app.lan_ip
        app.APPS_DIR=Path(self.td.name); app.DEMO=False
        app.oidc_client_for=lambda *a,**k: {"client_id":"kirranas-kirranvr","client_secret":"s3cret"}
        app.lan_ip=lambda: "192.168.11.102"
        self.data=app.APPS_DIR/"kirranvr"/"data"; self.data.mkdir(parents=True)
    def tearDown(self):
        app.APPS_DIR=self.old_apps; app.DEMO=self.old_demo
        app.oidc_client_for=self.old_oidc; app.lan_ip=self.old_ip
        self.td.cleanup()
    def _bundle(self):
        return self._json.loads((self.data/"config.json").read_text())
    def test_merge_imports_bundle_cameras_with_quality(self):
        (self.data/"config.json").write_text(self._json.dumps({
            "storage_path":"/srv/kirranvr","retention_days":8,
            "cameras":[{"id":"abc","name":"Pargola","ip":"192.168.22.6",
                "main_rtsp":"rtsp://192.168.22.6:554/stream1","username":"u",
                "password":"pw","record_mode":"always","record_quality":"web720",
                "retention_days":14,"schedule_hours":list(range(24)),
                "detect":{"motion":True,"person":True,"vehicle":True}}]}))
        cfg={"nvr":{"cameras":[],"storage_path":"/srv/kirranvr","retention_days":14}}
        self.assertTrue(app.merge_nvr_from_bundle(cfg))
        cam=cfg["nvr"]["cameras"][0]
        self.assertEqual(cam["name"],"Pargola")
        self.assertEqual(cam["record_quality"],"web720")
        self.assertEqual(cfg["nvr"]["retention_days"],8)
    def test_sync_writes_quality_and_preserves_bundle_secrets(self):
        (self.data/"config.json").write_text(self._json.dumps({
            "storage_path":"/srv/kirranvr","retention_days":8,
            "oidc":{"issuer":"https://192.168.11.102:8768","client_id":"kirranas-kirranvr",
                    "client_secret":"keepme","ca_file":"/kirranas-ca.pem"},
            "layout":{"order":["abc"],"cols":2},
            "cameras":[{"id":"abc","name":"Pargola","ip":"192.168.22.6",
                "main_rtsp":"rtsp://192.168.22.6:554/stream1","username":"u",
                "password":"bundlepw","record_mode":"always",
                "record_quality":"original","retention_days":14}]}))
        nvr={"storage_path":"/srv/tank/cams","retention_days":8,"alerts":{},
             "cameras":[{"id":"mod1","name":"Pargola","ip":"192.168.22.6",
                "main_rtsp":"rtsp://192.168.22.6:554/stream1","username":"u",
                "password":"","record_mode":"always","record_quality":"h265",
                "retention_days":30,"schedule_hours":list(range(24)),
                "detect":{"motion":True,"person":False,"vehicle":False}}]}
        note=app.sync_nvr_to_bundle(nvr)
        self.assertIn("Synced",note)
        b=self._bundle()
        self.assertEqual(b["cameras"][0]["record_quality"],"h265")
        self.assertEqual(b["cameras"][0]["retention_days"],30)
        self.assertEqual(b["cameras"][0]["password"],"bundlepw")
        self.assertEqual(b["oidc"]["client_secret"],"keepme")
        self.assertEqual(b["layout"]["cols"],2)
        self.assertEqual(b["storage_path"],"/srv/tank/cams")
    def test_sync_skips_when_bundle_not_installed(self):
        import shutil; shutil.rmtree(app.APPS_DIR/"kirranvr")
        note=app.sync_nvr_to_bundle({"cameras":[],"storage_path":"/srv/kirranvr"})
        self.assertIn("applies when the KirraNVR bundle is installed",note)
        self.assertFalse((app.APPS_DIR/"kirranvr").exists())
    def test_ui_browse_retention_and_quality(self):
        src=open(app.__file__).read()
        for tok in ("nvrBrowseStorage","Default keep days (new cameras)",
                    "Apply keep-days to all cameras","apply_retention_all",
                    "nvrQual-","syncs to the KirraNVR bundle"):
            self.assertIn(tok,src)

class TestNativeInstallChoice(unittest.TestCase):
    def test_modes_audit(self):
        self.assertEqual(app.install_modes("kirranvr")["native"],"available")
        for bid in ("jellyfin","adguard","kirrateam-vault","kirraphotos","duplicati","urbackup","nextcloud-onlyoffice"):
            self.assertEqual(app.install_modes(bid)["native"],"available",bid)
            self.assertIn(bid,app.NATIVE_SPECS)
        self.assertEqual(app.install_modes("immich")["native"],"docker-only")
        for b in app.BUNDLES:
            self.assertIn(b["id"],app.NATIVE_SUPPORT)
    def test_native_demo_install(self):
        import tempfile
        old=(app.DEMO,app.APPS_DIR,app.STATE_PATH)
        with tempfile.TemporaryDirectory() as td:
            app.DEMO=True; app.APPS_DIR=pathlib.Path(td)/"apps"
            app.STATE_PATH=pathlib.Path(td)/"state.json"
            try:
                r=app.install_bundle("kirranvr",mode="native")
                self.assertTrue(r["ok"],r)
                unit=(app.APPS_DIR/"kirranvr"/"native"/"kirranvr.service").read_text()
                self.assertIn("kirranvr.service",unit+ "kirranvr.service")
                self.assertIn("KIRRANVR_HOME=",unit)
                self.assertIn("8770",unit)
                inst=json.loads((app.APPS_DIR/"kirranvr"/"native"/"installed.json").read_text())
                self.assertEqual(inst["mode"],"native")
                r2=app.install_bundle("immich",mode="native")
                self.assertFalse(r2["ok"]); self.assertIn("docker-only",r2["error"])
            finally:
                app.DEMO,app.APPS_DIR,app.STATE_PATH=old
    def test_ui_choice(self):
        src=open(app.__file__).read()
        for tok in ("Install native (OS)","Install Docker","mode='+encodeURIComponent(mode)",
                    "works on 32-bit"):
            self.assertIn(tok,src)

class PikiStudioTests(unittest.TestCase):
    def test_builtin_bundle_gate_and_modes(self):
        b=[x for x in app.BUNDLES if x["id"]=="pikistudio"]
        self.assertEqual(len(b),1); self.assertTrue(b[0].get("builtin"))
        self.assertIn("Arib Mahmud",b[0]["description"])
        g=app.gate_app("pikistudio"); self.assertIsNotNone(g); self.assertTrue(g["builtin"])
        self.assertEqual(app.gate_url(g,"192.168.1.10","sso"),"/apps/pikistudio/")
        self.assertEqual(app.gate_url(g,"192.168.1.10","app"),"/apps/pikistudio/")
        m=app.install_modes("pikistudio")
        self.assertEqual(m["native"],"builtin"); self.assertFalse(m["docker"])
        self.assertTrue((app.EMBEDDED_APPS_DIR/"pikistudio"/"index.html").exists())
        self.assertEqual((app.EMBEDDED_APPS_DIR/"pikistudio"/"VERSION").read_text().strip(),"0.6.0")
        self.assertTrue((app.EMBEDDED_APPS_DIR/"pikistudio"/"docs"/"USER-GUIDE.md").exists())
    def test_dashboard_always_installed_running(self):
        apps=app.dashboard_bundle_apps({},{},port_open=lambda p: False,running_names=set())
        piki=[a for a in apps if a["id"]=="pikistudio"]
        self.assertEqual(len(piki),1)
        self.assertTrue(piki[0]["_installed"]); self.assertTrue(piki[0]["_running"])
        self.assertEqual(piki[0]["_mode"],"builtin")
    def test_zero_setup_install_and_action(self):
        import tempfile
        old=(app.DEMO,app.STATE_PATH,app.NAS_ONLY,app.audit)
        with tempfile.TemporaryDirectory() as td:
            app.DEMO=False; app.STATE_PATH=pathlib.Path(td)/"state.json"; app.NAS_ONLY=True; app.audit=lambda *a,**k: None
            try:
                r=app.start_bundle_install("pikistudio",mode="docker")
                self.assertTrue(r["ok"],r); self.assertTrue(r.get("job"))
                self.assertIn("built into KirraNAS",r["message"])
                st=json.loads(app.STATE_PATH.read_text())
                self.assertTrue(st["apps"]["pikistudio"]["installed"])
                a=app.app_action("pikistudio","stop")
                self.assertTrue(a["ok"]); self.assertIn("always running",a["message"])
            finally:
                app.DEMO,app.STATE_PATH,app.NAS_ONLY,app.audit=old
    def test_permission_rules(self):
        old=(app.DEMO,app.config)
        app.DEMO=False
        app.config=lambda: {"shares":[
            {"name":"family","path":"/srv/family","readonly":False,"guest":False,
             "permissions":{"users":{"alice":"rw","bob":"ro"},"groups":{}}},
            {"name":"archive","path":"/srv/archive","readonly":True,"guest":False,
             "permissions":{"users":{},"groups":{}}}]}
        try:
            # own home yes, other home no (normal user); admin yes
            self.assertEqual(app.pikistudio_allowed("/home/alice/Videos","alice","user")[1],"")
            self.assertIn("own home",app.pikistudio_allowed("/home/bob","alice","user")[1])
            self.assertEqual(app.pikistudio_allowed("/home/bob","root","admin")[1],"")
            # outside roots no
            self.assertIn("outside",app.pikistudio_allowed("/etc","alice","admin")[1])
            self.assertIn("outside",app.pikistudio_allowed("/srv/../etc","alice","admin")[1])
            # share permissions
            self.assertEqual(app.pikistudio_allowed("/srv/family/clip.mp4","alice","user",write=True)[1],"")
            self.assertIn("read-only",app.pikistudio_allowed("/srv/family","bob","user",write=True)[1])
            self.assertEqual(app.pikistudio_allowed("/srv/family","bob","user")[1],"")
            self.assertIn("do not have access",app.pikistudio_allowed("/srv/family","carol","user")[1])
            self.assertIn("read-only",app.pikistudio_allowed("/srv/archive","alice","user",write=True)[1])
            # plain pool path allowed like File Manager
            self.assertEqual(app.pikistudio_allowed("/srv/tank/movies","alice","user",write=True)[1],"")
        finally:
            app.DEMO,app.config=old
    def test_me_and_list_demo(self):
        old=(app.DEMO,app.config)
        app.DEMO=True; app.config=lambda: {"shares":[]}
        try:
            me=app.pikistudio_me("alice","user")
            self.assertTrue(me["ok"]); self.assertEqual(me["username"],"alice")
            self.assertEqual(me["home"],"/home/alice")
            self.assertIn("Arib Mahmud",me["credit"])
            lst=app.pikistudio_list("/srv","alice","user")
            self.assertTrue(lst["ok"]); self.assertTrue(lst["entries"])
        finally:
            app.DEMO,app.config=old

class MobileNavTests(unittest.TestCase):
    def test_menu_scrollable_min_max_hide(self):
        old=app.DEMO; app.DEMO=True
        try: html=app.page("admin")
        finally: app.DEMO=old
        # menu-style navigation: hamburger + minimise/maximise/hide controls
        for needle in ('id=menuBtn','toggleMenu()',"setMenu('min')","setMenu('max')",
                       "setMenu('hidden')",'aria-label="KirraNAS menu"'):
            self.assertIn(needle,html)
        # column is capped between topbar/taskbar and scrolls (not whole screen)
        self.assertIn('max-height:calc(100dvh - 114px)',html)
        self.assertIn('overflow-y:auto',html)
        self.assertIn('-webkit-overflow-scrolling:touch',html)
        self.assertIn('body.menu-max #dock{width:min(232px,80vw)}',html)
        self.assertIn('@media(max-width:760px)',html)
        self.assertIn('min-height:52px',html)  # touch targets

class PortalHealthTests(unittest.TestCase):
    def test_installer_verifies_portal_and_firewall(self):
        install=(Path(__file__).resolve().parent.parent/"install.sh").read_text()
        for needle in ("verify_portal 90 || exit 1","portal_answers",
                       "ufw allow \"$PORT/tcp\"","journalctl -u \"$APP\"",
                       "Portal not answering after panel install",
                       "sudo systemctl restart kirranas"):
            self.assertIn(needle,install)
        src=(Path(__file__).resolve().parent.parent/"app.py").read_text()
        # Gate repair is synchronous before redirect (25 Dec 2026:
        # non-blocking skip sent Rasel to KirraNVR with old-IP issuer)
        self.assertNotIn("acquire(blocking=False)",src)
        self.assertIn("ensure_app_host_current(app_id, host)",src)


class SetupWizardGuidanceTests(unittest.TestCase):
    """Rasel 25 Dec 2026: install success + Help must point to the app
    setup wizard for users not using KirraNAS login; SSO skips it."""
    def test_install_success_and_help_mention_setup_wizard(self):
        src=pathlib.Path(app.__file__).read_text()
        self.assertIn("SETUP_WIZARD_NOTE",src)
        self.assertGreaterEqual(src.count("SETUP_WIZARD_NOTE"),3)
        self.assertIn("KirraNVR setup wizard (/setup)",src)
        help_text=" ".join(str(x) for x in app.HELP_TOPICS)
        self.assertIn("setup wizard",help_text)
        self.assertIn("Choosing Continue with KirraNAS skips the wizard",help_text)


class IsoConsoleTests(unittest.TestCase):
    """Rasel 25 Dec 2026: i386 ISO on real NAS stuck after
    graphical.target — no boot menu, no login/banner. Causes: isolinux
    had no vesamenu UI (menu invisible, prompt 0) and the installer
    unit's Conflicts=getty@tty1 stopped the getty before systemd
    evaluated its install-only condition."""
    def test_iso_menu_and_getty(self):
        root=Path(__file__).resolve().parent.parent
        iso=(root/"build-iso.sh").read_text()
        self.assertIn("ui vesamenu.c32",iso)
        self.assertIn("menu title $APP_NAME",iso)
        self.assertNotIn("Conflicts=getty@tty1.service\n",iso)
        self.assertIn("ConditionKernelCommandLine=!kirranas_install=1",iso)
        self.assertIn("systemctl enable getty@tty1.service",iso)
        self.assertIn("systemctl set-default multi-user.target",iso)
        banner=(root/"scripts/kirranas-banner.sh").read_text()
        self.assertIn("Live console login: user / live",banner)

    def test_iso_grub_packages_and_preflight(self):
        # Rasel 25 Dec 2026: install died at bootloader step,
        # grub-install/update-grub not found (grub-common only in ISO).
        root=Path(__file__).resolve().parent.parent
        iso=(root/"build-iso.sh").read_text()
        for pkg in ("grub2-common","grub-pc","grub-pc-bin","grub-efi-amd64"):
            self.assertIn(pkg,iso)
        inst=(root/"scripts/kirranas-install.sh").read_text()
        self.assertIn("command -v grub-install",inst)
        self.assertIn("apt-get install -y grub-pc grub2-common",inst)
        # preflight must run before partitioning/erasing
        self.assertLess(inst.index("command -v grub-install"),
                        inst.index("progress 10"))
        # live /run must not be bind-mounted into the target chroot
        self.assertNotIn("for d in dev dev/pts proc sys run",inst)


class LiveInstallTests(unittest.TestCase):
    """Rasel 25 Dec 2026: graphical step-by-step installer in the live
    portal — visual disk/partition layout, guided whole-disk/manual
    sizes, summary, progress bar. Simulated only; no real disk touched."""
    def setUp(self):
        self._demo, self._live = app.DEMO, app.os.environ.get("KIRRANAS_LIVE")
        app.DEMO = True
        app.os.environ["KIRRANAS_LIVE"] = "1"

    def tearDown(self):
        app.DEMO = self._demo
        if self._live is None:
            app.os.environ.pop("KIRRANAS_LIVE", None)
        else:
            app.os.environ["KIRRANAS_LIVE"] = self._live

    def test_live_detection_override(self):
        self.assertTrue(app.is_live_mode())
        app.os.environ["KIRRANAS_LIVE"] = "0"
        self.assertFalse(app.is_live_mode())

    def test_whole_disk_plan(self):
        segs, err = app.live_partition_plan(500_000_000_000, "whole")
        self.assertEqual(err, "")
        # BIOS boot second (right after ESP), never last: Rasel's legacy
        # install 26 Dec 2026 died at GRUB with no BIOS Boot Partition.
        self.assertEqual([s["key"] for s in segs], ["esp", "bios", "root"])
        bios = next(s for s in segs if s["key"] == "bios")
        self.assertEqual(bios["size_bytes"], 4 * 1024 * 1024)
        # GPT/alignment overhead stays unallocated so the plan fits.
        self.assertEqual(500_000_000_000
                         - sum(s["size_bytes"] for s in segs),
                         app._LIVE_GPT_OVERHEAD_BYTES)

    def test_manual_plan_data_rest_and_swap(self):
        segs, err = app.live_partition_plan(500_000_000_000, "manual", 60,
                                            "rest", 0, 4)
        self.assertEqual(err, "")
        self.assertEqual([s["key"] for s in segs],
                         ["esp", "bios", "root", "data", "swap"])
        data = next(s for s in segs if s["key"] == "data")
        self.assertEqual(data["mount"], "/srv/data")

    def test_manual_plan_unallocated(self):
        segs, err = app.live_partition_plan(500_000_000_000, "manual", 60,
                                            "none", 0, 0)
        self.assertEqual(err, "")
        self.assertIn("free", [s["key"] for s in segs])

    def test_plan_rejections(self):
        self.assertTrue(app.live_partition_plan(8_000_000_000, "whole")[1])
        self.assertTrue(app.live_partition_plan(500_000_000_000, "manual", 5)[1])
        self.assertTrue(app.live_partition_plan(
            500_000_000_000, "manual", 400, "size", 200)[1])
        self.assertTrue(app.live_partition_plan(500_000_000_000, "bogus")[1])

    def test_wizard_validation(self):
        ok, err = app.live_install_plan(form(disk="sdb", mode="whole"))
        self.assertEqual(err, "")
        self.assertEqual(ok["confirm_text"], "ERASE /dev/sdb")
        self.assertTrue(app.live_install_plan(form(disk="../sdb"))[1])
        self.assertTrue(app.live_install_plan(
            form(disk="sdb", hostname="Bad Host!"))[1])
        self.assertTrue(app.live_install_plan(
            form(disk="sdb", admin_user="root"))[1])
        # password + typed ERASE required to start
        self.assertTrue(app.live_install_plan(
            form(disk="sdb", password="short", password2="short",
                 confirm="ERASE /dev/sdb"), require_password=True)[1])
        self.assertTrue(app.live_install_plan(
            form(disk="sdb", password="longenough1", password2="longenough1",
                 confirm="ERASE"), require_password=True)[1])

    def test_live_medium_disk_refused(self):
        orig = app._live_medium_disk
        app._live_medium_disk = lambda: "sdb"
        try:
            plan, err = app.live_install_plan(form(disk="sdb"))
            self.assertIn("live install media", err)
            disks = {d["name"]: d for d in app.live_install_disks()}
            self.assertFalse(disks["sdb"]["selectable"])
            self.assertTrue(disks["sdc"]["selectable"])
            self.assertTrue(disks["sdc"]["partitions"])  # visual layout data
        finally:
            app._live_medium_disk = orig

    def test_ventoy_usb_not_selectable(self):
        # Rasel's real 32-bit NAS 25 Dec 2026: Ventoy USB /dev/sdf
        # (sdf1 label 'Ventoy', tran usb) was selectable in step 1.
        self.assertEqual(app._parent_disk_name("/dev/sdf1"), "sdf")
        self.assertEqual(app._parent_disk_name("/dev/nvme0n1p2"), "nvme0n1")
        self.assertEqual(app._parent_disk_name("/dev/mmcblk0p1"), "mmcblk0")
        self.assertEqual(app._parent_disk_name("/dev/loop0"), "")
        ventoy = {"name": "sdf", "tran": "usb"}
        parts = [{"name": "sdf1", "label": "Ventoy", "mountpoint": ""},
                 {"name": "sdf2", "label": "VTOYEFI", "mountpoint": ""}]
        live, selectable, reason = app._live_disk_block(ventoy, parts, set())
        self.assertTrue(live)
        self.assertFalse(selectable)
        self.assertIn("live install media", reason)
        # plain USB disk in live mode is also blocked; internal SATA is not
        live, selectable, reason = app._live_disk_block(
            {"name": "sdg", "tran": "usb"}, [], set())
        self.assertFalse(selectable)
        self.assertIn("USB disk", reason)
        live, selectable, reason = app._live_disk_block(
            {"name": "sda", "tran": "ata"}, [], set())
        self.assertTrue(selectable)
        # console installer carries the same refusals
        root = Path(__file__).resolve().parent.parent
        sh = (root / "scripts/kirranas-install.sh").read_text()
        self.assertIn("Ventoy live install media", sh)
        self.assertIn("backing_file", sh)

    def test_simulated_install_job(self):
        import time as _t
        r = app.start_live_install(form(
            disk="sdb", mode="manual", root_gb="60", data_mode="rest",
            hostname="kirranas", admin_user="admin",
            password="longenough1", password2="longenough1",
            confirm="ERASE /dev/sdb"), role="admin")
        self.assertTrue(r["ok"], r)
        for _ in range(50):
            job = app.JOBS[r["job"]]
            if job["done"]:
                break
            _t.sleep(0.2)
        self.assertTrue(job["done"] and job["ok"])
        self.assertEqual(job["pct"], 100)
        self.assertIn("DEMO simulated", job["message"])
        self.assertNotIn("longenough1", str(job))  # password never stored

    def test_non_admin_and_not_live_refused(self):
        app.DEMO = False
        r = app.start_live_install(form(disk="sdb"), role="user")
        self.assertIn("admin only", r["error"])
        app.os.environ["KIRRANAS_LIVE"] = "0"
        r = app.start_live_install(form(disk="sdb"), role="admin")
        self.assertIn("already installed", r["error"])

    def test_banner_and_wizard_in_page(self):
        html = app.page("admin")
        self.assertIn("LIVE MODE — KirraNAS is not installed yet", html)
        self.assertIn("Install KirraNAS to disk", html)
        self.assertIn("function openLiveInstall", html)
        self.assertIn("Guided — use whole disk (recommended)", html)
        self.assertIn("Manual sizes", html)
        app.os.environ["KIRRANAS_LIVE"] = "0"
        self.assertNotIn("LIVE MODE — KirraNAS is not installed yet",
                         app.page("admin"))

    def test_install_script_noninteractive(self):
        root = Path(__file__).resolve().parent.parent
        sh = (root / "scripts/kirranas-install.sh").read_text()
        self.assertIn("KIRRANAS_INSTALL_NONINTERACTIVE", sh)
        self.assertIn('progress 100 "Done"', sh)
        self.assertIn("KIRRANAS_ROOT_BYTES", sh)
        # Rasel 25 Dec: line 231 "u: unbound variable" — $u in the chroot
        # double-quoted string was expanded by the outer set -u shell.
        self.assertIn(r'systemctl enable \"\$u\"', sh)
        self.assertIn("KIRRANAS_BOOTLOADER", sh)  # both/bios/uefi choice
        self.assertIn("BOOTLOADER=bios", sh)      # i386 defaults BIOS
        self.assertIn("holds the live medium", sh)  # disk_problem() refusal
        self.assertIn("sudo kirranas-install",
                      (root / "scripts/kirranas-banner.sh").read_text())

    def test_install_script_bios_boot_partition_mandatory(self):
        # Rasel legacy-BIOS install 26 Dec 2026, failed 85%: "this GPT
        # partition label contains no BIOS Boot Partition; embedding
        # won't be possible". Cause: ef02 created last, root rounded UP
        # to whole MiB ate its space, "|| true" hid the sgdisk failure.
        root = Path(__file__).resolve().parent.parent
        sh = (root / "scripts/kirranas-install.sh").read_text()
        # ef02 created before root, sized 4MiB, failure not swallowed
        self.assertLess(sh.index('ef02 -c $N:"BIOS boot"'),
                        sh.index('8300 -c $N:"KirraNAS root"'))
        self.assertIn("-n $N:0:+4M -t $N:ef02", sh)
        self.assertNotIn('ef02 -c $N:"BIOS boot" "$DISK" >/dev/null || true', sh)
        # floor MiB, never round up into the next partition's space
        self.assertIn("mib() { echo $(( $1 / 1048576 )); }", sh)
        self.assertNotIn("($1 + 1048575)", sh)
        # verified present before formatting/copying
        self.assertIn("BIOS boot partition (ef02) was not created", sh)
        self.assertLess(sh.index("BIOS boot partition (ef02) was not created"),
                        sh.index('progress 25 "Formatting partitions"'))

    def test_install_script_first_boot_dhcp(self):
        # Rasel 27 Dec 2026: 32-bit AND 64-bit installs completed but
        # booted with "waiting for network/DHCP" — live-config gives
        # the live system its address in the overlay only, and the
        # squashfs interfaces file has no stanza, so the installed
        # system never asked DHCP for an address.
        root = Path(__file__).resolve().parent.parent
        sh = (root / "scripts/kirranas-install.sh").read_text()
        self.assertIn("20-kirranas-dhcp.network", sh)
        self.assertIn("Name=en* eth*", sh)
        self.assertIn("DHCP=yes", sh)
        self.assertIn("systemctl enable systemd-networkd systemd-resolved systemd-networkd-wait-online", sh)
        # Rasel 30 Dec 2026: enablement must be verified in the TARGET,
        # not silently || true in a chroot; first-boot preset pass must
        # not disable wait-online (upstream 90-systemd.preset does).
        self.assertIn('systemctl --root="$MNT" enable systemd-networkd', sh)
        self.assertIn("multi-user.target.wants/systemd-networkd.service", sh)
        self.assertIn("network-online.target.wants/systemd-networkd-wait-online.service", sh)
        self.assertIn("10-kirranas.preset", sh)
        self.assertIn("enable systemd-networkd-wait-online.service", sh)
        self.assertIn("source /etc/network/interfaces.d/*", sh)
        self.assertIn("apt-get install -y systemd systemd-resolved", sh)
        self.assertIn("interfaces.d/kirranas-dhcp", sh)  # ifupdown fallback
        self.assertIn("stub-resolv.conf", sh)
        iso = (root / "build-iso.sh").read_text()
        self.assertNotIn("\nsystemd-networkd\n", iso)  # not a package; in systemd
        self.assertIn("\nsystemd-resolved\n", iso)
        # build hook fails loudly if networkd/enablement missing, and
        # the image carries the preset that survives first boot
        self.assertIn("ERROR: systemd-networkd binary missing from image", iso)
        self.assertIn("system-preset/10-kirranas.preset", iso)
        self.assertIn("enable systemd-networkd-wait-online.service", iso)
        # curl repair also fixes config-present-but-networkd-disabled
        inst = (root / "install.sh").read_text()
        self.assertIn("! systemctl is-enabled systemd-networkd", inst)
        self.assertIn("10-kirranas.preset", inst)
        # portal Network static/DHCP must work without nmcli (ISO installs)
        src = (root / "app.py").read_text()
        self.assertIn("def _networkd_apply", src)
        self.assertIn("def _nmcli_connection", src)
        self.assertIn("conn = _nmcli_connection(iface)", src)

    def test_install_script_no_silent_exit_and_shorthand(self):
        # Rasel, real 32-bit NAS 25 Dec 2026: installer exited silently
        # after he typed /dev/sda — unguarded lsblk PKNAME assignment
        # under set -e + pipefail with stderr suppressed.
        root = Path(__file__).resolve().parent.parent
        sh = (root / "scripts/kirranas-install.sh").read_text()
        self.assertNotIn('LIVE_DISK="/dev/$(lsblk', sh)
        self.assertIn("normalize_disk", sh)          # sda shorthand
        self.assertIn("Try again (Ctrl-C to cancel)", sh)  # retry loop
        self.assertIn("ERROR: KirraNAS installer stopped", sh)  # ERR trap
        self.assertIn('ERASE ${DISK#/dev/}', sh)     # ERASE sda accepted


class PoolImportExportTests(unittest.TestCase):
    ZPOOL_IMPORT = """   pool: tank
     id: 12345678901234567890
  state: ONLINE
 action: The pool can be imported using its name or numeric identifier.
 config:

        tank        ONLINE
          mirror-0  ONLINE
            sdb     ONLINE
            sdc     ONLINE
   pool: oldpool
     id: 98765432109876543210
  state: DEGRADED
 action: The pool can be imported despite missing or damaged devices.
 config:
        oldpool     DEGRADED
          sdd       ONLINE
"""
    BTRFS_SHOW = """Label: 'mediapool'  uuid: 11111111-2222-3333-4444-555555555555
        Total devices 2 FS bytes used 1.20TiB
        devid    1 size 2.00TiB used 1.10TiB path /dev/sdd1
        devid    2 size 2.00TiB used 1.10TiB path /dev/sde1

Label: none  uuid: aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee
        Total devices 1 FS bytes used 10.00GiB
        devid    1 size 500.00GiB used 10.00GiB path /dev/sdf1
"""

    def test_parse_zpool_import(self):
        pools = app._parse_zpool_import(self.ZPOOL_IMPORT)
        self.assertEqual([p["name"] for p in pools], ["tank", "oldpool"])
        self.assertEqual(pools[0]["id"], "12345678901234567890")
        self.assertEqual(pools[0]["devices"], ["sdb", "sdc"])
        self.assertEqual(pools[1]["state"], "DEGRADED")

    def test_parse_btrfs_show(self):
        pools = app._parse_btrfs_show(self.BTRFS_SHOW)
        self.assertEqual(pools[0]["name"], "mediapool")
        self.assertEqual(pools[0]["devices"], ["/dev/sdd1", "/dev/sde1"])
        self.assertEqual(pools[1]["name"], "")

    def test_import_requires_detected_pool_and_typed_name(self):
        old = app.DEMO
        app.DEMO = True
        try:
            found = app.discover_importable_pools()
            self.assertEqual({p["fs"] for p in found}, {"zfs", "btrfs"})
            bad = app.pool_import(form(fs="zfs", id="12345678901234567890", confirm="wrong"))
            self.assertFalse(bad["ok"])
            ghost = app.pool_import(form(fs="zfs", id="999", confirm="oldpool"))
            self.assertFalse(ghost["ok"])
            ok = app.pool_import(form(fs="zfs", id="12345678901234567890", confirm="oldpool"))
            self.assertTrue(ok["ok"], ok)
            self.assertIn("no formatting", ok["message"])
        finally:
            app.DEMO = old

    def test_export_requires_typed_name_and_pool_type(self):
        old = app.DEMO
        app.DEMO = True
        try:
            bad = app.pool_export(form(pool="tank", confirm="nope"))
            self.assertFalse(bad["ok"])
        finally:
            app.DEMO = old

    def test_import_export_ui_and_routes_present(self):
        src = pathlib.Path(app.__file__).read_text()
        for needle in ("/api/pools/importable", "/api/pools/import", "/api/pools/export",
                       "Import an existing pool", "Export pool", "never formats"):
            self.assertIn(needle, src)


class KirraOfficeOpenTests(unittest.TestCase):
    def test_nc_path_mapping(self):
        self.assertEqual(app.office_nc_path("/srv/tank/Docs/a.docx", "rasel")[0],
                         "/KirraNAS Storage (Pools & Shares)/tank/Docs/a.docx")
        self.assertEqual(app.office_nc_path("/home/rasel/a.xlsx", "rasel")[0],
                         "/Home (rasel)/a.xlsx")
        self.assertEqual(app.office_nc_path("/mnt/usb/a.pptx", "rasel")[0],
                         "/KirraNAS Mounts/usb/a.pptx")
        bad, why = app.office_nc_path("/home/other/a.docx", "rasel")
        self.assertIsNone(bad); self.assertIn("another user", why)
        self.assertIsNone(app.office_nc_path("/etc/passwd", "rasel")[0])

    def test_office_open_direct_no_kirracloud(self):
        # Rasel hub12 26 Dec 2026: docx refused-to-connect because the
        # editor iframed KirraCloud/Nextcloud :8443 (down). KirraOffice
        # is the default — open directly, no KirraCloud required.
        old = app.DEMO; app.DEMO = True
        try:
            r = app.office_open("/srv/tank/My Doc.docx", "rasel", "192.168.11.12")
            self.assertTrue(r["ok"], r)
            self.assertTrue(r["url"].startswith("/office/edit?path="), r)
            self.assertNotIn("8443", r["url"])
            self.assertTrue(r["editor"])
            self.assertFalse(app.office_open("/srv/tank/photo.jpg", "rasel", "h")["ok"])
            page = app.office_editor_page("/srv/tank/My Doc.docx", "rasel", "192.168.11.12")
            self.assertIn(b"8483/web-apps/apps/api/documents/api.js", page)
            self.assertIn(b"DocsAPI.DocEditor", page)
            self.assertIn(b"/office/callback?token=", page)
            self.assertIn(b'"token"', page)  # JWT-signed config
            # KirraNAS-window mode embeds DocsAPI directly (no nested
            # iframe of /office/edit — that broke in-window, Rasel)
            self.assertIn("8483/web-apps/apps/api/documents/api.js", r["api_js"])
            self.assertEqual(r["config"]["document"]["title"], "My Doc.docx")
            src = Path(app.__file__).read_text()
            self.assertIn("new DocsAPI.DocEditor(body.querySelector('#ofEd'),r.config)", src)
            self.assertNotIn("'<iframe src=\"'+r.url+'\"", src)
        finally:
            app.DEMO = old

    def test_office_token_and_callback_save(self):
        import tempfile
        old = app.DEMO; app.DEMO = True
        try:
            with tempfile.TemporaryDirectory() as td:
                doc = Path(td) / "a.docx"; doc.write_bytes(b"old")
                tok = app._office_token(doc, "rasel")
                self.assertEqual(app._office_token_ok(tok), doc.resolve())
                self.assertIsNone(app._office_token_ok(tok + "x"))
                edited = Path(td) / "edited.bin"; edited.write_bytes(b"new-content")
                out = app.office_callback(tok, {"status": 2, "url": edited.as_uri()})
                self.assertEqual(out, {"error": 0})
                self.assertEqual(doc.read_bytes(), b"new-content")
                self.assertEqual(app.office_callback("bad", {"status": 2}), {"error": 1})
        finally:
            app.DEMO = old

    def test_file_manager_office_ui_and_mounts(self):
        src = Path(app.__file__).read_text()
        self.assertIn("data-dots", src)
        self.assertIn("Open in browser tab", src)
        self.assertIn("Open in KirraNAS", src)
        # no floating tab-vs-window choice: straight to remembered mode
        self.assertNotIn("ofGoWin", src)
        self.assertIn("kirraOfficeOpenMode", src)
        self.assertIn("/mnt:/mnt/mnt", src)  # mounts visible in KirraOffice
        self.assertIn("KirraNAS Mounts", src)

    def test_kirracloud_rename_and_native_mode(self):
        bundle = next(b for b in app.BUNDLES if b["id"] == "nextcloud-onlyoffice")
        self.assertIn("KirraCloud", bundle["name"])
        self.assertTrue(callable(app.configure_kirracloud))
        self.assertTrue(callable(app.configure_kirracloud_native))
        src = Path(app.__file__).read_text()
        self.assertIn('mode == "native"', src)
        self.assertIn("/office/edit?path=", src)  # direct KirraOffice, no KirraCloud iframe
        self.assertIn("kirracloud.conf", src)

class KirraCloudPermissionTests(unittest.TestCase):
    # Rasel hub12: KirraCloud cannot write config
    def test_fix_permissions_creates_www_data_dirs(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            orig=app.APPS_DIR
            app.APPS_DIR=Path(td)
            try:
                out=app.kirracloud_fix_permissions()
                base=Path(td)/"nextcloud-onlyoffice"/"nextcloud"
                for sub in ("config","data","apps","custom_apps"):
                    self.assertTrue((base/sub).is_dir(),sub)
                self.assertIn("host-chown",out)
            finally:
                app.APPS_DIR=orig
        src=Path(app.__file__).read_text()
        for needle in ("kirracloud_fix_permissions","kirracloud_config_writable",
                       "33:33","config-writable","kirracloud.permissions"):
            self.assertIn(needle,src,needle)


class FileManagerSelectTests(unittest.TestCase):
    # Rasel 26 Dec 2026: File Browser same ⋯ + tick-box selection as
    # KirraPhotos, bottom bar Open in KirraNAS / new tab.
    def test_fm_dots_tick_bottom_bar(self):
        src = Path(app.__file__).read_text()
        for needle in ("data-dots", "data-tick", "fmBottom", "fmbottom",
                       "🪟 Open in KirraNAS", "↗ Open in new tab",
                       "oncontextmenu", "selected</b>"):
            self.assertIn(needle, src, needle)
        # clean cards: no per-item button row in File Manager any more
        fm = src[src.index("async function initFiles"):src.index("function filterApps")]
        self.assertNotIn("data-ren", fm)
        self.assertNotIn("data-del", fm)

    def test_fm_thumbnails_and_no_floating_doc_choice(self):
        # Rasel 26 Dec: thumbnail on file browser missing; remove the
        # floating doc choice, go straight to the remembered mode.
        src = Path(app.__file__).read_text()
        for needle in ("/api/files/thumb", "def file_thumbnail",
                       "fmthumb", "loading=lazy"):
            self.assertIn(needle, src, needle)
        self.assertNotIn("ofGoTab", src)
        self.assertNotIn("ofPref", src)
        self.assertIn("openOffice(path);return;", src)
        self.assertIn("if(mode)localStorage.kirraOfficeOpenMode=mode;", src)
        # real thumbnail: make a photo, thumb it, original untouched
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            pic = Path(td) / "photo.jpg"
            # minimal valid JPEG via ffmpeg if present, else skip body
            import shutil, subprocess
            if shutil.which("ffmpeg"):
                subprocess.run(["ffmpeg", "-hide_banner", "-loglevel",
                                "error", "-f", "lavfi", "-i",
                                "color=c=red:s=800x600", "-frames:v", "1",
                                str(pic)], check=True)
                orig = pic.read_bytes()
                old_demo, old_root = app.DEMO, app.ROOT
                app.DEMO = True  # _safe_path allows temp dir in demo
                app.ROOT = Path(td)
                try:
                    thumb = app.file_thumbnail(str(pic))
                finally:
                    app.DEMO, app.ROOT = old_demo, old_root
                self.assertIsNotNone(thumb)
                body, ctype = thumb
                self.assertEqual(ctype, "image/jpeg")
                self.assertEqual(body[:2], b"\xff\xd8")
                self.assertLess(len(body), len(orig) + 20000)
                self.assertEqual(pic.read_bytes(), orig)
            self.assertIsNone(app.file_thumbnail(str(Path(td) / "x.txt")))

class SshToggleTests(unittest.TestCase):
    def test_ssh_admin_only_and_ui(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        self.assertIn("def ssh_status()", src)
        self.assertIn("def ssh_action(form", src)
        self.assertIn("SSH settings are admin only", src)
        self.assertIn("Settings are admin only", src)
        self.assertIn("Service changes are admin only", src)
        self.assertIn("60-kirranas.conf", src)
        self.assertIn('"/usr/sbin/sshd", "-t"', src)
        self.assertIn("Turn SSH on", src)
        self.assertIn("sshHarden", src)
        # non-admin refused without touching system (DEMO off in test import)
        r = app.ssh_action({"action": ["disable"]}, role="user")
        self.assertFalse(r["ok"])
        r = app.ssh_action({"action": ["bogus"]}, role="admin")
        self.assertFalse(r["ok"])

class KirraPlaySeparateAppsTests(unittest.TestCase):
    def test_separate_default_apps_and_suite_v05(self):
        default, other = app.app_store_bundle_sections()
        ids = [b["id"] for b in default]
        for bid in ("kirraplay", "kirramedia", "kirracast", "kirraplaysuite"):
            self.assertIn(bid, ids)
        self.assertLess(ids.index("kirraplay"), ids.index("kirraplaysuite"))
        for bid, (mode, port, https) in app.KIRRAPLAY_APPS.items():
            b = next(x for x in app.BUNDLES if x["id"] == bid)
            self.assertEqual(b["port"], port)
            compose = app.bundle_compose(bid)
            self.assertIn(f"KIRRAPLAY_MODE={mode}", compose)
            self.assertIn(f"KIRRAPLAY_PORT={port}", compose)
            self.assertIn(f":{https}/auth/oidc/callback", compose)
            self.assertIn(f"kirranas-{bid}", compose)
            self.assertEqual(app.https_proxy_registry(cfg={})[bid]["backends"], [port])
            self.assertEqual(app.install_modes(bid)["native"], "available")
            spec = app.NATIVE_SPECS[bid]
            self.assertEqual(spec["port"], port)
            unit = app._generic_native_unit(bid, spec, "/tmp/kp", "192.168.1.9")
            self.assertIn(f"KIRRAPLAY_MODE={mode}", unit)
            self.assertIn(f"KIRRAPLAY_OIDC_CLIENT_ID=kirranas-{bid}", unit)
            gate = app.gate_app(bid)
            self.assertEqual(gate["sso_path"], "/auth/oidc/login")
        shipped = Path(app.__file__).parent / "apps" / "kirraplaysuite"
        self.assertEqual((shipped / "VERSION").read_text().strip(), "0.7.7")
        # bundle deps + icons (Rasel hub12 26 Dec: YouTube fetch failed,
        # icons missing — PNGs never shipped in embedded copy)
        for bid in ("kirraplay", "kirramedia", "kirracast", "kirraplaysuite"):
            compose = app.bundle_compose(bid)
            for tok in ("yt-dlp", "deno", "ffmpeg",
                        "/opt/kirraplaysuite-data/tools"):
                self.assertIn(tok, compose, (bid, tok))
            spec = app.NATIVE_SPECS[bid]
            for tok in ("yt-dlp", "nodejs", "ffmpeg"):
                self.assertIn(tok, spec["apt"], (bid, tok))
            self.assertIn("deno", spec["script"])
        for icon in ("icon-play.svg", "icon-media.svg", "icon-cast.svg",
                     "icon-suite.svg"):
            self.assertTrue((shipped / "static" / icon).exists(), icon)
        index = (shipped / "static" / "index.html").read_text()
        self.assertNotIn("-192.png", index)
        self.assertIn("icon-suite.svg", index)
        self.assertIn("ytdlp_common_args", (shipped / "app.py").read_text())
        self.assertIn('VERSION = "0.7.7"', (shipped / "app.py").read_text())

    def test_app_store_status_icons_per_card(self):
        # Every App Store card shows a status icon: running /
        # installed-stopped / not installed.
        self.assertEqual(app.app_status_icon(True, True), ("🟢", "Running", "on"))
        self.assertEqual(app.app_status_icon(True, False), ("🟠", "Installed · stopped", "mid"))
        self.assertEqual(app.app_status_icon(False, False), ("⚪", "Not installed", "off"))
        src = Path(app.__file__).read_text()
        # catalog cards + bundle cards both render the icon
        self.assertGreaterEqual(src.count("class='statusicon'"), 2)
        self.assertIn("app_status_icon(_inst,_run)", src)
        self.assertIn("app_status_icon(rec.get", src)

class PrinterTests(unittest.TestCase):
    def test_avahi_parse_and_name(self):
        txt = ("=;eth0;IPv4;Office\\032Printer;_ipp._tcp;local;"
               "printer.local;192.168.11.50;631;"
               '"rp=ipp/print" "ty=HP LaserJet"\n'
               "=;eth0;IPv4;Office\\032Printer;_ipps._tcp;local;"
               "printer.local;192.168.11.50;443;\"rp=ipp/print\"\n"
               "+;eth0;IPv4;ignored;_ipp._tcp;local\n")
        found = app._parse_avahi_printers(txt)
        self.assertEqual(len(found), 2)
        self.assertEqual(found[0]["name"], "Office Printer")
        self.assertIn("ipp://192.168.11.50:631/ipp/print",
                      [f["uri"] for f in found])
        self.assertEqual(app._printer_name("Office Printer!"), "Office-Printer")
        self.assertEqual(app._printer_name(""), "Printer")

    def test_printer_ui_and_routes_wired(self):
        src = Path(app.__file__).read_text()
        for tok in ("🖨️ Printers", "printerDiscover", "printFiles",
                    "data-a=print", "fmBBPrint", "/api/printers",
                    "KirraPrint (drop files to print)",
                    "ensure_print_queue_watcher", "-m\", \"everywhere\""):
            self.assertIn(tok, src, tok)
        install = (Path(app.__file__).parent / "install.sh").read_text()
        self.assertIn("cups cups-client avahi-utils", install)

    def test_print_rejects_bad_file_and_nonadmin_add(self):
        old = app.DEMO
        try:
            app.DEMO = False
            r = app.printer_action({"action": ["add"], "host": ["10.0.0.9"]},
                                   role="user")
            self.assertFalse(r["ok"])
            self.assertIn("admin only", r["error"])
            r = app.print_file("/srv/does-not-exist-xyz.pdf")
            self.assertFalse(r["ok"])
        finally:
            app.DEMO = old

    def test_dock_grouped_system_menu(self):
        src = Path(app.__file__).read_text()
        for tok in ("data-group=system", "🛠️ Kirra System",
                    "data-group=files", "Files &amp; Sharing",
                    "data-group=apps", "📦 Kirra Apps",
                    "toggleDockGroup", "kirraDockCollapsed"):
            self.assertIn(tok, src, tok)
        # Kirra System group holds tools/network/storage/backup neighbours
        seg = src[src.index("data-group=system"):src.index("data-group=files")]
        for tok in ("data-win=system", "data-win=network",
                    "data-win=storage", "data-win=services",
                    "data-win=settings"):
            self.assertIn(tok, seg, tok)
        seg = src[src.index("data-group=apps"):src.index("data-group=help")]
        self.assertIn("data-win=backup", seg)

    def test_selfsigned_ssl_one_click_renew(self):
        src = Path(app.__file__).read_text()
        for tok in ("renew-selfsigned", "Issue / renew self-signed SSL",
                    "raRenew", "ensure_tls(force=True)", "days_left",
                    "will not overwrite it"):
            self.assertIn(tok, src, tok)
        # non-admin cannot renew
        old = app.DEMO
        try:
            app.DEMO = False
            r = app.remote_access_action(
                {"action": ["renew-selfsigned"]}, role="user")
            self.assertFalse(r["ok"])
            self.assertIn("admin only", r["error"])
        finally:
            app.DEMO = old

    def test_file_manager_thumbnail_list_view(self):
        src = Path(app.__file__).read_text()
        for tok in ("fmViewThumb", "🖼️ Thumbnails", "fmViewList",
                    "☰ List", "kirraFmView", "kirraFmSize",
                    ".fmgrid.list", "setFmView", "setFmSize"):
            self.assertIn(tok, src, tok)

    def test_freessl_optional_csr_flow(self):
        src = Path(app.__file__).read_text()
        for tok in ("FreeSSL certificate (optional)", "csr-generate",
                    "freessl-install", "raCsr", "raFreeSsl",
                    ".freessl-key.pem"):
            self.assertIn(tok, src, tok)
        import tempfile
        old_root, old_demo = app.ROOT, app.DEMO
        try:
            app.ROOT = Path(tempfile.mkdtemp()); app.DEMO = False
            bad = app._generate_csr("not a domain")
            self.assertFalse(bad["ok"])
            r = app._generate_csr("nas.example.com")
            self.assertTrue(r["ok"], r)
            self.assertIn("BEGIN CERTIFICATE REQUEST", r["csr"])
            self.assertNotIn("PRIVATE KEY", r["csr"])
            self.assertTrue((app.ROOT / ".freessl-key.pem").exists())
            # non-admin cannot use it
            rr = app.remote_access_action(
                {"action": ["csr-generate"], "domain": ["nas.example.com"]},
                role="user")
            self.assertFalse(rr["ok"])
        finally:
            app.ROOT, app.DEMO = old_root, old_demo


class FileManagerArchiveTests(unittest.TestCase):
    # Rasel 26 Dec 2026: "Should we also have compress and uncompress
    # features as well in the file manager".
    def setUp(self):
        import tempfile
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self._old = (app.FILE_ROOTS, app.DEMO, app.audit)
        app.FILE_ROOTS = [str(self.root)]
        app.DEMO = False
        app.audit = lambda *a, **k: None
        (self.root / "docs" / "sub").mkdir(parents=True)
        (self.root / "docs" / "a.txt").write_text("hello")
        (self.root / "docs" / "sub" / "b.txt").write_text("nested")
        (self.root / "photo.jpg").write_bytes(b"\xff\xd8fake")

    def tearDown(self):
        app.FILE_ROOTS, app.DEMO, app.audit = self._old
        self._td.cleanup()

    def test_compress_zip_roundtrip_and_originals_untouched(self):
        import zipfile
        r = app.compress_files([str(self.root / "docs"),
                                str(self.root / "photo.jpg")], "backup")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["name"], "backup.zip")
        self.assertEqual(r["files"], 3)
        with zipfile.ZipFile(self.root / "backup.zip") as zf:
            self.assertEqual(sorted(zf.namelist()),
                             ["docs/", "docs/a.txt", "docs/sub/",
                              "docs/sub/b.txt", "photo.jpg"])
            self.assertEqual(zf.read("docs/sub/b.txt"), b"nested")
        self.assertEqual((self.root / "docs" / "a.txt").read_text(), "hello")
        # extract to folder: new folder named after archive
        x = app.extract_archive(str(self.root / "backup.zip"), "folder")
        self.assertTrue(x["ok"], x)
        self.assertEqual(Path(x["dest"]).name, "backup")
        self.assertEqual((self.root / "backup" / "docs" / "a.txt").read_text(),
                         "hello")
        # again: unique folder, first extraction untouched
        x2 = app.extract_archive(str(self.root / "backup.zip"), "folder")
        self.assertTrue(x2["ok"], x2)
        self.assertEqual(Path(x2["dest"]).name, "backup (2)")

    def test_compress_never_overwrites_and_default_names(self):
        (self.root / "docs.zip").write_bytes(b"keep me")
        r = app.compress_files([str(self.root / "docs")], "")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["name"], "docs (2).zip")
        self.assertEqual((self.root / "docs.zip").read_bytes(), b"keep me")
        r = app.compress_files([str(self.root / "photo.jpg")], "photo.zip")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["name"], "photo.zip")
        bad = app.compress_files([str(self.root / "photo.jpg")], "../evil")
        self.assertFalse(bad["ok"])
        self.assertFalse((self.root.parent / "evil.zip").exists())

    def test_compress_targz_and_extract_here(self):
        r = app.compress_files([str(self.root / "docs")], "docs",
                               fmt="targz")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["name"], "docs.tar.gz")
        out = self.root / "out"; out.mkdir()
        import shutil
        shutil.copy(self.root / "docs.tar.gz", out / "docs.tar.gz")
        x = app.extract_archive(str(out / "docs.tar.gz"), "here")
        self.assertTrue(x["ok"], x)
        self.assertEqual((out / "docs" / "sub" / "b.txt").read_text(),
                         "nested")
        # second time: would overwrite -> refused, nothing changed
        x2 = app.extract_archive(str(out / "docs.tar.gz"), "here")
        self.assertFalse(x2["ok"])
        self.assertIn("overwrite", x2["error"])
        self.assertIn("Extract to folder", x2["error"])

    def test_extract_refuses_zip_slip_absolute_and_links(self):
        import zipfile, tarfile, io
        evil = self.root / "evil.zip"
        with zipfile.ZipFile(evil, "w") as zf:
            zf.writestr("ok.txt", "ok")
            zf.writestr("../escape.txt", "x")
        r = app.extract_archive(str(evil), "folder")
        self.assertFalse(r["ok"])
        self.assertIn("Unsafe path", r["error"])
        self.assertFalse((self.root.parent / "escape.txt").exists())
        self.assertFalse((self.root / "evil").exists())  # nothing written
        absz = self.root / "abs.zip"
        with zipfile.ZipFile(absz, "w") as zf:
            zf.writestr("/tmp/abs-escape.txt", "x")
        self.assertFalse(app.extract_archive(str(absz), "here")["ok"])
        link = self.root / "link.tar"
        with tarfile.open(link, "w") as tf:
            info = tarfile.TarInfo("sneaky")
            info.type = tarfile.SYMTYPE; info.linkname = "/etc/passwd"
            tf.addfile(info)
            data = b"hi"
            info = tarfile.TarInfo("hi.txt"); info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        r = app.extract_archive(str(link), "folder")
        self.assertFalse(r["ok"])
        self.assertIn("link", r["error"])
        self.assertFalse((self.root / "link").exists())

    def test_extract_corrupt_unsupported_and_duplicate(self):
        (self.root / "broken.zip").write_bytes(b"not a zip at all")
        r = app.extract_archive(str(self.root / "broken.zip"), "folder")
        self.assertFalse(r["ok"])
        self.assertIn("corrupt", r["error"])
        self.assertFalse((self.root / "broken").exists())
        (self.root / "old.7z").write_bytes(b"7z")
        r = app.extract_archive(str(self.root / "old.7z"), "folder")
        self.assertFalse(r["ok"])
        self.assertIn("not supported yet", r["error"])
        import zipfile
        dup = self.root / "dup.zip"
        with zipfile.ZipFile(dup, "w") as zf:
            zf.writestr("a.txt", "1"); zf.writestr("a.txt", "2")
        r = app.extract_archive(str(dup), "folder")
        self.assertFalse(r["ok"])
        self.assertIn("twice", r["error"])

    def test_compress_skips_symlinks_and_outside_roots_refused(self):
        import os
        try:
            os.symlink("/etc/passwd", self.root / "docs" / "link.txt")
        except OSError:
            self.skipTest("symlinks unavailable")
        r = app.compress_files([str(self.root / "docs")], "safe")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["skipped"], 1)
        import zipfile
        with zipfile.ZipFile(self.root / "safe.zip") as zf:
            self.assertNotIn("docs/link.txt", zf.namelist())
        self.assertFalse(app.compress_files(["/etc/passwd"], "x")["ok"])
        self.assertFalse(app.extract_archive("/etc/passwd", "here")["ok"])

    def test_file_action_wiring_and_ui(self):
        import json
        r = app.file_action(form(action="compress", path=str(self.root),
                                 paths=json.dumps([str(self.root / "docs")]),
                                 name="via-api", format="zip"))
        self.assertTrue(r["ok"], r)
        self.assertTrue((self.root / "via-api.zip").is_file())
        r = app.file_action(form(action="extract",
                                 path=str(self.root / "via-api.zip"),
                                 mode="folder"))
        self.assertTrue(r["ok"], r)
        self.assertTrue((self.root / "via-api" / "docs" / "a.txt").is_file())
        src = Path(app.__file__).read_text()
        for tok in ("🗜️ Compress to ZIP", "📦 Extract here",
                    "📦 Extract to folder", "fmBBZip", "data-a=compress",
                    "data-a=extract-here", "data-a=extract-folder",
                    "compressItems", "extractItem", "def compress_files",
                    "def extract_archive"):
            self.assertIn(tok, src, tok)
        fm = src[src.index("async function initFiles"):
                 src.index("function filterApps")]
        for banned in ("alert(", "confirm(", "prompt("):
            self.assertNotIn(banned, fm, banned)

class CatalogNativeTests(unittest.TestCase):
    def test_metube_and_other_catalog_native(self):
        for aid in ("metube","filebrowser","syncthing","qbittorrent","gitea",
                    "uptimekuma","vaultwarden","grafana","photoprism",
                    "jellyfin","nextcloud","adguard"):
            self.assertTrue(app.native_available(aid), aid)
            self.assertIsNotNone(app.native_spec_for(aid), aid)
            self.assertEqual(app.install_modes(aid)["native"], "available", aid)
        spec = app.CATALOG_NATIVE_SPECS["metube"]
        self.assertEqual(spec["port"], 8087)
        unit = app._generic_native_unit("metube", spec, "/tmp/mt-home", "nas")
        self.assertIn("DOWNLOAD_DIR=/tmp/mt-home/downloads", unit)
        self.assertIn("PORT=8087", unit)
        # catalog.json agrees
        cat = {a["id"]: a for a in app.CATALOG}
        self.assertEqual(cat["metube"]["native_status"], "available")
        self.assertIn("native", cat["metube"]["install_modes"])
        # fetch fix (hub12 27 Dec): native deps incl. watchfiles + yt-dlp
        # extras, Docker env pins downloads/state + PUID, reinstall pulls
        self.assertIn("watchfiles", spec["script"])
        self.assertIn("yt-dlp[default,curl-cffi,deno]", spec["script"])
        self.assertIn("DOWNLOAD_DIR=/downloads", cat["metube"]["environment"])
        self.assertIn("PUID=1000", cat["metube"]["environment"])
        src = Path(app.__file__).read_text()
        self.assertIn('"pull"]', src)
        self.assertIn("os.chown(_p, 1000, 1000)", src)
        # docker-only stays honest
        self.assertFalse(app.native_available("immich"))
        r = app.start_catalog_install("immich", "native")
        self.assertFalse(r["ok"]); self.assertIn("native", r["error"])
    def test_catalog_native_ui_wiring(self):
        src = Path(app.__file__).read_text()
        for tok in ("Install native (OS)", "start_catalog_install",
                    "CATALOG_NATIVE_SPECS", "act('{a['id']}','install','native')"):
            self.assertIn(tok, src, tok)

class AppStoreMaximisedTests(unittest.TestCase):
    def test_store_opens_maximised(self):
        # Rasel 27 Dec: App Store should open in maximum view — all
        # entry points (dock, Installed Apps button, Apps top tab
        # added 30 Dec) pass max=true.
        src = Path(app.__file__).read_text()
        self.assertEqual(
            src.count("openModule('store','App Store',980,680,true)"), 4)  # + Backup install/refresh
        self.assertNotIn("openModule('store','App Store',980,680)\"", src)

class AllAppsDockerLxcTests(unittest.TestCase):
    def test_every_app_has_docker_route(self):
        # Rasel 27 Dec: all apps Docker + LXC. Every bundle except the
        # built-in PikiStudio must produce a Docker Compose definition,
        # and every catalog (Other) app must name a Docker image — so
        # the whole App Store installs in Docker, including inside a
        # Proxmox LXC with nesting enabled.
        for b in app.BUNDLES:
            if b.get("builtin"):
                continue
            compose = app.bundle_compose(b["id"])
            self.assertTrue(compose and "services:" in compose, b["id"])
        for a in app.catalog():
            self.assertTrue(a.get("image"), a["id"])
    def test_lxc_creator_enables_docker(self):
        script = (Path(app.__file__).parent
                  / "scripts" / "kirranas-lxc-create.sh").read_text()
        self.assertIn("nesting=1", script)
        self.assertIn("keyctl=1", script)


class CaseInsensitiveUsernameTests(unittest.TestCase):
    """Rasel 28 Dec 2026: username login case-insensitive everywhere,
    password strictly case-sensitive, one canonical identity across
    PAM/SSO/lockout/audit, no duplicate accounts differing only by case."""

    def setUp(self):
        import tempfile
        self._td = tempfile.TemporaryDirectory()
        td = Path(self._td.name)
        self._orig = (app.CONFIG_PATH, app.DEMO)
        app.CONFIG_PATH = td / "config.json"
        app.DEMO = False
        app.LOGIN_FAILS.clear()
        # Existing portal admin stored with chosen casing; it must keep
        # working and stay the canonical form (no home/app-data move).
        cfg = {"admin": {"username": "Rasel", **app.hash_pw("Secret123")},
               "users": [], "shares": []}
        app.CONFIG_PATH.write_text(json.dumps(cfg))

    def tearDown(self):
        app.CONFIG_PATH, app.DEMO = self._orig
        app.LOGIN_FAILS.clear()
        self._td.cleanup()

    def test_mixed_case_login_wrong_case_password_fails(self):
        for typed in ("Rasel", "rasel", "RASEL", "rAsEl", " rasel "):
            self.assertEqual(app.canonical_username(typed), "Rasel", typed)
            self.assertEqual(app.authenticate(typed, "Secret123"),
                             ("admin", "portal"), typed)
            # Password is never folded.
            self.assertEqual(app.authenticate(typed, "secret123"),
                             (None, None), typed)
            self.assertEqual(app.authenticate(typed, "SECRET123"),
                             (None, None), typed)

    def test_host_pam_sees_canonical_name_exact_password(self):
        import types
        from unittest import mock
        pw = types.SimpleNamespace(pw_name="rasel", pw_uid=1000,
                                   pw_gid=1000, pw_shell="/bin/bash",
                                   pw_dir="/home/rasel")
        seen = []
        def fake_pam(username, password, service="kirranas"):
            seen.append((username, password))
            return password == "Secret123"
        def fake_getpwnam(name):
            if name == "rasel":
                return pw
            raise KeyError(name)
        with mock.patch.object(app.pwd, "getpwnam", fake_getpwnam), \
             mock.patch.object(app.pwd, "getpwall", return_value=[pw]), \
             mock.patch.object(app, "pam_authenticate", fake_pam), \
             mock.patch.object(app, "user_groups", return_value=set()):
            self.assertEqual(app.canonical_username("RASEL"), "rasel")
            self.assertEqual(app.authenticate("RASEL", "Secret123"),
                             ("user", "host"))
            self.assertEqual(app.authenticate("Rasel", "secret123"),
                             (None, None))
        self.assertEqual(seen, [("rasel", "Secret123"),
                                ("rasel", "secret123")])

    def test_lockout_counts_across_case_variants_and_audits_canonical(self):
        ip = "192.168.11.99"
        for typed in ("Rasel", "rasel", "RASEL", "rAsEl"):
            self.assertFalse(app.record_login_result(typed, ip, False))
            self.assertTrue(app.login_attempt_allowed("RASEL", ip))
        self.assertTrue(app.record_login_result("raSEL", ip, False))
        self.assertFalse(app.login_attempt_allowed("rasel", ip))
        self.assertFalse(app.login_attempt_allowed("RASEL", ip))
        # One bucket only, keyed on the canonical account.
        self.assertEqual(list(app.LOGIN_FAILS), [("Rasel", ip)])
        audit = json.loads(app.CONFIG_PATH.read_text())["audit"]
        lockouts = [a for a in audit if a["action"] == "login.lockout"]
        self.assertEqual(len(lockouts), 1)
        self.assertEqual(lockouts[0]["detail"], f"Rasel from {ip}")
        # Success clears the same canonical bucket.
        app.record_login_result("RASEL", ip, True)
        self.assertEqual(app.LOGIN_FAILS, {})

    def test_sso_claims_canonical(self):
        import base64
        token = app.oidc_id_token("kirranas-test", "RASEL",
                                  "https://nas.local:8768", role="admin")
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        self.assertEqual(claims["sub"], "Rasel")
        self.assertEqual(claims["preferred_username"], "Rasel")
        self.assertEqual(claims["email"], "Rasel@kirranas.local")

    def test_duplicate_case_creation_rejected(self):
        app.DEMO = True  # demo host users include rasel + admin
        for typed in ("Rasel", "RASEL", "rasel"):
            r = app.user_action(form(action="create", name=typed,
                                     password="Secret123", role="user"))
            self.assertFalse(r["ok"], typed)
            self.assertIn("already exists", r["error"], typed)
        # Reserved names are case-insensitive too.
        r = app.user_action(form(action="create", name="ROOT",
                                 password="Secret123", role="user"))
        self.assertFalse(r["ok"])
        # A genuinely new mixed-case name is created canonical/lowercase.
        r = app.user_action(form(action="create", name="Alice",
                                 password="Tr7!kQ9#mZ2$xW", role="user"))
        self.assertTrue(r["ok"], r)
        self.assertIn("alice", r["message"])

    def test_share_acl_canonical_and_most_restrictive(self):
        perms = app._share_perms({"permissions": {
            "users": {"Rasel": "rw", "RASEL": "deny"}, "groups": {}}})
        self.assertEqual(perms["users"], {"Rasel": "deny"})

    def test_totp_legacy_case_key_migrates(self):
        cfg = json.loads(app.CONFIG_PATH.read_text())
        cfg["totp"] = {"RASEL": {"secret": "JBSWY3DPEHPK3PXP",
                                 "enabled": True}}
        app.CONFIG_PATH.write_text(json.dumps(cfg))
        r = app.totp_action(form(action="status"), "rasel")
        self.assertTrue(r["enabled"], r)
        saved = json.loads(app.CONFIG_PATH.read_text())
        # status is read-only in memory; enrolment path writes canonical
        r = app.totp_action(form(action="setup"), "RASEL")
        self.assertTrue(r["ok"], r)
        saved = json.loads(app.CONFIG_PATH.read_text())
        self.assertEqual(list(saved["totp"]), ["Rasel"])

    def test_build_iso_builder_patches(self):
        # 27 Dec builder-local patches, now in the repo: efiboot 16MB
        # (BOOTX64.EFI is ~9.4MB) and live-build lazy-unmount fallback
        # for LXC builds (chroot/sys "target is busy").
        script = (Path(app.__file__).parent / "build-iso.sh").read_text()
        self.assertIn('efiboot.img" bs=1M count=16', script)
        self.assertIn("umount -l", script)
        self.assertIn("chroot_sysfs", script)


class LiveDemoTests(unittest.TestCase):
    """Rasel 28 Dec 2026: demo must reflect the real portal exactly,
    sample data only (Kirra demo standard, same as KirraWatch)."""

    def test_demo_is_exact_portal_sample_only(self):
        root = Path(app.__file__).parent
        demo = (root / "demo" / "index.html").read_text()
        pages = (root / "docs" / "demo" / "index.html").read_text()
        self.assertEqual(demo, pages)
        self.assertTrue((root / "tools" / "build_demo.py").exists())
        self.assertIn("DEMO — SAMPLE DATA ONLY", demo)
        self.assertIn("real KirraNAS portal layout", demo)
        for marker in ("App Store", "Storage", "Shares", "Users",
                       "kirranas-demo", "demo-user"):
            self.assertIn(marker, demo)
        # Installed Apps shows the Kirra apps (Rasel, 28 Dec 2026)
        i = demo.find("Installed Apps</h2>")
        installed = demo[i:i + 6000]
        for kirra in ("KirraWatch", "KirraBackup", "KirraEncode",
                      "KirraPhotos", "KirraNVR"):
            self.assertIn(kirra, installed)
        # no real host/LAN identity in the public demo
        for leak in ("192.168.11.", "ashi-VM-mint", "/home/hatch"):
            self.assertNotIn(leak, demo)
        self.assertIn("https://kirrasyncau.github.io/KirraNAS/demo/",
                      (root / "README.md").read_text())


class MenuNavigationSopTests(unittest.TestCase):
    """Rasel, 30 Dec 2026: KirraWatch menu/navigation SOP on KirraNAS —
    floating bottom-right dock (Menu / Action [count] / Top), Action
    Needed first with live badge, aria-current, Esc/outside close with
    focus return, one submenu panel remembered, one action source
    refreshed every 30s, logo = home, no browser popups."""

    @classmethod
    def setUpClass(cls):
        cls.src = (Path(__file__).resolve().parent.parent / "app.py").read_text()

    def test_floating_dock_menu_action_top(self):
        for need in ('id=kirraDock', 'id=kdMenu', '☰ Menu', 'id=kdAction',
                     '⚠ Action', 'id=kdBadge', 'id=kdTop', '↑ Top',
                     '#kirraDock{position:fixed;right:14px;bottom:62px'):
            self.assertIn(need, self.src)

    def test_action_needed_first_and_badge_greyed_at_zero(self):
        # first item in the grouped menu, before the System group
        self.assertLess(self.src.index('data-win=action'),
                        self.src.index('data-group=system'))
        self.assertIn('.kdBadge.zero{', self.src)
        self.assertIn("b.classList.toggle('zero',n===0)", self.src)
        self.assertIn("'Action Needed, none'", self.src)

    def test_one_action_source_refreshed_30s(self):
        self.assertIn("function actionNeededFromJobs", self.src)
        self.assertIn("j.status==='error'", self.src)
        self.assertIn("setInterval(refreshActionNeeded,30000)", self.src)
        # both badges fed from the same render
        self.assertIn("['kdBadge','dockActionBadge']", self.src)

    def test_aria_current_and_expanded(self):
        self.assertIn("setAttribute('aria-current','page')", self.src)
        self.assertIn("removeAttribute('aria-current')", self.src)
        self.assertIn('aria-controls=dock', self.src)
        self.assertIn('aria-controls=actionPanel', self.src)
        self.assertIn("h.setAttribute('aria-expanded'", self.src)

    def test_esc_outside_close_focus_return_one_panel(self):
        for need in ("e.key!=='Escape'", "closeKdPanels(true)",
                     "kdOpener.focus()", "closest('#kirraDock,#actionPanel,#dock,#menuBtn')",
                     "one submenu panel at a time",
                     "localStorage.setItem('kirraDockCollapsed'",
                     "localStorage.setItem('kirraLastPanel'"):
            self.assertIn(need, self.src)

    def test_logo_is_home_and_no_browser_popups(self):
        self.assertIn('id=homeBtn onclick="showDesktop()"', self.src)
        self.assertIn('aria-label="KirraNAS home — Desktop"', self.src)
        import re
        self.assertEqual(re.findall(r"\b(?:prompt|confirm|alert)\s*\(", self.src), [])

    def test_existing_navigation_kept(self):
        # grouped menu, maximise/minimise, App Store dock entry untouched
        for need in ('data-group=system', 'data-group=files',
                     'data-group=apps', 'data-group=help',
                     "setMenu('max');kdMenuTransient=false",
                     '__STORE_DOCK__', "openModule('store','App Store'"):
            self.assertIn(need, self.src)

    def test_no_duplicate_portal_top_tab_bar(self):
        # Rasel correction 30 Dec: left icon rail is the main menu;
        # the duplicate portal top-tab bar + portal submenu are gone.
        for gone in ('id=mainTabs', 'id=subMenu', 'const KIRRA_SECTIONS={',
                     'function kirraTab(', "data-tab=integrations",
                     'body.sub-open', '--subw'):
            self.assertNotIn(gone, self.src)
        for need in ('id=dock', 'aria-label="KirraNAS menu"',
                     'Expand all', 'Collapse all', 'kirraExpandAll(true)',
                     'class=dockexpand'):
            self.assertIn(need, self.src)

    def test_module_submenu_only_own_sections_starred_first(self):
        # Submenu = only that page's section breakdown, starred main
        # settings first, in page order; no generic filler.
        for need in ('const MODULE_SHELLS={',
                     "'⭐ Storage — main settings'",
                     "'📥 Import existing pool','#importPools'",
                     "'🗄️ ZFS Manager','#zfsMgr'",
                     "'🌿 btrfs Manager','#btrfsMgr'",
                     "'➕ Create a pool','h:Create a Pool'",
                     "'💽 Disk Manager','h:Disk Manager'",
                     "'🩺 SMART & health','#dmSmartShort'",
                     "'📦 Volumes / Datasets','h:Volumes'",
                     'function goToSection(id,label,smooth)',
                     'function restoreModuleSection(id)',
                     "localStorage.setItem('kirraModuleSection:'+id,label)",
                     "setAttribute('aria-current','page')"):
            self.assertIn(need, self.src)
        for filler in ("['🔌 Integrations','settings']",
                       "['⚠ Action Needed','action'],['❓ Help','help']",
                       "tabs:[['Overview',id]"):
            self.assertNotIn(filler, self.src)
        # every module shell's first section is starred main settings
        import re
        shells = [x for x in re.findall(
            r"sections:\[\n? ?\['([^']+)'", self.src) if x.strip() != '⭐']
        self.assertGreaterEqual(len(shells), 18)
        for first in shells:
            self.assertTrue(first.startswith('⭐'), first)
            self.assertIn('main settings', first)

    def test_header_subtitle_theme_logout(self):
        for need in ('class=brandsub', 'one login · LAN only', 'id=clock',
                     'id=themeSel', "applyTheme(this.value)",
                     'href=/logout>Logout'):
            self.assertIn(need, self.src)

    def test_mobile_rail_and_section_row(self):
        # Mobile: rail collapses to icons/menu, module submenu is a
        # horizontal scrollable row, window full-width above task bar.
        for need in ('@media(max-width:760px){\n.app-sub{flex-basis:auto;flex-direction:row',
                     'overflow-x:auto',
                     '.win.max{inset:56px 4px 56px 4px!important}',
                     "if(innerWidth<760&&document.body.classList.contains('menu-max'))setMenu('min')"):
            self.assertIn(need, self.src)

    def test_backup_whole_structure_others_no_top_tabs(self):
        # Backup keeps whole KirraBackup & Sync structure inside its
        # own app; portal adds NO duplicate tabs/submenu around it
        # (Rasel CT104 screenshot 30 Dec: duplicate tabs, submenu
        # overlap, gate card offset/clipped, overlay bleed).
        for need in ('const MODULE_SHELLS={', 'function wrapAppShell(id,title,body)',
                     "wrapAppShell(id,title,body);wireForms(body)",
                     'if(sh.tabs){', 'app-jobbar',
                     'closing this window does not stop a job',
                     "src=\"/gate/kirrabackup?go=sso\"",
                     '#win-backup .app-content{display:flex',
                     '.win{position:fixed;z-index:300;background:#180e34;',
                     "if(!sh.sections.length)sub.style.display='none';"):
            self.assertIn(need, self.src)
        # no portal tabs duplicate Backup's own tabs
        self.assertEqual(self.src.count("tabs:[['Overview'"), 0)

    def test_kirrabackup_real_oidc_sso(self):
        # Continue with KirraNAS = real OIDC SSO for KirraBackup
        # (gate must never say Backup does not support SSO).
        self.assertIn('"kirrabackup":"/oidc/login"', self.src)
        self.assertIn('"kirrabackup":"/oidc/callback"', self.src)
        self.assertIn('KIRRABACKUP_OIDC_ISSUER', self.src)
        self.assertIn('8478/oidc/callback', self.src)
        bk=(Path(__file__).resolve().parent.parent
            / "apps" / "kirrabackup" / "app.py").read_text()
        for need in ('def oidc_cfg()', 'def oidc_exchange(',
                     '"/oidc/login"', '"/oidc/callback"',
                     'Continue with ', 'via"] = "kirranas"',
                     'record_sso_user(user, groups)'):
            self.assertIn(need, bk)
        for need in ('id=dock', 'id=taskbar', 'id=kirraDock', 'function makeWin'):
            self.assertIn(need, self.src)

    def test_sop_doc_exists_with_credit(self):
        doc=(Path(__file__).resolve().parent.parent
             / "docs" / "MENU-NAVIGATION-SOP.md").read_text()
        for need in ('KirraWatch', 'KirraBackup & Sync', 'main settings',
                     'left icon rail is the main menu',
                     'no duplicate portal top-tab bar',
                     'Rasel Mahmud', 'Ashi and Arizrah',
                     'KirraSyncAU@gmail.com'):
            self.assertIn(need, doc)

    def test_apps_open_full_right_column_by_default(self):
        # Rasel 30 Dec 2026: "make it open on the side right column
        # fully" — no small floating window over the dashboard.
        for need in ("if(max!==false)win.classList.add('max')",
                     'Default open = full right column',
                     'function syncMaxBtn(win)',
                     "win.classList.add('max');syncMaxBtn(win);const body",
                     '.win.max{inset:58px 8px 58px calc(var(--dockw) + 4px)!important}',
                     '.win.max{inset:56px 4px 56px 4px!important}'):
            self.assertIn(need, self.src)
        # System Tools (the screenshot) opens through openModule,
        # which now maximises by default
        self.assertIn("openModule('system','System Tools')", self.src)
        doc=(Path(__file__).resolve().parent.parent
             / "docs" / "MENU-NAVIGATION-SOP.md").read_text()
        self.assertIn('Default open: full right column', doc)

    def test_app_shell_subtitle_not_raw_submenu_list(self):
        # Duplicate `sub` key made the subtitle render the submenu
        # array as a comma list; subtitle/submenu are separate now.
        self.assertIn("subtitle:'Backup and sync", self.src)
        self.assertIn('sh.subtitle', self.src)
        self.assertNotIn(",sub:'", self.src)
        self.assertNotIn("\n sub:'", self.src)

    def test_bottom_task_bar_standard(self):
        # Rasel 30 Dec 2026: bottom task bar is the Kirra standard —
        # KirraNAS button left, open window tabs, latest-task pill
        # bottom-right expanding Tasks (Time/Task/Status/Stage).
        for need in ('id=kirraHomeBtn', 'onclick="showDesktop()"',
                     'aria-label="Open windows"', 'id=tasks',
                     'function renderTasks()', "b.classList.toggle('active',on)",
                     'id=tasklog', 'aria-controls=jobPanel',
                     "setAttribute('aria-expanded',jobPanelOpen?'true':'false')",
                     '<th>Time</th><th>Task</th><th>Status</th><th>Stage</th>',
                     'click a row to expand output',
                     '#tasks{display:flex', 'overflow-x:auto',
                     'id=clearTabsBtn', 'aria-label="Clear all open tabs"',
                     'onclick="clearAllTabs()"',
                     '#tasklog{flex:0 1 auto;min-width:0;margin-left:auto'):
            self.assertIn(need, self.src)
        # tabs scroll in their strip; the pill is never pushed off
        self.assertNotIn('#taskbar{position:fixed;left:0;right:0;bottom:0;'
                         'height:52px;z-index:500;display:flex;'
                         'align-items:center;gap:8px;padding:6px 12px;\n'
                         'background:rgba(18,8,38,.78);'
                         'backdrop-filter:blur(14px);border-top:1px solid '
                         'rgba(255,255,255,.12);overflow-x:auto}', self.src)

    def test_task_bar_progress_and_expanded_rows_stay_live(self):
        for need in ("jobStatusIcon(j)+' '+j.status+(run?' '+pct+'%':'')",
                     'class=jobprog role=progressbar',
                     'const expandedJobs=new Set()',
                     'jobDetailCache[id]=await',
                     "onkeydown=\"if(event.key===\\'Enter\\'",
                     'Open progress window'):
            self.assertIn(need, self.src)
        # old freeze: rows stopped refreshing while a row was expanded
        self.assertNotIn("const open=[...rows.querySelectorAll('.jobdetail')]"
                         ".length;\n   if(!open)", self.src)

    def test_closing_job_window_does_not_stop_job(self):
        for need in ('Closing this window does not stop the job',
                     'Closing the progress window does not stop the job',
                     "const wid='app-action-'+title.toLowerCase()",
                     'if(win._jobTimer){clearInterval(win._jobTimer)'):
            self.assertIn(need, self.src)
        doc=(Path(__file__).resolve().parent.parent
             / "docs" / "MENU-NAVIGATION-SOP.md").read_text()
        for need in ('Bottom task bar standard', 'KirraNAS button, bottom-left',
                     'Open app window tabs', 'Latest-task status pill, bottom-right',
                     'Time / Task / Status / Stage',
                     'Closing a window does not stop the job',
                     'Rasel Mahmud', 'KirraSyncAU@gmail.com'):
            self.assertIn(need, doc)
class KirraNasTokenScopeTests(unittest.TestCase):
    """Rasel correction 30 Dec: KirraNAS mints tokens only for agents
    connecting TO KirraNAS. KirraWatch mints its own kwa_ tokens;
    legacy kwa_ tokens are auto-revoked on list and never check in."""

    def setUp(self):
        import os
        self._env = os.environ.get("KIRRANAS_AGENT_TOKENS_PATH")
        self._store = app._AGENT_TOKEN_STORE
        self._audit = app.audit
        self.audits = []
        app.audit = lambda action, detail="": self.audits.append(action)
        self.tmp = tempfile.mkdtemp()
        os.environ["KIRRANAS_AGENT_TOKENS_PATH"] = str(
            Path(self.tmp) / "agent-tokens.json")
        app._AGENT_TOKEN_STORE = None

    def tearDown(self):
        import os
        app._AGENT_TOKEN_STORE = self._store
        app.audit = self._audit
        if self._env is None:
            os.environ.pop("KIRRANAS_AGENT_TOKENS_PATH", None)
        else:
            os.environ["KIRRANAS_AGENT_TOKENS_PATH"] = self._env

    def test_kirranas_mints_only_backup_agent_tokens(self):
        r = app.integration_tokens_action(
            form(action="create", name="Office-PC",
                 agent_type="kirrabackup-windows"), "admin", "rasel")
        self.assertTrue(r["ok"]); self.assertTrue(r["token"].startswith("kba_"))
        r = app.integration_tokens_action(
            form(action="create", name="Office-PC",
                 agent_type="kirrawatch-windows"), "admin", "rasel")
        self.assertFalse(r["ok"]); self.assertEqual(r["_status"], 400)
        self.assertIn("KirraWatch", r["error"])
        lst = app.integration_tokens_action(form(action="list"), "admin", "rasel")
        self.assertEqual([t["id"] for t in lst["agent_types"]],
                         ["kirrabackup-windows"])

    def test_legacy_kwa_auto_revoked_and_never_checks_in(self):
        # simulate a pre-correction kwa_ token left in the store file
        # (the store itself no longer mints kirrawatch-windows)
        import hashlib
        tok = "kwa_legacy-test-token"
        rec = {"id": "legacy000001", "name": "Old-PC",
               "agent_type": "kirrawatch-windows",
               "hash": hashlib.sha256(tok.encode()).hexdigest(),
               "created_at": 1, "created_by": "admin",
               "last_used_at": None, "use_count": 0, "revoked_at": None}
        Path(app.agent_token_store().path).write_text(
            json.dumps({"tokens": [rec], "audit": []}))
        out, code = app.integration_agent_checkin(
            tok, "kirrawatch-windows", "10.0.0.5")
        self.assertEqual((out["ok"], code), (False, 401))
        lst = app.integration_tokens_action(form(action="list"), "admin", "rasel")
        legacy = [t for t in lst["tokens"] if t["id"] == rec["id"]][0]
        self.assertTrue(legacy["legacy"]); self.assertTrue(legacy["revoked_at"])
        self.assertIn("KirraWatch", lst["migration_note"])
        self.assertIn("agent_token.legacy_revoked", self.audits)
        # backup check-in still works end to end
        r = app.integration_tokens_action(
            form(action="create", name="PC2",
                 agent_type="kirrabackup-windows"), "admin", "rasel")
        out, code = app.integration_agent_checkin(
            r["token"], "kirrabackup-windows", "10.0.0.6")
        self.assertEqual((out["ok"], code), (True, 200))


class IntegrationRevealSettingsTests(unittest.TestCase):
    """Rasel 30 Dec: Show current token + Generate NEW (KirraWatch
    style), settings details table, collapsible File tools bar,
    share Edit/Delete card buttons."""

    def setUp(self):
        import os, tempfile
        self._os = os
        self._demo = app.DEMO; app.DEMO = False
        self._store = app._AGENT_TOKEN_STORE
        self._audit = app.audit
        self.audits = []
        app.audit = lambda action, detail="": self.audits.append(action)
        self.tmp = tempfile.mkdtemp()
        os.environ["KIRRANAS_AGENT_TOKENS_PATH"] = str(
            Path(self.tmp) / "agent-tokens.json")
        app._AGENT_TOKEN_STORE = None

    def tearDown(self):
        app.DEMO = self._demo
        app._AGENT_TOKEN_STORE = self._store
        app.audit = self._audit
        os.environ.pop("KIRRANAS_AGENT_TOKENS_PATH", None)

    def test_reveal_rotate_settings_and_reauth(self):
        r = app.integration_tokens_action(
            form(action="create", name="Office-PC",
                 agent_type="kirrabackup-windows"), "admin", "rasel")
        self.assertTrue(r["ok"], r)
        tid = r["record"]["id"]
        # no password -> refused (not demo)
        bad = app.integration_tokens_action(
            form(action="reveal", id=tid), "admin", "rasel")
        self.assertFalse(bad["ok"]); self.assertEqual(bad["_status"], 403)
        # demo reauth bypass reveals same token
        orig = app.DEMO; app.DEMO = True
        try:
            got = app.integration_tokens_action(
                form(action="reveal", id=tid), "admin", "rasel")
            self.assertEqual(got["token"], r["token"])
            rot = app.integration_tokens_action(
                form(action="rotate", id=tid), "admin", "rasel")
            self.assertTrue(rot["ok"]); self.assertNotEqual(rot["token"], r["token"])
        finally:
            app.DEMO = orig
        lst = app.integration_tokens_action(form(action="list"), "admin", "rasel")
        st = lst["settings"]
        for k in ("hostname", "lan_ip", "portal_port", "portal_url",
                  "agent_url", "checkin_url", "rows", "active_count"):
            self.assertIn(k, st)
        self.assertEqual(st["portal_port"], 8768)
        self.assertIn("agent_token.revealed", self.audits)
        self.assertIn("agent_token.rotated", self.audits)

    def test_ui_strings_toolbar_and_shares(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        for need in ("Show current token", "Generate NEW token",
                     "auto-hides", "cannot show — hashed only",
                     "integrationSettingsHtml", "Receiver / service",
                     "fmToolsToggle", "kirra-fm-tools", "aria-expanded",
                     "🧰 File tools", "deleteShare", "✏️ Edit",
                     "🗑️ Delete", "folder and its files are NOT deleted","/gate/kirrabackup","/kirrabackup-icon.png",
                     
                     "Installing another agent?",
                     "Admin password to reveal token",
                     "Show existing agent token", "Copy token",
                     "Existing token stays hidden until an admin reveals it",
                     "Generate NEW agent token (replaces existing)",
                     "integrationAgentPanel", "integrationRevealPanel",
                     "No agent tokens yet — create the first token above"):
            self.assertIn(need, src)
        sop = (Path(__file__).resolve().parent.parent / "docs"
               / "MENU-NAVIGATION-SOP.md").read_text()
        for need in ("Token panel standard", "always visible",
                     "Each app mints its own"):
            self.assertIn(need, sop)
        # share test action validates path
        orig = app.DEMO; app.DEMO = True
        try:
            t = app.share_action(form(action="test", path="/srv/photos"),
                                 role="admin")
            self.assertTrue(t["ok"], t)
            bad = app.share_action(form(action="test", path="relative"),
                                   role="admin")
            self.assertFalse(bad["ok"])
        finally:
            app.DEMO = orig


class AppAccessAclTests(unittest.TestCase):
    """Rasel 30 Dec 2026: per-installed-app ACLs — admin allow/deny
    KirraNAS users, enforced Gatekeeper + OIDC, default allow until
    set, admin always allowed, canonical usernames, audit."""

    CFG = {"admin": {"username": "Rasel"},
           "users": [{"name": "family", "role": "user"},
                     {"name": "guest", "role": "user"}]}

    def test_default_allow_preserved(self):
        for user in ("family", "guest", "anyone"):
            ok, why = app.app_access_allowed("kirrawatch", user, "user",
                                             dict(self.CFG))
            self.assertTrue(ok, user)
            self.assertEqual(why, "default")

    def test_deny_canonical_and_others_still_allowed(self):
        cfg = dict(self.CFG, app_access={
            "kirrawatch": {"users": {"Family": "deny"}}})
        self.assertFalse(app.app_access_allowed(
            "kirrawatch", "FAMILY", "user", cfg)[0])
        self.assertTrue(app.app_access_allowed(
            "kirrawatch", "guest", "user", cfg)[0])

    def test_allowlist_admin_always_allowed(self):
        cfg = dict(self.CFG, app_access={
            "kirrawatch": {"users": {"family": "allow"}}})
        self.assertTrue(app.app_access_allowed(
            "kirrawatch", "Family", "user", cfg)[0])
        self.assertFalse(app.app_access_allowed(
            "kirrawatch", "guest", "user", cfg)[0])
        # config admin (any case) and session admin both always in
        self.assertTrue(app.app_access_allowed(
            "kirrawatch", "RASEL", "user", cfg)[0])
        self.assertTrue(app.app_access_allowed(
            "kirrawatch", "guest", "admin", cfg)[0])
        # deny entry cannot lock out an admin
        cfg2 = dict(self.CFG, app_access={
            "kirrawatch": {"users": {"rasel": "deny"}}})
        self.assertTrue(app.app_access_allowed(
            "kirrawatch", "rasel", "user", cfg2)[0])

    def test_oidc_client_maps_to_bundle_and_alias_acl(self):
        self.assertEqual(app.app_id_for_oidc_client("kirranas-nextcloud"),
                         "nextcloud-onlyoffice")
        cfg = dict(self.CFG, app_access={
            "nextcloud-onlyoffice": {"users": {"guest": "deny"}}})
        self.assertFalse(app.app_access_allowed(
            "nextcloud", "guest", "user", cfg)[0])

    def test_set_clear_and_audit(self):
        old = (app.DEMO, app.CONFIG_PATH)
        try:
            app.DEMO = False
            with tempfile.TemporaryDirectory() as td:
                app.CONFIG_PATH = Path(td) / "config.json"
                app.save_json(app.CONFIG_PATH, dict(self.CFG))
                # non-admin cannot set
                r = app.set_app_access("kirrawatch",
                                       form(access_family="deny"),
                                       actor="family", role="user")
                self.assertFalse(r["ok"])
                r = app.set_app_access("kirrawatch",
                                       form(access_FAMILY="deny",
                                            access_guest="allow"),
                                       actor="Rasel", role="admin")
                self.assertTrue(r["ok"], r)
                saved = json.loads(app.CONFIG_PATH.read_text())
                self.assertEqual(saved["app_access"]["kirrawatch"]["users"],
                                 {"family": "deny", "guest": "allow"})
                self.assertTrue(any(
                    a["action"] == "app_access.update"
                    for a in saved.get("audit", [])))
                # unknown user rejected, nothing saved over
                r = app.set_app_access("kirrawatch",
                                       form(access_nobody="deny"),
                                       actor="Rasel", role="admin")
                self.assertFalse(r["ok"])
                # clear -> default allow again
                r = app.set_app_access("kirrawatch", form(clear="1"),
                                       actor="Rasel", role="admin")
                self.assertTrue(r["ok"], r)
                saved = json.loads(app.CONFIG_PATH.read_text())
                self.assertNotIn("app_access", saved)
        finally:
            app.DEMO, app.CONFIG_PATH = old

    def test_enforcement_points_and_picker_ui(self):
        src = Path(app.__file__).read_text()
        for tok in ("app_access.denied", "oidc-authorize", "oidc-token",
                    "Access not allowed", "No account was created",
                    "async function appAccess(id)", "🔐 Access",
                    "/access", "app_access_data", "set_app_access"):
            self.assertIn(tok, src)
        # denied at authorize before any code is issued
        auth = src[src.index('if path == "/oidc/authorize"'):]
        self.assertLess(auth.index("app_access_allowed"),
                        auth.index("OIDC_CODES[code]"))

    def test_probe_redirect_to_login_is_up(self):
        # KirraWatch on .29: /health redirects to /login, HEAD 501.
        # Probe uses GET and treats the redirect as answering.
        import http.server, threading
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "/login")
                self.send_header("Content-Length", "0")
                self.end_headers()
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            gate = app.gate_app("kirrawatch")
            gate["backend_port"] = srv.server_address[1]
            probe = app.app_probe(gate, timeout=2)
            self.assertTrue(probe["ok"], probe)
            self.assertEqual(probe["status"], 302)
        finally:
            srv.shutdown()
        gate = app.gate_app("kirrawatch")
        gate["backend_port"] = 1  # nothing listens on port 1
        self.assertFalse(app.app_probe(gate, timeout=0.3)["ok"])

    def test_kirrawatch_health_head_trusted_proxy(self):
        kw = (Path(app.__file__).parent / "apps" / "kirrawatch"
              / "app.py").read_text()
        for tok in ('u.path == "/health"', "def do_HEAD",
                    "def trusted_proxy", "KIRRAWATCH_TRUSTED_PROXIES",
                    "setup wizard (/setup)"):
            self.assertIn(tok, kw)
        compose = app.bundle_compose("kirrawatch")
        self.assertIn("KIRRAWATCH_TRUSTED_PROXIES=127.0.0.1,::1,"
                      "172.16.0.0/12", compose)
        # still user-choice, never default-installed
        self.assertNotIn("kirrawatch", app.DEFAULT_INSTALLED_BUNDLES)
        self.assertEqual(app.gate_url(app.gate_app("kirrawatch"),
                                      "nas", "app"),
                         "https://nas:8479/login")

class FileManagerParityTests(unittest.TestCase):
    # Rasel 30 Dec 2026: show/hide hidden files + full standard file
    # browser (docs/FILE-BROWSER-PARITY.md: 36 included, 10 deferred,
    # 2 out of scope). Existing thumbnails/list/S-M-L/compress-extract/
    # print/office/photo/tick-⋯-bottom bar are retained (covered by
    # FileManagerSelectTests / FileManagerArchiveTests above).
    def setUp(self):
        import tempfile
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        self._old = (app.FILE_ROOTS, app.DEMO, app.audit, app.CONFIG_PATH)
        app.FILE_ROOTS = [str(self.root)]
        app.DEMO = False
        self.audits = []
        app.audit = lambda a, d="": self.audits.append((a, d))
        app.CONFIG_PATH = self.root / "config.json"
        (self.root / "docs" / "sub").mkdir(parents=True)
        (self.root / "docs" / "a.txt").write_text("hello")
        (self.root / "docs" / "sub" / "b.txt").write_text("nested!")
        (self.root / "photo.jpg").write_bytes(b"\xff\xd8fake")
        (self.root / "big.bin").write_bytes(b"x" * 5000)
        (self.root / ".secret").write_text("hidden")
        (self.root / ".hdir").mkdir()
        (self.root / "dest").mkdir()
        import os
        os.utime(self.root / "photo.jpg", (1700000000, 1700000000))
        os.utime(self.root / "big.bin", (1800000000, 1800000000))

    def tearDown(self):
        (app.FILE_ROOTS, app.DEMO, app.audit,
         app.CONFIG_PATH) = self._old
        self._td.cleanup()

    def names(self, **kw):
        r = app.list_files(str(self.root), **kw)
        self.assertNotIn("error", r, r)
        return [e["name"] for e in r["entries"]], r

    def test_hidden_excluded_by_default_shown_on_request(self):
        names, r = self.names()
        self.assertNotIn(".secret", names)
        self.assertNotIn(".hdir", names)
        self.assertEqual(r["hidden_total"], 2)
        self.assertFalse(r["show_hidden"])
        names, r = self.names(show_hidden=True)
        self.assertIn(".secret", names)
        self.assertIn(".hdir", names)
        entry = [e for e in r["entries"] if e["name"] == ".secret"][0]
        self.assertTrue(entry["hidden"])
        # demo listing obeys the same rule
        app.DEMO = True
        try:
            demo = app.list_files("/srv")
            self.assertNotIn(".hidden-demo",
                             [e["name"] for e in demo["entries"]])
            demo = app.list_files("/srv", show_hidden=True)
            self.assertIn(".hidden-demo",
                          [e["name"] for e in demo["entries"]])
        finally:
            app.DEMO = False

    def test_sort_name_size_date_type_both_directions(self):
        names, _ = self.names(sort="name", direction="asc")
        self.assertEqual(names[:2], ["dest", "docs"])  # folders first
        self.assertEqual(names[2:], ["big.bin", "photo.jpg"])
        names, _ = self.names(sort="name", direction="desc")
        self.assertEqual(names, ["docs", "dest", "photo.jpg", "big.bin"])
        names, _ = self.names(sort="size", direction="asc")
        self.assertEqual(names[2:], ["photo.jpg", "big.bin"])
        names, _ = self.names(sort="size", direction="desc")
        self.assertEqual(names[2:], ["big.bin", "photo.jpg"])
        names, _ = self.names(sort="date", direction="asc")
        self.assertEqual(names[2:], ["photo.jpg", "big.bin"])
        names, _ = self.names(sort="date", direction="desc")
        self.assertEqual(names[2:], ["big.bin", "photo.jpg"])
        names, _ = self.names(sort="type", direction="asc")
        self.assertEqual(names[2:], ["big.bin", "photo.jpg"])
        names, _ = self.names(sort="bogus", direction="sideways")
        self.assertEqual(names[2:], ["big.bin", "photo.jpg"])  # name asc

    def test_in_folder_search_filter(self):
        names, r = self.names(query="PHOTO")
        self.assertEqual(names, ["photo.jpg"])
        self.assertEqual(r["shown"], 1)
        names, _ = self.names(query="secret")
        self.assertEqual(names, [])  # hidden stays hidden in search
        names, _ = self.names(query="secret", show_hidden=True)
        self.assertEqual(names, [".secret"])
        names, _ = self.names(query="no-such-thing")
        self.assertEqual(names, [])

    def test_copy_move_conflict_and_confirmed_overwrite(self):
        r = app.transfer_files([str(self.root / "docs")],
                               str(self.root / "dest"), "copy")
        self.assertTrue(r["ok"], r)
        self.assertEqual(
            (self.root / "dest" / "docs" / "sub" / "b.txt").read_text(),
            "nested!")
        self.assertTrue((self.root / "docs" / "a.txt").exists())
        # conflict: refused whole, nothing overwritten
        (self.root / "dest" / "docs" / "a.txt").write_text("keep me")
        r = app.transfer_files([str(self.root / "docs")],
                               str(self.root / "dest"), "copy")
        self.assertFalse(r["ok"])
        self.assertTrue(r["conflict"])
        self.assertEqual(
            (self.root / "dest" / "docs" / "a.txt").read_text(), "keep me")
        # confirmed overwrite replaces
        r = app.transfer_files([str(self.root / "docs")],
                               str(self.root / "dest"), "copy",
                               overwrite=True)
        self.assertTrue(r["ok"], r)
        self.assertEqual(
            (self.root / "dest" / "docs" / "a.txt").read_text(), "hello")
        # cut + paste = move
        r = app.transfer_files([str(self.root / "photo.jpg")],
                               str(self.root / "dest"), "move")
        self.assertTrue(r["ok"], r)
        self.assertFalse((self.root / "photo.jpg").exists())
        self.assertTrue((self.root / "dest" / "photo.jpg").exists())
        # paste into same folder / into itself / outside roots refused
        r = app.transfer_files([str(self.root / "big.bin")],
                               str(self.root), "copy")
        self.assertFalse(r["ok"]); self.assertTrue(r["conflict"])
        r = app.transfer_files([str(self.root / "docs")],
                               str(self.root / "docs" / "sub"), "move")
        self.assertFalse(r["ok"]); self.assertIn("itself", r["error"])
        self.assertFalse(app.transfer_files(
            [str(self.root / "big.bin")], "/etc", "copy")["ok"])
        self.assertFalse(app.transfer_files(
            ["/etc/passwd"], str(self.root / "dest"), "copy")["ok"])
        self.assertFalse(app.transfer_files(
            [str(self.root)], str(self.root / "dest"), "move")["ok"])

    def test_copy_skips_symlinks(self):
        import os
        try:
            os.symlink("/etc/passwd", self.root / "docs" / "link.txt")
        except OSError:
            self.skipTest("symlinks unavailable")
        r = app.transfer_files([str(self.root / "docs")],
                               str(self.root / "dest"), "copy")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["skipped"], 1)
        self.assertFalse((self.root / "dest" / "docs" / "link.txt").exists())

    def test_duplicate_never_overwrites(self):
        r = app.duplicate_files([str(self.root / "big.bin")])
        self.assertTrue(r["ok"], r)
        self.assertTrue((self.root / "big copy.bin").exists())
        r = app.duplicate_files([str(self.root / "big.bin")])
        self.assertTrue((self.root / "big copy 2.bin").exists())
        (self.root / "pack.tar.gz").write_bytes(b"gz")
        r = app.duplicate_files([str(self.root / "pack.tar.gz")])
        self.assertTrue((self.root / "pack copy.tar.gz").exists(), r)
        r = app.duplicate_files([str(self.root / "docs")])
        self.assertTrue((self.root / "docs copy" / "a.txt").exists())

    def test_new_folder_text_rename_delete_guards(self):
        r = app.make_folder(str(self.root), "New Folder")
        self.assertTrue(r["ok"], r)
        r = app.make_folder(str(self.root), "New Folder")
        self.assertFalse(r["ok"]); self.assertTrue(r["conflict"])
        self.assertFalse(app.make_folder(str(self.root), "../evil")["ok"])
        self.assertFalse(app.make_folder(str(self.root), "a/b")["ok"])
        r = app.create_text_file(str(self.root), "notes")
        self.assertTrue(r["ok"], r)
        self.assertTrue((self.root / "notes.txt").exists())
        r = app.create_text_file(str(self.root), "notes.txt")
        self.assertFalse(r["ok"]); self.assertTrue(r["conflict"])
        self.assertFalse(app.create_text_file(str(self.root), "x/y")["ok"])
        # rename onto existing file refused, original kept
        r = app.rename_file(str(self.root / "big.bin"), "photo.jpg")
        self.assertFalse(r["ok"]); self.assertTrue(r["conflict"])
        self.assertEqual((self.root / "photo.jpg").read_bytes(),
                         b"\xff\xd8fake")
        r = app.rename_file(str(self.root / "big.bin"), "renamed.bin")
        self.assertTrue(r["ok"], r)
        self.assertFalse(app.rename_file(
            str(self.root / "renamed.bin"), "../evil")["ok"])
        # delete batch: one bad path refuses the whole batch
        r = app.delete_files([str(self.root / "renamed.bin"), "/etc/passwd"])
        self.assertFalse(r["ok"])
        self.assertTrue((self.root / "renamed.bin").exists())
        self.assertFalse(app.delete_files([str(self.root)])["ok"])
        r = app.delete_files([str(self.root / "renamed.bin")])
        self.assertTrue(r["ok"], r)
        self.assertFalse((self.root / "renamed.bin").exists())

    def test_properties_and_permissions_view(self):
        import os
        os.chmod(self.root / "big.bin", 0o640)
        r = app.file_properties(str(self.root / "big.bin"))
        self.assertTrue(r["ok"], r)
        p = r["properties"]
        self.assertEqual(p["size"], 5000)
        self.assertEqual(p["type"], "BIN file")
        self.assertEqual(p["permissions"]["mode_octal"], "640")
        self.assertEqual(p["permissions"]["mode_text"], "-rw-r-----")
        self.assertTrue(p["permissions"]["owner"]["write"])
        self.assertFalse(p["permissions"]["other"]["read"])
        self.assertTrue(p["owner"])
        r = app.file_properties(str(self.root / "docs"))
        p = r["properties"]
        self.assertTrue(p["dir"])
        self.assertEqual(p["files"], 2)
        self.assertEqual(p["folders"], 1)
        self.assertEqual(p["size"], len("hello") + len("nested!"))
        self.assertFalse(app.file_properties("/etc/passwd")["ok"])

    def test_share_link_expiry_revoke_and_hashing(self):
        r = app.create_share_link(str(self.root / "docs"), 24, "rasel")
        self.assertFalse(r["ok"])  # folders cannot be shared
        r = app.create_share_link(str(self.root / "big.bin"), 24, "rasel")
        self.assertTrue(r["ok"], r)
        token = r["link"].split("/")[-1]
        # raw token is never stored; only its hash
        stored = (self.root / "config.json").read_text()
        self.assertNotIn(token, stored)
        self.assertEqual(app.resolve_share_link(token),
                         (self.root / "big.bin").resolve())
        self.assertIsNone(app.resolve_share_link("wrong-token"))
        links = app.list_share_links()["links"]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["created_by"], "rasel")
        # expired link stops resolving
        import json as _json
        cfg = _json.loads(stored)
        cfg["file_shares"][0]["expires"] = 1
        (self.root / "config.json").write_text(_json.dumps(cfg))
        self.assertIsNone(app.resolve_share_link(token))
        # fresh link, then revoke
        r = app.create_share_link(str(self.root / "big.bin"), 1, "rasel")
        token = r["link"].split("/")[-1]
        self.assertIsNotNone(app.resolve_share_link(token))
        self.assertTrue(app.revoke_share_link(r["id"])["ok"])
        self.assertIsNone(app.resolve_share_link(token))
        self.assertFalse(app.revoke_share_link(r["id"])["ok"])

    def test_file_action_wiring_audit_and_ui(self):
        import json
        r = app.file_action(form(
            action="copy", path=str(self.root / "dest"),
            dest=str(self.root / "dest"),
            paths=json.dumps([str(self.root / "big.bin")])))
        self.assertTrue(r["ok"], r)
        r = app.file_action(form(
            action="move", path=str(self.root),
            dest=str(self.root),
            paths=json.dumps([str(self.root / "dest" / "big.bin")])))
        self.assertFalse(r["ok"])  # big.bin already in root: conflict
        r = app.file_action(form(action="properties",
                                 path=str(self.root / "big.bin")))
        self.assertTrue(r["ok"], r)
        self.assertIn("permissions", r["properties"])
        r = app.file_action(form(action="share-create",
                                 path=str(self.root / "big.bin"),
                                 hours="24"), user="rasel")
        self.assertTrue(r["ok"], r)
        actions = [a for a, _d in self.audits]
        self.assertIn("file.copy", actions)
        self.assertIn("file.share.create", actions)
        src = Path(app.__file__).read_text()
        for tok in ("fmHidden", "kirraFmHidden", "fmSort", "kirraFmSort",
                    "fmSearch", "fmBack", "fmForward", "fmRefresh",
                    "fmPaste", "fmClip", "fmNewText", "fmSelAll",
                    "fmSelInvert", "fmSetClip", "fmPasteInto",
                    "fmDuplicate", "fmProperties", "fmShare",
                    "data-a=copy", "data-a=cut", "data-a=dup",
                    "data-a=props", "data-a=share", "fmBBCopy",
                    "fmBBCut", "fmBBDup", "fmBBProps", "fmBBShare",
                    "Select all", "Invert", "Hidden files",
                    "def transfer_files", "def duplicate_files",
                    "def create_text_file", "def file_properties",
                    "def create_share_link", "def resolve_share_link",
                    "/share/"):
            self.assertIn(tok, src, tok)
        fm = src[src.index("async function initFiles"):
                 src.index("function filterApps")]
        for banned in ("alert(", "confirm(", "prompt("):
            self.assertNotIn(banned, fm, banned)
        # parity checklist doc: counts + credit
        doc = (Path(app.__file__).parent / "docs"
               / "FILE-BROWSER-PARITY.md").read_text()
        for tok in ("Included: **36**", "Deferred: **10**",
                    "Out of scope: **2**", "Total audited: **48**",
                    "Rasel Mahmud", "Ashi + Arizrah",
                    "KirraSyncAU@gmail.com"):
            self.assertIn(tok, doc, tok)

class CatalogNativeTests(unittest.TestCase):
    def test_metube_and_other_catalog_native(self):
        for aid in ("metube","filebrowser","syncthing","qbittorrent","gitea",
                    "uptimekuma","vaultwarden","grafana","photoprism",
                    "jellyfin","nextcloud","adguard"):
            self.assertTrue(app.native_available(aid), aid)
            self.assertIsNotNone(app.native_spec_for(aid), aid)
            self.assertEqual(app.install_modes(aid)["native"], "available", aid)
        spec = app.CATALOG_NATIVE_SPECS["metube"]
        self.assertEqual(spec["port"], 8087)
        unit = app._generic_native_unit("metube", spec, "/tmp/mt-home", "nas")
        self.assertIn("DOWNLOAD_DIR=/tmp/mt-home/downloads", unit)
        self.assertIn("PORT=8087", unit)
        # catalog.json agrees
        cat = {a["id"]: a for a in app.CATALOG}
        self.assertEqual(cat["metube"]["native_status"], "available")
        self.assertIn("native", cat["metube"]["install_modes"])
        # fetch fix (hub12 27 Dec): native deps incl. watchfiles + yt-dlp
        # extras, Docker env pins downloads/state + PUID, reinstall pulls
        self.assertIn("watchfiles", spec["script"])
        self.assertIn("yt-dlp[default,curl-cffi,deno]", spec["script"])
        self.assertIn("DOWNLOAD_DIR=/downloads", cat["metube"]["environment"])
        self.assertIn("PUID=1000", cat["metube"]["environment"])
        src = Path(app.__file__).read_text()
        self.assertIn('"pull"]', src)
        self.assertIn("os.chown(_p, 1000, 1000)", src)
        # docker-only stays honest
        self.assertFalse(app.native_available("immich"))
        r = app.start_catalog_install("immich", "native")
        self.assertFalse(r["ok"]); self.assertIn("native", r["error"])
    def test_catalog_native_ui_wiring(self):
        src = Path(app.__file__).read_text()
        for tok in ("Install native (OS)", "start_catalog_install",
                    "CATALOG_NATIVE_SPECS", "act('{a['id']}','install','native')"):
            self.assertIn(tok, src, tok)

class AppStoreMaximisedTests(unittest.TestCase):
    def test_store_opens_maximised(self):
        # Rasel 27 Dec: App Store should open in maximum view — both
        # entry points (dock + Installed Apps button) pass max=true.
        src = Path(app.__file__).read_text()
        self.assertEqual(
            src.count("openModule('store','App Store',980,680,true)"), 4)  # + Backup install/refresh
        self.assertNotIn("openModule('store','App Store',980,680)\"", src)

class AllAppsDockerLxcTests(unittest.TestCase):
    def test_every_app_has_docker_route(self):
        # Rasel 27 Dec: all apps Docker + LXC. Every bundle except the
        # built-in PikiStudio must produce a Docker Compose definition,
        # and every catalog (Other) app must name a Docker image — so
        # the whole App Store installs in Docker, including inside a
        # Proxmox LXC with nesting enabled.
        for b in app.BUNDLES:
            if b.get("builtin"):
                continue
            compose = app.bundle_compose(b["id"])
            self.assertTrue(compose and "services:" in compose, b["id"])
        for a in app.catalog():
            self.assertTrue(a.get("image"), a["id"])
    def test_lxc_creator_enables_docker(self):
        script = (Path(app.__file__).parent
                  / "scripts" / "kirranas-lxc-create.sh").read_text()
        self.assertIn("nesting=1", script)
        self.assertIn("keyctl=1", script)


class CaseInsensitiveUsernameTests(unittest.TestCase):
    """Rasel 28 Dec 2026: username login case-insensitive everywhere,
    password strictly case-sensitive, one canonical identity across
    PAM/SSO/lockout/audit, no duplicate accounts differing only by case."""

    def setUp(self):
        import tempfile
        self._td = tempfile.TemporaryDirectory()
        td = Path(self._td.name)
        self._orig = (app.CONFIG_PATH, app.DEMO)
        app.CONFIG_PATH = td / "config.json"
        app.DEMO = False
        app.LOGIN_FAILS.clear()
        # Existing portal admin stored with chosen casing; it must keep
        # working and stay the canonical form (no home/app-data move).
        cfg = {"admin": {"username": "Rasel", **app.hash_pw("Secret123")},
               "users": [], "shares": []}
        app.CONFIG_PATH.write_text(json.dumps(cfg))

    def tearDown(self):
        app.CONFIG_PATH, app.DEMO = self._orig
        app.LOGIN_FAILS.clear()
        self._td.cleanup()

    def test_mixed_case_login_wrong_case_password_fails(self):
        for typed in ("Rasel", "rasel", "RASEL", "rAsEl", " rasel "):
            self.assertEqual(app.canonical_username(typed), "Rasel", typed)
            self.assertEqual(app.authenticate(typed, "Secret123"),
                             ("admin", "portal"), typed)
            # Password is never folded.
            self.assertEqual(app.authenticate(typed, "secret123"),
                             (None, None), typed)
            self.assertEqual(app.authenticate(typed, "SECRET123"),
                             (None, None), typed)

    def test_host_pam_sees_canonical_name_exact_password(self):
        import types
        from unittest import mock
        pw = types.SimpleNamespace(pw_name="rasel", pw_uid=1000,
                                   pw_gid=1000, pw_shell="/bin/bash",
                                   pw_dir="/home/rasel")
        seen = []
        def fake_pam(username, password, service="kirranas"):
            seen.append((username, password))
            return password == "Secret123"
        def fake_getpwnam(name):
            if name == "rasel":
                return pw
            raise KeyError(name)
        with mock.patch.object(app.pwd, "getpwnam", fake_getpwnam), \
             mock.patch.object(app.pwd, "getpwall", return_value=[pw]), \
             mock.patch.object(app, "pam_authenticate", fake_pam), \
             mock.patch.object(app, "user_groups", return_value=set()):
            self.assertEqual(app.canonical_username("RASEL"), "rasel")
            self.assertEqual(app.authenticate("RASEL", "Secret123"),
                             ("user", "host"))
            self.assertEqual(app.authenticate("Rasel", "secret123"),
                             (None, None))
        self.assertEqual(seen, [("rasel", "Secret123"),
                                ("rasel", "secret123")])

    def test_lockout_counts_across_case_variants_and_audits_canonical(self):
        ip = "192.168.11.99"
        for typed in ("Rasel", "rasel", "RASEL", "rAsEl"):
            self.assertFalse(app.record_login_result(typed, ip, False))
            self.assertTrue(app.login_attempt_allowed("RASEL", ip))
        self.assertTrue(app.record_login_result("raSEL", ip, False))
        self.assertFalse(app.login_attempt_allowed("rasel", ip))
        self.assertFalse(app.login_attempt_allowed("RASEL", ip))
        # One bucket only, keyed on the canonical account.
        self.assertEqual(list(app.LOGIN_FAILS), [("Rasel", ip)])
        audit = json.loads(app.CONFIG_PATH.read_text())["audit"]
        lockouts = [a for a in audit if a["action"] == "login.lockout"]
        self.assertEqual(len(lockouts), 1)
        self.assertEqual(lockouts[0]["detail"], f"Rasel from {ip}")
        # Success clears the same canonical bucket.
        app.record_login_result("RASEL", ip, True)
        self.assertEqual(app.LOGIN_FAILS, {})

    def test_sso_claims_canonical(self):
        import base64
        token = app.oidc_id_token("kirranas-test", "RASEL",
                                  "https://nas.local:8768", role="admin")
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        self.assertEqual(claims["sub"], "Rasel")
        self.assertEqual(claims["preferred_username"], "Rasel")
        self.assertEqual(claims["email"], "Rasel@kirranas.local")

    def test_duplicate_case_creation_rejected(self):
        app.DEMO = True  # demo host users include rasel + admin
        for typed in ("Rasel", "RASEL", "rasel"):
            r = app.user_action(form(action="create", name=typed,
                                     password="Secret123", role="user"))
            self.assertFalse(r["ok"], typed)
            self.assertIn("already exists", r["error"], typed)
        # Reserved names are case-insensitive too.
        r = app.user_action(form(action="create", name="ROOT",
                                 password="Secret123", role="user"))
        self.assertFalse(r["ok"])
        # A genuinely new mixed-case name is created canonical/lowercase.
        r = app.user_action(form(action="create", name="Alice",
                                 password="Tr7!kQ9#mZ2$xW", role="user"))
        self.assertTrue(r["ok"], r)
        self.assertIn("alice", r["message"])

    def test_share_acl_canonical_and_most_restrictive(self):
        perms = app._share_perms({"permissions": {
            "users": {"Rasel": "rw", "RASEL": "deny"}, "groups": {}}})
        self.assertEqual(perms["users"], {"Rasel": "deny"})

    def test_totp_legacy_case_key_migrates(self):
        cfg = json.loads(app.CONFIG_PATH.read_text())
        cfg["totp"] = {"RASEL": {"secret": "JBSWY3DPEHPK3PXP",
                                 "enabled": True}}
        app.CONFIG_PATH.write_text(json.dumps(cfg))
        r = app.totp_action(form(action="status"), "rasel")
        self.assertTrue(r["enabled"], r)
        saved = json.loads(app.CONFIG_PATH.read_text())
        # status is read-only in memory; enrolment path writes canonical
        r = app.totp_action(form(action="setup"), "RASEL")
        self.assertTrue(r["ok"], r)
        saved = json.loads(app.CONFIG_PATH.read_text())
        self.assertEqual(list(saved["totp"]), ["Rasel"])

    def test_build_iso_builder_patches(self):
        # 27 Dec builder-local patches, now in the repo: efiboot 16MB
        # (BOOTX64.EFI is ~9.4MB) and live-build lazy-unmount fallback
        # for LXC builds (chroot/sys "target is busy").
        script = (Path(app.__file__).parent / "build-iso.sh").read_text()
        self.assertIn('efiboot.img" bs=1M count=16', script)
        self.assertIn("umount -l", script)
        self.assertIn("chroot_sysfs", script)



class LxcFastInstallTests(unittest.TestCase):
    def test_container_slim_and_progress(self):
        install = (Path(__file__).resolve().parent.parent / "install.sh").read_text()
        self.assertIn("IN_CONTAINER", install)
        self.assertIn("KIRRA_FULL_PACKAGES", install)
        self.assertIn("apt_update_fresh", install)
        self.assertIn("docker.io docker-compose-v2", install)
        self.assertIn("Dpkg::Progress-Fancy=1", install)
        # slim container list must not carry the heavy bare-metal set
        slim = install.split("slim core packages")[1].split("else")[0]
        for heavy in ("samba-ad-dc", "nfs-kernel-server", "keepassxc", "cups-client"):
            self.assertNotIn(heavy, slim)
        creator = (Path(__file__).resolve().parent.parent / "scripts/kirranas-lxc-create.sh").read_text()
        self.assertIn("KIRRA_CONTAINER=1", creator)
        self.assertIn("START_TS", creator)


class BaseIsoOverlayTests(unittest.TestCase):
    def test_overlay_params_and_manifest(self):
        root = Path(__file__).resolve().parent.parent
        script = (root / "build-iso.sh").read_text()
        for frag in ("--app-name=", "--app-slug=", "--app-icon=",
                     "--default-app=", "--app-port=", "iso-overlay.json",
                     'OUT="${APP_SLUG}-${VERSION}-${ARCH}.iso"'):
            self.assertIn(frag, script)
        doc = (root / "docs/BASE-ISO.md").read_text()
        self.assertIn("one base", doc.lower())
        self.assertIn("Implemented (portal consumes the manifest)", doc)

    def test_overlay_dry_run(self):
        import subprocess
        root = Path(__file__).resolve().parent.parent
        out = subprocess.run(
            ["bash", "build-iso.sh", "--dry-run", "--arch=amd64",
             "--version=0.5.3", "--app-name=KirraWatch",
             "--app-slug=kirrawatch", "--default-app=kirrawatch",
             "--app-port=9443"],
            cwd=root, capture_output=True, text=True, timeout=60).stdout
        self.assertIn("app_slug=kirrawatch", out)
        self.assertIn("kirrawatch-0.5.3-amd64.iso", out)
        out = subprocess.run(
            ["bash", "build-iso.sh", "--dry-run", "--arch=i386",
             "--version=0.3.5.7"],
            cwd=root, capture_output=True, text=True, timeout=60).stdout
        self.assertIn("app_slug=kirranas", out)
        self.assertIn("kirranas-0.3.5.7-i386.iso", out)


class TestHelpAboutWrappers(unittest.TestCase):
    def test_cloud_office_card_about(self):
        for bid, upstream in (("nextcloud-onlyoffice", "Nextcloud"),
                              ("kirraoffice", "OnlyOffice")):
            b = next(x for x in app.BUNDLES if x["id"] == bid)
            for needle in ("Help → ⭐ About", upstream, "Rasel Mahmud",
                           "Ashi and Arizrah", "KirraSyncAU@gmail.com", "MIT",
                           "github.com/KirraSyncAU/KirraNAS/releases",
                           "github.com/KirraSyncAU/KirraNAS/issues",
                           "no passwords or tokens"):
                self.assertIn(needle, b["about"])
    def test_embedded_photos_encode_help_about(self):
        base = pathlib.Path(app.__file__).resolve().parent / "apps"
        photos = (base / "kirraphotos-app/app.py").read_text()
        encode = (base / "kirraencode/app.py").read_text()
        for src in (photos, encode):
            for needle in ("⭐ About", "Copy system info", "Rasel Mahmud",
                           "KirraSyncAU@gmail.com"):
                self.assertIn(needle, src)

class EditUserLoadingTests(unittest.TestCase):
    def test_edit_user_renders_form_first_into_shell_content(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        # window id exists so #win-useredit selectors resolve
        self.assertIn("win.id='win-'+id", src)
        # form renders into shell content, password first, async refresh
        self.assertIn("moduleShellState.useredit", src)
        self.assertIn("form is ready to use", src)
        self.assertIn("AbortController", src)
        self.assertIn("ueRetry", src)
        edit = src[src.index("moduleShellState.useredit"):src.index("data-del",src.index("moduleShellState.useredit"))]
        self.assertLess(edit.index("New password"), edit.index("Groups"))
    def test_list_users_single_scan_and_cache(self):
        src = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        body = src[src.index("def list_users"):src.index("def _admin_count")]
        self.assertIn("_shadow_locked_map", body)
        self.assertIn("_users_cache", body)
        self.assertNotIn("user_groups(", body)
        self.assertNotIn("host_user_role(", body)
