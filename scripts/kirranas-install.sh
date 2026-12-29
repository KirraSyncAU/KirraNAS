#!/usr/bin/env bash
# KirraNAS install-to-disk (run from the live ISO, as root).
# Safety: never auto-formats. The operator must pick a disk explicitly and
# type ERASE <disk> after seeing its model/serial/size. Data pool disks are
# untouched unless the operator deliberately selects one here.
set -euo pipefail

# Graphical installer (live portal) drives this script non-interactively:
# KIRRANAS_INSTALL_NONINTERACTIVE=1 + KIRRANAS_DISK/HOSTNAME/ADMIN_USER/
# CONFIRM/ROOT_BYTES/DATA_BYTES/SWAP_BYTES/BOOTLOADER env, admin password on stdin,
# "PROGRESS <pct> <stage>" lines on stdout for the portal progress bar.
# All safety checks below run in both modes.
progress() { echo "PROGRESS $1 $2"; }
NONINTERACTIVE="${KIRRANAS_INSTALL_NONINTERACTIVE:-0}"

# Never die silently (Rasel, real 32-bit NAS 25 Dec 2026: the installer
# exited with no message right after he typed /dev/sda). Any unexpected
# failure under set -e now says what happened and how to retry.
trap 'rc=$?; echo "ERROR: KirraNAS installer stopped (exit $rc, line $LINENO)." >&2; echo "Check the messages above, fix the cause, then re-run: sudo kirranas-install" >&2; echo "If partitioning had not started above, nothing was erased." >&2' ERR

# Accept "sda" as well as "/dev/sda" (and trim stray spaces).
normalize_disk() {
  local d="$1"
  d="${d#"${d%%[![:space:]]*}"}"; d="${d%"${d##*[![:space:]]}"}"
  case "$d" in
    "") echo "" ;;
    /dev/*) echo "$d" ;;
    */*) echo "/dev/${d##*/}" ;;
    *) echo "/dev/$d" ;;
  esac
}

# Disk backing the live medium, or empty if it cannot be identified.
# Every step is guarded: the old unguarded
#   an unguarded lsblk PKNAME command-substitution assignment
# killed the installer silently under set -e + pipefail whenever lsblk
# failed on the live source (stderr was suppressed, so no message).
# Resolve a mount source to its parent disk, following loop devices to
# their backing file. Ventoy boots the ISO as a file on a USB partition
# via a loop device, so the live source is /dev/loopN with no PKNAME and
# the Ventoy USB looked like an ordinary selectable disk (Rasel's real
# 32-bit NAS, 25 Dec 2026). Every step guarded (set -e + pipefail).
resolve_disk() {
  local src="$1" pk backing name
  src="${src%%\[*}"
  case "$src" in /dev/*) ;; *) echo ""; return ;; esac
  name="${src#/dev/}"
  case "$name" in
    loop*)
      backing="$(cat "/sys/block/$name/loop/backing_file" 2>/dev/null || true)"
      [ -n "$backing" ] || backing="$(losetup -n -O BACK-FILE "$src" 2>/dev/null | head -1 || true)"
      backing="${backing% (deleted)}"
      case "$backing" in
        /*)
          src="$(findmnt -no SOURCE -T "$backing" 2>/dev/null || true)"
          resolve_disk "$src"
          ;;
        *) echo "" ;;
      esac
      ;;
    *)
      pk="$(lsblk -no PKNAME "$src" 2>/dev/null | head -1)" || pk=""
      if [ -n "$pk" ]; then
        echo "/dev/$pk"
      else
        case "$name" in
          nvme*n*p[0-9]*|mmcblk*p[0-9]*) echo "/dev/${name%p[0-9]*}" ;;
          sd[a-z]*[0-9]|vd[a-z]*[0-9]|xvd[a-z]*[0-9]|hd[a-z]*[0-9])
            echo "/dev/$(echo "$name" | sed 's/[0-9]*$//')" ;;
          *) echo "$src" ;;
        esac
      fi
      ;;
  esac
}
live_disk() {
  local target src disk
  for target in /run/live/medium /lib/live/mount/medium /run/live/rootfs; do
    src="$(findmnt -no SOURCE "$target" 2>/dev/null || true)"
    [ -n "$src" ] || continue
    disk="$(resolve_disk "$src")"
    if [ -n "$disk" ]; then echo "$disk"; return; fi
  done
  echo ""
}
# True if the disk carries a Ventoy/live partition label.
has_ventoy_label() {
  lsblk -no LABEL "$1" 2>/dev/null | grep -qiE '^(ventoy|vtoyefi)$'
}

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo kirranas-install" >&2; exit 1; }

echo "=== KirraNAS installer ==="
echo "This installs KirraNAS (Debian + portal on :8768) to a chosen disk."
echo "The chosen disk will be COMPLETELY ERASED. Pool/data disks you do"
echo "not select here are not touched."
LIVE_DISK="$(live_disk)"
# Prints why a disk cannot be used, or nothing if it is acceptable.
# Refuses loop/ram devices and the disk backing the live medium.
disk_problem() {
  if [ -z "$1" ] || [ ! -b "$1" ]; then
    echo "Not a block device: ${2:-$1} (looked for $1). Type e.g. sda or /dev/sda."
  else
    case "$1" in
      /dev/loop*|/dev/ram*) echo "Refusing live/ram device: $1" ;;
      *)
        if [ -n "$LIVE_DISK" ] && [ "$1" = "$LIVE_DISK" ]; then
          echo "Refusing: $1 holds the live medium. Choose another disk."
        elif has_ventoy_label "$1"; then
          echo "Refusing: $1 is Ventoy live install media. Choose an internal disk."
        elif [ "$(lsblk -dno TRAN "$1" 2>/dev/null | head -1)" = "usb" ]; then
          echo "Refusing: $1 is a USB disk — not selectable in the live installer. Choose an internal disk."
        fi
        ;;
    esac
  fi
}
if [ "$NONINTERACTIVE" = "1" ]; then
  DISK="$(normalize_disk "${KIRRANAS_DISK:-}")"
  PROBLEM="$(disk_problem "$DISK" "${KIRRANAS_DISK:-}")"
  [ -z "$PROBLEM" ] || { echo "$PROBLEM" >&2; exit 1; }
else
  echo
  lsblk -d -o NAME,SIZE,MODEL,SERIAL,TYPE,TRAN | grep -v loop || true
  while :; do
    echo
    read -r -p "Install to disk (e.g. sda, /dev/sda, /dev/nvme0n1): " DISK_RAW \
      || { echo "Cancelled — nothing changed." >&2; exit 1; }
    DISK="$(normalize_disk "$DISK_RAW")"
    PROBLEM="$(disk_problem "$DISK" "$DISK_RAW")"
    [ -z "$PROBLEM" ] && break
    echo "$PROBLEM Try again (Ctrl-C to cancel)." >&2
  done
fi
lsblk -o NAME,SIZE,MODEL,SERIAL,FSTYPE,MOUNTPOINTS "$DISK" || true
if [ "$NONINTERACTIVE" = "1" ]; then
  CONFIRM="${KIRRANAS_CONFIRM:-}"
  HOSTNAME_IN="${KIRRANAS_HOSTNAME:-kirranas}"
  ADMIN_USER="${KIRRANAS_ADMIN_USER:-admin}"
  IFS= read -r ADMIN_PW || true
  [ -n "${ADMIN_PW:-}" ] || { echo "No admin password received." >&2; exit 1; }
else
  CONFIRM=""
  for _try in 1 2 3; do
    echo
    read -r -p "Type exactly: ERASE $DISK   to continue: " CONFIRM \
      || { echo "Cancelled — nothing changed." >&2; exit 1; }
    if [ "$CONFIRM" = "ERASE $DISK" ] || [ "$CONFIRM" = "ERASE ${DISK#/dev/}" ]; then
      break
    fi
    echo "Confirmation mismatch — type exactly: ERASE $DISK" >&2
    CONFIRM=""
  done
  [ -n "$CONFIRM" ] || { echo "Aborting, nothing changed." >&2; exit 1; }
fi
if [ "$NONINTERACTIVE" = "1" ]; then
  if [ "$CONFIRM" != "ERASE $DISK" ] && [ "$CONFIRM" != "ERASE ${DISK#/dev/}" ]; then
    echo "Confirmation mismatch — aborting, nothing changed." >&2; exit 1
  fi
fi
if [ "$NONINTERACTIVE" != "1" ]; then
  read -r -p "Hostname [kirranas]: " HOSTNAME_IN \
    || { echo "Cancelled — nothing changed." >&2; exit 1; }
  HOSTNAME_IN="${HOSTNAME_IN:-kirranas}"
  read -r -p "Admin username to create (sudo, portal + SMB login) [admin]: " ADMIN_USER \
    || { echo "Cancelled — nothing changed." >&2; exit 1; }
  ADMIN_USER="${ADMIN_USER:-admin}"
  while :; do
    read -r -s -p "Password for $ADMIN_USER: " ADMIN_PW \
      || { echo; echo "Cancelled — nothing changed." >&2; exit 1; }; echo
    read -r -s -p "Repeat password: " ADMIN_PW2 \
      || { echo; echo "Cancelled — nothing changed." >&2; exit 1; }; echo
    [ -n "$ADMIN_PW" ] && [ "$ADMIN_PW" = "$ADMIN_PW2" ] && break
    echo "Passwords empty or do not match, try again."
  done
fi
case "$HOSTNAME_IN" in *[!a-z0-9-]*|"") echo "Invalid hostname: $HOSTNAME_IN" >&2; exit 1;; esac
# Canonical admin username (Rasel 28 Dec): accept any typed case, create
# the host account lowercase; portal login is case-insensitive after that.
# Passwords are never folded — strictly case-sensitive.
ADMIN_USER="$(printf '%s' "$ADMIN_USER" | tr '[:upper:]' '[:lower:]')"
case "$ADMIN_USER" in *[!a-z0-9_-]*|""|root|user|live) echo "Invalid admin username: $ADMIN_USER" >&2; exit 1;; esac
ROOT_BYTES="${KIRRANAS_ROOT_BYTES:-0}"
DATA_BYTES="${KIRRANAS_DATA_BYTES:-0}"
SWAP_BYTES="${KIRRANAS_SWAP_BYTES:-0}"
case "$ROOT_BYTES$DATA_BYTES$SWAP_BYTES" in *[!0-9]*) echo "Invalid partition sizes." >&2; exit 1;; esac
# Bootloader choice: both (default amd64), bios (legacy only, ignore UEFI —
# Rasel's 32-bit NAS 25 Dec 2026), uefi only. i386 defaults to bios.
BOOTLOADER="${KIRRANAS_BOOTLOADER:-}"
if [ -z "$BOOTLOADER" ]; then
  case "$(uname -m)" in i386|i686) BOOTLOADER=bios;; *) BOOTLOADER=both;; esac
fi
if [ "$NONINTERACTIVE" != "1" ]; then
  read -r -p "Bootloader [both/bios/uefi, Enter=$BOOTLOADER]: " BOOTLOADER_IN \
    || { echo "Cancelled — nothing changed." >&2; exit 1; }
  BOOTLOADER="${BOOTLOADER_IN:-$BOOTLOADER}"
fi
case "$BOOTLOADER" in both|bios|uefi) ;; *) echo "Invalid bootloader: $BOOTLOADER (both, bios or uefi)" >&2; exit 1;; esac

# Bootloader preflight BEFORE anything is erased: the 0.3.5.1 i386 ISO
# shipped grub-common only, so grub-install/update-grub did not exist and
# the install failed at 85% after copying (Rasel, 25 Dec 2026). If the
# tools are missing, try installing them into the live system (network).
# NOTE: that alone does NOT fix the target -- the copy step unsquashfs-es
# the original filesystem.squashfs, so apt changes in the live overlay are
# lost (Rasel retry, 25 Dec 2026). The chroot step below therefore also
# installs grub into the target if missing there. Fail here, disk
# untouched, rather than after partitioning.
if ! command -v grub-install >/dev/null 2>&1 || ! command -v update-grub >/dev/null 2>&1; then
  echo "==> Bootloader tools missing in live system; installing grub-pc + grub2-common..."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update && apt-get install -y grub-pc grub2-common || true
fi
if ! command -v grub-install >/dev/null 2>&1 || ! command -v update-grub >/dev/null 2>&1; then
  echo "ERROR: grub-install/update-grub not available and could not be installed." >&2
  echo "Nothing was erased. Connect network, then run:" >&2
  echo "  sudo apt-get update && sudo apt-get install -y grub-pc grub2-common" >&2
  echo "then re-run the installer." >&2
  exit 1
fi

part() { case "$DISK" in *nvme*|*mmcblk*) echo "${DISK}p$1";; *) echo "${DISK}$1";; esac; }
MNT="$(mktemp -d /tmp/kirranas-install.XXXXXX)"
cleanup() {
  for d in dev/pts dev proc sys run; do mountpoint -q "$MNT/$d" && umount "$MNT/$d" || true; done
  mountpoint -q "$MNT/boot/efi" && umount "$MNT/boot/efi" || true
  mountpoint -q "$MNT" && umount "$MNT" || true
}
trap cleanup EXIT

progress 10 "Partitioning $DISK"
echo "==> Partitioning $DISK (GPT: 512MiB ESP + 4MiB BIOS boot + root + optional data/swap)"
DISK_BYTES="$(blockdev --getsize64 "$DISK")"
# Reserve GPT/alignment overhead on top of the partitions themselves:
# 1MiB alignment at the start, backup GPT at the end, and sgdisk aligning
# every partition start. Rasel's legacy-BIOS install (26 Dec 2026) failed
# at 85% with "this GPT partition label contains no BIOS Boot Partition":
# the BIOS boot partition was created LAST, the root size was rounded UP
# to whole MiB and ate the space reserved for it, and "|| true" hid the
# sgdisk failure -- so GRUB had nowhere to embed and refused blocklists.
ESP_BYTES=$((512*1024*1024)); BIOS_BYTES=$((4*1024*1024)); OVERHEAD_BYTES=$((8*1024*1024))
if [ "$ROOT_BYTES" -eq 0 ]; then
  ROOT_BYTES=$((DISK_BYTES - ESP_BYTES - BIOS_BYTES - OVERHEAD_BYTES - DATA_BYTES - SWAP_BYTES))
fi
TOTAL_BYTES=$((ESP_BYTES + BIOS_BYTES + OVERHEAD_BYTES + ROOT_BYTES + DATA_BYTES + SWAP_BYTES))
[ "$ROOT_BYTES" -ge $((12*1000*1000*1000)) ] || { echo "System partition too small." >&2; exit 1; }
[ "$TOTAL_BYTES" -le "$DISK_BYTES" ] || { echo "Partition sizes exceed disk size." >&2; exit 1; }
# Floor to whole MiB, never round up: rounding up can only steal space
# from the partitions that follow.
mib() { echo $(( $1 / 1048576 )); }
wipefs -a "$DISK"
sgdisk --zap-all "$DISK" >/dev/null
N=1
sgdisk -n $N:0:+512M -t $N:ef00 -c $N:"EFI System" "$DISK" >/dev/null; ESP="$(part $N)"; N=$((N+1))
# BIOS boot partition for legacy GRUB on GPT -- created SECOND, before
# root/data/swap, and mandatory: if this fails the install stops here,
# before formatting/copying, instead of dying at the bootloader step.
sgdisk -n $N:0:+4M -t $N:ef02 -c $N:"BIOS boot" "$DISK" >/dev/null; BIOSP="$(part $N)"; BIOS_N=$N; N=$((N+1))
sgdisk -n $N:0:+$(mib "$ROOT_BYTES")M -t $N:8300 -c $N:"KirraNAS root" "$DISK" >/dev/null; ROOTP="$(part $N)"; N=$((N+1))
DATAP=""; SWAPP=""
if [ "$DATA_BYTES" -gt 0 ]; then
  sgdisk -n $N:0:+$(mib "$DATA_BYTES")M -t $N:8300 -c $N:"KirraNAS data" "$DISK" >/dev/null; DATAP="$(part $N)"; N=$((N+1))
fi
if [ "$SWAP_BYTES" -gt 0 ]; then
  sgdisk -n $N:0:+$(mib "$SWAP_BYTES")M -t $N:8200 -c $N:"Swap" "$DISK" >/dev/null; SWAPP="$(part $N)"; N=$((N+1))
fi
partprobe "$DISK" || true; sleep 2
# Verify the BIOS boot partition really exists (ef02) before formatting
# or copying anything -- legacy GRUB cannot embed without it on GPT.
if ! sgdisk --print "$DISK" | grep -qiE "^[[:space:]]*$BIOS_N[[:space:]].*EF02"; then
  echo "ERROR: BIOS boot partition (ef02) was not created on $DISK." >&2
  echo "Legacy BIOS GRUB cannot install on GPT without it. Nothing was" >&2
  echo "formatted or copied yet; re-run the installer." >&2
  sgdisk --print "$DISK" >&2 || true
  exit 1
fi
echo "==> BIOS boot partition: $BIOSP (ef02, 4MiB)"
progress 25 "Formatting partitions"
mkfs.vfat -F 32 -n KIRRAEFI "$ESP"
mkfs.ext4 -F -L kirranas-root "$ROOTP"
if [ -n "$DATAP" ]; then mkfs.ext4 -F -L kirranas-data "$DATAP"; fi
if [ -n "$SWAPP" ]; then mkswap -L kirranas-swap "$SWAPP"; fi
mount "$ROOTP" "$MNT"
mkdir -p "$MNT/boot/efi"
mount "$ESP" "$MNT/boot/efi"

progress 40 "Copying KirraNAS system to disk"
echo "==> Copying system to disk"
SQUASH=""
for c in /run/live/medium/live/filesystem.squashfs /lib/live/mount/medium/live/filesystem.squashfs; do
  if [ -f "$c" ]; then SQUASH="$c"; break; fi
done
if [ -n "$SQUASH" ] && command -v unsquashfs >/dev/null; then
  unsquashfs -f -d "$MNT" "$SQUASH" >/dev/null
else
  rsync -aAX --exclude=/proc/* --exclude=/sys/* --exclude=/dev/* \
        --exclude=/run/* --exclude=/tmp/* --exclude=/mnt/* \
        --exclude=/media/* --exclude=/run/live/* / "$MNT"/
fi
# The squashfs root (and /opt) can carry mode 770 from the ISO build
# chroot. Installed as-is, / is not traversable by non-root users:
# dbus dies with status 200/CHDIR, pam_systemd cannot reach the system
# bus, and console login loops straight back to the banner even with
# the correct password (VM103, Rasel 27 Dec 2026). Force sane modes.
chmod 755 "$MNT"
[ -d "$MNT/opt" ] && chmod 755 "$MNT/opt"
# Fresh identity per install: a baked-in machine-id suppresses
# first-boot (sshd host keys never generate, ssh fails to start).
rm -f "$MNT/etc/machine-id" "$MNT/var/lib/dbus/machine-id"
rm -f "$MNT"/etc/ssh/ssh_host_*_key "$MNT"/etc/ssh/ssh_host_*_key.pub

ROOT_UUID="$(blkid -s UUID -o value "$ROOTP")"
ESP_UUID="$(blkid -s UUID -o value "$ESP")"
progress 70 "Configuring installed system"
cat > "$MNT/etc/fstab" <<EOF
UUID=$ROOT_UUID / ext4 defaults,noatime 0 1
UUID=$ESP_UUID /boot/efi vfat umask=0077 0 1
EOF
if [ -n "$DATAP" ]; then
  DATA_UUID="$(blkid -s UUID -o value "$DATAP")"
  mkdir -p "$MNT/srv/data"
  echo "UUID=$DATA_UUID /srv/data ext4 defaults,noatime,nofail 0 2" >> "$MNT/etc/fstab"
fi
if [ -n "$SWAPP" ]; then
  SWAP_UUID="$(blkid -s UUID -o value "$SWAPP")"
  echo "UUID=$SWAP_UUID none swap sw 0 0" >> "$MNT/etc/fstab"
fi
echo "$HOSTNAME_IN" > "$MNT/etc/hostname"
printf '127.0.0.1 localhost\n127.0.1.1 %s\n' "$HOSTNAME_IN" > "$MNT/etc/hosts"
# Network on first boot: DHCP on every wired interface. Live mode gets
# its address from live-config at runtime (overlay only), and the
# squashfs /etc/network/interfaces has no interface stanza at all --
# without this, the installed system boots with no IP and the portal
# is unreachable ("waiting for network/DHCP", Rasel 27 Dec 2026, both
# 32-bit and 64-bit). systemd-networkd + resolved are enabled in the
# chroot step below; if they cannot be installed there, an ifupdown
# DHCP stanza for the live interface is written as fallback instead.
mkdir -p "$MNT/etc/systemd/system-preset"
cat > "$MNT/etc/systemd/system-preset/10-kirranas.preset" <<'EOF'
enable systemd-networkd.service
enable systemd-resolved.service
enable systemd-networkd-wait-online.service
EOF
mkdir -p "$MNT/etc/systemd/network"
cat > "$MNT/etc/systemd/network/20-kirranas-dhcp.network" <<'EOF'
[Match]
Name=en* eth*

[Network]
DHCP=yes
IPv6AcceptRA=yes
EOF
# network-online must not stall boot for minutes on a second,
# unplugged NIC: any one interface up is enough, 30s cap.
mkdir -p "$MNT/etc/systemd/system/systemd-networkd-wait-online.service.d"
cat > "$MNT/etc/systemd/system/systemd-networkd-wait-online.service.d/kirranas.conf" <<'EOF'
[Service]
ExecStart=
ExecStart=/usr/lib/systemd/systemd-networkd-wait-online --any --timeout=30
EOF
# First-boot wizard: portal /setup creates the portal admin; flag for banner.
mkdir -p "$MNT/opt/kirranas"
touch "$MNT/opt/kirranas/.first-boot"
rm -f "$MNT/opt/kirranas/config.json" "$MNT/opt/kirranas/cert.pem" \
      "$MNT/opt/kirranas/key.pem" "$MNT/opt/kirranas/ca.pem" \
      "$MNT/opt/kirranas/ca-key.pem" "$MNT/opt/kirranas/oidc-key.pem" \
      "$MNT/opt/kirranas/leaf.csr" "$MNT/opt/kirranas/leaf.ext" \
      "$MNT/opt/kirranas/ca.srl"

progress 85 "Installing bootloader ($BOOTLOADER)"
echo "==> Installing bootloader ($BOOTLOADER)"
# NOTE: do NOT bind-mount the live /run into the chroot -- update-initramfs
# then sees the live system and refuses ("update-initramfs is disabled"),
# leaving the installed system with the live initrd (Rasel, 25 Dec 2026).
for d in dev dev/pts proc sys; do
  mkdir -p "$MNT/$d"; mount --bind "/$d" "$MNT/$d"
done
mkdir -p "$MNT/run"
cp -L /etc/resolv.conf "$MNT/etc/resolv.conf" 2>/dev/null || true
chroot "$MNT" /bin/sh -c "id '$ADMIN_USER' >/dev/null 2>&1 || useradd -m -s /bin/bash -G sudo '$ADMIN_USER'"
printf '%s:%s\n' "$ADMIN_USER" "$ADMIN_PW" | chroot "$MNT" chpasswd
chroot "$MNT" /bin/sh -c "
  set -e
  printf '@include common-auth\n@include common-account\n' > /etc/pam.d/kirranas
  ssh-keygen -A 2>/dev/null || true
  systemctl enable kirranas kirranas-banner ssh smbd nmbd nfs-kernel-server 2>/dev/null || true
  # DHCP on first boot (see 20-kirranas-dhcp.network written above).
  # networkd/resolved are separate packages on bookworm; install them
  # into the target now while the live network is up if missing.
  if [ ! -e /usr/lib/systemd/systemd-networkd ] && [ ! -e /lib/systemd/systemd-networkd ]; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update && apt-get install -y systemd systemd-resolved || echo networkd-install-failed-using-ifupdown-fallback
  fi
  systemctl enable systemd-networkd systemd-resolved systemd-networkd-wait-online 2>/dev/null || true
  for u in webmin casaos-message-bus casaos-user-service casaos-local-storage casaos-app-management casaos casaos-gateway; do systemctl enable \"\$u\" 2>/dev/null || true; done
  systemctl disable kirranas-installer 2>/dev/null || true
  if ! command -v grub-install >/dev/null 2>&1 || ! command -v update-grub >/dev/null 2>&1; then
    echo Installing-bootloader-tools-into-target
    export DEBIAN_FRONTEND=noninteractive
    apt-get update && apt-get install -y grub-pc grub2-common
  fi
  update-initramfs -u
  case '$BOOTLOADER' in both|uefi)
    grub-install --target=x86_64-efi --efi-directory=/boot/efi \
                 --bootloader-id=KirraNAS --removable --no-nvram || \
      { [ '$BOOTLOADER' = uefi ] && exit 1; echo UEFI-bootloader-failed-continuing-with-BIOS; } ;;
  esac
  case '$BOOTLOADER' in both|bios)
    grub-install --target=i386-pc '$DISK' || \
      { [ '$BOOTLOADER' = bios ] && exit 1; echo BIOS-bootloader-failed-continuing-with-UEFI; } ;;
  esac
  update-grub
"
if [ -e "$MNT/usr/lib/systemd/systemd-networkd" ] || [ -e "$MNT/lib/systemd/systemd-networkd" ]; then
  # Enable from the live host with --root (deterministic offline symlink
  # creation; chroot systemctl enable above is best-effort only) and
  # VERIFY the symlinks in the target. Silent enable failure shipped
  # installs that booted with no network (Rasel 27-30 Dec 2026).
  systemctl --root="$MNT" enable systemd-networkd systemd-resolved \
    systemd-networkd-wait-online >/dev/null 2>&1 || true
  if [ ! -e "$MNT/etc/systemd/system/multi-user.target.wants/systemd-networkd.service" ] \
     || [ ! -e "$MNT/etc/systemd/system/network-online.target.wants/systemd-networkd-wait-online.service" ]; then
    echo "ERROR: systemd-networkd could not be enabled in the installed system." >&2
    echo "The installed system would boot with NO network. Fix from this live session:" >&2
    echo "  sudo systemctl --root=$MNT enable systemd-networkd systemd-resolved systemd-networkd-wait-online" >&2
    echo "then re-run the installer check before rebooting." >&2
    exit 1
  fi
  echo "Network: DHCP via systemd-networkd (enabled in installed system, verified)"
  # DNS from DHCP via systemd-resolved stub (replaces the live copy).
  rm -f "$MNT/etc/resolv.conf"
  ln -s ../run/systemd/resolve/stub-resolv.conf "$MNT/etc/resolv.conf"
else
  # No networkd in target and it could not be installed: ifupdown +
  # dhcpcd are in the image, so give the live wired interface (same
  # hardware, same name after reboot) a DHCP stanza instead.
  LIVE_IFACE="$(ip route show default 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -1)"
  if [ -n "$LIVE_IFACE" ]; then
    mkdir -p "$MNT/etc/network/interfaces.d"
    printf 'allow-hotplug %s\niface %s inet dhcp\n' "$LIVE_IFACE" "$LIVE_IFACE" \
      > "$MNT/etc/network/interfaces.d/kirranas-dhcp"
    # interfaces.d is only read when the main file sources it.
    grep -qs 'interfaces.d' "$MNT/etc/network/interfaces" 2>/dev/null || \
      printf 'source /etc/network/interfaces.d/*\n' >> "$MNT/etc/network/interfaces"
    systemctl --root="$MNT" enable networking >/dev/null 2>&1 || true
    if [ -e "$MNT/sbin/ifup" ] || [ -e "$MNT/usr/sbin/ifup" ]; then
      echo "Network: ifupdown DHCP on $LIVE_IFACE (networkd unavailable)"
    else
      echo "WARNING: no systemd-networkd and no ifupdown in installed system;" >&2
      echo "it will boot with NO network until one is installed from the console." >&2
    fi
  fi
fi
progress 95 "Finishing up"
sync
progress 100 "Done"
echo
echo "=== Done. Remove the install media and reboot. ==="
echo "Portal: https://<this-machine-ip>:8768  (first-boot wizard creates"
echo "the portal admin; OS user '$ADMIN_USER' also logs in via PAM)."
