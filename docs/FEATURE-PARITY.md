# KirraNAS feature checklist

## Done
- [x] Web desktop, windows, dock, taskbar, widgets/graphs
- [x] Host PAM login + portal admin, OIDC SSO provider
- [x] Storage wizard drag/drop, pools btrfs/ZFS/ext4/xfs/ntfs/exfat, Mirror/RAIDZ1/RAIDZ2/RAID10, progress
- [x] Disk Manager: partition table/partitions, format all filesystems, wipe, SMART attributes/tests/schedule, destroy pool, scrub/balance, rescan, spin-down
- [x] Filesystem Manager: every filesystem listed with capacity/inodes/warnings; label, read-only offline check, TRIM, grow-only resize, defrag; RAID/LVM/LUKS/swap discovery + format protection; storage admin-only (docs/STORAGE.md audit)
- [x] Shares SMB/NFS create
- [x] File Manager browse/upload/download/mkdir/rename/delete
- [x] App Store 35 apps, bundles Nextcloud+OnlyOffice/Immich/AdGuard, custom Docker, installed apps, open tab/window
- [x] Users host pickup, create/edit/delete/lock, ACLs
- [x] Web shell, audit log
- [x] KirraNAS own System Tools (primary panel); CasaOS/Webmin optional upstream legacy opt-in only (`--with-panels`, not default/recommended); Cosmos advanced/optional bundle
- [x] curl installer, ISO scaffold, boot banner

## Building now (no prompting needed)
- [ ] Network: interfaces, IP/DHCP/static, DNS, hostname, routes
- [ ] Services: systemd list/start/stop/restart/enable, logs per service
- [ ] Tasks: cron jobs CRUD, scripts runner, scheduled tasks
- [ ] Log Management: journal viewer, search, download
- [ ] Docker Manager: containers/images/volumes/networks, start/stop/logs, compose stacks
- [ ] System: updates (apt), packages, reboot/shutdown, time/NTP, firewall (ufw)
- [ ] Shares edit/delete, share permissions, NFS exports view
- [ ] Remote mounts: SMB/NFS/cloud (rclone) mount manager
- [ ] Backup: rsync jobs to pool/remote, snapshots btrfs/ZFS schedule
- [ ] Monitoring: SMART alerts, disk usage per pool/share, session monitoring (who/logins)
- [ ] Reporting/SNMP/Syslog settings
- [ ] CLI: kirranas command
- [ ] Desktop sync clients guidance (Nextcloud/Syncthing bundle)
- [ ] Directory & Domain (Samba AD DC) — later phase
- [ ] ISO build + test, README open-source promise, CI

## Disk management (KirraNAS own design, clean-room)
Adopted: ZFS Manager in Storage — pool health/errors/capacity/frag/last scrub, scrub scheduling (weekly/monthly), dataset create + properties (compression/quota/recordsize/atime), snapshot create/clone/rollback/destroy (typed confirmation), snapshot scheduling with keep-count retention. Own design; upstream ZFS tools credited, no third-party code or branding copied.
Roadmap: replication send/receive (local + SSH remote), snapshot diff, vdev add/attach/replace wizard, ARC/IO stats, pool import/export, encryption key management, fleet view. Full storage matrix + deferred reasons: docs/STORAGE.md.
