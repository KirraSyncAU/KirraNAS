#!/usr/bin/env bash
# KirraNAS install-to-disk (run from the live ISO, as root).
# Safety: never auto-formats. The operator must pick a disk explicitly and
# type ERASE <disk> after seeing its model/serial/size. Data pool disks are
# untouched unless the operator deliberately selects one here.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo kirranas-install" >&2; exit 1; }

echo "=== KirraNAS installer ==="
echo "This installs KirraNAS (Debian + portal on :8768) to a chosen disk."
echo "The chosen disk will be COMPLETELY ERASED. Pool/data disks you do"
echo "not select here are not touched."
echo
lsblk -d -o NAME,SIZE,MODEL,SERIAL,TYPE,TRAN | grep -v loop || true
echo
read -r -p "Install to disk (e.g. /dev/sda, /dev/nvme0n1): " DISK
[ -b "$DISK" ] || { echo "Not a block device: $DISK" >&2; exit 1; }
case "$DISK" in /dev/loop*|/dev/ram*) echo "Refusing live/ram device." >&2; exit 1;; esac
# Refuse the disk backing the live medium, if identifiable.
LIVE_SRC="$(findmnt -no SOURCE /run/live/medium 2>/dev/null || true)"
if [ -n "$LIVE_SRC" ]; then
  LIVE_DISK="/dev/$(lsblk -no PKNAME "$LIVE_SRC" 2>/dev/null | head -1)"
  [ "$DISK" = "$LIVE_DISK" ] && { echo "Refusing: $DISK holds the live medium." >&2; exit 1; }
fi
echo
lsblk -o NAME,SIZE,MODEL,SERIAL,FSTYPE,MOUNTPOINTS "$DISK"
echo
read -r -p "Type exactly: ERASE $DISK   to continue: " CONFIRM
[ "$CONFIRM" = "ERASE $DISK" ] || { echo "Confirmation mismatch — aborting, nothing changed."; exit 1; }

read -r -p "Hostname [kirranas]: " HOSTNAME_IN
HOSTNAME_IN="${HOSTNAME_IN:-kirranas}"
read -r -p "Admin username to create (sudo, portal + SMB login) [admin]: " ADMIN_USER
ADMIN_USER="${ADMIN_USER:-admin}"
while :; do
  read -r -s -p "Password for $ADMIN_USER: " ADMIN_PW; echo
  read -r -s -p "Repeat password: " ADMIN_PW2; echo
  [ -n "$ADMIN_PW" ] && [ "$ADMIN_PW" = "$ADMIN_PW2" ] && break
  echo "Passwords empty or do not match, try again."
done

part() { case "$DISK" in *nvme*|*mmcblk*) echo "${DISK}p$1";; *) echo "${DISK}$1";; esac; }
ESP="$(part 1)"; ROOTP="$(part 2)"
MNT="$(mktemp -d /tmp/kirranas-install.XXXXXX)"
cleanup() {
  for d in dev/pts dev proc sys run; do mountpoint -q "$MNT/$d" && umount "$MNT/$d" || true; done
  mountpoint -q "$MNT/boot/efi" && umount "$MNT/boot/efi" || true
  mountpoint -q "$MNT" && umount "$MNT" || true
}
trap cleanup EXIT

echo "==> Partitioning $DISK (GPT: 512MiB ESP + root)"
wipefs -a "$DISK"
sgdisk --zap-all "$DISK" >/dev/null
sgdisk -n 1:0:+512M -t 1:ef00 -c 1:"EFI System" \
       -n 2:0:0     -t 2:8300 -c 2:"KirraNAS root" "$DISK" >/dev/null
# BIOS boot partition for legacy GRUB on GPT
sgdisk -n 3:0:+2M -t 3:ef02 -c 3:"BIOS boot" "$DISK" >/dev/null || true
partprobe "$DISK" || true; sleep 2
mkfs.vfat -F 32 -n KIRRAEFI "$ESP"
mkfs.ext4 -F -L kirranas-root "$ROOTP"
mount "$ROOTP" "$MNT"
mkdir -p "$MNT/boot/efi"
mount "$ESP" "$MNT/boot/efi"

echo "==> Copying system to disk"
SQUASH=""
for c in /run/live/medium/live/filesystem.squashfs /lib/live/mount/medium/live/filesystem.squashfs; do
  [ -f "$c" ] && SQUASH="$c" && break
done
if [ -n "$SQUASH" ] && command -v unsquashfs >/dev/null; then
  unsquashfs -f -d "$MNT" "$SQUASH" >/dev/null
else
  rsync -aAX --exclude=/proc/* --exclude=/sys/* --exclude=/dev/* \
        --exclude=/run/* --exclude=/tmp/* --exclude=/mnt/* \
        --exclude=/media/* --exclude=/run/live/* / "$MNT"/
fi

ROOT_UUID="$(blkid -s UUID -o value "$ROOTP")"
ESP_UUID="$(blkid -s UUID -o value "$ESP")"
cat > "$MNT/etc/fstab" <<EOF
UUID=$ROOT_UUID / ext4 defaults,noatime 0 1
UUID=$ESP_UUID /boot/efi vfat umask=0077 0 1
EOF
echo "$HOSTNAME_IN" > "$MNT/etc/hostname"
printf '127.0.0.1 localhost\n127.0.1.1 %s\n' "$HOSTNAME_IN" > "$MNT/etc/hosts"
# First-boot wizard: portal /setup creates the portal admin; flag for banner.
mkdir -p "$MNT/opt/kirranas"
touch "$MNT/opt/kirranas/.first-boot"
rm -f "$MNT/opt/kirranas/config.json" "$MNT/opt/kirranas/cert.pem" \
      "$MNT/opt/kirranas/key.pem" "$MNT/opt/kirranas/ca.pem" \
      "$MNT/opt/kirranas/ca-key.pem" "$MNT/opt/kirranas/oidc-key.pem" \
      "$MNT/opt/kirranas/leaf.csr" "$MNT/opt/kirranas/leaf.ext" \
      "$MNT/opt/kirranas/ca.srl"

echo "==> Installing bootloader (UEFI + BIOS)"
for d in dev dev/pts proc sys run; do
  mkdir -p "$MNT/$d"; mount --bind "/$d" "$MNT/$d"
done
chroot "$MNT" /bin/sh -c "id '$ADMIN_USER' >/dev/null 2>&1 || useradd -m -s /bin/bash -G sudo '$ADMIN_USER'"
printf '%s:%s\n' "$ADMIN_USER" "$ADMIN_PW" | chroot "$MNT" chpasswd
chroot "$MNT" /bin/sh -c "
  set -e
  printf '@include common-auth\n@include common-account\n' > /etc/pam.d/kirranas
  systemctl enable kirranas kirranas-banner ssh smbd nmbd nfs-kernel-server 2>/dev/null || true
  for u in webmin casaos-message-bus casaos-user-service casaos-local-storage casaos-app-management casaos casaos-gateway; do systemctl enable "$u" 2>/dev/null || true; done
  systemctl disable kirranas-installer 2>/dev/null || true
  update-initramfs -u
  grub-install --target=x86_64-efi --efi-directory=/boot/efi \
               --bootloader-id=KirraNAS --removable --no-nvram || true
  grub-install --target=i386-pc '$DISK' || true
  update-grub
"
sync
echo
echo "=== Done. Remove the install media and reboot. ==="
echo "Portal: https://<this-machine-ip>:8768  (first-boot wizard creates"
echo "the portal admin; OS user '$ADMIN_USER' also logs in via PAM)."
