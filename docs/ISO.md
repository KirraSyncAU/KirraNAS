# KirraNAS bootable ISO — plan

Goal: download one ISO, write it to USB, boot the NAS box/VM, answer a
short first-boot wizard, and KirraNAS is running — no manual Debian
install, no YAML. Same ease as the curl installer, for bare metal.

Status: **plan + build scaffold** (`build-iso.sh`). No ISO is published
yet; the curl installer on Debian/Ubuntu is the supported route today:

```bash
curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash
```

## Approach: Debian live-build

Build on Debian `live-build` (the official Debian live image tooling)
rather than forking an installer:

1. **Base:** Debian 12 (bookworm) amd64, minimal, non-free firmware
   included for common NICs/storage controllers.
2. **Packages baked in:** python3, Docker Engine + Compose plugin,
   openssh-server (key-only, off by default until wizard enables it),
   samba, nfs-kernel-server, smartmontools, rclone, ffmpeg.
3. **KirraNAS baked in:** this repo copied to `/opt/kirranas`,
   `kirranas.service` enabled, dashboard on port 8768.
4. **First-boot wizard** (console + web): hostname, admin user/password,
   network (DHCP default), data disk/pool selection (never auto-format
   a disk with existing data — explicit confirmation with disk serial
   shown), shares, app bundles (Photos/Immich, Media/Jellyfin,
   Documents/Nextcloud+OnlyOffice), SSL/domain or Cloudflare Tunnel,
   backup target. Recommended defaults at every step.
5. **Persistence:** two modes —
   - *Install mode (default):* guided install to the chosen system disk
     (Debian installer preseed), data pool untouched.
   - *Live mode:* try KirraNAS from USB without installing.
6. **Updates:** KirraNAS updates via re-running `install.sh`; OS updates
   via apt with a dashboard prompt. ISO re-released per KirraNAS version.

## Build scaffold

`build-iso.sh` in the repo root checks for `live-build`, writes a
minimal live-build config (package list, KirraNAS hook, preseed) and
runs `lb build` when run as root on Debian. Without live-build/root it
prints the exact setup commands instead of failing obscurely:

```bash
sudo apt-get install -y live-build
sudo ./build-iso.sh            # produces kirranas-<version>-amd64.iso
./build-iso.sh --dry-run       # show config/steps only
```

## Safety rules

- Installer must never format/wipe a disk without explicit confirmation
  naming the disk model + serial.
- Dashboard stays LAN-only until the wizard sets a login + SSL.
- SSH off by default; enabling it requires a key or strong password.
- Default credentials: none shipped. The wizard creates the admin
  account on first boot; the ISO contains no passwords.

## Roadmap

1. live-build config + hook in repo (scaffold done).
2. First-boot wizard service (console prompt + web redirect).
3. Preseed install mode; test in Proxmox VM + one bare-metal box.
4. Publish ISO + SHA256 checksums on GitHub Releases; link from README
   and kirrasync.au.
5. ARM64 image if demand appears.
