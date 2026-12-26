#!/usr/bin/env bash
# Fetches the pinned docker-jitsi-meet release and writes its .env (plan, section 5.3).
# Run it again after changing ../.env: passwords that exist are kept.
set -euo pipefail
cd "$(dirname "$0")"

VERSION=${JITSI_VERSION:-stable-11509-2}
DIR=docker-jitsi-meet

[ -f ../.env ] || { echo "Create .env first: make env"; exit 1; }
read_env() { sed -n "s/^$1=\([^#]*\).*/\1/p" ../.env | tail -1 | sed 's/[[:space:]]*$//'; }

if [ ! -d "$DIR" ]; then
  echo "Fetching docker-jitsi-meet $VERSION"
  mkdir "$DIR"
  curl -fsSL "https://github.com/jitsi/docker-jitsi-meet/archive/refs/tags/$VERSION.tar.gz" |
    tar -xz -C "$DIR" --strip-components=1
fi
if [ ! -f "$DIR/.env" ]; then
  cp "$DIR/env.example" "$DIR/.env"
  (cd "$DIR" && ./gen-passwords.sh && rm -f .env.bak)
fi

set_env() {
  local file="$DIR/.env"
  grep -v "^$1=" "$file" > "$file.new" || true
  printf '%s=%s\n' "$1" "$2" >> "$file.new"
  mv "$file.new" "$file"
}

SECRET=$(read_env JWT_APP_SECRET)
[ "${#SECRET}" -ge 32 ] || { echo "JWT_APP_SECRET in .env needs 32 characters or more"; exit 1; }
ADVERTISE=$(read_env LAN_IP)
if [ "$(read_env EDGE_ENABLED)" = 1 ]; then ADVERTISE="$(read_env EDGE_PUBLIC_IP),$ADVERTISE"; fi
[ -n "$ADVERTISE" ] || { echo "Set LAN_IP in .env to this computer's address on the Wi-Fi"; exit 1; }

set_env COMPOSE_PROJECT_NAME ccp-jitsi
set_env JITSI_IMAGE_VERSION "${JITSI_IMAGE_VERSION:-$VERSION}"
set_env CONFIG "$PWD/config"
set_env PUBLIC_URL "$(read_env JITSI_URL)"
set_env JVB_ADVERTISE_IPS "$ADVERTISE"
# Caddy does HTTPS. Jitsi's own ports stay on this computer.
set_env DISABLE_HTTPS 1
set_env ENABLE_HTTP_REDIRECT 0
set_env HTTP_PORT 127.0.0.1:8000
set_env HTTPS_PORT 127.0.0.1:8444

set_env ENABLE_AUTH 1
set_env ENABLE_GUESTS 0
set_env AUTH_TYPE jwt
set_env JWT_APP_ID "$(read_env JWT_APP_ID)"
set_env JWT_APP_SECRET "$SECRET"
set_env JWT_ACCEPTED_ISSUERS "$(read_env JWT_APP_ID)"
set_env JWT_ACCEPTED_AUDIENCES "$(read_env JWT_APP_ID)"
set_env JWT_ALLOW_EMPTY 0
set_env XMPP_MUC_MODULES token_affiliation
# Tells everyone in the room which signed identity each person has. The agent needs it to know the host.
set_env XMPP_MODULES presence_identity
set_env ENABLE_AUTO_OWNER 0
set_env WHITEBOARD_COLLAB_SERVER_URL_BASE http://whiteboard.meet.jitsi

if [ -n "$(read_env TURN_CREDENTIALS)" ]; then
  HOST=$(read_env TURN_HOST)
  set_env TURN_CREDENTIALS "$(read_env TURN_CREDENTIALS)"
  set_env TURN_HOST "$HOST"
  set_env TURN_PORT 3478
  set_env TURNS_HOST "$HOST"
  set_env TURNS_PORT 5349
  set_env TURN_TRANSPORT udp,tcp
fi
chmod 600 "$DIR/.env"
# Jitsi's containers run as user 1000 and need to write to these folders. Their parent is
# closed to other users of this computer, because it holds Jitsi's own passwords.
mkdir -p config && chmod 700 config
sed -n 's/.*- ${CONFIG}\/\([^:]*\):.*/\1/p' "$DIR/docker-compose.yml" | sort -u | while read -r folder; do
  mkdir -p "config/$folder"
  [ "$(id -u)" = 1000 ] || chmod 777 "config/$folder"
done
echo "Jitsi is configured for $(read_env JITSI_URL). Start it with: make jitsi"
