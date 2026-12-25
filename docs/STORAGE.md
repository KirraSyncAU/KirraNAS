# KirraNAS storage & disk management — parity audit

Concept, idea, product vision, founder and project management: **Rasel Mahmud**.
Developers: Ashi and Arizrah (AI assistants on Rasel's team).
Contact: KirraSyncAU@gmail.com

Audit date: 25 December 2026. This is the checklist Rasel asked for:
*all features required to manage storage/disk for all filesystems* —
what KirraNAS includes, what is deferred and why, and what is
deliberately out of scope for a portal button. Reference NAS products
were used as a feature checklist only; no competitor branding or code.

## Safety rules (apply to every action below)

1. Storage changes are **admin only** (backend-enforced, not just hidden UI).
2. Destructive actions (format, wipe, partition delete/table, pool/dataset
   destroy, RAID-profile convert, grow) need **typed confirmation**.
3. The **system disk/mounts**, **mounted** targets and **pool/array/LVM/LUKS
   members** are refused for destructive actions, with the reason shown.
4. **Check is read-only and offline** (unmount first). **Resize is grow-only.**
   Repair, shrink, secure-erase/sanitize and destructive bad-block tests are
   not portal buttons (see Deferred).
5. Commands run as argv lists (never a shell), every field is allowlisted,
   and every action is audit-logged.
6. Mounts persist in `/etc/fstab` **by UUID** with `nofail`, so a missing
   USB disk never blocks boot.

## Included — disks & partitions

- [x] Disk discovery: brand/model/serial/firmware/interface/transport,
      HDD vs SSD, removable, read-only, WWN, TRIM support, in-use reason
      (system/mounted/pool/LVM/LUKS/RAID member, whole device tree)
- [x] Rescan disks (SCSI + NVMe + partprobe) for newly attached disks
- [x] Visual partition layout bar + unallocated space, per-partition
      size/filesystem/label/UUID/mount/used-free
- [x] Partition table create (GPT recommended / MBR legacy), typed confirm
- [x] Partition create (size or all remaining, optional name), delete
      (typed confirm)
- [x] Format partition/disk: ext4, ext3, ext2, btrfs, xfs, ntfs, exfat,
      vfat, f2fs, swap — with per-filesystem label rules
- [x] Wipe whole disk (typed confirm, system/mounted refused)
- [x] Mount/unmount with read-only option, fstab-by-UUID persistence;
      swap on/off with fstab persistence
- [x] Spin down idle unmounted disk (hdparm standby)

## Included — health & monitoring

- [x] SMART health/temperature/power-on hours on every disk card
- [x] SMART attributes table, NVMe wear % / media errors / unsafe shutdowns
- [x] SMART short/long self-test start, last-test result, weekly-short /
      monthly-long schedule
- [x] Warnings: filesystem 80%/90% full, inode exhaustion, SMART FAILED,
      hot disk (≥55 °C) — shown at the top of Storage
- [x] Capacity used/free bars + donut per pool; inode % per filesystem

## Included — pools & RAID levels

- [x] Guided pool wizard (drag/tap disks, in-use disks blocked, progress
      bar + task bar, typed pool-name confirm)
- [x] btrfs pools: Single, RAID1 mirror, RAID5, RAID6, RAID10
- [x] ZFS pools: Single, Mirror, RAIDZ1, RAIDZ2, RAID10 (striped mirror
      pairs — even disk count enforced), optional AES-256-GCM encryption,
      compression lz4 + atime off by default
- [x] Single-disk pools: ext4, xfs, ntfs, exfat (RAID refused honestly
      instead of silently using one disk)
- [x] Pool import/export for existing ZFS/Btrfs pools (typed confirm,
      never formats, force only with typed FORCE)
- [x] Pool mount/unmount, destroy (typed confirm, disks wiped),
      discovered pools under `/srv` and `/mnt` for btrfs/ZFS/ext4/xfs/
      ntfs/exfat/vfat/f2fs, fstab persistence, mountpoint choice
- [x] Pool maintenance per filesystem: scrub/balance (btrfs), scrub/status
      (ZFS), status/TRIM (ext4/xfs/ntfs/exfat), honest "no online scrub"
      guidance for filesystems without one

## Included — ZFS Manager

- [x] Pool health/capacity/fragmentation/scan/errors, scrub now +
      weekly/monthly schedule, autotrim + autoexpand, clear error counts
      (typed confirm)
- [x] Datasets: create, rename, destroy (typed confirm), properties —
      compression, quota/refquota, reservation/refreservation, recordsize,
      atime, readonly, sync, copies, checksum, dedup
- [x] Zvols: create block devices with size
- [x] Snapshots: create, clone, rollback, destroy (typed confirm),
      hourly/daily/weekly schedule with keep-count retention

## Included — Btrfs Manager

- [x] Pool usage/scrub/balance state, device list, compression, quota,
      dedup/compression-ratio report (compsize when installed)
- [x] Subvolumes: create, delete (typed confirm), readonly toggle
- [x] Snapshots: create (readonly, `.kirra-snapshots`), schedule with
      retention, rollback (previous version kept), send/receive replication
      to another pool/NAS folder
- [x] Per-subvolume compression + defrag recompress, quota limits
- [x] Scrub/balance now + schedules, scrub cancel/resume, balance
      convert RAID profile (typed confirm), grow to fill disks,
      device add/remove/replace (typed confirm), device stats reset

## Included — Filesystem Manager (all other filesystems)

- [x] Every block device/filesystem listed: device, type, filesystem,
      label, UUID (via Disk Manager), size, used %, inode %, mount,
      removable flag, capability list per filesystem
- [x] Label: ext2/3/4, xfs, btrfs, ntfs, exfat, vfat, f2fs, swap
      (per-filesystem length rules; unmount-first where required)
- [x] Read-only offline check: ext2/3/4 (`e2fsck -n`), xfs
      (`xfs_repair -n`), btrfs (`check --readonly`), ntfs (`ntfsfix -n`),
      exfat, vfat, f2fs; ZFS members directed to pool scrub
- [x] TRIM (`fstrim -v`) for mounted ext4/xfs/btrfs/exfat/vfat/f2fs
- [x] Grow-only resize: ext2/3/4, btrfs, xfs, ntfs (typed confirm)
- [x] Defrag: ext4 (`e4defrag`), xfs (`xfs_fsr`), btrfs (recompress)
- [x] Missing-tool report with the exact package to install; installer
      and ISO include all storage tools (e2fsprogs, exfatprogs, f2fs-tools,
      hdparm, mdadm, lvm2, cryptsetup-bin, nvme-cli, quota, util-linux)

## Included — RAID / LVM / LUKS / swap discovery

- [x] md RAID arrays from `/proc/mdstat`, LVM PV/VG/LV report, LUKS
      volumes, active swap — listed in Storage and protected from
      formatting/pool creation

## Deferred (roadmap, with reason)

- [ ] md RAID create/manage (grow, replace, reshape), LVM create/resize,
      LUKS create/unlock — needs a guided wizard with recovery-key handling;
      guessing at array/encryption layouts from a portal is how data dies
- [ ] ZFS vdev add/attach/replace, cache/log/special vdevs, hot spares,
      send/receive replication, snapshot diff, encryption key management
- [ ] Btrfs incremental send, seed devices, qgroup detail view
- [ ] Partition resize/move (grow filesystem is included; moving partition
      boundaries needs an offline, reboot-aware flow)
- [ ] User/group quotas (ext4/xfs project quotas), capacity forecast,
      usage-by-share report, SMART/pool email/push alerts
- [ ] Disk identify (enclosure LED), secure-erase/sanitize, bad-block
      surface test — destructive/irreversible, needs spare-disk test rig
- [ ] Filesystem repair (fsck fix, xfs_repair, btrfs check --repair),
      shrink — backup-first console operations, not one-click portal work
- [ ] iSCSI targets, multipath, merger/union pools, tiered cache pools

## Out of scope

- [ ] Proprietary/vendor RAID firmware management, SAN fibre-channel
      zoning, clustered filesystems (Ceph/Gluster) — KirraNAS is a
      single-box home/small-business NAS; upstream tools remain available
      in the Shell for experts.

## Counts

- Included feature groups above: **8** (disks/partitions, health, pools,
  ZFS, Btrfs, Filesystem Manager, RAID/LVM/LUKS discovery, safety rules)
  covering **60+** individual actions, each admin-gated and audit-logged.
- Deferred: **8** groups. Out of scope: **1** group.
- Verified by unit tests (demo mode: overview, pool plans incl. RAID10
  pairs/RAIDZ2, format/label/check/TRIM/resize refusals, SMART test,
  ZFS/Btrfs new actions, admin gate) — real-disk operations still need
  Rasel's spare-disk test on the NAS/VM before calling them hardware-proven.
