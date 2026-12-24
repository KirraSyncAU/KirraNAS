#!/usr/bin/env bash
# KirraNAS installer (one command). Supported: Debian, Ubuntu, Linux Mint (apt);
# best-effort: Fedora/RHEL/Rocky/Alma (dnf), Arch/Manjaro (pacman), openSUSE (zypper).
#
#   curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash
#   curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash -s -- --with-docker
#
# Idempotent: safe to re-run to update. Existing config.json/state are kept.
# Docker is installed by default so the app store works out of the box; use --no-docker to skip it.
set -euo pipefail

APP="kirranas"
APP_NAME="KirraNAS"
REPO="KirraSyncAU/KirraNAS"
PORT="8768"
BRANCH="${KIRRA_BRANCH:-main}"
INSTALL_DIR="${KIRRA_INSTALL_DIR:-/opt/$APP}"
# The service runs as root (NAS appliance model, like CasaOS/Webmin):
# creating storage pools/filesystems and applying SMB/NFS config need
# root. Portal login uses host OS accounts via PAM (root / sudo users).
# Override with KIRRA_SERVICE_USER only if you accept storage/share
# features being unavailable.
SERVICE_USER="${KIRRA_SERVICE_USER:-root}"
WITH_DOCKER="1"
WITH_PANELS="1"  # CasaOS (default/recommended) + Webmin alternative panels by default; Cosmos is an opt-in advanced bundle
DRY_RUN=0
UNINSTALL=0
PURGE=0
EXTRA_PKGS=""

usage() {
  cat <<EOF
$APP_NAME installer (Debian/Ubuntu/Mint; best-effort Fedora/RHEL, Arch, openSUSE)

Usage:
  install.sh [--with-docker|--no-docker] [--branch NAME] [--dry-run]
  install.sh --uninstall [--purge]

Options:
  --with-docker   Install Docker Engine + Compose plugin if missing
  --no-docker     Do not install Docker
  --no-panels     Do not install CasaOS + Webmin alternative panels (default: install)
  --branch NAME   GitHub branch to install (default: main)
  --dry-run       Print what would happen, change nothing
  --uninstall     Stop/remove the systemd service (keeps $INSTALL_DIR data)
  --purge         With --uninstall, also delete $INSTALL_DIR
  -h, --help      This help

Environment: KIRRA_INSTALL_DIR, KIRRA_SERVICE_USER, KIRRA_BRANCH
Dashboard:   https://<host>:$PORT/  (LAN only - do not port-forward)
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --with-docker) WITH_DOCKER=1 ;;
    --no-docker) WITH_DOCKER=0 ;;
    --with-panels) WITH_PANELS=1 ;;
    --no-panels) WITH_PANELS=0 ;;
    --branch) BRANCH="${2:?--branch needs a name}"; shift ;;
    --dry-run) DRY_RUN=1 ;;
    --uninstall) UNINSTALL=1 ;;
    --purge) PURGE=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

log() { printf '\n==> %s\n' "$*"; }
run() {
  if [ "$DRY_RUN" = 1 ]; then printf '[dry-run] %s\n' "$*"; else "$@"; fi
}

# Re-exec with sudo when needed (not for --help/--dry-run).
if [ "$(id -u)" -ne 0 ] && [ "$DRY_RUN" = 0 ]; then
  if command -v sudo >/dev/null 2>&1 && [ -f "$0" ]; then
    exec sudo -E bash "$0" "$@"
  fi
  echo "Please run as root (or install sudo): curl ... | sudo bash" >&2
  exit 1
fi

uninstall() {
  log "Uninstalling $APP_NAME service"
  if command -v systemctl >/dev/null 2>&1; then
    run systemctl disable --now "$APP" 2>/dev/null || true
  fi
  run rm -f "/etc/systemd/system/$APP.service" "/etc/systemd/system/$APP-banner.service"
  if command -v systemctl >/dev/null 2>&1; then run systemctl daemon-reload; fi
  if [ "$PURGE" = 1 ]; then
    log "Purging $INSTALL_DIR"
    run rm -rf "$INSTALL_DIR"
  else
    echo "Kept data/config in $INSTALL_DIR (re-run with --uninstall --purge to delete)."
  fi
  echo "$APP_NAME uninstalled."
  exit 0
}
[ "$UNINSTALL" = 1 ] && uninstall

# --- Distro detection: apt family first-class, others best-effort
DISTRO_ID="unknown"; DISTRO_LIKE=""
if [ -r /etc/os-release ]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  DISTRO_ID="${ID:-unknown}"; DISTRO_LIKE="${ID_LIKE:-}"
fi
PKG=""
case " $DISTRO_ID $DISTRO_LIKE " in
  *" debian "*|*" ubuntu "*|*" linuxmint "*) PKG="apt" ;;
  *" fedora "*|*" rhel "*|*" centos "*|*" rocky "*|*" almalinux "*) PKG="dnf" ;;
  *" arch "*|*" manjaro "*) PKG="pacman" ;;
  *" suse "*|*" opensuse "*) PKG="zypper" ;;
esac
[ -n "$PKG" ] || { command -v apt-get >/dev/null 2>&1 && PKG="apt"; }
[ -n "$PKG" ] || { command -v dnf >/dev/null 2>&1 && PKG="dnf"; }
[ -n "$PKG" ] || { command -v pacman >/dev/null 2>&1 && PKG="pacman"; }
[ -n "$PKG" ] || { command -v zypper >/dev/null 2>&1 && PKG="zypper"; }
log "Detected distro: $DISTRO_ID (package manager: ${PKG:-none})"
if [ -z "$PKG" ] && [ "$DRY_RUN" = 0 ]; then
  echo "Unsupported distro '$DISTRO_ID': no apt/dnf/pacman/zypper found." >&2
  echo "KirraNAS needs only Python 3.10+. Manual install:" >&2
  echo "  git clone https://github.com/$REPO.git && cd $APP && python3 app.py" >&2
  exit 1
fi

log "Installing packages (python3 $EXTRA_PKGS) via ${PKG:-dry-run}"
case "$PKG" in
  apt)
    export DEBIAN_FRONTEND=noninteractive
    run apt-get update -qq
    # shellcheck disable=SC2086
    run apt-get install -y -qq python3 ca-certificates curl tar samba samba-ad-dc krb5-user winbind ldb-tools nfs-kernel-server smartmontools btrfs-progs zfsutils-linux gdisk parted dosfstools ntfs-3g xfsprogs acl libpam0g keepassxc rclone python3-cryptography ffmpeg $EXTRA_PKGS ;;
  dnf)
    # shellcheck disable=SC2086
    run dnf install -y -q python3 ca-certificates curl tar ffmpeg $EXTRA_PKGS ;;
  pacman)
    # shellcheck disable=SC2086
    run pacman -Sy --noconfirm --needed python ca-certificates curl tar ffmpeg $EXTRA_PKGS ;;
  zypper)
    # shellcheck disable=SC2086
    run zypper --non-interactive install python3 ca-certificates curl tar ffmpeg $EXTRA_PKGS ;;
  *)
    echo "[dry-run] install python3 ca-certificates curl tar with distro package manager" ;;
esac

if [ "$WITH_DOCKER" = 1 ]; then
  if command -v docker >/dev/null 2>&1; then
    log "Docker already installed: $(docker --version 2>/dev/null || echo present)"
  else
    log "Installing Docker Engine + Compose (official convenience script)"
    if [ "$DRY_RUN" = 1 ]; then
      echo "[dry-run] curl -fsSL https://get.docker.com | sh"
    else
      curl -fsSL https://get.docker.com | sh
    fi
  fi
  if command -v systemctl >/dev/null 2>&1; then
    run systemctl enable --now docker || true
  fi
fi

# --- Fetch source: local checkout if beside this script, else GitHub tarball
SCRIPT_DIR=""
case "${BASH_SOURCE[0]:-}" in
  */*) SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd || true)" ;;
esac
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/app.py" ] && [ "${KIRRA_FORCE_DOWNLOAD:-0}" != 1 ]; then
  log "Installing from local checkout: $SCRIPT_DIR"
  SRC="$SCRIPT_DIR"
else
  TARBALL="https://github.com/$REPO/archive/refs/heads/$BRANCH.tar.gz"
  log "Downloading $APP_NAME from $TARBALL"
  if [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] curl -fsSL $TARBALL | tar -xz -C $STAGE --strip-components=1"
    SRC="$STAGE"
  else
    curl -fsSL "$TARBALL" | tar -xz -C "$STAGE" --strip-components=1
    SRC="$STAGE"
  fi
fi

# --- Install files, preserving existing config/state on update
log "Installing to $INSTALL_DIR"
run mkdir -p "$INSTALL_DIR"
KEEP="$(mktemp -d)"
for f in config.json state.json; do
  if [ -f "$INSTALL_DIR/$f" ]; then run cp -a "$INSTALL_DIR/$f" "$KEEP/$f"; fi
done
if [ "$DRY_RUN" = 0 ]; then
  # Copy app files (not VCS/caches); config.json restored afterwards.
  (cd "$SRC" && tar --exclude='./.git' --exclude='./__pycache__' \
      --exclude='./config.json' -cf - .) | (cd "$INSTALL_DIR" && tar -xf -)
  for f in config.json state.json; do
    if [ -f "$KEEP/$f" ]; then cp -a "$KEEP/$f" "$INSTALL_DIR/$f"; fi
  done
  if [ ! -f "$INSTALL_DIR/config.json" ] && [ -f "$INSTALL_DIR/config.example.json" ]; then
    cp "$INSTALL_DIR/config.example.json" "$INSTALL_DIR/config.json"
  fi
else
  echo "[dry-run] copy $SRC -> $INSTALL_DIR (preserving config.json/state.json)"
fi
rm -rf "$KEEP"

# --- Service user + permissions
if [ "$SERVICE_USER" != "root" ] && ! id "$SERVICE_USER" >/dev/null 2>&1; then
  log "Creating service user $SERVICE_USER"
  run useradd --system --home-dir "$INSTALL_DIR" --shell "$(command -v nologin || echo /usr/sbin/nologin)" "$SERVICE_USER" || true
fi
if [ "$SERVICE_USER" = "root" ]; then
  run chown -R root:root "$INSTALL_DIR" || true
else
  run chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR" || true
  echo "WARNING: service user is not root — storage pools and share apply will fail."
fi
if [ "$WITH_DOCKER" = 1 ] && getent group docker >/dev/null 2>&1; then
  run usermod -aG docker "$SERVICE_USER" || true
fi

# --- systemd service
log "Writing systemd service $APP.service"
if [ "$DRY_RUN" = 1 ]; then
  echo "[dry-run] write /etc/systemd/system/$APP.service (User=$SERVICE_USER, port $PORT)"
else
  cat > "/etc/systemd/system/$APP.service" <<UNIT
[Unit]
Description=$APP_NAME dashboard
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$SERVICE_USER
WorkingDirectory=$INSTALL_DIR
ExecStart=$(command -v python3 || echo /usr/bin/python3) $INSTALL_DIR/app.py --port $PORT
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
UNIT
fi

if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  run systemctl daemon-reload
  run systemctl enable "$APP"
  run systemctl restart "$APP"
  if [ "$DRY_RUN" = 0 ]; then
    for _ in 1 2 3 4 5 6 7 8 9 10; do
      if curl -kfsS -o /dev/null "https://127.0.0.1:$PORT/" 2>/dev/null; then break; fi
      sleep 1
    done
  fi
else
  echo "systemd not running here; start manually: python3 $INSTALL_DIR/app.py --port $PORT"
fi

# --- PAM service so portal login accepts host OS accounts
log "Installing PAM service (portal login = OS user)"
if [ "$DRY_RUN" = 1 ]; then
  echo "[dry-run] write /etc/pam.d/$APP"
elif [ -d /etc/pam.d ]; then
  if [ -f /etc/pam.d/common-auth ]; then
    printf '@include common-auth\n@include common-account\n' > "/etc/pam.d/$APP"
  elif [ -f /etc/pam.d/system-auth ]; then
    printf 'auth include system-auth\naccount include system-auth\n' > "/etc/pam.d/$APP"
  else
    printf 'auth required pam_unix.so\naccount required pam_unix.so\n' > "/etc/pam.d/$APP"
  fi
fi

# --- Alternative panels: Webmin + CasaOS are systemd services (not Docker).
# Enable them at boot and start now when installed; never fail the install.
if [ "$WITH_PANELS" = 1 ] && command -v systemctl >/dev/null 2>&1; then
  log "Enabling alternative panels at boot (Webmin, CasaOS — systemd services)"
  for unit in webmin casaos-message-bus casaos-user-service casaos-local-storage casaos-app-management casaos casaos-gateway; do
    if [ "$DRY_RUN" = 1 ]; then
      echo "[dry-run] systemctl enable --now $unit (if installed)"
    elif systemctl cat "$unit" >/dev/null 2>&1; then
      systemctl enable --now "$unit" || true
      echo "  $unit: $(systemctl is-enabled "$unit" 2>/dev/null || echo unknown), $(systemctl is-active "$unit" 2>/dev/null || echo unknown)"
    else
      echo "  $unit: not installed (skipped)"
    fi
  done
fi

# --- Login banner: branding + portal address on console before/after login
log "Installing login banner (portal address)"
if [ "$DRY_RUN" = 1 ]; then
  echo "[dry-run] install /etc/update-motd.d/99-kirranas + boot banner service + /etc/issue"
else
  mkdir -p /etc/update-motd.d
  cp "$INSTALL_DIR/scripts/kirranas-banner.sh" /etc/update-motd.d/99-kirranas 2>/dev/null || true
  chmod +x /etc/update-motd.d/99-kirranas "$INSTALL_DIR/scripts/kirranas-banner.sh" 2>/dev/null || true
  # Refresh /etc/issue at boot (after network) so the console shows the
  # KirraNAS OS banner and the real portal address before anyone logs in.
  cat > "/etc/systemd/system/$APP-banner.service" <<BANNER
[Unit]
Description=$APP_NAME console banner (portal address)
After=network-online.target
Wants=network-online.target
Before=getty@tty1.service

[Service]
Type=oneshot
ExecStart=/bin/sh $INSTALL_DIR/scripts/kirranas-banner.sh --issue
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
BANNER
  if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
    systemctl daemon-reload || true
    systemctl enable "$APP-banner" || true
    systemctl restart "$APP-banner" || true
  fi
  sh "$INSTALL_DIR/scripts/kirranas-banner.sh" --issue || true
fi

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
# kirranas hosts: hostname must resolve to LAN IP, not 127.0.1.1 (SSO)
if [ -n "$IP" ] && [ "$(id -u)" = 0 ]; then
  HN="$(hostname)"
  sed -i "/[[:space:]]$HN\([[:space:]]\|$\)/d" /etc/hosts 2>/dev/null || true
  echo "$IP $HN kirranas" >> /etc/hosts
fi
[ -n "$IP" ] || IP="<host>"
cat <<EOF

$APP_NAME installed.
  Dashboard : https://$IP:$PORT/  (self-signed certificate - accept the browser warning once)
  Service   : systemctl status $APP
  Logs      : journalctl -u $APP -f
  Update    : re-run this installer (config/state are preserved)
  Uninstall : sudo bash install.sh --uninstall

Sign in with your OS user (root or a sudo user), or create a portal admin on first open.
LAN only - never port-forward port $PORT; use the Remote Access wizard instead.
EOF
