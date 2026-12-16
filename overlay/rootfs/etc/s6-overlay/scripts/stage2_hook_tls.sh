#!/command/with-contenv bashio
# shellcheck shell=bash
# ==============================================================================
# Tailscale (TLS export) fork
# Runs upstream's stage2 hook unchanged, then switches the tls-export service
# off when it is not enabled. The upstream hook path is filled in at build time.
# ==============================================================================

"@UPSTREAM_STAGE2_HOOK@" || exit $?

if ! bashio::config.true 'tls_export'; then
  rm -f /etc/s6-overlay/user-bundles.d/user/contents.d/tls-export
fi
