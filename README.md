# KirraNAS

![KirraNAS icon](assets/icon.webp)

**KirraNAS OS** — a NAS operating layer on Debian/Ubuntu: dashboard, storage,
shares, users, shell and a one-click app store in one place.

**Open source, no limitations, no subscription.** KirraNAS gives you a
different experience: the pieces home-server users usually find missing —
full disk management, host-user sync, ACLs, SSO, Webmin/CasaOS alternatives
beside it — are built in, free, for everyone.

## Web desktop

Web desktop: dock, live widgets, draggable/resizable windows with embedded apps (Immich, Nextcloud, OnlyOffice, Jellyfin, Webmin, CasaOS, Cosmos links), taskbar, rich App Store cards.

## Screenshot

![KirraNAS dashboard (demo data)](docs/screenshot-desktop.png)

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
service. Docker: `docker compose up -d`.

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

## ISO (planned)

Bootable USB ISO plan and build scaffold: [docs/ISO.md](docs/ISO.md)
(`build-iso.sh`, Debian live-build). Until the first ISO release, use
the curl installer above on Debian/Ubuntu.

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
your KirraNAS/OS account signs you into the built-in apps — KirraOffice
(Nextcloud + OnlyOffice) today, with the same SSO wiring for other
OIDC-capable bundles. No separate passwords per app, no subscription
identity service. Alternative panels that cannot do OIDC (CasaOS) keep
their own login, and KirraNAS says so plainly.

## KirraOffice and third-party apps

KirraOffice is a KirraNAS bundle that installs and auto-configures the
upstream open-source **Nextcloud** and **ONLYOFFICE** applications. KirraNAS
does not copy, fork or rebrand their code; the apps keep their own names,
licences (Nextcloud and ONLYOFFICE Document Server are AGPL-licensed) and
trademarks, which belong to their respective owners. The same applies to
every app in the store (Immich, Jellyfin, Webmin, CasaOS and others):
KirraNAS installs and manages them, credit and ownership stay upstream.

KirraOffice login: use KirraNAS SSO with your KirraNAS/OS account. The
fallback Nextcloud `admin` password is generated at install and stored on
the server in `/opt/kirranas/config.json` (`nextcloud.admin_password`,
root-only), or reset it with
`docker exec -u www-data nextcloud-onlyoffice-nextcloud-1 php occ user:resetpassword admin`.

KirraPhotos (PhotoPrism bundle) default login: `admin` / `kirraphotos` —
change it after first login in Settings → Account. Jellyfin asks you to
create its admin in the first-run wizard.
