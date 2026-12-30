#!/usr/bin/env bash
# KirraNAS installer (one command). Supported: Debian, Ubuntu, Linux Mint (apt);
# best-effort: Fedora/RHEL/Rocky/Alma (dnf), Arch/Manjaro (pacman), openSUSE (zypper).
#
#   curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash
#   curl -fsSL https://raw.githubusercontent.com/KirraSyncAU/KirraNAS/main/install.sh | sudo bash -s -- --with-docker
#
# Idempotent: safe to re-run to update. Existing config.json/state are kept.
# Docker is installed by default so the app store works out of the box; use --no-docker to skip it.
# KirraNAS own System Tools built in; CasaOS/Webmin/Cosmos are NOT installed.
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
WITH_PANELS="0"  # CasaOS/Webmin/Cosmos removed (Rasel 27 Dec): System Tools is KirraNAS own; --with-panels is legacy opt-in only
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
  --with-panels   Legacy opt-in: also install CasaOS + Webmin (not installed by default)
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

START_TS=$(date +%s)
log() { printf '\n==> [%ss] %s\n' "$(( $(date +%s) - START_TS ))" "$*"; }
# Container (LXC) fast path (Rasel 30 Dec: LXC install taking so long):
# the full bare-metal package set (Samba AD DC, NFS kernel server,
# KeePassXC, CUPS, storage tools...) is hundreds of MB, mostly unusable
# or slow inside an unprivileged LXC, and -qq hid all progress so it
# looked hung. In a container install the slim core now; heavy optional
# packages install on first use / with KIRRA_FULL_PACKAGES=1.
IN_CONTAINER=0
[ "${KIRRA_CONTAINER:-0}" = 1 ] && IN_CONTAINER=1
command -v systemd-detect-virt >/dev/null 2>&1 && systemd-detect-virt --container >/dev/null 2>&1 && IN_CONTAINER=1
[ -e /run/.containerenv ] && IN_CONTAINER=1
grep -qa '^container=' /proc/1/environ 2>/dev/null && IN_CONTAINER=1
apt_update_fresh() {
  # Skip a second apt-get update when lists are <1h old (the LXC creator
  # already updated; repeating it was minutes of silence).
  local newest
  newest=$(find /var/lib/apt/lists -maxdepth 1 -name '*_Packages*' -printf '%T@\n' 2>/dev/null | sort -n | tail -1)
  [ -n "$newest" ] && [ $(( $(date +%s) - ${newest%.*} )) -lt 3600 ]
}
portal_answers() {
  # Any HTTP response (200/302/401) proves portal listening; curl -k for self-signed.
  curl -ksS -o /dev/null --max-time 3 "https://127.0.0.1:$PORT/" 2>/dev/null \
    || curl -sS -o /dev/null --max-time 3 "http://127.0.0.1:$PORT/" 2>/dev/null
}
verify_portal() {
  # $1 = seconds to wait. Never claim success on a dead portal
  # (Rasel Mint VM 25 Dec 2026: installer printed success, browser timed out).
  local wait_s="${1:-90}" i
  [ "$DRY_RUN" = 1 ] && { echo "[dry-run] verify portal answers on https://127.0.0.1:$PORT (wait ${wait_s}s)"; return 0; }
  for i in $(seq 1 "$wait_s"); do
    if portal_answers; then echo "  Portal answering on https://127.0.0.1:$PORT/ (after ${i}s)"; return 0; fi
    sleep 1
  done
  echo "ERROR: KirraNAS portal is NOT answering on port $PORT after ${wait_s}s." >&2
  systemctl status "$APP" --no-pager -l 2>&1 | head -30 >&2 || true
  journalctl -u "$APP" -n 40 --no-pager 2>&1 >&2 || true
  ss -tlnp 2>/dev/null | grep -E ":$PORT\\b" >&2 || echo "  Nothing listening on $PORT (ss)." >&2
  cat >&2 <<RECOVERY
Recovery (run on this machine):
  sudo systemctl restart kirranas
  systemctl status kirranas --no-pager
  journalctl -u kirranas -n 50 --no-pager
  curl -k https://127.0.0.1:$PORT/
  ss -tlnp | grep $PORT
  hostname -I   # confirm the IP you open in the browser is current
If curl works locally but the browser times out, the firewall is dropping it:
  sudo ufw allow $PORT/tcp && sudo ufw status
RECOVERY
  return 1
}
open_firewall() {
  [ "$DRY_RUN" = 1 ] && { echo "[dry-run] if ufw/firewalld active, allow $PORT/tcp + HTTPS app proxies 8443:8486,8500:8599"; return 0; }
  if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -qi '^Status: active'; then
    log "Firewall (ufw) is active — allowing KirraNAS $PORT/tcp and HTTPS app proxies 8443:8486,8500:8599/tcp (LAN)"
    ufw allow "$PORT/tcp" comment 'KirraNAS portal' || true
    ufw allow 8443:8486/tcp comment 'KirraNAS HTTPS app proxies' || true
    ufw allow 8500:8599/tcp comment 'KirraNAS custom-app HTTPS proxies' || true
  fi
  if command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
    log "Firewall (firewalld) is active — allowing KirraNAS $PORT/tcp and HTTPS app proxies 8443-8486,8500-8599/tcp"
    firewall-cmd --permanent --add-port="$PORT/tcp" >/dev/null 2>&1 || true
    firewall-cmd --permanent --add-port=8443-8486/tcp >/dev/null 2>&1 || true
    firewall-cmd --permanent --add-port=8500-8599/tcp >/dev/null 2>&1 || true
    firewall-cmd --reload >/dev/null 2>&1 || true
  fi
}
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

log "Installing packages (python3 + ffmpeg for the PikiStudio render engine $EXTRA_PKGS) via ${PKG:-dry-run}"
case "$PKG" in
  apt)
    export DEBIAN_FRONTEND=noninteractive
    if apt_update_fresh; then log "Package lists are fresh (<1h) — skipping apt-get update"; else run apt-get update; fi
    if [ "$IN_CONTAINER" = 1 ] && [ "${KIRRA_FULL_PACKAGES:-0}" != 1 ]; then
      log "Container/LXC detected — slim core packages (portal first; heavy Samba/NFS/AD/CUPS/storage tools install on first use, or re-run with KIRRA_FULL_PACKAGES=1)"
      # shellcheck disable=SC2086
      run apt-get install -y -o Dpkg::Progress-Fancy=1 python3 ca-certificates curl tar util-linux acl libpam0g rclone python3-cryptography ffmpeg fonts-dejavu-core smartmontools btrfs-progs gdisk parted dosfstools e2fsprogs hdparm $EXTRA_PKGS
    else
      # shellcheck disable=SC2086
      run apt-get install -y -o Dpkg::Progress-Fancy=1 python3 ca-certificates curl tar samba samba-ad-dc krb5-user winbind ldb-tools nfs-kernel-server smartmontools btrfs-progs zfsutils-linux gdisk parted dosfstools ntfs-3g xfsprogs e2fsprogs exfatprogs f2fs-tools hdparm mdadm lvm2 cryptsetup-bin nvme-cli quota util-linux acl libpam0g keepassxc rclone python3-cryptography ffmpeg fonts-dejavu-core cups cups-client avahi-utils avahi-daemon $EXTRA_PKGS
    fi ;;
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
    if [ "$IN_CONTAINER" = 1 ] && [ "$PKG" = apt ]; then
      # get.docker.com re-runs apt update + adds a repo inside LXC (slow,
      # silent). Debian's docker.io + compose plugin is one apt transaction.
      log "Installing Docker from Debian packages (docker.io + compose) — container fast path"
      run apt-get install -y -o Dpkg::Progress-Fancy=1 docker.io docker-compose-v2 || run apt-get install -y docker.io docker-compose
    else
      log "Installing Docker Engine + Compose (official convenience script)"
      if [ "$DRY_RUN" = 1 ]; then
        echo "[dry-run] curl -fsSL https://get.docker.com | sh"
      else
        curl -fsSL https://get.docker.com | sh
      fi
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
  open_firewall
  verify_portal 90 || exit 1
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

# --- Optional upstream panels: CasaOS + Webmin are systemd services
# (not Docker), installed ONLY with the legacy --with-panels opt-in —
# never by default and not recommended; KirraNAS own System Tools are
# primary. Upstream installers, credited — never forked. A panel
# failure warns but never loses the KirraNAS install itself.
PANEL_WEBMIN="skipped (default; --with-panels to opt in)"
PANEL_CASAOS="skipped (default; --with-panels to opt in)"
panel_progress() { printf '  [%s/4] %s\n' "$1" "$2"; }
unit_exists() { command -v systemctl >/dev/null 2>&1 && systemctl cat "$1" >/dev/null 2>&1; }

install_webmin() {
  panel_progress 1 "Webmin: checking"
  if unit_exists webmin; then
    echo "  Webmin already installed."
  elif [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] download official webmin-setup-repo.sh, run it with --force, then install webmin package"
  else
    case "$PKG" in
      apt|dnf|zypper)
        panel_progress 2 "Webmin: adding official Webmin repository"
        local tmp; tmp="$(mktemp -d)"
        if ! curl -fsSL https://raw.githubusercontent.com/webmin/webmin/master/webmin-setup-repo.sh -o "$tmp/webmin-setup-repo.sh"; then
          echo "  WARNING: could not download Webmin repository setup script." >&2
          rm -rf "$tmp"; PANEL_WEBMIN="FAILED (download) — re-run installer to retry"; return 0
        fi
        if ! sh "$tmp/webmin-setup-repo.sh" --force; then
          echo "  WARNING: Webmin repository setup failed." >&2
          rm -rf "$tmp"; PANEL_WEBMIN="FAILED (repository setup) — re-run installer to retry"; return 0
        fi
        rm -rf "$tmp"
        panel_progress 3 "Webmin: installing package (this can take a few minutes)"
        local ok=1
        case "$PKG" in
          apt) apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --install-recommends webmin || ok=0 ;;
          dnf) dnf install -y webmin || ok=0 ;;
          zypper) zypper --non-interactive install webmin || ok=0 ;;
        esac
        if [ "$ok" != 1 ] || ! unit_exists webmin; then
          echo "  WARNING: Webmin package install did not complete." >&2
          PANEL_WEBMIN="FAILED (package install) — re-run installer to retry"; return 0
        fi
        ;;
      *)
        echo "  WARNING: Webmin auto-install is not supported with package manager '${PKG:-none}'." >&2
        PANEL_WEBMIN="not supported on this distro — install Webmin manually"
        return 0 ;;
    esac
  fi
  panel_progress 4 "Webmin: enabling at boot and starting"
  if [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] systemctl enable --now webmin"
    PANEL_WEBMIN="would install + enable (https://<host>:10000)"
  elif unit_exists webmin; then
    systemctl daemon-reload || true
    systemctl enable --now webmin || true
    PANEL_WEBMIN="$(systemctl is-enabled webmin 2>/dev/null || echo unknown), $(systemctl is-active webmin 2>/dev/null || echo unknown) — https://<host>:10000"
    echo "  webmin: $PANEL_WEBMIN"
  else
    PANEL_WEBMIN="FAILED (service missing) — re-run installer to retry"
  fi
}

install_casaos() {
  panel_progress 1 "CasaOS: checking"
  local arch; arch="$(uname -m)"
  case "$arch" in
    x86_64|amd64|aarch64|arm64|armv7l|armv7*) ;;
    *)
      echo "  CasaOS does not support architecture '$arch' (32-bit NAS-only mode); skipping CasaOS."
      PANEL_CASAOS="unsupported on $arch (CasaOS needs amd64/arm64/armv7)"
      return 0 ;;
  esac
  if [ "$WITH_DOCKER" != 1 ] && ! command -v docker >/dev/null 2>&1; then
    echo "  CasaOS needs Docker, but --no-docker was given; skipping CasaOS."
    PANEL_CASAOS="skipped (needs Docker; --no-docker given)"
    return 0
  fi
  if unit_exists casaos-gateway; then
    echo "  CasaOS already installed."
  elif [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] download official CasaOS installer https://get.casaos.io and run it"
  else
    panel_progress 2 "CasaOS: downloading official installer"
    local tmp; tmp="$(mktemp -d)"
    if ! curl -fsSL https://get.casaos.io -o "$tmp/casaos-install.sh"; then
      echo "  WARNING: could not download CasaOS installer." >&2
      rm -rf "$tmp"; PANEL_CASAOS="FAILED (download) — re-run installer to retry"; return 0
    fi
    panel_progress 3 "CasaOS: installing services (this can take a few minutes)"
    if ! bash "$tmp/casaos-install.sh"; then
      echo "  WARNING: CasaOS installer reported a failure." >&2
      rm -rf "$tmp"; PANEL_CASAOS="FAILED (upstream installer) — re-run installer to retry"; return 0
    fi
    rm -rf "$tmp"
    if ! unit_exists casaos-gateway; then
      echo "  WARNING: CasaOS services were not found after install." >&2
      PANEL_CASAOS="FAILED (services missing) — re-run installer to retry"; return 0
    fi
  fi
  # CasaOS gateway port lives in /etc/casaos/gateway.ini as `port=` under
  # [gateway] (default 80). An earlier KirraNAS installer wrote the wrong
  # key HttpPort=3868, which CasaOS ignores — gateway stayed on 80 while
  # the portal waited on 3868 (Mint VM, 25 Dec 2026). Set the real key,
  # drop stray HttpPort lines. KirraNAS fronts it HTTPS 8447; HTTP 3868
  # stays LAN fallback.
  if [ "$DRY_RUN" = 0 ] && [ -f /etc/casaos/gateway.ini ]; then
    sed -i '/^[[:space:]]*HttpPort[[:space:]]*=/Id' /etc/casaos/gateway.ini || true
    if grep -q '^[[:space:]]*port[[:space:]]*=' /etc/casaos/gateway.ini; then
      sed -i 's/^[[:space:]]*port[[:space:]]*=.*/port=3868/' /etc/casaos/gateway.ini || true
    elif grep -q '^\[gateway\]' /etc/casaos/gateway.ini; then
      sed -i '/^\[gateway\]/a port=3868' /etc/casaos/gateway.ini || true
    else
      printf '\n[gateway]\nport=3868\n' >> /etc/casaos/gateway.ini || true
    fi
    echo "  CasaOS gateway.ini: $(grep -E '^[[:space:]]*port[[:space:]]*=' /etc/casaos/gateway.ini | head -1)"
  fi
  # Silence harmless PIDFile=/var/run legacy warning with a drop-in.
  if [ "$DRY_RUN" = 0 ] && systemctl show casaos-gateway -p PIDFile 2>/dev/null | grep -q '/var/run/'; then
    mkdir -p /etc/systemd/system/casaos-gateway.service.d
    printf '[Service]\nPIDFile=\nPIDFile=/run/casaos/gateway.pid\n' \
      > /etc/systemd/system/casaos-gateway.service.d/kirranas-pidfile.conf
    systemctl daemon-reload || true
  fi
  panel_progress 4 "CasaOS: enabling at boot and starting (port 3868)"
  if [ "$DRY_RUN" = 1 ]; then
    echo "[dry-run] set CasaOS gateway [gateway] port=3868 in /etc/casaos/gateway.ini; systemctl enable --now casaos-* units (gateway last)"
    PANEL_CASAOS="would install + enable (https://<host>:8447 via KirraNAS proxy; http://<host>:3868 LAN fallback)"
  else
    systemctl daemon-reload || true
    for unit in casaos-message-bus casaos-user-service casaos-local-storage casaos-app-management casaos casaos-gateway; do
      if unit_exists "$unit"; then
        systemctl enable --now "$unit" || true
        echo "  $unit: $(systemctl is-enabled "$unit" 2>/dev/null || echo unknown), $(systemctl is-active "$unit" 2>/dev/null || echo unknown)"
      else
        echo "  $unit: not present after CasaOS install (check CasaOS installer output above)"
      fi
    done
    # Gateway reads gateway.ini at start; restart LAST so 3868 takes effect,
    # then verify it actually answers (small VMs can take a while).
    systemctl restart casaos-gateway 2>/dev/null || true
    casa_ok=""
    for i in $(seq 1 30); do
      if curl -fsS -o /dev/null --max-time 2 http://127.0.0.1:3868/ 2>/dev/null \
         || curl -s -o /dev/null --max-time 2 http://127.0.0.1:3868/; then casa_ok=1; break; fi
      sleep 2
    done
    if [ -n "$casa_ok" ]; then
      echo "  CasaOS answering on http://127.0.0.1:3868"
      PANEL_CASAOS="$(systemctl is-enabled casaos-gateway 2>/dev/null || echo unknown), $(systemctl is-active casaos-gateway 2>/dev/null || echo unknown), port 3868 answering — https://<host>:8447 via KirraNAS proxy; http://<host>:3868 LAN fallback"
    else
      echo "  WARNING: CasaOS gateway not answering on 3868 yet. Check: grep port /etc/casaos/gateway.ini; ss -tlnp | grep casaos; journalctl -u casaos-gateway -n 30" >&2
      PANEL_CASAOS="installed but port 3868 NOT answering yet — in KirraNAS press Restart on CasaOS (auto-repairs gateway port), or check journalctl -u casaos-gateway"
    fi
  fi
}

if [ "$WITH_PANELS" = 1 ]; then
  log "Installing optional upstream panels (legacy --with-panels opt-in): CasaOS + Webmin"
  install_casaos
  install_webmin
  echo "  Panels summary:"
  echo "    CasaOS: $PANEL_CASAOS"
  echo "    Webmin: $PANEL_WEBMIN"
else
  log "Optional upstream panels not installed (KirraNAS own System Tools built in)"
fi

# --- Network repair: ISO installs before 27 Dec 2026 booted with no
# DHCP config at all (live-config only configured the live overlay).
# If nothing manages the wired interfaces (no NetworkManager, no
# networkd .network file, no ifupdown dhcp/static stanza), configure
# systemd-networkd DHCP. Systems with working network management
# (Mint/Ubuntu NetworkManager, existing static config) are untouched.
if [ "$DRY_RUN" = 1 ]; then
  echo "[dry-run] if no network manager config exists, write /etc/systemd/network/20-kirranas-dhcp.network (DHCP) and enable systemd-networkd/resolved"
elif [ "$(id -u)" = 0 ] && command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ] \
     && ! command -v nmcli >/dev/null 2>&1 \
     && { ! ls /etc/systemd/network/*.network >/dev/null 2>&1 \
          || ! systemctl is-enabled systemd-networkd >/dev/null 2>&1; } \
     && ! grep -qsE '^[[:space:]]*iface[[:space:]]+[^[:space:]]+[[:space:]]+inet[[:space:]]+(dhcp|static)' \
          /etc/network/interfaces /etc/network/interfaces.d/* 2>/dev/null; then
  log "No network configuration found — setting up DHCP (systemd-networkd)"
  if [ ! -e /usr/lib/systemd/systemd-networkd ] && [ ! -e /lib/systemd/systemd-networkd ] \
     && command -v apt-get >/dev/null 2>&1; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y systemd systemd-resolved || true
  fi
  if [ -e /usr/lib/systemd/systemd-networkd ] || [ -e /lib/systemd/systemd-networkd ]; then
    mkdir -p /etc/systemd/network
    cat > /etc/systemd/network/20-kirranas-dhcp.network <<'NETEOF'
[Match]
Name=en* eth*

[Network]
DHCP=yes
IPv6AcceptRA=yes
NETEOF
    mkdir -p /etc/systemd/system/systemd-networkd-wait-online.service.d
    cat > /etc/systemd/system/systemd-networkd-wait-online.service.d/kirranas.conf <<'NETEOF'
[Service]
ExecStart=
ExecStart=/usr/lib/systemd/systemd-networkd-wait-online --any --timeout=30
NETEOF
    mkdir -p /etc/systemd/system-preset
    printf 'enable systemd-networkd.service\nenable systemd-resolved.service\nenable systemd-networkd-wait-online.service\n' \
      > /etc/systemd/system-preset/10-kirranas.preset
    systemctl enable --now systemd-networkd systemd-resolved systemd-networkd-wait-online 2>/dev/null || true
    if systemctl is-enabled systemd-resolved >/dev/null 2>&1; then
      ln -sf ../run/systemd/resolve/stub-resolv.conf /etc/resolv.conf || true
    fi
  fi
fi

# --- Login-loop repair: ISO installs before 27 Dec 2026 could have
# / (and /opt) mode 770 from the ISO build chroot. Non-root users then
# cannot traverse /, dbus dies (200/CHDIR), pam_systemd cannot reach
# the system bus and console login loops back to the banner even with
# the correct password; missing ssh host keys also stop ssh starting.
if [ "$DRY_RUN" = 1 ]; then
  echo "[dry-run] chmod 755 / /opt if needed, generate ssh host keys if missing, restart dbus/ssh if repaired"
elif [ "$(id -u)" = 0 ]; then
  _repaired=0
  for _d in / /opt; do
    _m="$(stat -c %a "$_d" 2>/dev/null || echo 755)"
    case "$_m" in *[0246]) chmod 755 "$_d" && _repaired=1 ;; esac
  done
  if ! ls /etc/ssh/ssh_host_*_key >/dev/null 2>&1 && command -v ssh-keygen >/dev/null 2>&1; then
    ssh-keygen -A >/dev/null 2>&1 && _repaired=1
  fi
  if [ "$_repaired" = 1 ]; then
    log "Repaired root directory permissions / ssh host keys (login loop fix)"
    systemctl restart dbus ssh 2>/dev/null || true
  fi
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

# Panels/Docker installs can disturb networking or the service; prove the
# portal still answers at the very end, restart once if not, else fail loudly.
if [ "$DRY_RUN" = 0 ] && command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  if ! portal_answers; then
    log "Portal not answering after panel install — restarting $APP"
    systemctl restart "$APP" || true
  fi
  verify_portal 90 || exit 1
fi
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
# kirranas hosts: hostname must resolve to LAN IP, not 127.0.1.1 (SSO)
if [ -n "$IP" ] && [ "$(id -u)" = 0 ] && [ "$DRY_RUN" = 0 ]; then
  HN="$(hostname)"
  sed -i "/[[:space:]]$HN\([[:space:]]\|$\)/d" /etc/hosts 2>/dev/null || true
  echo "$IP $HN kirranas" >> /etc/hosts
fi
[ -n "$IP" ] || IP="<host>"
cat <<EOF

$APP_NAME installed.
  Dashboard : https://$IP:$PORT/  (self-signed certificate - accept the browser warning once)
  CasaOS    : https://$IP:8447/  (KirraNAS HTTPS proxy, same certificate; $PANEL_CASAOS)
              LAN fallback only: http://$IP:3868/ — never port-forward CasaOS
  Webmin    : https://$IP:10000/  ($PANEL_WEBMIN)
  Service   : systemctl status $APP
  Logs      : journalctl -u $APP -f
  Update    : re-run this installer (config/state are preserved)
  Uninstall : sudo bash install.sh --uninstall

Sign in with your OS user (root or a sudo user), or create a portal admin on first open.
LAN only - never port-forward port $PORT; use the Remote Access wizard instead.
EOF
