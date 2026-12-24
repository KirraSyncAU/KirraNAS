# KirraNAS feature checklist

## Done
- [x] Web desktop, windows, dock, taskbar, widgets/graphs
- [x] Host PAM login + portal admin, OIDC SSO provider
- [x] Storage wizard drag/drop, pools btrfs/ZFS/ext4, RAID, progress
- [x] Disk Manager: partitions, format, wipe, SMART, destroy pool, scrub/balance
- [x] Shares SMB/NFS create
- [x] File Manager browse/upload/download/mkdir/rename/delete
- [x] App Store 35 apps, bundles Nextcloud+OnlyOffice/Immich/AdGuard, custom Docker, installed apps, open tab/window
- [x] Users host pickup, create/edit/delete/lock, ACLs
- [x] Web shell, audit log
- [x] CasaOS (default/recommended) + Webmin default alternative panels; Cosmos advanced/optional bundle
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
