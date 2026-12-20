# KirraNAS

![KirraNAS icon](assets/icon.webp)

A NAS operating layer on Debian — dashboard, storage, shares, users and a
one-click app store, in the class of FygoOS / TrueNAS / Unraid but simple and
open source.

## Screenshot

![KirraNAS dashboard (demo data)](docs/screenshot-dashboard.png)

**We do not recreate great apps.** Immich, Jellyfin, Nextcloud and OnlyOffice
are installed and managed via Docker Compose. KirraEncode, KirraBackup and
KirraWatch are first-party apps in the store.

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
