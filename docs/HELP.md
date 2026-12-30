# KirraNAS Help — How-to Guide

Searchable in-portal: open **❓ Help** in the KirraNAS dock. This file mirrors the in-portal topics.

KirraNAS OS is a KirraSyncAU product, conceived and led by Rasel Mahmud (Founder — concept, vision, project direction) and developed by the KirraSyncAU engineering team (Ashi and Arizrah, AI development assistants).


## Start here


### Getting started with KirraNAS

![KirraNAS login page — sign in with your NAS username and password](screenshot-login.svg)

*KirraNAS login page — sign in with your NAS username and password*

Welcome! KirraNAS is your home for files, photos, documents and apps — one login for everything, no subscription.
1. Open `https://<your-nas-address>:8768` in your browser. Accept the certificate warning once (self-signed on your home network; see Remote Access for a real certificate).
2. Sign in with your KirraNAS/OS username and password. Root/sudo users are admins; everyone else is a normal user.
3. The Desktop shows system widgets and Installed Apps. The dock on the left opens every module.
4. New NAS? Follow this order: create users → create a storage pool → add shares → install apps → set up backup.
**Golden rule:** test with spare disks first. Creating pools and partitions formats disks — KirraNAS always asks you to type a confirmation, and never formats anything by itself.



### Install KirraNAS — all ways (live portal graphical, boot menu, or existing Debian)

Full illustrated guide: [INSTALL.md](INSTALL.md). Two ways from the ISO — same installer, same safety checks, only the disk you choose + confirm is erased:

**Way A — Graphical installer in the live portal (recommended)**
Booted the KirraNAS ISO? You are in **LIVE MODE** — nothing is installed yet and changes are lost on reboot. Open the portal address from the console banner (e.g. `https://192.168.11.139:8768`), sign in with the temporary live account, and click the gold **💾 Install KirraNAS to disk** banner:

![Live portal on a real 32-bit NAS: LIVE MODE banner with Install KirraNAS to disk button](install-real-live.svg)

*Real screenshot: live portal, gold LIVE MODE banner at the top. Installed systems never show it.*

1. **Choose disk** — every disk shows model, serial, size and its current partition layout as a visual bar. The live install media (including Ventoy USB) and USB disks cannot be chosen; your other (data pool) disks are not touched and pool disks are labelled.

   ![Step 1 choose disk on a real NAS, serials redacted](install-real-step1.svg)

   *Real screenshot, serials blacked out. The Ventoy USB at the bottom is now greyed out (fixed after this screenshot).*

2. **Partitioning** — Guided whole disk (recommended: EFI boot + KirraNAS system fills the disk) or Manual sizes (system GB, optional data partition rest/fixed/none at `/srv/data`, optional swap). The bar previews the exact new layout.

   ![Step 2 guided partitioning on a real NAS with layout preview](install-real-step2.svg)

   *Real screenshot: Guided whole disk, swap 0, proposed-layout bar.*

3. **Hostname & admin** — name the NAS and create its admin account (portal + SMB + sudo login after reboot).

   ![Step 3 hostname and admin](install-step3-admin.svg)

4. **Summary** — check disk model/serial, layout table and warnings, then type `ERASE /dev/<disk>` to enable Install. **Everything on that disk is permanently erased** — backup first.

   ![Step 4 summary with typed ERASE](install-step4-summary.svg)

5. **Install** — progress bar, stage and live log; then remove the install media and reboot. Portal: `https://<machine-ip>:8768`, sign in with the new admin.

   ![Step 5 progress bar and live log](install-step5-progress.svg)

**Way B — Direct install from the boot menu (console)**
Boot the USB and choose **Install KirraNAS to disk (erases chosen disk only)** in the boot menu (menu waits 10 seconds, then auto-boots Live — choose promptly). The console installer lists disks with model/serial/size and prompts: disk (`sda` or `/dev/sda`) → type exactly `ERASE /dev/<disk>` → hostname → admin username/password. Wrong entries re-prompt; Ctrl+C cancels safely before partitioning. Then remove USB, reboot, sign in at `https://<machine-ip>:8768`.

**Way C — Existing Debian/Ubuntu/Mint (no ISO)**
Already running Debian, Ubuntu or Mint? Run one command in a terminal: `curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash`

![Way C shell output: installer progress, Portal answering, KirraNAS installed](install-wayc-shell.svg)

Success in the shell: stages print `==> …`, the installer proves `Portal answering on https://127.0.0.1:8768/`, and it ends `KirraNAS installed.` with your Dashboard address. Then sign in at `https://<machine-ip>:8768` with your Linux account. Re-running repairs/upgrades in place.

![Boot menu: Live / Install / failsafe](install-boot-menu.svg)

![Console installer prompts](install-console.svg)

- Already booted Live? `sudo kirranas-install` in Shell/console runs the same console installer without rebooting.
- Console stuck at boot messages? Press **Ctrl+Alt+F2** for the login/banner.
- 32-bit machines install NAS-only mode (no Docker/App Store); storage, shares, Directory/AD and native Kirra apps work, with a clear notice in the portal.

### Desktop, widgets and windows

![KirraNAS desktop with widgets, Installed Apps and the dock](screenshot-desktop.svg)

*KirraNAS desktop with widgets, Installed Apps and the dock*

- **Widgets:** click **Add widget** to add CPU, memory, storage, network, GPU, services, Docker and history charts. Remove a widget with its ✕.
- **Windows:** modules open as windows you can move, minimise, maximise and close. They stay open while you work — no page reloads.
- **Installed Apps:** green dot = running, red dot = stopped (click ▶ Start). Clicking a running app opens the KirraNAS sign-in choice page (gatekeeper).
- **Themes:** pick an accent in My Profile; the portal remembers it.
- **Phone:** open the portal in your phone browser and choose **Add to Home Screen** — KirraNAS installs as a full-screen app (PWA).


## People


### Users and roles

![Users module — accounts, roles and ACL setup](screenshot-users.svg)

*Users module — accounts, roles and ACL setup*

KirraNAS uses your system (Debian/Ubuntu) accounts — the same username/password works for the portal, SMB shares and SSH. Portal-only users are marked in the list.
1. Open **Users** (admin only).
2. **Create user:** username, password (also sets the SMB password), role `user` or `admin`. Admins get sudo and full portal control.
3. **Edit:** change groups, shell or password; lock/unlock an account; delete (home folder is kept).
- Give every family member their own account — shares, KirraCloud home folders and vaults are per-user.
- Forgot a password? An admin can reset it in Users. Locked out after failed logins? Wait 5 minutes (login lockout) or ask an admin.


### Directory & Domain (Active Directory)

KirraNAS can be your Active Directory domain controller (Samba AD DC: DNS, Kerberos, LDAP, Group Policy), managed in the portal — no Windows Server needed. RSAT also works.

1. Open **Directory** (admin only). Domain/realm and hostname cannot be renamed later; use a subdomain you control (ad.example.com, not .local), static/reserved IP, client DNS pointing to this NAS.
2. Wizard: domain, NetBIOS name, DNS forwarder, strong Administrator password, type the domain to confirm. Existing smb.conf is backed up; local SMB users/shares do not become AD objects automatically.
3. Manage domain users, groups + members, OUs, computers, password policy and DNS records in the portal.
4. Join Windows: DNS = NAS IP, join ad.example.com as Administrator. Linux: realmd/SSSD (workstations) or Winbind (Samba file servers). GPOs are authored in RSAT GPMC; Samba delivers via SYSVOL.

Full guide: docs/DIRECTORY.md in the repo.

### Security: 2FA, passkeys, lockout

![Settings and profile — 2FA, passkeys and security options](screenshot-settings.svg)

*Settings and profile — 2FA, passkeys and security options*

KirraNAS is Essential Eight aligned. Protect your login:
1. **2FA (authenticator app):** My Profile → Two-factor authentication → Set up 2FA, scan/enter the secret in your authenticator app, then Enable with a 6-digit code. Login then asks for the code.
2. **Passkey:** My Profile → Register passkey, then use **Sign in with passkey** (fingerprint/face/PIN). Needs HTTPS on this NAS address.
3. **Lockout:** 5 failed logins = 5-minute lock for that user/address. Sessions expire after 12 hours.
4. **Audit Log** (dock) records logins and changes; admins can export it.
- SSO apps inherit this protection: one strong KirraNAS login guards everything.
- Keep automatic security updates on (System Tools) and check the Audit Log weekly if the portal is reachable remotely.


## Storage


### Creating a storage pool

![Storage wizard — drag disks into a new pool](screenshot-storage.svg)

*Storage wizard — drag disks into a new pool*

A pool combines disks into one storage space with protection if a disk dies.
1. Open **Storage**. In the guided wizard, drag disks into **New pool** (or tap to select). Disks in use are greyed out with the reason.
2. Choose filesystem: **btrfs** (flexible, snapshots, compression on), **ZFS** (checksums, raidz, compression on, optional encryption), or single-disk **ext4/xfs/ntfs/exfat**.
3. Choose protection: **Mirror** (2+ disks, safest), **RAIDZ1/RAID5** (3+ disks), **RAIDZ2/RAID6** (4+ disks, survives 2 failures), **RAID10** (even disks, 4+) or **Single** (no protection).
4. Name the pool, check the usable-capacity summary, type the pool name to confirm, and create. **This formats the selected disks.** Watch the progress bar.
- Pools mount under `/srv/<name>` and survive reboots. Mount/unmount and destroy (typed confirmation) are in the pools list.

### Import / export an existing pool (move disks between systems)
- **Import:** attach disks that already hold a ZFS or btrfs pool (from another NAS/system). Open **Storage** → **📥 Import an existing pool** lists detected unmanaged pools with devices/state. Click **Import pool**, type the pool name to confirm. Import **never formats** — ZFS uses `zpool import` and mounts at `/srv/<name>`; btrfs mounts by UUID at `/srv/<label>` and is added to fstab. Data stays exactly as it was.
- **ZFS force-import:** if the pool was not exported on the old system, normal import refuses. Only type `FORCE` if that system is switched off for good — forcing while it still runs can corrupt the pool.
- **Export:** on a ZFS/btrfs pool card click **📤 Export pool** and type the pool name. It unmounts/unregisters safely (refuses while apps/shares are using it) and **does not delete data** — move the disks and import on the other system, or re-import here. Export before moving disks whenever you can.
- Name clashes and non-empty `/srv/<name>` folders are refused with an explanation; nothing is overwritten.
- Usable space: Mirror ≈ smallest disk; RAIDZ1 ≈ (disks−1) × smallest; RAID10 ≈ half.



### Btrfs Manager: subvolumes, snapshots, compression

![Btrfs Manager](screenshot-storage.svg)

Storage module, Btrfs Manager section (parity with ZFS Manager):
- **Subvolumes:** create per-folder subvolumes (photos, documents) so each snapshots separately. Delete needs typed path confirmation.
- **Snapshots:** Snapshot now (readonly, in `.kirra-snapshots`), schedule hourly/daily/weekly with keep-count retention, rollback (previous version kept as `.pre-rollback`), delete. Instant/space-efficient, same pool — keep KirraBackup off-site too.
- **Compression:** zstd:3 default; per subvolume up to zstd:15, lzo, or none. Defrag recompresses existing files.
- **Quota:** enable + per-subvolume limits. **Scrub/balance:** status + schedules.
- **Disks:** Add/Remove/Replace with typed confirmation. **Replication:** send/receive snapshot to another pool/NAS folder.

### Filesystem Manager: every filesystem

Storage lists every disk, partition, pool, RAID array, LVM volume, LUKS volume and swap, with capacity/inode use and warnings (80%/90% full, SMART failed, hot disk). Safe actions per filesystem: **Label**, **Check** (read-only, offline — unmount first), **TRIM** (SSD), **Grow** (grow-only resize), **Defrag** (ext4/xfs/btrfs). RAID/LVM/LUKS are discovered and protected from formatting; creating/unlocking them is roadmap. Repair, shrink and secure-erase are deliberately not portal buttons — backup first, then Shell/console. Full audit matrix: docs/STORAGE.md.

### Disk Manager: partitions and health

![Disk Manager — partitions, formatting and SMART health](screenshot-storage.svg)

*Disk Manager — partitions, formatting and SMART health*

Disk Manager is the one place for individual disks (Storage module, lower half).
1. Pick a disk — model, size, serial and **SMART health/temperature** are shown.
2. **Partition table** (GPT/MBR), **Create partition**, then **Format** as ext4/ext3/ext2/btrfs/xfs/ntfs/exfat/vfat/f2fs/swap with a label — typed confirmation required.
3. **Mount/unmount** partitions (read-only option); mounts persist across reboots by UUID. **Label**, **Check**, **Rescan disks**, **SMART short/long test + schedule**, **Spin down** idle disks.
4. **Wipe whole disk** needs you to type the disk name. System, mounted and pool-member targets are protected. Storage changes are admin only.
- SMART warning or failing health? Back up that disk's data now and plan replacement — see Troubleshooting: storage.
- New disk not visible? Check cables/power, then Refresh. USB disks appear here too.


### Shares: SMB and NFS

![Shares module — add SMB/NFS shares for Windows, Mac and Linux](screenshot-shares.svg)

*Shares module — add SMB/NFS shares for Windows, Mac and Linux*

Shares make a folder available to other computers on your network.
1. Open **Shares** → name (e.g. `photos`), path (Browse to pick, usually under `/srv/<pool>`), protocol **SMB** (Windows/Mac) or **NFS** (Linux), read-only if needed → **Add share**. Samba reloads automatically.
2. **Edit permissions:** click **🔐 Edit permissions** on Photos/Media/any share — set each user/group to read/write, read only or deny, toggle guest access, list NFS clients (address + rw/ro), then **Save & apply**. KirraNAS reloads Samba + NFS and mirrors the rules into folder ACLs (recursive optional). Delete share keeps the folder.
3. Connect from Windows: `\<nas-address>\photos` with your KirraNAS username/password. Mac: Finder → Go → Connect to Server → `smb://<nas-address>/photos`. Linux: `smb://` in Files, or NFS mount.
- SMB uses mandatory signing and encryption where supported.
- Share not visible? Same network? Correct username (SMB password is set when the user is created/reset)? See Troubleshooting.


### Folder permissions (ACLs)

![ACL setup in Users — per-folder permissions](screenshot-users.svg)

*ACL setup in Users — per-folder permissions*

ACLs give fine-grained access beyond owner/group/other — e.g. family can read photos, only you can write.
1. Open **Users → ACL setup**. Browse to the folder.
2. Who: `u:username` or `g:groupname`. Permissions: `rwx` full, `r-x` read+enter, `rw-` read/write files, `---` no access.
3. Tick **recursive** to apply to existing contents, **default** so new files inherit it → **Set ACL**.
4. **View ACL** shows current entries; **Remove entry** deletes one.
- Tip: share the folder (Shares) + ACL per user = private family folders on one share.


## Files & apps


### File Manager

![File Manager — drag-and-drop upload, viewer and editor](screenshot-files.svg)

*File Manager — drag-and-drop upload, viewer and editor*

Browse pools (`/srv`), mounts (`/mnt`) and home folders (`/home`).
- **Upload:** drag & drop files anywhere in the grid, or use Upload. **Download/rename/delete** from each file tile.
- **Compress:** tick files/folders (or ⋯ on one item) → **🗜️ Compress to ZIP**, name the archive (ZIP or TAR.GZ). It is created beside the selection, originals are untouched, and an existing archive is never overwritten — a free name like `name (2).zip` is used.
- **Extract:** ⋯ on a `.zip`, `.tar`, `.tar.gz` or `.tgz` → **📦 Extract here** (refuses if anything would be overwritten) or **📦 Extract to folder** (new folder named after the archive). Unsafe archives (paths escaping the folder, links) and corrupt files are refused with a plain message; `.7z`/`.rar` are not supported yet.
- **Open:** text/config/code files open in an editor (Save writes back); PDF, images, video and audio open in the viewer; other types download.
- **New folder** and inline rename — windows stay open, nothing reloads.
- Can't see a pool? It may be unmounted — check Storage. Can't write? Check share/ACL permissions for your user.


### App Store and bundles

![App Store — zero-config bundles with KirraNAS SSO](screenshot-appstore.svg)

*App Store — zero-config bundles with KirraNAS SSO*

- **Default — Kirra apps** (top): only Kirra apps — KirraOffice, KirraCloud, KirraPhotos, KirraPlay, KirraMedia, KirraCast, KirraPlay Suite, KirraNVR, KirraEncode, KirraBackup, KirraWatch, KirraTeam Vault, PikiStudio (built-in, zero setup). **KirraCloud, KirraOffice and KirraPhotos are installed by default** on 64-bit systems: once, in the background, with progress in the task bar (never in live/demo or 32-bit NAS-only mode; an admin can opt out with `default_apps_install: false` in config, and a failed attempt is not retried every restart — install from the cards any time). KirraOffice comes inside KirraCloud (one shared document server); its standalone card is for office-only installs. KirraPlay Suite, KirraNVR, PikiStudio, KirraEncode, KirraBackup and KirraWatch stay in the Default section and install from their cards when you choose (KirraPlay Suite fixes ship in upcoming releases). Install self-configures everything, including KirraNAS login, and health-checks before reporting success. Normal users never hit setup pain: Continue with KirraNAS just works. Prefer your own app account instead? Kirra apps offer a setup wizard (`/setup`) after installation / from their login screen to create an app admin — SSO is always optional.
- **Other apps:** normal upstream apps — Immich, upstream PhotoPrism/Jellyfin apps, Dockhand, the catalog and custom Docker apps. Credited, never defaults, installed only if you choose. Search/filter, Install, Open, Start/Stop. Apps marked SSO get a KirraNAS login client created automatically.
- Installs can take a few minutes (image downloads). Green dot on the Desktop = running.
- Upstream apps are credited and never forked/rebranded; Kirra bundles prewire them for you.
- 32-bit NAS-only mode has no App Store/Docker (see that topic).


### KirraNAS sign-in choice (gatekeeper)

![Sign-in choice — Continue with KirraNAS or the app's own login](screenshot-gatekeeper.svg)

*Sign-in choice — Continue with KirraNAS or the app's own login*

Clicking an installed app opens a choice page with the app icon:
- **Continue with KirraNAS** — sign in once with your KirraNAS account (SSO). Your home folder, pools and shares are visible inside the app. Admins get admin rights in the app too.
- **Continue with <App> login** — the app's own login page. Use an app-only account; no KirraNAS user needed — but NAS folders/mounts are **not** visible to that account.
- **Per-app access (admin):** App Store card → **🔐 Access** (installed apps) — pick each KirraNAS user and set **Allow / Deny / Default**. No list set = everyone allowed (default, unchanged). If anyone is Allow, only Allow users plus admins can use Continue with KirraNAS for that app; Deny always blocks that user. Admins are always allowed. A denied user sees a plain "Access not allowed" page and no account is created in the app. This controls KirraNAS sign-in only — the app's own username/login (setup wizard) is managed inside the app. Set everyone to Default to clear the list. Changes and denials are in the Audit Log.
- **App not answering / certificate warning:** opening an app first probes it (a redirect to its login/setup means it is up). If it is stopped you get a plain "not answering yet — start it from Installed Apps" page instead of a dead tab. Apps open in a top-level tab over HTTPS with the KirraNAS self-signed certificate; a browser warning is expected until you trust the KirraNAS CA (Advanced → Proceed on your own NAS). KirraWatch is optional, not installed by default — install it from its App Store card only if you choose; first open goes to its own setup wizard (`/setup`) to create its admin, or use Continue with KirraNAS first.
This gives flexibility: family uses KirraNAS login, guests can use app accounts.
- **First time / no KirraNAS login?** Kirra apps (KirraNVR, KirraDisk, KirraBackup, KirraWatch, KirraMedia) have a **setup wizard** at `/setup`, linked from their login screen and shown right after installation: create your own app admin account there. Choosing Continue with KirraNAS skips the wizard. On an existing KirraNVR/KirraDisk install, sign in with KirraNAS/Linux first, then open `/setup` — so a stranger on the LAN cannot claim admin.
- Every app opens over HTTPS (KirraNAS certificate): apps that only serve HTTP, like KirraNVR (HTTPS 8448), Jellyfin (8450) and Dockhand (8451), are fronted by a KirraNAS HTTPS proxy — plain HTTP ports are LAN fallback only, never port-forward them. Custom apps get an HTTPS proxy port from 8500.
- Apps without SSO (CasaOS, Cosmos, Webmin) still pass the KirraNAS front door first, then their own login — use the same username/password there for a smooth experience.


### PikiStudio (video editor)

PikiStudio is a free, open-source video editor (concept and creation:
Arib Mahmud) built into KirraNAS — no Docker install, no setup, no
separate account, and it works in 32-bit NAS-only mode too.
1. Open **Installed Apps → PikiStudio** (or its App Store card) →
   **Continue with KirraNAS**. The editor opens at
   `https://<your-nas>:8768/apps/pikistudio/` signed in as you.
   Opening that address directly asks for your KirraNAS login first.
2. **Import from NAS** (Media tab or the NAS button): browse your home
   folder, pools, mounts and shares you have permission for, tap a
   video/photo/audio file to add it to the timeline.
3. **Save project to NAS** writes `<project>.pikistudio.json` to a
   folder you pick. **Export → KirraNAS** destination saves the
   rendered MP4/WebM/PNG to a chosen NAS folder and shows the exact
   saved path. Browser rendering uploads only the finished file.
4. **Render on the NAS (v0.6.0):** in Export pick **KirraNAS
   engine** to render with FFmpeg on the NAS in the background
   (built in, zero setup, up to 2160p). A preflight lists the
   estimate and every approximation (synth music/SFX and browser
   TTS are silent in engine renders; some scenes/animations are
   approximated) for you to confirm, then progress/ETA/cancel show
   and the result saves to your chosen folder with the exact path.
   Jobs are private to you; browser export always stays available.
- Normal users see only their own home folder; share read-only rules
  are honoured. Saved files belong to your user and appear in File
  Manager and shares like any other NAS file.


### KirraCloud (files) + KirraOffice (documents)

![Opening KirraCloud — Continue with KirraNAS for SSO](screenshot-kirraoffice.svg)

*Opening KirraCloud — Continue with KirraNAS for SSO*

KirraCloud is the bundle: Nextcloud (your cloud files) + KirraOffice (the OnlyOffice document-editor integration), auto-configured with KirraNAS SSO. Install via Docker or native — File Manager document opening works either way (Docker: HTTPS 8443; native: http 8080, OnlyOffice document server on 8082).
1. Install the bundle in App Store, then open via Installed Apps → **Continue with KirraNAS**. No separate password.
2. Documents (Word/Excel/PowerPoint) edit in the browser via OnlyOffice; PDFs open in the viewer.
3. **Home (<username>)** folder = your NAS home folder. **KirraNAS Storage (Pools & Shares)** = your pools. **KirraNAS Mounts** = /mnt mounts. Files saved there are real NAS files, also visible in File Manager/shares.
4. **Open documents from File Manager:** click a Word/Excel/PowerPoint/OpenDocument file (or its 📘 button) → **Open in browser tab** (recommended) or **Open in KirraNAS window**. You land straight in the OnlyOffice editor, signed in automatically with KirraNAS SSO — no second password — and edits save back to the same NAS file. The 📘 button remembers your tab/window choice. PDFs get the 📘 button too. Files in another user's home cannot open as you (each home mounts only for its owner); pool/share files can. If KirraCloud is not installed, KirraNAS says so — install the bundle first (Docker or native). Existing installs: reinstall/recreate the KirraCloud bundle once so the /mnt mount is added.
5. Phone/desktop sync: use the Nextcloud app with this server address and KirraNAS login.
- Fallback admin exists for emergencies (App Store notes). Document won't open? See Troubleshooting: apps.


### KirraPhotos, KirraPlay Suite and Jellyfin

![Installed Apps on the dashboard — KirraPhotos and Jellyfin](screenshot-dashboard.svg)

*Installed Apps on the dashboard — KirraPhotos and Jellyfin*

- **KirraPhotos** (own app): install Docker or native from its App Store card, open via gate (HTTPS 8481). Continue with KirraNAS signs you straight into your gallery (SSO, no KirraPhotos setup/login; home + pool Pictures/Photos folders found automatically, scan progress shown). Timeline, Albums, Folders, Places (EXIF GPS), Search, Favourites, metadata edit, viewer, archive and encrypted locked folder; originals stay in place. Own login/setup is only for standalone use. **Photos in File Manager** open in the KirraPhotos viewer (click the photo or its 📷 button): big ‹ › prev/next arrows over the whole folder, ←/→ keyboard, touch swipe, counter, download/tab/KirraPhotos-app buttons. Inside KirraPhotos, click any card for the same full-screen viewer. **64-bit full features; ⚠️ 32-bit limited mode** — viewer + archive only with smaller pages and an in-app warning; locked folder, face recognition, AI search, video transcoding and RAW processing are 64-bit only. Your photos are not changed by the limit — move the library to a 64-bit KirraNAS to unlock them.
- **PhotoPrism** (optional upstream photos app, credited): install bundle, open via gate → Continue with KirraNAS. It indexes photos from your pools (`/srv`, originals) and every user home folder (`/home/<username>` appears as `home/<username>` in the library — put photos in `~/Photos`). Originals stay in place. **Privacy note:** PhotoPrism has one shared library, so home photos indexed there are visible to other PhotoPrism users; keep private photos out of `~/Photos` or restrict PhotoPrism accounts. OIDC maps each KirraNAS username to its own PhotoPrism account, but the library itself is shared. First login if asked: admin / kirraphotos — change it in Settings → Account.
- **KirraPlay Suite** (default media): KirraPlay player + KirraMedia music library + KirraCast casting to network speakers/TVs. Install Docker or native (native recommended for speaker discovery; Docker uses host networking for the same reason), open via gate (HTTPS 8482), Continue with KirraNAS SSO or its own login/setup wizard, and browse-and-select music folders from pools/homes/mounts. No subscription or cloud account; online metadata off by default; your files and open streams only. Speakers must be on the same network segment (not guest Wi-Fi).
- **Jellyfin** (optional upstream media app, credited): movies/TV/music server. Bundle pre-creates admin, language and the KirraNAS sign-in button, and mounts `/srv`, `/mnt`, `/home` so libraries can point at pool folders (e.g. `/srv/tank/movies`).
- **No images / how to add folders?** There is no add-folder step inside PhotoPrism — KirraNAS already mounts pools (`/srv`) and home folders as its library. Put photos in a pool folder (`/srv/<pool>/…`) or `~/Photos` (`~/Pictures` also works), PhotoPrism indexes automatically on install and every 3 hours; to index right now, click **🔍 Scan / Index photos** on the App Store PhotoPrism card (progress in a window + task bar), then open PhotoPrism and photos appear in Search/Library. Inside PhotoPrism, Library → Index does the same scan.
- New media not showing? Jellyfin → Dashboard → Scan library; PhotoPrism indexes every 3 hours automatically; for immediate indexing use **🔍 Scan / Index photos** on the App Store PhotoPrism card (or PhotoPrism Library → Index).


### KirraVault (personal passwords)

![KirraVault — personal KeePass vault](screenshot-vault.svg)

*KirraVault — personal KeePass vault*

Your personal KeePass vault, behind your KirraNAS login + 2FA/passkey.
1. Open **KirraVault**, choose a strong master password (10+ characters) → **Create vault**. The master password is never stored — if you forget it, the vault cannot be opened.
2. **Unlock / list entries** with the master password; **Add entry** for title/username/password/URL.
3. Vault file `KirraVault.kdbx` lives in your home folder — desktop/mobile KeePass apps can open the same file (sync via KirraCloud/share).
- Back up the .kdbx file with KirraBackup like any important file.


### KirraTeam Vault (shared passwords)

![KirraTeam Vault sign-in via Continue with KirraNAS](screenshot-gatekeeper.svg)

*KirraTeam Vault sign-in via Continue with KirraNAS*

KirraTeam Vault (Vaultwarden) is for teams/families sharing logins.
1. Install bundle; open via gate → **Continue with KirraNAS** (identifier looks like `username@kirranas.local` if asked).
2. First time: create your **master password** — SSO proves who you are; the master password encrypts your vault. Never share it.
3. Create an **Organisation** + collections, invite members, assign who sees what. Admins can manage members and recovery.
4. Browser/mobile Bitwarden-compatible apps connect to `https://<nas>:8445`.
- Stuck on login page? See Troubleshooting: login & SSO (cache/redirect).


## Backup


### KirraBackup & Sync

![KirraBackup & Sync — rclone jobs and visual scheduling](screenshot-backup.svg)

*KirraBackup & Sync — rclone jobs and visual scheduling*

Powered by three upstream engines (credited, never forked): **rclone** sync/mount to 70+ clouds, **Duplicati** encrypted deduplicated versioned backup, **UrBackup** PC file+whole-disk image backup.
1. **Unified job:** name, source, destination (pool/share or `remote:path`), engine, encryption (rclone crypt remote), retention days, schedule → Add job, Run, Verify (restore test).
2. **Bundles:** install Duplicati/UrBackup from App Store; open via gate (Continue with KirraNAS front door, then app admin).
3. **Windows agent:** download the PowerShell script — installs rclone, connects to KirraNAS SMB, versioned copy + daily Scheduled Task; optional rclone mount as drive K: (WinFsp).
- **Essential Eight:** regular scheduled backups, versioned/encrypted, offline or immutable copy ransomware cannot reach, test restores (Verify). 3-2-1: 3 copies, 2 media, 1 off-site. Design: docs/KIRRABACKUP.md; standalone product: https://github.com/KirraSyncAU/kirrabackup.


### Connect another NAS / network share

![Connect a network share wizard in KirraBackup & Sync](screenshot-backup.svg)

*Connect a network share wizard in KirraBackup & Sync*

Mount shares from another NAS/server into KirraNAS (they appear under `/mnt` in File Manager, apps and backup jobs).
1. KirraBackup & Sync → **Connect a network share** → SMB / NFS / SFTP / WebDAV.
2. Enter server IP/hostname, username, password → **1️⃣ Test connection** (status shows while testing) → available shares are listed in a window → pick one → **2️⃣ Connect / Mount**. Success shows the `/mnt` path. No shares listed? Check credentials and that SMB is enabled on that server.
3. Mount persists across reboots; credentials are stored root-only.
- Great for migrating from an old NAS: connect it, then sync jobs copy everything to your new pool.


## System


### Network settings

![Network module — interfaces, hostname, static IP/DHCP](screenshot-network.svg)

*Network module — interfaces, hostname, static IP/DHCP*

Open **Network** to see interfaces, IP, MAC, DNS and gateway.
- **Hostname:** set a friendly name (e.g. `kirranas`); KirraNAS updates `/etc/hosts` so SSO addresses stay correct.
- **Static IP:** interface + address like `192.168.1.50/24` + gateway/DNS → Apply. Or **Use DHCP**. Changing IP disconnects this session — reconnect at the new address:8768.
- **After an IP change** KirraNAS repairs itself: on startup and when you open an app it rewrites the old address stored in app sign-in URLs (KirraNVR, KirraPhotos, KirraTeam Vault, catalog SSO apps, native services), recreates those apps, updates SSO redirect registrations and re-issues its certificate for the new IP. No reinstall needed — open the app from Installed Apps and choose **Continue with KirraNAS**. The first open after a change may take a few seconds while the app restarts.
- Recommendation: reserve the NAS address in your router (DHCP reservation) so it never changes — apps and SSO stay stable.


### Services

![Dashboard — system status at a glance](screenshot-dashboard.svg)

*Dashboard — system status at a glance*

Open **Services**, filter by name, and Start/Stop/Restart/Enable/Disable system services (smbd, nfs, docker, kirranas…).
- Enable = starts at boot. Restart after config changes if an app asks.
- Don't stop `kirranas`, `ssh` or networking unless you have console access — you could lock yourself out.
- Service keeps failing? Check Logs for that unit.


### Scheduler (tasks & cron)

![Scheduler — cron tasks and run-now commands](screenshot-scheduler.svg)

*Scheduler — cron tasks and run-now commands*

Open **Scheduler** to automate jobs.
1. Add scheduled task: cron schedule + command. Examples: `0 3 * * *` daily 03:00; `30 2 * * 0` Sundays 02:30; `*/15 * * * *` every 15 minutes.
2. **Run script/command now** tests a command immediately and shows output.
- Backup jobs scheduled in KirraBackup appear here too.
- Commands run as root — double-check paths; test manually first.


### Logs and Audit Log

![Dashboard and Audit Log — who did what](screenshot-dashboard.svg)

*Dashboard and Audit Log — who did what*

- **Logs:** pick a service (optional, e.g. `smbd`), search text, line count → View logs. Start here when something misbehaves.
- **Audit Log:** who logged in and what changed in KirraNAS (users, shares, apps, security). Export for records.
- Sharing logs for support? Remove passwords/tokens first — KirraNAS never prints secrets, but commands you ran might.


### Web Shell

![Web Shell opens from the dock (admin only)](screenshot-desktop.svg)

*Web Shell opens from the dock (admin only)*

Admin-only terminal in the browser (real shell on the NAS).
- Type commands, Enter to run; Ctrl+C interrupts; Restart shell starts fresh. Actions are audit-logged.
- Use for advanced tasks only — the portal covers normal work safely. Destructive commands (`rm`, `mkfs`, `dd`) have no undo.
- Prefer SSH from your computer for long jobs; the shell is for quick fixes.


### Docker Manager & custom apps

![App Store and Docker apps](screenshot-appstore.svg)

*App Store and Docker apps*

- **Docker Manager:** containers/images list, start/stop/restart/remove, and logs in a maximised searchable window.
- **Custom Docker App** (App Store): form (name/image/ports/volumes/env) or paste YAML compose → install. Mount pool folders like `/srv/tank/myapp:/data`.
- SSO-capable apps: KirraNAS creates the login client; finish OIDC in the app's settings with the client details if the bundle doesn't prewire it.
- Container won't start? Docker logs first — usually port clash or missing volume folder.


### Optional upstream panels (not default)

![Installed Apps — optional upstream panels/apps if installed](screenshot-dashboard.svg)

*Installed Apps — optional upstream panels/apps, only if you installed them*

KirraNAS is the primary panel and its own System Tools are built in — no extra panel is needed or installed by default. If you chose an optional upstream panel/app (CasaOS/Webmin via the legacy `--with-panels` installer opt-in, or a bundle), open it via Installed Apps (gate front door first):
- **CasaOS** (optional upstream panel, not default/recommended; HTTPS port 8447 via KirraNAS proxy if installed; CasaOS itself is HTTP 3868, kept as LAN fallback — never port-forward either).
- **Webmin** (optional upstream panel, not default; 10000 if installed): deep system administration.
- **Dockhand** (3000): Docker management with native **Continue with KirraNAS** login.
- **Cosmos Cloud (advanced/optional)** (8444): reverse proxy + own identity provider; use its own login.
These are upstream projects, credited, never forked. KirraNAS remains your main login, panel and storage manager.


### Remote Access (from anywhere)

![Remote Access wizard — Tailscale, Cloudflare, SSL](screenshot-remote-access.svg)

*Remote Access wizard — Tailscale, Cloudflare, SSL*

Settings → 🌐 Remote Access wizard. Safest first:
1. **Tailscale (recommended):** admin installs + connects once; every user then opens the portal via MagicDNS/`100.x` address from anywhere. No open ports.
2. **Cloudflare Tunnel:** your own hostname (e.g. `nas.example.com`), token stored securely, no port forwarding. Add a Cloudflare Access policy.
3. **Real SSL:** Let's Encrypt DNS-01 or bring-your-own certificate — removes browser warnings.
4. **DDNS + port forward:** last resort only, with real SSL + 2FA/passkeys + updates.
Status is readable by all users; changes are admin only. Full guide: docs/REMOTE-ACCESS.md in the repo.


### Settings, updates and about

![Settings — portal port, System Tools, Remote Access, About](screenshot-settings.svg)

*Settings — portal port, System Tools, Remote Access, About*

- **Settings:** portal port (default 8768; changing restarts portal), Remote Access wizard, About/version.
- **Updates:** System Tools checks/applies OS updates; enable automatic security updates. KirraNAS itself updates by re-running the installer or pulling the new release — settings and data stay.
- Before big updates: ensure backup job is current. Reboot/poweroff (typed confirmation) live in System Tools.
- About shows version, GitHub/releases links and KirraSyncAU credit.


### 32-bit NAS-only mode

![NAS-only mode desktop — no Docker/App Store on 32-bit](screenshot-desktop.svg)

*NAS-only mode desktop — no Docker/App Store on 32-bit*

On 32-bit hardware (or `KIRRANAS_NAS_ONLY=1`), KirraNAS runs NAS-only because Docker doesn't support 32-bit:
- **Available:** users, Directory & Domain (Active Directory — Samba AD DC runs natively on 32-bit, no Docker needed), disks/pools, shares, File Manager, network, services, scheduler, logs, shell, KirraBackup, security.
- **Native apps available:** KirraNVR installs directly on the OS (systemd, no Docker) — App Store card shows **Install native (OS)**.
- **Hidden:** Docker bundles and optional upstream panels.
Everything else — including SSO identity for other machines — works the same. Perfect second life for an old PC.

### Docker or Native install?
Apps that can run directly on the OS offer a choice on their App Store card:
- **🐳 Install Docker** — isolated container, easy update/remove (64-bit).
- **🖥️ Install native (OS)** — systemd service on the OS itself; lighter, no Docker, works on 32-bit. All Kirra apps offer native: KirraNVR, KirraPhotos (64-bit full; ⚠️ 32-bit limited viewer + archive), PhotoPrism, KirraCloud, KirraTeam Vault, Jellyfin, AdGuard, Duplicati, UrBackup (PikiStudio is built in). Some upstreams publish no 32-bit build (PhotoPrism/Jellyfin/Vaultwarden/OnlyOffice) — the card/installer says so plainly on 32-bit; KirraNVR/AdGuard/PikiStudio/UrBackup/Nextcloud run natively on 32-bit. Immich/Dockhand/Cosmos are Docker-only (multi-service / manage Docker itself). Data/config is kept if you switch modes.


## Troubleshooting


### Troubleshooting: login problems

![Login page — check username, 2FA code and lockout](screenshot-login.svg)

*Login page — check username, 2FA code and lockout*

- **Password rejected:** Caps Lock? Correct username? 5 failures = 5-min lockout — wait, or admin reset in Users.
- **2FA code rejected:** phone clock must be automatic/time-synced; codes rotate every 30s.
- **Passkey fails:** use the exact HTTPS NAS address you registered on; accept/trust the certificate; try password login, re-register passkey.
- **Certificate warning:** expected with self-signed on LAN — accept once, or install real SSL (Remote Access).
- **Page stuck/old:** hard-refresh (Ctrl+Shift+R). KirraNAS login now clears its own cache; one manual clear may be needed after very old versions.
- **Can't reach portal:** NAS powered? Same network/VPN? Correct IP:8768? Try the IP from the boot banner/console.


### Troubleshooting: app sign-in / SSO

![Gatekeeper — choose Continue with KirraNAS for SSO](screenshot-gatekeeper.svg)

*Gatekeeper — choose Continue with KirraNAS for SSO*

- **App asks its own login:** you chose **Continue with <App> login** at the gate — go back and choose **Continue with KirraNAS** for SSO + NAS folders.
- **Redirect loop / stuck on KirraNAS login:** hard-refresh once; ensure you open apps via the gate/Installed Apps (same NAS address everywhere — don't mix IP and hostname).
- **Vaultwarden master password page:** normal after SSO — SSO = identity, master password = vault encryption.
- **Nextcloud 504/timeout:** NAS busy or app starting — wait a minute, retry; check Docker logs; heavy first-sync/indexing slows small VMs.
- **SSO broke after IP/domain/port change / invalid_client:** open the app from Installed Apps and choose **Continue with KirraNAS** — KirraNAS re-registers the app login and updates its redirect address automatically. If it persists, reinstall the bundle from the App Store (data kept). Keep the NAS address stable (DHCP reservation) where possible.


### Troubleshooting: disks, pools, shares

![Storage — check disks, pools and SMART health](screenshot-storage.svg)

*Storage — check disks, pools and SMART health*

- **Disk missing:** cables/power, Refresh in Disk Manager; check Logs for errors.
- **SMART warning:** back up now, replace disk, rebuild mirror/raidz. Don't ignore reallocated/pending sectors.
- **Pool not mounted:** Storage → mount; if it refuses, check Logs (disk errors) before forcing anything.
- **Share not visible/connect fails:** same network, `\\\\<nas>\<share>` spelling, KirraNAS username/password (SMB password set at user create/reset), service `smbd` running.
- **Permission denied:** ACL/share read-only setting; check Users → View ACL on the folder.
- **Pool full:** File Manager largest folders, empty app trash (Nextcloud), expand pool with larger disks per filesystem rules — backup first.


### Troubleshooting: apps and Docker

![Help guide — searchable troubleshooting topics](screenshot-help.svg)

*Help guide — searchable troubleshooting topics*

- **Red dot / stopped:** click ▶ Start on Desktop; if it stops again, Docker Manager → logs.
- **Install failed:** internet/DNS on NAS, disk space, port already used by another app — logs name the cause.
- **App opens blank/502:** still starting (give it a minute), or wrong scheme — open via Installed Apps/gate, not a typed http/https guess.
- **OnlyOffice document error:** reopen via KirraCloud SSO; ensure NAS address unchanged since install.
- **Update an app:** App Store reinstall/update keeps data volumes; backup first for important apps.


## KirraNVR cameras

KirraNVR finds and records your cameras — no RTSP path hunting, no YAML.

1. Open **KirraNVR** in the dock → **Discover cameras** (ONVIF + mDNS + network scan).
2. Pick a suggestion (brand + confidence), enter camera username/password, **Test**, then **Add this camera**.
3. Recording: **Record to** folder via 📁 Browse (a `kirranvr` folder is added under the folder you pick), per camera always/schedule (tap hours)/motion/off and **Quality** — Original copy (~15–25 GB/day), H.265 compressed (~6–14 GB/day) or Web 720p (~3–7 GB/day). Cameras added in the bundle appear in the module automatically, and saving in the module syncs to the bundle recording engine (that camera restarts at the new quality within a minute). The top **Default keep days** is only for new cameras — each camera's own **Keep days** overrides it; **Apply keep-days to all cameras** sets them all at once. Install/open the KirraNVR bundle for live view + recording engine; **Continue with KirraNAS** SSO. Reinstalling the bundle rebuilds it from GitHub (data/config kept), so bundle updates land without losing cameras.
4. Playback: pick camera + date, click a gold timeline bar or a recording. **▶ Play full day** plays continuously across every segment (gaps skipped, moving playhead + day clock, coverage shown). **⚡ Quick summary** makes a timelapse of the whole recorded day — 60× (~24 min), 300× (~5 min) or 900× (~1½ min) — with progress, then plays it and offers ⬇ Export summary (MP4). Motion-only highlights arrive with AI detection (phase 2).
- Motion/person/vehicle AI: phase 2 (local). Only record cameras you own; camera VLAN with no internet recommended; never port-forward cameras.
