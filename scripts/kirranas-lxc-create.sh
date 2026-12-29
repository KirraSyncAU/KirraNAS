#!/bin/bash
# =============================================================================
# KirraNAS — Proxmox LXC creator
# Concept, idea, product vision and project management — Rasel Mahmud
# (founder, KirraSyncAU). Developers: Ashi + Arizrah. KirraSyncAU@gmail.com
#
# WHAT THIS DOES
#   Run this ON YOUR PROXMOX HOST (as root). It creates a Debian LXC,
#   installs KirraNAS inside it, and sets up two accounts:
#     netadmin  — your admin account. A temporary password is printed ONCE
#                 at the end and you MUST change it at first login
#                 (forced reset). Also use it as the KirraNAS portal admin.
#     support   — OPTIONAL, only if you set SUPPORT_PUBKEY (see below):
#                 a support account (SSH key + sudo) for someone YOU
#                 trust to verify fixes. Not created by default.
#
# HOW TO RUN
#   1. Copy this file to your Proxmox host, e.g.:
#        scp kirranas-lxc-create.sh root@<proxmox-ip>:/root/
#   2. On the Proxmox host:
#        bash /root/kirranas-lxc-create.sh
#   3. Answer the prompts (Enter = default): CTID, hostname, storage,
#      bridge, DHCP or static IP, privileged or unprivileged.
#   4. At the end it prints the LXC IP, portal URL and the one-time
#      netadmin temporary password. SAVE IT — it is not stored anywhere.
#
# PRIVILEGED vs UNPRIVILEGED (you will be asked)
#   Unprivileged (default, safer): recommended. Nesting is enabled so
#     Docker apps work inside. Some low-level features (raw disk access,
#     some NFS/SMB mounts) may be limited.
#   Privileged: full access like a VM — best if KirraNAS must manage
#     disks/pools or mount shares directly. Less isolation from the host.
#
# NETWORKING / DISCOVERY NOTE
#   The LXC gets its own IP on your bridge (vmbr0 by default), so it is
#   on your LAN like a normal machine. Speaker/TV discovery (SSDP/mDNS)
#   works when the LXC is on the SAME subnet as the speakers/TVs. If
#   they are on another subnet/VLAN, use KirraCast "Scan extra subnets".
#
# SAFE TO RE-RUN: if the CTID already exists it stops and tells you;
# account setup inside is idempotent. Nothing is deleted.
# =============================================================================
set -euo pipefail

# Optional support account: only created if you explicitly set your
# trusted person's SSH public key, e.g.
#   SUPPORT_PUBKEY="ssh-ed25519 AAAA... name" bash kirranas-lxc-create.sh
SUPPORT_PUBKEY="${SUPPORT_PUBKEY:-}"
SUPPORT_USER="${SUPPORT_USER:-support}"
KIRRANAS_INSTALL_URL="https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh"

START_TS=$(date +%s)
step() { echo; echo "==> [$(( $(date +%s) - START_TS ))s] $*"; }
ask() { # ask "Prompt" "default" -> echoes answer
  local prompt="$1" def="$2" ans=""
  read -r -p "$prompt [$def]: " ans || true
  echo "${ans:-$def}"
}

command -v pct >/dev/null || { echo "ERROR: run this on the Proxmox host (pct not found)."; exit 1; }
[ "$(id -u)" = "0" ] || { echo "ERROR: run as root on the Proxmox host."; exit 1; }

step "KirraNAS LXC setup — press Enter for defaults"
NEXT_ID="$(pvesh get /cluster/nextid 2>/dev/null || echo 200)"
CTID="$(ask 'Container ID (CTID)' "$NEXT_ID")"
HOSTNAME_CT="$(ask 'Hostname' 'kirranas')"
STORAGE="$(ask 'Storage for root disk' 'local-lvm')"
DISK_GB="$(ask 'Disk size GB' '32')"
CORES="$(ask 'CPU cores' '2')"
RAM_MB="$(ask 'RAM MB' '4096')"
BRIDGE="$(ask 'Network bridge' 'vmbr0')"
IPMODE="$(ask 'IP: dhcp or static' 'dhcp')"
IPCONF="ip=dhcp"
if [ "$IPMODE" = "static" ]; then
  IPADDR="$(ask 'Static IP with CIDR e.g. 192.168.11.50/24' '192.168.11.50/24')"
  GATEWAY="$(ask 'Gateway' '192.168.11.1')"
  IPCONF="ip=$IPADDR,gw=$GATEWAY"
fi
PRIV="$(ask 'Privileged container? yes/no (no = safer, nesting on for Docker)' 'no')"
UNPRIV=1; [ "$PRIV" = "yes" ] && UNPRIV=0

if pct status "$CTID" >/dev/null 2>&1; then
  echo "ERROR: CTID $CTID already exists. Pick another ID or remove it first: pct destroy $CTID"
  exit 1
fi

step "Finding latest Debian template"
# Filter by HOST architecture: pveam lists every arch, and a plain
# sort -V picks e.g. debian-13 arm64 on an x86_64 host, which then
# fails to create/start (Rasel, 27 Dec). Map uname -m to the arch
# suffix used in template names (…_amd64.tar.zst / …_arm64.tar.zst).
case "$(uname -m)" in
  x86_64|amd64)   HOST_ARCH="amd64" ;;
  aarch64|arm64)  HOST_ARCH="arm64" ;;
  i386|i686)      HOST_ARCH="i386" ;;
  *) echo "ERROR: unsupported host architecture '$(uname -m)'."; exit 1 ;;
esac
pveam update >/dev/null 2>&1 || true
TEMPLATE="$(pveam available --section system 2>/dev/null | awk -v arch="$HOST_ARCH" '/debian-1[23]-standard/ && index($2, "_" arch ".tar") > 0 {print $2}' | sort -V | tail -1)"
[ -n "$TEMPLATE" ] || { echo "ERROR: no Debian template for $HOST_ARCH found via pveam."; exit 1; }
echo "Template: $TEMPLATE (host arch: $HOST_ARCH)"
if ! pveam list local 2>/dev/null | grep -q "$TEMPLATE"; then
  step "Downloading template (one-off)"
  pveam download local "$TEMPLATE"
fi

step "Creating LXC $CTID ($HOSTNAME_CT)"
pct create "$CTID" "local:vztmpl/$TEMPLATE" \
  --hostname "$HOSTNAME_CT" \
  --storage "$STORAGE" --rootfs "$STORAGE:$DISK_GB" \
  --cores "$CORES" --memory "$RAM_MB" --swap 512 \
  --net0 "name=eth0,bridge=$BRIDGE,$IPCONF" \
  --unprivileged "$UNPRIV" \
  --features nesting=1,keyctl=1 \
  --onboot 1 --start 1

step "Waiting for network inside LXC"
for i in $(seq 1 30); do
  IP="$(pct exec "$CTID" -- hostname -I 2>/dev/null | awk '{print $1}' || true)"
  [ -n "${IP:-}" ] && break
  sleep 2
done
[ -n "${IP:-}" ] || { echo "ERROR: LXC got no IP. Check bridge/DHCP, then: pct enter $CTID"; exit 1; }
echo "LXC IP: $IP"

step "Installing base packages + SSH inside LXC"
pct exec "$CTID" -- bash -c '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y -o Dpkg::Progress-Fancy=1 curl sudo openssh-server ca-certificates
  systemctl enable --now ssh || systemctl enable --now sshd || true
'

step "Creating account: netadmin (yours)"
TEMP_PW="$(head -c 18 /dev/urandom | base64 | tr -d '/+=' | head -c 16)"
pct exec "$CTID" -- bash -c "
  set -e
  id netadmin >/dev/null 2>&1 || useradd -m -s /bin/bash netadmin
  echo 'netadmin:$TEMP_PW' | chpasswd
  chage -d 0 netadmin
  usermod -aG sudo netadmin
"

if [ -n "$SUPPORT_PUBKEY" ]; then
  step "Creating optional support account: $SUPPORT_USER"
  pct exec "$CTID" -- bash -c "
    set -e
    id $SUPPORT_USER >/dev/null 2>&1 || useradd -m -s /bin/bash $SUPPORT_USER
    usermod -aG sudo $SUPPORT_USER
    echo '$SUPPORT_USER ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/$SUPPORT_USER
    chmod 440 /etc/sudoers.d/$SUPPORT_USER
    install -d -m 700 -o $SUPPORT_USER -g $SUPPORT_USER /home/$SUPPORT_USER/.ssh
    touch /home/$SUPPORT_USER/.ssh/authorized_keys
    grep -qxF '$SUPPORT_PUBKEY' /home/$SUPPORT_USER/.ssh/authorized_keys || echo '$SUPPORT_PUBKEY' >> /home/$SUPPORT_USER/.ssh/authorized_keys
    chmod 600 /home/$SUPPORT_USER/.ssh/authorized_keys
    chown -R $SUPPORT_USER:$SUPPORT_USER /home/$SUPPORT_USER/.ssh
  "
fi

step "Installing KirraNAS (portal usually 3-8 min on fast LAN; default apps Cloud/Office/Photos then install in background with portal progress)"
pct exec "$CTID" -- bash -c "curl -fsSL $KIRRANAS_INSTALL_URL | KIRRA_CONTAINER=1 bash" || {
  echo "WARNING: KirraNAS installer reported an error. Enter the LXC and re-run:"
  echo "  pct enter $CTID"
  echo "  curl -fsSL $KIRRANAS_INSTALL_URL | bash"
}

echo
echo "=============================================================="
echo " KirraNAS LXC ready"
echo "   CTID:      $CTID   Hostname: $HOSTNAME_CT"
echo "   IP:        $IP"
echo "   Portal:    https://$IP:8768"
echo "   SSH:       ssh netadmin@$IP"
echo "   netadmin temporary password (shown ONCE, change at first login):"
echo "       $TEMP_PW"
echo "   First login forces a password reset. Use netadmin as your"
echo "   KirraNAS portal admin account too."
[ -n "$SUPPORT_PUBKEY" ] && echo "   Support SSH key installed ($SUPPORT_USER@$IP, sudo)."
echo "=============================================================="
