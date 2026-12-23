#!/usr/bin/env bash
# KirraNAS ISO build scaffold (Debian live-build). See docs/ISO.md.
# Produces kirranas-<version>-amd64.iso when run as root on Debian with
# live-build installed. --dry-run prints the config/steps only.
set -euo pipefail

VERSION="${KIRRANAS_VERSION:-0.3.0}"
OUT="kirranas-${VERSION}-amd64.iso"
WORK="${KIRRANAS_ISO_WORK:-$PWD/iso-build}"
DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1
if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  echo "Usage: sudo ./build-iso.sh [--dry-run]"
  echo "Builds $OUT with Debian live-build. See docs/ISO.md."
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
  echo "[dry-run] lb config --distribution trixie --architectures amd64 --binary-images iso-hybrid"
  echo "[dry-run] package list: python3 docker.io docker-compose openssh-server samba nfs-kernel-server smartmontools rclone ffmpeg"
  echo "[dry-run] hook: copy KirraNAS to /opt/kirranas, enable kirranas.service (port 8768)"
  echo "[dry-run] lb build  ->  $OUT"
  exit 0
fi

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo ./build-iso.sh" >&2; exit 1; }

mkdir -p "$WORK/config/package-lists" "$WORK/config/hooks/live" \
         "$WORK/config/includes.chroot/opt/kirranas"
cd "$WORK"
lb config --distribution trixie --architectures amd64 \
  --binary-images iso-hybrid --debian-installer live \
  --archive-areas "main contrib non-free non-free-firmware" --security false --apt-indices false --linux-packages linux-image --linux-flavours amd64

cat > config/package-lists/kirranas.list.chroot <<'EOF'
python3
docker.io
docker-compose
openssh-server
samba
nfs-kernel-server
smartmontools
btrfs-progs
libpam0g
rclone
ffmpeg
curl
ca-certificates
EOF

# Bake KirraNAS itself into the image (no config.json, no passwords).
REPO_DIR="${KIRRANAS_REPO_DIR:-/root/kirranas}"
[ -d "$REPO_DIR" ] || REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
cp -a "$REPO_DIR"/app.py "$REPO_DIR"/catalog.json "$REPO_DIR"/README.md "$REPO_DIR"/LICENSE "$REPO_DIR"/VERSION config/includes.chroot/opt/kirranas/ && cp -a "$REPO_DIR"/assets "$REPO_DIR"/scripts config/includes.chroot/opt/kirranas/

cat > config/hooks/live/0100-kirranas.hook.chroot <<'EOF'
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
systemctl enable kirranas docker || true
mkdir -p /etc/update-motd.d
cp /opt/kirranas/scripts/kirranas-banner.sh /etc/update-motd.d/99-kirranas || true
chmod +x /etc/update-motd.d/99-kirranas /opt/kirranas/scripts/kirranas-banner.sh || true
cat > /etc/systemd/system/kirranas-banner.service <<'BANNER'
[Unit]
Description=KirraNAS console banner (portal address)
After=network-online.target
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
# No default credentials: first-boot wizard creates the admin account.
EOF
chmod +x config/hooks/live/0100-kirranas.hook.chroot

log "Building ISO (this takes a while)"
lb build
mv -f live-image-amd64.hybrid.iso "$REPO_DIR/$OUT" 2>/dev/null || true
log "Done: $OUT"
sha256sum "$REPO_DIR/$OUT" || true
echo "Write to USB with balenaEtcher / dd, boot, follow the first-boot wizard."
