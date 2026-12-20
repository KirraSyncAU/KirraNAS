# KirraNAS design (Rasel, 20 Dec 2026)
NAS OS on Debian (like FygoOS/TrueNAS/Unraid class), web UI, app ecosystem via Docker Compose.
- Core: storage pools (btrfs/ZFS), disks/SMART, shares (SMB/NFS), users/groups/permissions, snapshots, network, updates, monitoring.
- App store (one-click compose installs, do not recreate): Immich, Jellyfin, Nextcloud, OnlyOffice, plus KirraEncode/KirraBackup/KirraWatch built-in.
- Install: Debian base + installer script v1, ISO later. Reverse proxy + SSL (Caddy/Cloudflare Tunnel), SSO later.
- Phases: 1 dashboard+shares+apps on existing Debian VM; 2 storage management; 3 installer/ISO; 4 app store polish.
- MIT/AGPL decision pending, KirraSyncAU org, professional ICT icon no letter.
