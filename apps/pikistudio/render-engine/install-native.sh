#!/usr/bin/env bash
# PikiStudio render engine — native systemd install (Debian/Ubuntu/Mint).
# Concept and creation: Arib Mahmud. MIT licence.
#
#   sudo bash install-native.sh [--token SECRET]
#
# Installs pikirender.py to /opt/pikistudio-render, runs it as a
# loopback-only systemd service on 127.0.0.1:8771, and prints the
# KirraNAS config.json snippet that points KirraNAS at it.
# KirraNAS's built-in engine needs none of this — use native only if
# you want rendering in its own service (e.g. CPU limits via systemd).
set -euo pipefail
TOKEN="${PIKI_RENDER_TOKEN:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    --token) TOKEN="${2:?--token needs a value}"; shift ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done
[ "$(id -u)" = 0 ] || { echo "Run with sudo." >&2; exit 1; }
SRC="$(cd "$(dirname "$0")/.." && pwd)"
[ -f "$SRC/pikirender.py" ] || { echo "pikirender.py not found beside render-engine/" >&2; exit 1; }
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "Installing ffmpeg + python3..."
  apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg python3 fonts-dejavu-core
fi
[ -n "$TOKEN" ] || TOKEN="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
mkdir -p /opt/pikistudio-render/fonts /var/lib/pikistudio-render
cp "$SRC/pikirender.py" /opt/pikistudio-render/
cp "$SRC/fonts/Inter-Bold.ttf.b64" /opt/pikistudio-render/fonts/ 2>/dev/null || true
printf 'PIKI_RENDER_TOKEN=%s\n' "$TOKEN" > /etc/pikistudio-render.env
chmod 600 /etc/pikistudio-render.env
cat > /etc/systemd/system/pikistudio-render.service <<UNIT
[Unit]
Description=PikiStudio render engine (Python + FFmpeg, loopback only)
After=network.target

[Service]
Type=simple
EnvironmentFile=/etc/pikistudio-render.env
ExecStart=$(command -v python3) /opt/pikistudio-render/pikirender.py --serve --host 127.0.0.1 --port 8771 --root /srv --root /mnt --root /home --data-dir /var/lib/pikistudio-render
Restart=on-failure
RestartSec=3
Nice=10

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now pikistudio-render
sleep 1
curl -fsS -H "X-Piki-Token: $TOKEN" http://127.0.0.1:8771/api/pikistudio/render/health || true
echo
echo "PikiStudio render service installed (127.0.0.1:8771, loopback only)."
echo "Point KirraNAS at it — add to KirraNAS config.json and restart kirranas:"
echo "  \"pikistudio_render\": {\"mode\": \"native\", \"url\": \"http://127.0.0.1:8771\", \"token\": \"$TOKEN\"}"
echo "Remove that block (or set mode builtin) to go back to the built-in engine."
