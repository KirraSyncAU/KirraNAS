#!/usr/bin/env bash
# KirraNAS ISO build scaffold (Debian live-build). See docs/ISO.md.
# Produces kirranas-<version>-amd64.iso when run as root on Debian with
# live-build installed. --dry-run prints the config/steps only.
set -euo pipefail

VERSION="${KIRRANAS_VERSION:-0.3.2}"
ARCH="${KIRRANAS_ARCH:-amd64}"          # amd64 | i386
UEFI="${KIRRANAS_UEFI:-1}"              # 1 = add GRUB EFI boot (amd64)
INSTALLER="${KIRRANAS_INSTALLER:-1}"    # 1 = install-to-disk option
# Base-ISO overlay (Rasel 30 Dec 2026): ONE base KirraNAS ISO template,
# reused for app ISOs by parameters only -- never fork the builder.
#   --app-name=KirraWatch --app-slug=kirrawatch \
#   --app-icon=path/to/icon.png --default-app=kirrawatch --app-port=9443
# Defaults reproduce the plain KirraNAS ISO exactly.
APP_NAME="${KIRRA_APP_NAME:-KirraNAS}"
APP_SLUG="${KIRRA_APP_SLUG:-kirranas}"
APP_ICON="${KIRRA_APP_ICON:-}"
DEFAULT_APP="${KIRRA_DEFAULT_APP:-}"
APP_PORT="${KIRRA_APP_PORT:-8768}"
for arg in "$@"; do
  case "$arg" in
    --arch=*) ARCH="${arg#--arch=}";;
    --uefi) UEFI=1;; --no-uefi) UEFI=0;;
    --installer) INSTALLER=1;; --no-installer) INSTALLER=0;;
    --version=*) VERSION="${arg#--version=}";;
    --app-name=*) APP_NAME="${arg#--app-name=}";;
    --app-slug=*) APP_SLUG="${arg#--app-slug=}";;
    --app-icon=*) APP_ICON="${arg#--app-icon=}";;
    --default-app=*) DEFAULT_APP="${arg#--default-app=}";;
    --app-port=*) APP_PORT="${arg#--app-port=}";;
  esac
done
case "$APP_SLUG" in *[!a-z0-9-]*|"") echo "Bad --app-slug: $APP_SLUG (a-z0-9-)" >&2; exit 1;; esac
case "$APP_PORT" in *[!0-9]*|"") echo "Bad --app-port: $APP_PORT" >&2; exit 1;; esac
[ -z "$APP_ICON" ] || [ -f "$APP_ICON" ] || { echo "ERROR: --app-icon not found: $APP_ICON" >&2; exit 1; }
VOLID="$(printf '%s' "$APP_SLUG" | tr 'a-z-' 'A-Z_' | cut -c1-32)"
# KirraNVR ISO defaults to its own camera icon (assets/kirranvr-icon.svg,
# from the KirraNVR repo favicon work) unless --app-icon overrides it.
SCRIPT_DIR_EARLY="$(cd "$(dirname "$0")" && pwd)"
if [ "$DEFAULT_APP" = kirranvr ] && [ -z "$APP_ICON" ] && [ -f "$SCRIPT_DIR_EARLY/assets/kirranvr-icon.svg" ]; then
  APP_ICON="$SCRIPT_DIR_EARLY/assets/kirranvr-icon.svg"
fi
# Windows Desktop Agent installers (EXE + MSI only, agent 0.3.7). Large
# and not in git: baked into a KirraNVR ISO only when the real files are
# present at build time (KIRRA_AGENT_DOWNLOADS_DIR or
# apps/kirranvr/downloads/) AND hash-verify; otherwise the ISO ships
# with KirraNVR's plain "not hosted yet" card and the placement path
# /opt/kirranvr/downloads/. Never fake binaries, never a build kit.
AGENT_EXE="KirraNVRAgent-Setup-0.3.7.exe"
AGENT_EXE_SIZE=144779265
AGENT_EXE_SHA256=8d24045473342fcdc6ebcdc8dd368ff7a347c2ed9a558c15652105ea27d323b9
AGENT_MSI="KirraNVRAgent-0.3.7.msi"
AGENT_MSI_SIZE=155279360
AGENT_MSI_SHA256=98fecf4d28fde3ab30ffe49617472aed33f436ce345e8166aac697c4d3ba1aef
agent_dl_dir() {
  if [ -n "${KIRRA_AGENT_DOWNLOADS_DIR:-}" ]; then printf '%s' "$KIRRA_AGENT_DOWNLOADS_DIR";
  else printf '%s' "$SCRIPT_DIR_EARLY/apps/kirranvr/downloads"; fi
}
agent_file_state() { # file size sha -> present-verified|present-BAD|absent
  local f="$(agent_dl_dir)/$1"
  [ -f "$f" ] || { echo absent; return; }
  if [ "$(stat -c%s "$f" 2>/dev/null)" = "$2" ] && \
     [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$3" ]; then echo present-verified;
  else echo present-BAD; fi
}
case "$ARCH" in amd64|i386) ;; *) echo "Unsupported arch: $ARCH (amd64|i386)" >&2; exit 1;; esac
# Debian 13 (trixie) dropped i386 as a release architecture (no installer/
# live images), so the 32-bit NAS-only build uses bookworm. 32-bit has no
# Docker: app.py detects the arch and hides Docker/App Store/bundles/panels.
if [ "$ARCH" = i386 ]; then
  DIST="${KIRRANAS_DIST:-bookworm}"; FLAVOUR=686-pae; UEFI=0
else
  DIST="${KIRRANAS_DIST:-trixie}"; FLAVOUR=amd64
fi
OUT="${APP_SLUG}-${VERSION}-${ARCH}.iso"
WORK="${KIRRANAS_ISO_WORK:-$PWD/iso-build-$ARCH}"
# Resolve before cd "$WORK" below, or the repo fallback points at iso-build/.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1
if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  echo "Usage: sudo ./build-iso.sh [--dry-run] [--arch=amd64|i386] [--uefi|--no-uefi] [--installer|--no-installer] [--version=X.Y.Z]"
  echo "       [--app-name=NAME] [--app-slug=slug] [--app-icon=path] [--default-app=id] [--app-port=PORT]"
  echo "Builds $OUT with Debian live-build. One base ISO template; app ISOs"
  echo "reuse it via the overlay parameters. See docs/BASE-ISO.md."
  exit 0
fi

log() { printf '\n==> %s\n' "$*"; }

if ! command -v lb >/dev/null 2>&1; then
  cat <<'EOF'
live-build is not installed. On a Debian build host:

  sudo apt-get update
  sudo apt-get install -y live-build
  sudo ./build-iso.sh

Alternatively use the curl installer on an existing Debian/Ubuntu:
  curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash
EOF
  [ "$DRY_RUN" = 1 ] || exit 1
fi

log "Writing live-build config in $WORK"
if [ "$DRY_RUN" = 1 ]; then
  echo "[dry-run] mkdir -p $WORK/config/{package-lists,hooks/live,includes.chroot/opt/kirranas}"
  echo "[dry-run] lb config --distribution $DIST --architectures $ARCH --binary-images iso-hybrid (UEFI=$UEFI installer=$INSTALLER)"
  echo "[dry-run] packages: python3 samba samba-ad-dc krb5-user nfs rclone $([ "$ARCH" = amd64 ] && echo docker.io docker-compose || echo '(no Docker on 32-bit)')"
  echo "[dry-run] hook: copy KirraNAS to /opt/kirranas, enable kirranas.service (port 8768); optional apps bundled (KirraWatch v0.5.0, install only if chosen)"
  echo "[dry-run] overlay: app_name=$APP_NAME app_slug=$APP_SLUG default_app=${DEFAULT_APP:-none} app_port=$APP_PORT app_icon=${APP_ICON:-none} volid=$VOLID"
  if [ "$DEFAULT_APP" = kirranvr ]; then
    echo "[dry-run] kirranvr: embedded server apps/kirranvr (VERSION $(cat "$SCRIPT_DIR_EARLY/apps/kirranvr/VERSION" 2>/dev/null || echo MISSING)) baked to /opt/kirranas/apps/kirranvr; packages += ffmpeg avahi-utils libpam0g; native default install offline"
    echo "[dry-run] kirranvr agent EXE: $(agent_file_state "$AGENT_EXE" "$AGENT_EXE_SIZE" "$AGENT_EXE_SHA256") ($AGENT_EXE)"
    echo "[dry-run] kirranvr agent MSI: $(agent_file_state "$AGENT_MSI" "$AGENT_MSI_SIZE" "$AGENT_MSI_SHA256") ($AGENT_MSI)"
    echo "[dry-run] kirranvr agent placement if absent: /opt/kirranvr/downloads/ (plain not-hosted card until placed)"
  fi
  echo "[dry-run] lb build  ->  $OUT"
  exit 0
fi

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo ./build-iso.sh" >&2; exit 1; }
if [ "$UEFI" = 1 ] && [ "$ARCH" = amd64 ]; then
  missing=""
  for tool in xorriso grub-mkstandalone mkfs.vfat mmd mcopy; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
  done
  [ -f /usr/lib/ISOLINUX/isohdpfx.bin ] || missing="$missing isolinux(isohdpfx.bin)"
  if [ -n "$missing" ]; then
    echo "ERROR: UEFI build needs host tools, missing:$missing" >&2
    echo "Install: sudo apt-get install -y xorriso grub-efi-amd64-bin isolinux mtools dosfstools" >&2
    echo "Or rebuild BIOS-only explicitly with --no-uefi." >&2
    exit 1
  fi
fi

mkdir -p "$WORK/config/package-lists" "$WORK/config/hooks/live" \
         "$WORK/config/includes.chroot/opt/kirranas" \
         "$WORK/config/includes.chroot/etc/systemd/network" \
         "$WORK/config/includes.chroot/etc/systemd/system-preset" \
         "$WORK/config/bootloaders/isolinux"
cd "$WORK"
# NOTE: live-build 3.0~a57 (Ubuntu) predates trixie. Its debian-installer
# stage tries to install lilo/grub/linux-image-2.6-amd64, none of which
# exist in trixie, so the installer is disabled (live image only) and the
# bootloader is pinned to syslinux. memtest/win32-loader are off for the
# same reason (win32-loader only makes sense with an installer).
# Pin Debian mode + mirrors explicitly: live-build otherwise inherits
# the build host's distro, so building on Ubuntu tries
# archive.ubuntu.com for trixie, then wants casper instead of live-boot
# (26 Dec 2026). Pass the host HTTP
# proxy through when set (sandboxed build hosts); live-build removes it
# from the chroot apt config before the image is packed.
PROXY_ARGS=()
[ -n "${http_proxy:-${HTTP_PROXY:-}}" ] && PROXY_ARGS=(--apt-http-proxy "${http_proxy:-$HTTP_PROXY}")
lb config --mode debian --distribution "$DIST" --architectures "$ARCH" "${PROXY_ARGS[@]}" \
  --mirror-bootstrap http://deb.debian.org/debian/ \
  --mirror-chroot http://deb.debian.org/debian/ \
  --mirror-binary http://deb.debian.org/debian/ \
  --binary-images iso-hybrid --debian-installer false \
  --bootloader syslinux --memtest none --win32-loader false \
  --archive-areas "main contrib non-free non-free-firmware" --security false --apt-indices false --linux-packages linux-image --linux-flavours "$FLAVOUR" --firmware-chroot false --firmware-binary false --initsystem systemd --initramfs live-boot --zsync false

# Custom isolinux bootloader dir: the stock live-build 3.0 theme symlinks
# to pre-2013 syslinux paths (/usr/lib/syslinux/isolinux.bin, vesamenu.c32)
# and renders splash.svg.in with the long-gone `rsvg` binary, so it cannot
# build against trixie. These symlinks point at the trixie locations inside
# the chroot and are dereferenced there by lb_binary_syslinux. isolinux 6.x
# also needs ldlinux.c32 beside isolinux.bin at boot time.
cat > config/bootloaders/isolinux/isolinux.cfg <<EOF
# ui vesamenu.c32 is REQUIRED to show the menu: without it isolinux
# boots the default silently after the timeout and the Install entry
# is never seen (Rasel's 32-bit NAS, 25 Dec 2026).
ui vesamenu.c32
menu title $APP_NAME OS $VERSION ($ARCH) - choose Live or Install
menu color title 1;37;44 #ffffffff #00000000 std
include live.cfg
default live-$ARCH
prompt 0
timeout 100
EOF
# NB: @FLAVOUR@ expands empty under live-build 3.0, so hardcode amd64
# (the only architecture this script builds) to match isolinux.cfg default.
cat > config/bootloaders/isolinux/live.cfg <<EOF
label live-$ARCH
	menu label ^Live $APP_NAME ($ARCH)
	menu default
	kernel /live/vmlinuz
	append initrd=/live/initrd.img boot=live config components quiet

label install-$ARCH
	menu label ^Install $APP_NAME to disk (erases chosen disk only)
	kernel /live/vmlinuz
	append initrd=/live/initrd.img boot=live config components kirranas_install=1 quiet

label live-$ARCH-failsafe
	menu label ^Live ($ARCH failsafe)
	kernel /live/vmlinuz
	append initrd=/live/initrd.img boot=live config components noapic noapm nodma nomce nolapic nomodeset nosmp nosplash vga=normal
EOF
ln -sf /usr/lib/ISOLINUX/isolinux.bin config/bootloaders/isolinux/isolinux.bin
for mod in ldlinux.c32 vesamenu.c32 libcom32.c32 libutil.c32; do
  ln -sf "/usr/lib/syslinux/modules/bios/$mod" "config/bootloaders/isolinux/$mod"
done
# lb_binary_syslinux unconditionally unpacks/repacks a gfxboot "bootlogo"
# cpio archive in the bootloader dir; provide a valid empty one.
printf '' | cpio --quiet -o > config/bootloaders/isolinux/bootlogo

# GRUB: grub-common alone has no update-grub and no i386-pc modules --
# Rasel's 32-bit NAS install died at the bootloader step with
# 'grub-install: not found' (25 Dec 2026). grub2-common (update-grub) +
# grub-pc-bin (i386-pc modules) are required on BOTH arches. amd64 must
# NOT add grub-pc/grub-efi-amd64: those two meta packages Conflict in
# trixie, so apt refuses the whole install pass (amd64 build, 26 Dec
# 2026). The -bin module packages co-install fine and are all
# grub-install --target=i386-pc / --target=x86_64-efi need.
cat > config/package-lists/kirranas.list.chroot <<EOF
python3
python3-cryptography
systemd-resolved
dctrl-tools
live-boot
live-config
live-config-systemd
live-tools
user-setup
locales
keyboard-configuration
console-setup
librsvg2-bin
openssh-server
samba
samba-ad-dc
krb5-user
winbind
ldb-tools
nfs-kernel-server
nfs-common
smbclient
cifs-utils
smartmontools
btrfs-progs
libpam0g
acl
rsync
rclone
ffmpeg
curl
ca-certificates
openssl
gdisk
parted
dosfstools
ntfs-3g
xfsprogs
e2fsprogs
exfatprogs
f2fs-tools
hdparm
mdadm
lvm2
cryptsetup-bin
nvme-cli
quota
util-linux
keepassxc
squashfs-tools
grub-common
grub2-common
grub-pc-bin
efibootmgr
initramfs-tools
isolinux
syslinux
syslinux-common
syslinux-utils
genisoimage
xorriso
mtools
EOF
if [ "$ARCH" = amd64 ]; then
  cat >> config/package-lists/kirranas.list.chroot <<'EOF'
docker.io
docker-compose
grub-efi-amd64-bin
EOF
fi
if [ "$DEFAULT_APP" = kirranvr ]; then
  # KirraNVR native dependencies baked in (ffmpeg is also in the base
  # list; named again here so the app ISO never depends on apt at
  # first boot -- camera snapshot/stream/record need ffmpeg offline).
  cat >> config/package-lists/kirranas.list.chroot <<'EOF'
ffmpeg
avahi-utils
libpam0g
EOF
fi
# ZFS: zfsutils alone ships no kernel module. zfs-dkms must build it in the
# chroot, which needs dkms + headers matching the live kernel flavour, or
# zfs-load-module.service fails at boot (seen on Proxmox, 24 Dec 2026).
cat >> config/package-lists/kirranas.list.chroot <<EOF
zfsutils-linux
zfs-dkms
dkms
linux-headers-$FLAVOUR
EOF
# Last five are binary-stage build tools: old live-build checks for them
# inside the chroot (isolinux.bin, isohybrid, genisoimage) but queues the
# wrong package names for trixie, so pre-install them here.

# dctrl-tools + live-boot/live-config pre-installed above: live-build
# queues them in the live pass,
# but systemd-resolved postinst symlinks /etc/resolv.conf to the stub
# (absent in chroot), so that later apt fetch fails DNS (29 Dec 2026).

# DHCP baked into image (live + installed): without this installed system
# boots with no IP (Rasel 32-bit NAS, 28 Dec 2026).
cat > config/includes.chroot/etc/systemd/network/20-kirranas-dhcp.network <<'NETEOF'
[Match]
Name=en* eth*

[Network]
DHCP=yes
IPv6AcceptRA=yes
NETEOF
# First boot (installer deletes machine-id) runs systemd's preset pass:
# upstream 90-systemd.preset enables networkd/resolved but DISABLES
# systemd-networkd-wait-online, so network-online.target was reached
# before DHCP finished and the console banner/portal raced the address
# (Rasel 30 Dec 2026). 10- sorts first; first matching preset wins.
cat > config/includes.chroot/etc/systemd/system-preset/10-kirranas.preset <<'NETEOF'
enable systemd-networkd.service
enable systemd-resolved.service
enable systemd-networkd-wait-online.service
NETEOF
mkdir -p config/includes.chroot/etc/systemd/system/systemd-networkd-wait-online.service.d
cat > config/includes.chroot/etc/systemd/system/systemd-networkd-wait-online.service.d/kirranas.conf <<'NETEOF'
[Service]
ExecStart=
ExecStart=/usr/lib/systemd/systemd-networkd-wait-online --any --timeout=30
NETEOF

# Bake KirraNAS itself into the image (no config.json, no passwords).
REPO_DIR="${KIRRANAS_REPO_DIR:-$SCRIPT_DIR}"  # never a stale /root checkout
cp -a "$REPO_DIR"/app.py "$REPO_DIR"/catalog.json "$REPO_DIR"/README.md "$REPO_DIR"/LICENSE "$REPO_DIR"/VERSION config/includes.chroot/opt/kirranas/
cp -a "$REPO_DIR"/assets "$REPO_DIR"/scripts config/includes.chroot/opt/kirranas/
mkdir -p config/includes.chroot/opt/kirranas/apps && cp -a "$REPO_DIR"/apps/kirraphotos-app config/includes.chroot/opt/kirranas/apps/ 2>/dev/null || true
cp -a "$REPO_DIR"/apps/kirraplaysuite config/includes.chroot/opt/kirranas/apps/ 2>/dev/null || true
for _a in kirraencode kirrabackup kirrawatch; do cp -a "$REPO_DIR/apps/$_a" config/includes.chroot/opt/kirranas/apps/ 2>/dev/null || true; done
# KirraNVR server embedded (apps/kirranvr, version-stamped) so the
# native install works offline on every ISO; it is only the DEFAULT
# app on the KirraNVR overlay ISO, chosen-only on plain KirraNAS.
# Agent EXE/MSI are never copied from here (see below).
mkdir -p config/includes.chroot/opt/kirranas/apps/kirranvr
cp -a "$REPO_DIR/apps/kirranvr/app.py" "$REPO_DIR/apps/kirranvr/VERSION" config/includes.chroot/opt/kirranas/apps/kirranvr/
cp -a "$REPO_DIR/apps/kirranvr/assets" "$REPO_DIR/apps/kirranvr/downloads" config/includes.chroot/opt/kirranas/apps/kirranvr/
rm -f "config/includes.chroot/opt/kirranas/apps/kirranvr/downloads/$AGENT_EXE" \
      "config/includes.chroot/opt/kirranas/apps/kirranvr/downloads/$AGENT_MSI"
if [ "$DEFAULT_APP" = kirranvr ]; then
  [ -f "$REPO_DIR/apps/kirranvr/app.py" ] || { echo "ERROR: embedded KirraNVR missing (apps/kirranvr/app.py)" >&2; exit 1; }
  mkdir -p config/includes.chroot/opt/kirranvr/downloads
  for _spec in "$AGENT_EXE $AGENT_EXE_SIZE $AGENT_EXE_SHA256" "$AGENT_MSI $AGENT_MSI_SIZE $AGENT_MSI_SHA256"; do
    set -- $_spec
    case "$(agent_file_state "$1" "$2" "$3")" in
      present-verified)
        cp -a "$(agent_dl_dir)/$1" "config/includes.chroot/opt/kirranvr/downloads/$1"
        log "KirraNVR agent baked (hash verified): $1" ;;
      present-BAD)
        echo "ERROR: $1 in $(agent_dl_dir) does not match expected size/SHA256 -- refusing to bake an unverified installer" >&2; exit 1 ;;
      absent)
        log "KirraNVR agent NOT baked: $1 not present at build time; KirraNVR will show its plain not-hosted card until an admin places it in /opt/kirranvr/downloads/" ;;
    esac
  done
fi
mkdir -p config/includes.chroot/opt/kirranas/docs && cp -a "$REPO_DIR"/docs/screenshot-*.svg config/includes.chroot/opt/kirranas/docs/ 2>/dev/null || true

# Base-ISO overlay manifest: the ONE place app-ISO identity lives.
# Portal/first-boot reads /etc/kirranas/iso-overlay.json (default app
# to open/install, app port); base KirraNAS ISO ships slug=kirranas.
mkdir -p config/includes.chroot/etc/kirranas
DEFAULT_APP_VERSION=""
[ -n "$DEFAULT_APP" ] && [ -f "$REPO_DIR/apps/$DEFAULT_APP/VERSION" ] && \
  DEFAULT_APP_VERSION="$(tr -d ' \n' < "$REPO_DIR/apps/$DEFAULT_APP/VERSION")"
cat > config/includes.chroot/etc/kirranas/iso-overlay.json <<OVEREOF
{"app_name": "$APP_NAME", "app_slug": "$APP_SLUG", "default_app": "$DEFAULT_APP", "default_app_version": "$DEFAULT_APP_VERSION", "app_port": $APP_PORT, "base": "kirranas", "version": "$VERSION", "arch": "$ARCH"}
OVEREOF
cp config/includes.chroot/etc/kirranas/iso-overlay.json config/includes.chroot/opt/kirranas/iso-overlay.json
if [ -n "$APP_ICON" ]; then
  mkdir -p config/includes.chroot/opt/kirranas/assets
  cp -a "$APP_ICON" "config/includes.chroot/opt/kirranas/assets/app-icon.${APP_ICON##*.}"
fi

# live-build 3.0 runs config/hooks/*.chroot; newer live-build runs
# config/hooks/live/*.hook.chroot. Write both (hook is idempotent).
cat > config/hooks/0100-kirranas.hook.chroot <<'EOF'
#!/bin/sh
set -e
# Service runs as root (NAS appliance model): storage pools/filesystems
# and SMB/NFS apply need root. Portal login uses host OS accounts via PAM.
chown -R root:root /opt/kirranas
printf '@include common-auth\n@include common-account\n' > /etc/pam.d/kirranas
cat > /etc/systemd/system/kirranas.service <<'UNIT'
[Unit]
Description=KirraNAS dashboard
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
User=root
WorkingDirectory=/opt/kirranas
ExecStart=/usr/bin/python3 /opt/kirranas/app.py --port 8768
Restart=on-failure
RestartSec=3
[Install]
WantedBy=multi-user.target
UNIT
systemctl enable kirranas || true
# DHCP is not optional on a NAS: fail the build loudly if networkd is
# absent or enablement symlinks were not created (silent || true here
# shipped ISOs whose installed system booted with no network).
[ -e /usr/lib/systemd/systemd-networkd ] || [ -e /lib/systemd/systemd-networkd ] || { echo "ERROR: systemd-networkd binary missing from image" >&2; exit 1; }
systemctl enable systemd-networkd systemd-resolved systemd-networkd-wait-online
[ -e /etc/systemd/system/multi-user.target.wants/systemd-networkd.service ] || { echo "ERROR: systemd-networkd not enabled in image" >&2; exit 1; }
[ -e /etc/systemd/system/network-online.target.wants/systemd-networkd-wait-online.service ] || { echo "ERROR: systemd-networkd-wait-online not enabled in image" >&2; exit 1; }
# Regular file, not stub symlink: live-build lb_chroot_resolv remove
# fails through the dangling symlink in the build chroot (29 Dec).
printf 'nameserver 127.0.0.53\noptions edns0 trust-ad\n' > /etc/resolv.conf || true
# Alternative panels are systemd services: enable at boot when present in image
for u in webmin casaos-message-bus casaos-user-service casaos-local-storage casaos-app-management casaos casaos-gateway; do systemctl enable "$u" 2>/dev/null || true; done
# CasaOS gateway port: `port=` under [gateway] in /etc/casaos/gateway.ini
# (default 80; HttpPort is a wrong key CasaOS ignores — Mint VM 25 Dec 2026)
if [ -f /etc/casaos/gateway.ini ]; then
  sed -i '/^[[:space:]]*HttpPort[[:space:]]*=/Id' /etc/casaos/gateway.ini || true
  if grep -q '^[[:space:]]*port[[:space:]]*=' /etc/casaos/gateway.ini; then
    sed -i 's/^[[:space:]]*port[[:space:]]*=.*/port=3868/' /etc/casaos/gateway.ini || true
  elif grep -q '^\[gateway\]' /etc/casaos/gateway.ini; then
    sed -i '/^\[gateway\]/a port=3868' /etc/casaos/gateway.ini || true
  else
    printf '\n[gateway]\nport=3868\n' >> /etc/casaos/gateway.ini || true
  fi
fi
systemctl enable docker 2>/dev/null || true
install -m 0755 /opt/kirranas/scripts/kirranas-install.sh /usr/local/sbin/kirranas-install || true
cat > /etc/systemd/system/kirranas-installer.service <<'INST'
[Unit]
Description=KirraNAS install-to-disk (explicit disk choice, typed confirmation)
ConditionKernelCommandLine=kirranas_install=1
# Installer owns tty1 in install mode via the getty drop-in below.
# Do NOT use Conflicts=getty@tty1.service here: systemd stops the
# conflicting getty in the boot transaction BEFORE evaluating this
# unit's ConditionKernelCommandLine, so live boots lost their login
# prompt entirely (stuck after graphical.target, 25 Dec 2026).
Before=getty@tty1.service
[Service]
Type=simple
ExecStart=/usr/local/sbin/kirranas-install
StandardInput=tty-force
StandardOutput=tty
StandardError=tty
TTYPath=/dev/tty1
TTYReset=yes
TTYVHangup=yes
[Install]
WantedBy=multi-user.target
INST
systemctl enable kirranas-installer || true
# Live mode: login prompt on tty1. Install mode: getty stands aside so
# the installer owns the console.
mkdir -p /etc/systemd/system/getty@tty1.service.d
cat > /etc/systemd/system/getty@tty1.service.d/kirranas.conf <<'GETTY'
[Unit]
ConditionKernelCommandLine=!kirranas_install=1
GETTY
systemctl enable getty@tty1.service || true
# NAS appliance: no display manager, so graphical.target only confuses
# the console boot. Multi-user is the real finish line.
systemctl set-default multi-user.target || true
mkdir -p /etc/update-motd.d
cp /opt/kirranas/scripts/kirranas-banner.sh /etc/update-motd.d/99-kirranas || true
chmod +x /etc/update-motd.d/99-kirranas /opt/kirranas/scripts/kirranas-banner.sh || true
cat > /etc/systemd/system/kirranas-banner.service <<'BANNER'
[Unit]
Description=KirraNAS console banner (portal address)
After=network-online.target kirranas.service
Wants=network-online.target
Before=getty@tty1.service
[Service]
Type=oneshot
ExecStart=/bin/sh /opt/kirranas/scripts/kirranas-banner.sh --issue
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
BANNER
systemctl enable kirranas-banner || true
sh /opt/kirranas/scripts/kirranas-banner.sh --issue || true
# Verify DKMS actually built the ZFS module for the image kernel; fail the
# build loudly rather than shipping an ISO where ZFS cannot load.
KVER="$(ls /lib/modules | head -1)"
if ! find "/lib/modules/$KVER" -name 'zfs.ko*' | grep -q .; then
  dkms autoinstall -k "$KVER" || true
fi
find "/lib/modules/$KVER" -name 'zfs.ko*' | grep -q . || { echo "ERROR: zfs kernel module not built for $KVER" >&2; exit 1; }
depmod "$KVER" || true
# Only import from cache when a cache exists (fresh install/live: no pools,
# no FAILED units on console). Pools created later write the cache.
mkdir -p /etc/systemd/system/zfs-import-cache.service.d
printf '[Unit]\nConditionPathExists=/etc/zfs/zpool.cache\n' > /etc/systemd/system/zfs-import-cache.service.d/kirranas.conf
systemctl enable zfs-load-module zfs-import-cache zfs-mount zfs-zed 2>/dev/null || true
# No default credentials: first-boot wizard creates the admin account.
EOF
cp config/hooks/0100-kirranas.hook.chroot config/hooks/live/0100-kirranas.hook.chroot
chmod +x config/hooks/0100-kirranas.hook.chroot config/hooks/live/0100-kirranas.hook.chroot

# live-build in an LXC (builder, 27 Dec 2026): unmounting chroot/sys
# fails "target is busy" and aborts the build. Give live-build's
# proc/sysfs/selinuxfs unmounts a lazy-unmount fallback. Idempotent,
# original kept as .bak; harmless on a normal build host.
for _lb in /usr/lib/live/build/chroot_proc /usr/lib/live/build/chroot_sysfs \
           /usr/lib/live/build/chroot_selinuxfs; do
  [ -f "$_lb" ] || continue
  grep -q "umount -l chroot/" "$_lb" && continue
  [ -f "$_lb.bak" ] || cp -a "$_lb" "$_lb.bak"
  python3 - "$_lb" <<'PYEOF'
import pathlib, re, sys
f = pathlib.Path(sys.argv[1])
t = re.sub(r"(?m)^([ \t]*)(umount (chroot/\S+))$",
           r"\1\2 || umount -l \3", f.read_text())
f.write_text(t)
PYEOF
  log "live-build lazy-unmount fallback added to $_lb"
done

log "Building ISO (this takes a while)"
# Clear previous chroot/binary stage stamps (apt/bootstrap cache kept), or
# live-build skips every stage as "already done" and produces no ISO, and
# updated includes.chroot files would never enter the image.
lb clean --all || true; mkdir -p .build; touch .build/config
lb build
# live-build 3.0 names it binary.hybrid.iso, newer versions
# live-image-amd64.hybrid.iso.
for img in "live-image-$ARCH.hybrid.iso" binary.hybrid.iso; do
  if [ -f "$img" ]; then mv -f "$img" "$REPO_DIR/$OUT"; break; fi
done
[ -f "$REPO_DIR/$OUT" ] || { echo "ERROR: ISO image not produced" >&2; exit 1; }

# live.cfg points at /live/vmlinuz + /live/initrd.img, but live-build
# ships versioned names only (vmlinuz-<ver>) — menu looped forever
# (QEMU boot test 29 Dec 2026). Add unversioned copies, replay boot.
log "Adding /live/vmlinuz + /live/initrd.img copies for isolinux"
KWORK="$(mktemp -d)"
xorriso -osirrox on -indev "$REPO_DIR/$OUT" -extract /live "$KWORK/live" >/dev/null 2>&1
KERN="$(ls "$KWORK"/live/vmlinuz-* | head -1)"
INIT="$(ls "$KWORK"/live/initrd.img-* | head -1)"
[ -n "$KERN" ] && [ -n "$INIT" ] || { echo "ERROR: kernel/initrd not in ISO" >&2; exit 1; }
xorriso -indev "$REPO_DIR/$OUT" -outdev "$REPO_DIR/$OUT.new" \
  -map "$KERN" /live/vmlinuz -map "$INIT" /live/initrd.img \
  -boot_image any replay >/dev/null 2>&1
mv -f "$REPO_DIR/$OUT.new" "$REPO_DIR/$OUT"
rm -rf "$KWORK"

if [ "$UEFI" = 1 ] && [ "$ARCH" = amd64 ]; then
  log "Adding GRUB EFI boot (hybrid BIOS+UEFI)"
  # Host tools are required for UEFI; never silently ship BIOS-only.
  missing=""
  for tool in xorriso grub-mkstandalone mkfs.vfat mmd mcopy; do
    command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
  done
  [ -f /usr/lib/ISOLINUX/isohdpfx.bin ] || missing="$missing isolinux(isohdpfx.bin)"
  if [ -n "$missing" ]; then
    echo "ERROR: missing build-host tools:$missing" >&2
    echo "Install: sudo apt-get install -y xorriso grub-efi-amd64-bin isolinux mtools dosfstools" >&2
    exit 1
  fi
  if true; then
    EFIWORK="$REPO_DIR/.efi-work"; rm -rf "$EFIWORK"; mkdir -p "$EFIWORK"
    xorriso -osirrox on -indev "$REPO_DIR/$OUT" -extract / "$EFIWORK/iso" >/dev/null 2>&1
    KERNEL="$(cd "$EFIWORK/iso" && ls live/vmlinuz* 2>/dev/null | head -1)"
    INITRD="$(cd "$EFIWORK/iso" && ls live/initrd.img* 2>/dev/null | head -1)"
    [ -n "$KERNEL" ] && [ -n "$INITRD" ] || { echo "kernel/initrd not found in ISO" >&2; exit 1; }
    mkdir -p "$EFIWORK/iso/EFI/BOOT" "$EFIWORK/grub"
    cat > "$EFIWORK/grub/grub.cfg" <<GRUBCFG
set timeout=10
set default=0
# Standalone GRUB starts with root=(memdisk) (the embedded config), so
# /live/vmlinuz is NOT found until root is pointed at the ISO volume.
# Search by volume label (set via xorriso -volid "$VOLID" below), with a
# file-search fallback for USB/dd boots where the label may differ.
insmod part_gpt
insmod part_msdos
insmod iso9660
search --no-floppy --set=root --label $VOLID
if [ -z "\$root" ] || [ "\$root" = "memdisk" ]; then
  search --no-floppy --set=root --file /$KERNEL
fi
menuentry "Live $APP_NAME (amd64)" {
  linux /$KERNEL boot=live config quiet
  initrd /$INITRD
}
menuentry "Install $APP_NAME to disk (erases chosen disk only)" {
  linux /$KERNEL boot=live config kirranas_install=1 quiet
  initrd /$INITRD
}
menuentry "Live $APP_NAME (failsafe)" {
  linux /$KERNEL boot=live config noapic noapm nodma nomce nolapic nomodeset nosmp vga=normal
  initrd /$INITRD
}
GRUBCFG
    grub-mkstandalone -O x86_64-efi -o "$EFIWORK/iso/EFI/BOOT/BOOTX64.EFI" \
      "boot/grub/grub.cfg=$EFIWORK/grub/grub.cfg"
    # FAT EFI system image containing the same BOOTX64.EFI
    # 16MB: BOOTX64.EFI alone is ~9.4MB — the old 8MB image failed
    # "Disk full" at the UEFI step (builder, 27 Dec 2026).
    dd if=/dev/zero of="$EFIWORK/efiboot.img" bs=1M count=16 2>/dev/null
    mkfs.vfat "$EFIWORK/efiboot.img" >/dev/null
    mmd -i "$EFIWORK/efiboot.img" ::/EFI ::/EFI/BOOT
    mcopy -i "$EFIWORK/efiboot.img" "$EFIWORK/iso/EFI/BOOT/BOOTX64.EFI" ::/EFI/BOOT/
    cp "$EFIWORK/efiboot.img" "$EFIWORK/iso/EFI/BOOT/efiboot.img"
    xorriso -as mkisofs -iso-level 3 -full-iso9660-filenames \
      -volid "$VOLID" -output "$REPO_DIR/$OUT.uefi" \
      -isohybrid-mbr /usr/lib/ISOLINUX/isohdpfx.bin \
      -eltorito-boot isolinux/isolinux.bin -eltorito-catalog isolinux/boot.cat \
      -no-emul-boot -boot-load-size 4 -boot-info-table \
      -eltorito-alt-boot -e EFI/BOOT/efiboot.img -no-emul-boot \
      -isohybrid-gpt-basdat -append_partition 2 0xef "$EFIWORK/efiboot.img" \
      "$EFIWORK/iso"
    mv -f "$REPO_DIR/$OUT.uefi" "$REPO_DIR/$OUT"
    rm -rf "$EFIWORK"
    log "UEFI boot added: EFI/BOOT/BOOTX64.EFI + efiboot.img"
  fi
fi
log "Done: $OUT"
sha256sum "$REPO_DIR/$OUT" || true
echo "Write to USB with balenaEtcher / dd, boot, follow the first-boot wizard."
