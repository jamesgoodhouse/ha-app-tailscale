
## Fork addition: TLS certificate export

This build is the community Tailscale app with one extra feature: it can copy
this node's tailnet certificate (`<name>.<tailnet>.ts.net`) into `/ssl` and
keep it renewed. Everything else is upstream, rebuilt automatically whenever
upstream publishes a release.

### Option: `tls_export`

Turns the export on. Requires MagicDNS and HTTPS Certificates to be enabled on
the DNS page of the Tailscale admin console. It does **not** require
`share_homeassistant`.

The certificate is checked every 12 hours; Tailscale renews it well before it
expires and the new files are written to `/ssl` as soon as that happens. If the
export fails, it retries every minute and never stops the VPN.

### Option: `tls_cert_file` / `tls_key_file`

File names inside `/ssl` (no folders). Defaults: `fullchain.pem` and
`privkey.pem`.

### Option: `tls_restart`

Slugs of apps to restart after a new certificate is written, e.g.
`core_nginx_proxy`. Use `homeassistant` to restart Home Assistant Core.

### Using the certificate on your LAN

Recommended: keep Home Assistant on plain HTTP (required if you also use
`share_homeassistant`) and install the **NGINX Home Assistant SSL proxy** app
with `certfile: fullchain.pem`, `keyfile: privkey.pem` and the `.ts.net` name as
`domain`. Then add a DNS record on your router pointing the `.ts.net` name to
Home Assistant's LAN IP, and set `tls_restart: [core_nginx_proxy]`.

If you don't use `share_homeassistant`, you can instead put the files directly
in Home Assistant's `http:` configuration (`ssl_certificate: /ssl/fullchain.pem`,
`ssl_key: /ssl/privkey.pem`) and set `tls_restart: [homeassistant]`.
