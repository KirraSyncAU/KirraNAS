# KirraNAS design (Rasel, 20 Dec 2026)
KirraNAS OS on Debian/Ubuntu: web desktop, storage, shares, users, shell and Docker app ecosystem — open source, no limitations, no subscription.
- Core: storage pools (btrfs/ZFS), disks/SMART, shares (SMB/NFS), users/groups/permissions, snapshots, network, updates, monitoring.
- App store (one-click compose installs, do not recreate): Immich, Jellyfin, Nextcloud, OnlyOffice, plus KirraEncode/KirraBackup/KirraWatch built-in.
- Install: Debian base + installer script v1, ISO later. Reverse proxy + SSL (Caddy/Cloudflare Tunnel), SSO later.
- Phases: 1 dashboard+shares+apps on existing Debian VM; 2 storage management; 3 installer/ISO; 4 app store polish.
- MIT/AGPL decision pending, KirraSyncAU org, professional ICT icon no letter.
- Zero-config principle (Rasel 20 Dec): apps work once installed, no manual wiring.
- Bundles: Nextcloud+OnlyOffice pre-configured (connector, JWT, trusted domains), PDF reader/editor included; Photos bundle Immich; Media bundle Jellyfin; Adblocker (AdGuard Home/Pi-hole) easy setup with DNS guidance.
- Easy setup wizard: storage, users, apps, SSL/domain, backup target — recommended defaults, advanced options optional.
