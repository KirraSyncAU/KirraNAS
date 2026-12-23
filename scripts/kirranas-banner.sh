#!/bin/sh
# KirraNAS OS console banner: branding, description and web portal address.
# Used as /etc/update-motd.d/99-kirranas (after login) and, with --issue,
# to refresh /etc/issue at boot so the portal address shows before login.
VERSION="$(cat /opt/kirranas/VERSION 2>/dev/null || echo 0.2.1)"
HOST="$(hostname 2>/dev/null || echo kirranas)"
IPS="$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.' | grep -v '^127\.' || true)"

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
  echo "   Hostname  : $HOST"
  if [ -n "$IPS" ]; then
    for ip in $IPS; do echo "   Web portal: http://$ip:8768/"; done
  else
    echo "   Web portal: http://$HOST.local:8768/  (waiting for network/DHCP)"
  fi
  echo "   Sign in with your OS user (root or a sudo user), or the portal"
  echo "   admin account created on first open. No default password."
  echo "   Docs/GitHub: https://github.com/KirraSyncAU/KirraNAS"
  echo "   LAN only — do not port-forward 8768 without SSL."
  echo "  ----------------------------------------------------------------"
  echo ""
}

if [ "${1:-}" = "--issue" ]; then
  # /etc/issue is shown on the console before login; keep it plain text.
  banner > /etc/issue 2>/dev/null || banner
else
  banner
fi
