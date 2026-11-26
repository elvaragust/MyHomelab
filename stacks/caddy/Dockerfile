# Caddy + CrowdSec bouncer (blocks IPs that CrowdSec bans). Bump both versions deliberately.
ARG CADDY_VERSION=2.11.9
FROM caddy:${CADDY_VERSION}-builder-alpine AS builder
RUN xcaddy build --with github.com/hslatman/caddy-crowdsec-bouncer/http@v0.14.1

FROM caddy:${CADDY_VERSION}-alpine
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
