FROM caddy:2.10-alpine AS local
COPY caddy/Caddyfile.local /etc/caddy/Caddyfile
COPY caddy/panel.caddy caddy/edge.caddy /etc/caddy/

FROM caddy:2.10-builder-alpine AS builder
RUN xcaddy build --with github.com/caddy-dns/cloudflare

FROM caddy:2.10-alpine AS dns
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
COPY caddy/Caddyfile.dns /etc/caddy/Caddyfile
COPY caddy/panel.caddy caddy/edge.caddy /etc/caddy/
