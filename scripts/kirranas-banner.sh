#!/bin/sh
# KirraNAS OS console banner: branding, description and web portal address.
# Used as /etc/update-motd.d/99-kirranas (after login) and, with --issue,
# to refresh /etc/issue at boot so the portal address shows before login.
VERSION="$(cat /opt/kirranas/VERSION 2>/dev/null || echo 0.2.1)"
HOST="$(hostname 2>/dev/null || echo kirranas)"
IPS="$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.' | grep -v '^127\.' || true)"
# Portal is HTTPS once its certificate exists (generated on first start);
# only claim http if generation has not happened/failed.
if [ -f /opt/kirranas/cert.pem ] && [ -f /opt/kirranas/key.pem ]; then SCHEME=https; else SCHEME=http; fi
OS_NAME=""
if [ -r /etc/os-release ]; then
  OS_NAME="$(sed -n 's/^PRETTY_NAME="\(.*\)"$/\1/p' /etc/os-release | head -1)"
fi
[ -n "$OS_NAME" ] || OS_NAME="$(uname -s) $(uname -r)"

banner() {
  cat <<'ART'

   _  __ _                  _   _    _    ____
  | |/ /(_)_ __ _ __ __ _  | \ | |  / \  / ___|
  | ' / | | '__| '__/ _` | |  \| | / _ \ \___ \
  | . \ | | |  | | | (_| | | |\  |/ ___ \ ___) |
  |_|\_\|_|_|  |_|  \__,_| |_| \_/_/   \_\____/   OS
ART
  echo "  KirraNAS OS $VERSION — open-source NAS on Debian/Ubuntu"
  echo "  Storage pools (RAID/ZFS/btrfs), SMB/NFS shares, Docker app store,"
  echo "  file browser and system management from one web portal."
  echo "  ----------------------------------------------------------------"
  echo "    🌐   Provided by: KirraSyncAU | GitHub: https://github.com/KirraSyncAU/KirraNAS"
  echo ""
  echo "    🖥️   OS: $OS_NAME"
  echo "    🏠   Hostname: $HOST"
  if [ -n "$IPS" ]; then
    for ip in $IPS; do
      echo "    💡   IP Address: $ip"
      echo "    🌍   Web Portal: $SCHEME://$ip:8768/"
    done
  else
    echo "    💡   IP Address: waiting for network/DHCP"
    echo "    🌍   Web Portal: $SCHEME://$HOST.local:8768/"
  fi
  echo ""
  echo "  Sign in with your OS user (root or a sudo user), or the portal"
  echo "  admin account created on first open. No default password."
  echo "  LAN only — do not port-forward 8768; use Remote Access (Tailscale/Cloudflare) instead."
  echo "  ----------------------------------------------------------------"
  echo ""
}

if [ "${1:-}" = "--issue" ]; then
  # /etc/issue is shown on the console before login; keep it plain text.
  banner > /etc/issue 2>/dev/null || banner
else
  banner
fi
