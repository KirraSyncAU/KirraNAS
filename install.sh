#!/bin/bash
# KirraNAS installer for Debian. Run as root on a fresh Debian system/VM.
set -e
echo "KirraNAS installer"
apt-get update
apt-get install -y python3
if command -v docker >/dev/null 2>&1; then
  echo "Docker found: $(docker --version)"
else
  echo "Docker not found. App store installs will write compose files only."
  echo "Install Docker: https://docs.docker.com/engine/install/debian/"
fi
mkdir -p /opt/kirranas/apps
cp -r app.py assets /opt/kirranas/
[ -f config.json ] && cp config.json /opt/kirranas/ || cp config.example.json /opt/kirranas/config.json
cat > /etc/systemd/system/kirranas.service <<'UNIT'
[Unit]
Description=KirraNAS dashboard
After=network.target
[Service]
WorkingDirectory=/opt/kirranas
ExecStart=/usr/bin/python3 /opt/kirranas/app.py
Restart=on-failure
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now kirranas
echo "KirraNAS running on port 8768 (LAN only — do not port-forward without login/SSL)."
