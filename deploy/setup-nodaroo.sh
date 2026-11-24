#!/usr/bin/env bash
# One-shot provisioning for a fresh Ubuntu VM. Run from /opt/viral-clipper.
set -euo pipefail
APP=/opt/viral-clipper

if [ "$(id -u)" -ne 0 ]; then
  echo "run as root: sudo bash deploy/setup-nodaroo.sh" >&2
  exit 1
fi

apt-get update -y
DEBIAN_FRONTEND=noninteractive apt-get install -y \
  ffmpeg python3 python3-venv python3-pip curl ca-certificates rsync

# apt's yt-dlp is too old for YouTube; use the release binary
curl -fsSL https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp \
  -o /usr/local/bin/yt-dlp
chmod +x /usr/local/bin/yt-dlp

timedatectl set-timezone Asia/Kolkata || true

cd "$APP"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -e .

install -m 0644 deploy/viral-clipper.service /etc/systemd/system/viral-clipper.service
install -m 0644 deploy/viral-clipper.timer /etc/systemd/system/viral-clipper.timer
systemctl daemon-reload
systemctl enable --now viral-clipper.timer

if [ ! -f "$APP/.env" ]; then
  cp "$APP/.env.example" "$APP/.env"
  chmod 600 "$APP/.env"
  echo "created $APP/.env — fill it in, then: systemctl start viral-clipper.service"
fi

systemctl list-timers viral-clipper.timer --no-pager
