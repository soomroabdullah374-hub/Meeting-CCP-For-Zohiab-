#!/usr/bin/env bash
# Prepares a new Debian or Ubuntu VPS (plan, section 5.2). Run it as root in this folder:
#     ./setup.sh
# It is safe to run again after changing .env.
set -euo pipefail
cd "$(dirname "$0")"

[ "$(id -u)" = 0 ] || { echo "Run this as root"; exit 1; }
[ -f .env ] || { echo "Copy .env.example to .env and fill it in"; exit 1; }
chmod 600 .env
read_env() { sed -n "s/^$1=//p" .env | tail -1 | tr -d '[:space:]'; }
DOMAIN=$(read_env DOMAIN)
PUBLIC_IP=$(read_env PUBLIC_IP)
LAPTOP_PUBLIC_KEY=$(read_env LAPTOP_PUBLIC_KEY)
TURN_CREDENTIALS=$(read_env TURN_CREDENTIALS)
[[ "$DOMAIN" =~ ^[a-z0-9.-]+\.[a-z]+$ ]] || { echo "DOMAIN in .env is not a domain name"; exit 1; }
[[ "$PUBLIC_IP" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || { echo "PUBLIC_IP in .env is not an IPv4 address"; exit 1; }
[[ "$LAPTOP_PUBLIC_KEY" =~ ^[A-Za-z0-9+/]{43}=$ ]] || { echo "LAPTOP_PUBLIC_KEY in .env is not a WireGuard key"; exit 1; }
[[ "$TURN_CREDENTIALS" =~ ^[A-Za-z0-9]{32,}$ ]] || { echo "TURN_CREDENTIALS needs 32 letters and digits or more"; exit 1; }
# Passwords are switched off below. Without a key nobody could get in again.
KEYS=$(eval echo "~${SUDO_USER:-root}")/.ssh/authorized_keys
[ -s "$KEYS" ] || { echo "Add your SSH key to $KEYS first"; exit 1; }

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -qy wireguard nftables unattended-upgrades docker.io
docker compose version >/dev/null 2>&1 || apt-get install -qy docker-compose-v2 || apt-get install -qy docker-compose-plugin

fill() {
  sed -e "s|@DOMAIN@|$DOMAIN|g" -e "s|@PUBLIC_IP@|$PUBLIC_IP|g" -e "s|@TURN_CREDENTIALS@|$TURN_CREDENTIALS|g" \
    -e "s|@LAPTOP_PUBLIC_KEY@|$LAPTOP_PUBLIC_KEY|g" -e "s|@PRIVATE_KEY@|${PRIVATE_KEY:-}|g" "$1"
}

# SSH with keys only, and security updates without asking
printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin prohibit-password\n' \
  > /etc/ssh/sshd_config.d/00-ccp.conf
sshd -t && systemctl reload ssh
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
  > /etc/apt/apt.conf.d/20auto-upgrades

# The containers use the server's network, so Docker needs no firewall rules of its own.
# Its default ones would drop the forwarded media.
if [ ! -f /etc/docker/daemon.json ]; then
  mkdir -p /etc/docker
  echo '{ "iptables": false, "ip6tables": false }' > /etc/docker/daemon.json
  systemctl restart docker
  iptables -P FORWARD ACCEPT 2>/dev/null || true
elif ! grep -q '"iptables": *false' /etc/docker/daemon.json; then
  echo "Set \"iptables\": false in /etc/docker/daemon.json and run this again"; exit 1
fi

# The tunnel
umask 077
[ -f /etc/wireguard/ccp.key ] || wg genkey > /etc/wireguard/ccp.key
PRIVATE_KEY=$(cat /etc/wireguard/ccp.key)
fill wg0.vps.conf > /etc/wireguard/wg0.conf
systemctl enable -q wg-quick@wg0
systemctl restart wg-quick@wg0

# Firewall and forwarding
echo 'net.ipv4.ip_forward = 1' > /etc/sysctl.d/60-ccp.conf
sysctl -q -p /etc/sysctl.d/60-ccp.conf
fill nftables.conf > /etc/nftables.conf
nft -c -f /etc/nftables.conf
systemctl enable -q nftables
nft -f /etc/nftables.conf

# HTTPS first: coturn uses the same certificate
mkdir -p data/caddy data/caddy-config
fill turnserver.conf > data/turnserver.conf
chown -R 1000:1000 data
docker compose up -d caddy
CERT=data/caddy/caddy/certificates/acme-v02.api.letsencrypt.org-directory/meet.$DOMAIN/meet.$DOMAIN.crt
echo "Waiting for the certificate of meet.$DOMAIN"
for _ in $(seq 60); do [ -s "$CERT" ] && break; sleep 2; done
[ -s "$CERT" ] || { echo "No certificate yet. Does meet.$DOMAIN point to $PUBLIC_IP? See: docker compose logs caddy"; exit 1; }
docker compose up -d coturn
# coturn reads a renewed certificate when it gets this signal.
printf '#!/bin/sh\ndocker kill -s USR2 ccp-edge-coturn-1 >/dev/null 2>&1 || true\n' > /etc/cron.daily/ccp-coturn
chmod 755 /etc/cron.daily/ccp-coturn

echo
echo "Ready. The laptop's WireGuard needs this public key:"
wg pubkey < /etc/wireguard/ccp.key
