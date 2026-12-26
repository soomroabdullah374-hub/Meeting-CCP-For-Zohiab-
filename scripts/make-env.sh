#!/usr/bin/env bash
# Creates .env from .env.example with fresh secrets. It never touches an existing .env.
set -euo pipefail
cd "$(dirname "$0")/.."
[ ! -f .env ] || { echo ".env exists already; nothing changed."; exit 0; }

HOST=${1:-}
LAN_IP=${2:-$(hostname -I 2>/dev/null | awk '{print $1}')}
[ -n "$HOST" ] || HOST="${LAN_IP//./-}.sslip.io"  # fallback 1 in section 5.1

fill() { awk -v k="$1" -v v="$2" 'index($0, k"=") == 1 { print k "=" v; next } { print }' .env > .env.new && mv .env.new .env; }

umask 077
cp .env.example .env
fill DJANGO_SECRET_KEY "$(openssl rand -hex 32)"
fill JWT_APP_SECRET "$(openssl rand -hex 32)"
fill FIELD_ENCRYPTION_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
fill PUBLIC_HOST "$HOST"
fill LAN_IP "$LAN_IP"
fill PANEL_URL "https://$HOST:9443"
fill JITSI_URL "https://$HOST:8443"
echo "Created .env for $HOST ($LAN_IP). Add your email to ADMIN_EMAILS."
