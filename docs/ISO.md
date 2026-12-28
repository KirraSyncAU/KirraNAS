# KirraNAS bootable ISO

Download one ISO, write it to USB, boot the NAS box/VM, and install
either way — **A. graphical installer in the live portal** (boot Live →
gold **Install KirraNAS to disk** banner → 5-step wizard with visual
disk/partition bars, typed `ERASE <disk>`, progress bar) or
**B. direct install from the boot menu** (choose **Install KirraNAS to
disk** → console prompts). Full illustrated guide with every graphical
step: **[INSTALL.md](INSTALL.md)**.

Status: ISOs are built with `build-iso.sh` (Debian live-build, amd64 +
i386 NAS-only) and published on GitHub Releases with SHA256 checksums;
check the release notes for what a given download contains, as
main-branch fixes may be ahead of the published ISO until the next
verified rebuild. The curl installer on existing Debian/Ubuntu/Mint
remains supported too (Way C in INSTALL.md).

**Optional apps in the ISO:** KirraWatch v0.5.0 (Enterprise-grade
SIEM / SOC, simplified — Investigate, Cases, Agent Actions, OS Logs,
Apps, Log Forwarder, weekly report) is bundled under
`/opt/kirranas/apps/kirrawatch/` and installs only when chosen from
its App Store card — never by default, and never in 32-bit NAS-only
mode unless the card is available there. Auto-patch/app actions in
KirraWatch v0.5.0 run on a sample/mock executor (consent, signing and
reporting real; real execution per named test device later).

The rest of this file is the build approach/scaffold notes.

## Approach: Debian live-build

Build on Debian `live-build` (the official Debian live image tooling)
rather than forking an installer:

1. **Base:** Debian 12 (trixie) amd64, minimal, non-free firmware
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
