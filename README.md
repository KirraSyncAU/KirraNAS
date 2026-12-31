<p align="center">
  <img src="docs/security-banner.svg" alt="KirraNAS OS — one login for everything, Essential Eight aligned" width="880">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Essential%20Eight-aligned-7c5cff" alt="Essential Eight aligned">
  <img src="https://img.shields.io/badge/SSO-OIDC%20%2B%202FA%20%2B%20Passkeys-e8b64c" alt="SSO">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="License MIT">
  <img src="https://img.shields.io/badge/no%20limitations-no%20subscription-blue" alt="No subscription">
</p>

**The security-first, open-source NAS operating system on Debian/Ubuntu —
one login for everything, no limitations, no subscription.**

**▶ Try the live demo** (the real portal layout, sample data only,
nothing to install): https://kirrasyncau.github.io/KirraNAS/demo/

**🪟 KirraNAS Agent for Windows (sample)** — sync this PC to one or
more KirraNAS boxes: multi-NAS tabs, sync schedule per NAS, tray icon,
plain-English Agent Actions log, never deletes on the NAS.
▶ Agent live demo: https://kirrasyncau.github.io/KirraNAS/agent-demo/
Code + EXE/MSI build kit: [windows-agent/](windows-agent/README.md)

KirraNAS is unique because identity and security are built into the NAS
itself, not bolted on per app:

- 🔐 **One KirraNAS login for all integrated apps** — KirraNAS is the
  single sign-on provider (OIDC). Apps installed from the App Store get a
  KirraNAS SSO client automatically; your admin role carries into the app.
  Apps without SSO sit behind the KirraNAS gatekeeper with synced logins.
- 🛡️ **Essential Eight aligned** — TOTP 2FA + passkeys, login lockout,
  session expiry, automatic security updates, audit logging, SMB
  signing/encryption, encrypted ZFS pools.
- 🔑 **KirraVault + KirraTeam Vault** — built-in KeePass personal vault and
  team password manager with organizations and admin recovery.
- 🗄️ **Full storage management** — guided pool wizard (btrfs/ZFS/ext4/xfs/ntfs/exfat,
  Mirror/RAIDZ1/RAIDZ2/RAID10), Disk Manager (partitions, SMART tests,
  format, wipe), Filesystem Manager for every filesystem (label, read-only
  check, TRIM, grow, defrag), RAID/LVM/LUKS discovery, shares
  and ACLs, host-user sync (portal = OS = SMB users).
- ☁️📘📷 **KirraCloud, KirraOffice and KirraPhotos installed by default** —
  the App Store Default section shows only Kirra apps. KirraCloud
  (Nextcloud files + KirraOffice/OnlyOffice editing, SSO, PDF viewer,
  external storage and home folders) and KirraPhotos install by default
  on 64-bit systems, once, in the background with progress; KirraOffice
  comes inside KirraCloud (one shared document server). KirraPlay Suite,
  KirraNVR, PikiStudio, KirraEncode, KirraBackup and KirraWatch stay in
  the Default section, installed only if you choose them (KirraPlay
  Suite fixes ship in upcoming releases). Every other app is a normal
  App Store app, installed only if you choose it.
  Normal users never hit setup pain: bundles self-configure and
  health-check before reporting ready.
- 🔄 **KirraBackup & Sync (rclone + Duplicati + UrBackup, [design](docs/KIRRABACKUP.md), [KirraBackup repo](https://github.com/KirraSyncAU/kirrabackup))** — rclone GUI for local, NAS and 70+ cloud
- 🏢 **Directory & Domain (Active Directory, [guide](docs/DIRECTORY.md))** — KirraNAS as Samba AD DC (DNS/Kerberos/LDAP/GPO), managed in the web portal: provision wizard, domain users/groups/OUs/computers, password policy, DNS records, Windows/Linux join instructions. RSAT compatible.
- 📹 **KirraNVR (cameras, [KirraNVR repo](https://github.com/KirraSyncAU/KirraNVR))** — auto-discover ONVIF/RTSP cameras (ONVIF + mDNS + network scan), one-click add with brand/model/stream suggestions, live view grid, recording to pool/share with schedule + retention, Continue with KirraNAS SSO. Motion/person/vehicle AI roadmap (local, phase 2).
  storages, with a step-by-step share connect wizard.
- 🛍️ **App Store + custom Docker** (form/YAML), Docker manager, Web Shell,
  dashboard widget wizard, themes, PWA mobile install.
- 🌐 **KirraNAS is the primary panel** — its own System Tools are built in,
  one login, no extra panel needed. Optional upstream panels/apps are
  available only if you choose them: CasaOS and Webmin are a legacy
  installer opt-in (`--with-panels`, not installed by default, not
  recommended), and Dockhand and Cosmos (advanced/optional) are bundles.
  If CasaOS is installed, it only serves HTTP, so KirraNAS fronts it with
  an HTTPS reverse proxy on port 8447 using the KirraNAS certificate —
  the gate opens `https://<nas>:8447`, with plain HTTP 3868 kept as LAN
  fallback (never port-forward either). All credited upstream. We prewire
  great apps; we never fork or rebrand them.

**Install — five ways, illustrated guide: [docs/INSTALL.md](docs/INSTALL.md)**
(graphical ISO installer · boot-menu install · existing Debian/Ubuntu/Mint ·
**Proxmox LXC — [docs/LXC.md](docs/LXC.md)** · **Docker — [docs/DOCKER.md](docs/DOCKER.md)** ·
**Windows Hyper-V / WSL — [docs/WINDOWS-HYPERV-WSL.md](docs/WINDOWS-HYPERV-WSL.md)**
(Hyper-V VM recommended on Windows; WSL trial only, never storage pools))

- **A. Graphical installer in the live portal (recommended):** boot the
  KirraNAS ISO (Live), open the portal address from the console banner,
  sign in with the temporary live account, click the gold
  **💾 Install KirraNAS to disk** banner, and follow the 5-step wizard —
  choose disk (model/serial + visual layout bar) → guided/manual
  partitioning with layout preview → hostname & admin → summary + typed
  `ERASE /dev/<disk>` → progress bar, then remove USB and reboot.
- **B. Direct install from the boot menu:** choose
  **Install KirraNAS to disk (erases chosen disk only)** at boot and
  answer the console prompts (disk → `ERASE /dev/<disk>` → hostname →
  admin). Same installer, same safety checks; only the disk you choose
  and confirm is erased, pool/data disks are never touched.
- **C. Existing Debian/Ubuntu/Mint:** one command —

```bash
curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash
```

![Way C shell output: installer progress, Portal answering, KirraNAS installed](docs/install-wayc-shell.svg)

*Way C shell output (illustration, sample address): stages print
`==> …`, then `Portal answering`, ending `KirraNAS installed.` with
your dashboard address.*

- **D. Proxmox LXC:** on your Proxmox host, as root, one script creates
  a Debian LXC, installs KirraNAS inside it and sets up your `netadmin`
  account (one-time temporary password, forced reset at first login).
  Answer the prompts (Enter = default: CTID, hostname, storage, disk,
  cores, RAM, bridge, DHCP/static IP, privileged/unprivileged); at the
  end it prints the LXC IP and portal URL. Safe to re-run — if the CTID
  already exists it stops and deletes nothing.

```bash
curl -fsSL -o /root/kirranas-lxc-create.sh \
  https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/scripts/kirranas-lxc-create.sh
bash /root/kirranas-lxc-create.sh
```

  Full Proxmox LXC guide — privileged vs unprivileged, networking and
  speaker/TV discovery, optional support account: **[docs/LXC.md](docs/LXC.md)**.

- **E. Docker (try the portal anywhere):** on any machine with Docker —

```bash
git clone https://github.com/KirraSyncAU/KirraNAS.git
cd KirraNAS
cp config.example.json config.json
docker compose up -d --build
```

  Then open `https://<host>:8768`, accept the self-signed certificate
  once, and create your admin on the first-run setup page. Docker mode
  is for trying/evaluating the portal; for a real NAS (disks, pools,
  Samba shares, App Store installs) use Way A–D. Full Docker guide —
  volumes, updating, limits: **[docs/DOCKER.md](docs/DOCKER.md)**.

Then open `https://<your-nas>:8768` and sign in with your admin/Linux
account. 32-bit machines install NAS-only mode (no Docker) with
Directory/AD and native apps where supported.

![Live portal on a real 32-bit NAS: LIVE MODE banner with Install KirraNAS to disk button](docs/install-real-live.svg)

*Live-mode install banner (illustration, sample data). Every graphical
step and the boot-menu/console path are pictured in
[docs/INSTALL.md](docs/INSTALL.md).*


<!-- kirra-e8-security -->
## 🛡 Security first — Essential Eight aligned

![Security first](https://img.shields.io/badge/Security-first-6d28d9) ![Essential Eight aligned](https://img.shields.io/badge/Essential%20Eight-aligned-0f766e) ![Password recovery](https://img.shields.io/badge/Password-recovery%20added-16a34a) ![No backdoor](https://img.shields.io/badge/No-backdoor%20%2F%20no%20default%20password-b91c1c)

**KirraNAS is built security-first, following the Australian Cyber Security Centre (ACSC) Essential Eight.** Security is not an add-on: it is part of the KirraSyncAU Build SOP applied to every project — secure sign-in, least-privilege access, patching, backups, audit logging, and plain-English guidance for normal users. *(Essential Eight aligned/followed — this is a design and build standard, not a formal ACSC certification.)*

- **Secure sign-in by default** — password show/hide (👁) on every password field, live password-strength meter, confirm-password on setup/reset, and an Essential Eight recommendation card on the login and setup screens.
- **Password recovery added** — one-use recovery codes shown once at setup in an in-app modal (copy / download / print, with a “saved securely” tick before you continue), TOTP two-factor authentication with backup codes, KirraNAS SSO admin reset where connected, and local console/SSH or timed one-use USB/share reset-file recovery for the owner. **No backdoor and no default/master password.**
- **Account protection** — failed-login lockout, sessions cleared on reset, and every recovery attempt audit-logged in the Log Viewer / Agent Actions journal.
- **Essential Eight in practice** — application control and patching guidance, restricted admin privileges, multi-factor authentication, regular backups with restore testing, and hardening defaults are built into setup, Pre-Install/Post-Install and Help guidance across KirraSyncAU apps.

![KirraNAS secure sign-in — password eye, strength meter, Essential Eight card and password recovery](docs/screenshots/login-essential-eight.svg)

📖 Full guide: [docs/ACCOUNT-RECOVERY.md](docs/ACCOUNT-RECOVERY.md) — recovery codes, 2FA, SSO/console reset, and what to do if you are locked out.
<!-- /kirra-e8-security -->

## Web desktop

Web desktop: dock, live widgets, draggable/resizable windows with embedded apps (Immich, Nextcloud, OnlyOffice, Jellyfin and other installed apps), bottom taskbar with open-window tabs and a 🧹 Clear all open tabs button (closes windows only, never running jobs), rich App Store cards.


## Remote Access wizard
Settings → Remote Access guides normal users step by step: **Tailscale** (recommended — private, no open ports, MagicDNS), **Cloudflare Tunnel** (your hostname, no port forwarding, token stored mode-600), **real SSL** (Let's Encrypt DNS-01 guidance or bring-your-own certificate, validated before install), and DDNS/port-forwarding warnings as last resort. Domain/IP/port changes refresh `/etc/hosts` and show the new SSO issuer to update in apps. Status is readable by all signed-in users; changes are admin only. Full user guide: [docs/REMOTE-ACCESS.md](docs/REMOTE-ACCESS.md).
## Help / How-to guide

In-portal **❓ Help** (dock) covers everything step by step for normal users — getting started, users, pools, partitions, shares/ACLs, File Manager, apps/gatekeeper SSO, KirraCloud/Photos/Vault/Team Vault, backup, network, services, scheduler, logs, shell, Docker, System Tools, Remote Access, security, updates and troubleshooting — searchable, with ❓ links inside each module. Mirror: [docs/HELP.md](docs/HELP.md).


## Screenshots

All screenshots use demo/sample data.

![KirraNAS web desktop — live widgets and Installed Apps with status dots](docs/screenshot-desktop.svg)

*Web desktop: live CPU/memory/storage/network widgets, Installed Apps with real status dots — one KirraNAS login opens every integrated app.*

![KirraNAS login](docs/screenshot-login.svg)

*One login for everything: host/PAM users, TOTP 2FA, passkeys, lockout — Essential Eight aligned.*

The Users list badges every account by source — **Host-PAM** (host
Linux/PAM account) vs **App-only** (KirraNAS portal-only login) —
with per-source counts and a Show-source filter. Both are managed
in KirraNAS: these accounts are the KirraNAS SSO source, so Kirra
apps label them **KirraNAS SSO** and never edit them locally.

![Storage wizard and Disk Manager](docs/screenshot-storage.svg)

*Guided storage: drag disks into a pool, btrfs/ZFS/RAID with compression, Disk + Filesystem Manager with SMART, partitions, label/check/TRIM/grow for every filesystem. Full audit: docs/STORAGE.md.*

![File Manager](docs/screenshot-files.svg)

*File Manager: drag-and-drop upload, viewer/editor for documents, images, PDF and media, Thumbnails/List views, compress to ZIP/TAR.GZ and safe extract.*

![App Store with single sign-on](docs/screenshot-appstore.svg)

*App Store: Default section with only Kirra apps — KirraCloud, KirraOffice, KirraPhotos and KirraBackup & Sync installed by default (KirraBackup also in the left menu — backup is a core NAS function); KirraPlay Suite, KirraNVR (no left-menu entry), KirraTeam Vault, PikiStudio in the Default section, installed only if chosen — then Other apps (normal upstream apps like Immich, Jellyfin alternative, Dockhand). SSO prewired, admin role carried through, no per-app passwords.*

![KirraBackup and Sync](docs/screenshot-backup.svg)

*KirraBackup & Sync: rclone GUI with visual scheduling, cloud remotes and network-share connect wizard.*

![KirraBackup unified jobs and Essential Eight checklist](docs/screenshot-kirrabackup-essential-eight.svg)

*Unified backup jobs (rclone + Duplicati + UrBackup), Essential Eight checklist and Windows agent. Test guide: [kirrabackup TESTING.md](https://github.com/KirraSyncAU/kirrabackup/blob/main/TESTING.md).*

![KirraVault](docs/screenshot-vault.svg)

*KirraVault: per-user KeePass vault behind your KirraNAS login; KirraTeam Vault (Vaultwarden) for teams with SSO.*

![Settings and About](docs/screenshot-settings.svg)

*Settings/About: portal port, own System Tools, version and Essential Eight security positioning.*

![Dashboard Installed Apps](docs/screenshot-dashboard.svg)

*Installed Apps at a glance: green = running, red = stopped with one-click Start.*

**We do not recreate great apps.** Immich, Jellyfin, Nextcloud and OnlyOffice
are installed and managed via Docker Compose. KirraEncode, KirraBackup and
KirraWatch are first-party apps in the store.

## Security — Essential Eight aligned

KirraNAS is built security-first, aligned to the Australian Cyber Security
Centre **Essential Eight**: MFA everywhere (TOTP 2FA + passkeys at the
KirraNAS front door, inherited by every SSO app), least-privilege host
users and ACLs, automatic security updates, application control via the
curated App Store, audit logging, encrypted pools (ZFS AES-256-GCM),
SMB signing/encryption, login lockout and session expiry. One KirraNAS
login — protected by 2FA/passkey — signs you into integrated apps, with
your admin role carried through. No system is "hack proof"; KirraNAS
makes the secure path the easy path.

## Features (v1)

- Overview: CPU load, memory, uptime, storage volumes, Docker status
- Storage: configured volumes with used/free bars
- Shares: SMB/NFS share records; adding one generates the `smb.conf` /
  `/etc/exports` snippet for the admin to apply (nothing changes silently)
- Users: user records with roles; system account creation stays with admin
- App store: **35 apps in 11 categories** (`catalog.json`) — photos
  (Immich, PhotoPrism), media (Jellyfin, Plex, Emby), files/documents
  (Nextcloud, OnlyOffice, Paperless-ngx), network/security (AdGuard,
  Pi-hole, Vaultwarden, Tailscale, Wazuh), downloads (*arr, qBittorrent),
  monitoring, databases, AI (Ollama, Open WebUI, AnythingLLM) and the
  Kirra built-ins — with search and category filter. Install writes
  `apps/<name>/docker-compose.yml` from the catalog entry and runs
  `docker compose up -d` when Docker is available; Start/Stop too
- Demo mode with sample data; JSON APIs `/api/overview`, `/api/apps`

## Quick install (Debian/Ubuntu)

One command — installs Python, downloads KirraNAS to
`/opt/kirranas`, creates a systemd service and starts it:

```bash
curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash
```

Then open `https://<host>:8768/` on your LAN (self-signed certificate — accept it once; HTTPS enables single sign-on).

Docker is installed by default so the app store works immediately;
add `--no-docker` to skip it.

Options: `--with-docker` / `--no-docker`, `--branch NAME`, `--dry-run`
(print actions, change nothing), `--uninstall` (add `--purge` to also
delete `/opt/kirranas`). Re-running the installer updates in place and
preserves `config.json` and state.

Manual install:

```bash
git clone https://github.com/KirraSyncAU/KirraNAS.git
cd kirranas
cp config.example.json config.json   # edit as needed
python3 app.py                       # http://localhost:8768/
```

> LAN only: no login in v1 — never port-forward port 8768.

## Quick start

```bash
python3 app.py --demo        # try it with sample data, port 8768
cp config.example.json config.json   # edit volumes/shares/users
python3 app.py
```

On Debian: `sudo ./install.sh` installs to `/opt/kirranas` with a systemd
service. Docker: see **[docs/DOCKER.md](docs/DOCKER.md)** (`docker compose up -d --build`).

## How apps are installed

**Docker is the default** for third-party apps (Immich, Jellyfin, Nextcloud,
…): one compose file per app under `apps/<name>/`, easy to update, remove and
back up, and the app vendor's supported route. **LXC is an advanced option**
for users who prefer system containers (e.g. on Proxmox) — same catalog entry,
manual setup. **KirraEncode, KirraBackup and KirraWatch are built in** as
first-party apps. Zero-config bundles (e.g. Nextcloud + OnlyOffice pre-wired)
build on the Docker route.

## Architecture

Python standard library only — no dependencies. State in `state.json`,
configuration in `config.json`, app compose files under `apps/`. If the
dashboard stops, your shares and Docker apps keep running.

## ISO

Bootable USB ISO: [docs/ISO.md](docs/ISO.md) (`build-iso.sh`, Debian
live-build, amd64 + i386 NAS-only). **KirraWatch v0.5.0 is bundled in
the ISO as an optional App Store app** — it is not installed by
default; install it from its card when you choose (portal 8767, syslog
5514, NetFlow/IPFIX 2055, sFlow 6343, SNMP traps 1162). Check the
GitHub Release notes for what a published ISO contains, as main-branch
fixes may be ahead of the published ISO until the next verified
rebuild. The curl installer above on Debian/Ubuntu remains supported.

## Roadmap

1. Dashboard + shares + app store on an existing Debian VM (this release)
2. Storage management: pools (btrfs/ZFS), disks/SMART, snapshots
3. Installer ISO, reverse proxy + SSL, single sign-on
4. App store polish: updates, backups of app data, health checks

## Security

LAN-only in v1: there is no login yet. Do not port-forward port 8768.
Add login and SSL before any exposure beyond your home network.

## Licence

MIT © Rasel Mahmud. Part of the Kirra family by Kirra Sync AU.

## v2 full-featured
Admin login with first-run setup (no default password), real Samba share management, zero-config bundles (Nextcloud+OnlyOffice prewired, Immich, AdGuard), settings and audit log. App installs run via Docker; on Proxmox use a privileged LXC with nesting+keyctl.

## v4: logos, profile, graphs, more distros
App Store cards show official app logos (Simple Icons CDN, initial-letter
fallback offline), richer descriptions and official website links.
Click your name in the top bar for **My Profile**: display name, email,
theme accent and password change. Dashboard widgets include CPU/memory
and network history graphs (server-side ring buffer, ~15 min) and a
storage donut.

### Distro support matrix
| Distro | Installer | Notes |
|---|---|---|
| Debian 12+ | ✅ first-class | ISO is Debian-based |
| Ubuntu 22.04+ | ✅ first-class | apt |
| Linux Mint 21+ | ✅ first-class | apt (Ubuntu base) |
| Fedora / RHEL / Rocky / Alma | ⚠️ best-effort | dnf; Docker via get.docker.com |
| Arch / Manjaro | ⚠️ best-effort | pacman (`python` package) |
| openSUSE | ⚠️ best-effort | zypper |
| Other | manual | needs only Python 3.10+: `python3 app.py` |

The curl installer auto-detects the distro from `/etc/os-release`.
Full experience (ISO, disk setup RAID/ZFS/btrfs, Samba, Docker apps)
is Debian; on Mint/Ubuntu the script install gives the same dashboard.


## 🔐 Single sign-on with KirraNAS

**One login for everything.** KirraNAS is an OpenID Connect provider:
your KirraNAS/OS account signs you into the built-in apps — KirraCloud
(Nextcloud + OnlyOffice) today, with the same SSO wiring for other
OIDC-capable bundles. No separate passwords per app, no subscription
identity service. Verified SSO bundles: KirraCloud (Nextcloud),
KirraTeam Vault (Vaultwarden), KirraPhotos (PhotoPrism), Jellyfin
(SSO-Auth plugin auto-installed + "Sign in with KirraNAS" button) and
Dockhand (KirraNAS provider seeded + authentication enabled by default).
Optional upstream panels that cannot consume external OIDC (CasaOS, Cosmos)
keep their own login: KirraNAS mirrors the initial admin on uninitialised
CasaOS, but ongoing user/password sync into an already-initialised
CasaOS/Cosmos needs that panel's admin session, so it is a documented
limitation, not silently claimed. We do not fork upstream apps to force
SSO; a stale fork would be worse security than an honest limitation.

**KirraNAS gatekeeper page.** Every installed app opens through a KirraNAS
landing page (`/gate/<app>`) with two choices, so users always have the
flexibility to pick:

- **Continue with KirraNAS** — OIDC SSO as the NAS user. KirraNAS manages
  the account, and the user's NAS home folder, pools and shares are visible
  in the app where it supports them. For apps without OIDC, this verifies
  the KirraNAS session first (front door), then opens the app's own login.
- **Continue with <App> login** — the app's original login. App-only
  account, no NAS user management, and NAS mounts are **not visible** to
  those users.

Per-installed-app access: admins set Allow/Deny/Default per KirraNAS
user (App Store card → 🔐 Access). No list = everyone allowed
(default); Allow entries make it allow-only (admins always allowed);
denied users get a plain message at the gate/OIDC authorize and are
never provisioned in the app. The app's own login/setup-wizard
account stays separate, managed inside the app.

Catalog apps with zero-config KirraNAS login at install: Grafana, Gitea,
Paperless-ngx and Open WebUI (OIDC settings injected / auth source
registered automatically, KirraNAS CA trusted), plus PhotoPrism and
Vaultwarden. Dockhand keeps its native "Continue with KirraNAS" button.

## KirraCloud, KirraOffice and third-party apps

KirraCloud is a KirraNAS bundle (Nextcloud + KirraOffice/OnlyOffice) that installs and auto-configures the
upstream open-source **Nextcloud** and **ONLYOFFICE** applications. KirraNAS
does not copy, fork or rebrand their code; the apps keep their own names,
licences (Nextcloud and ONLYOFFICE Document Server are AGPL-licensed) and
trademarks, which belong to their respective owners. The same applies to
every app in the store (Immich, Jellyfin, Webmin, CasaOS and others):
KirraNAS installs and manages them, credit and ownership stay upstream.

KirraCloud login: use KirraNAS SSO with your KirraNAS/OS account. The
fallback Nextcloud `admin` password is generated at install and stored on
the server in `/opt/kirranas/config.json` (`nextcloud.admin_password`,
root-only), or reset it with
`docker exec -u www-data nextcloud-onlyoffice-nextcloud-1 php occ user:resetpassword admin`.

KirraPhotos (PhotoPrism bundle) default login: `admin` / `kirraphotos` —
change it after first login in Settings → Account.

KirraPhotos mounts pools (`/srv` as originals), `/mnt` and user home
folders (`/home`, indexed as `home/<username>` — put photos in
`~/Photos`). OIDC maps each KirraNAS username to its own PhotoPrism
account, but PhotoPrism has one shared library: indexed home photos are
visible to other KirraPhotos users, so keep private photos out of
`~/Photos` or restrict accounts. Jellyfin asks you to
create its admin in the first-run wizard.

## About KirraSyncAU

KirraSyncAU builds open, secure, subscription-free software. KirraNAS OS is a KirraSyncAU product, conceived and led by Rasel Mahmud (Founder — concept, vision, project direction) and developed by the KirraSyncAU engineering team (Ashi and Arizrah, AI development assistants).

## Copyright

Copyright and takedown notices: see [COPYRIGHT.md](COPYRIGHT.md) — contact **KirraSyncAU@gmail.com**.
