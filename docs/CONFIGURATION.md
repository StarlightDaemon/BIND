# BIND Configuration Guide

Use Settings to edit `config.env` for both services. Process environment variables and explicit command-line options override saved settings. For systemd overrides, use `systemctl edit bind` or `systemctl edit bind-rss`, then restart the affected service.

## Available Settings

### Target Domain
Change the audiobook site URL (if it moves domains):
```ini
# Edit /etc/systemd/system/bind.service
Environment="ABB_URL=http://audiobookbay.new-domain"
```

### Proxy Settings
Store proxy credentials in Settings or use a root-readable systemd `EnvironmentFile`. Unit files are generally world-readable. Set `BIND_PROXY` for one URL, or set `BIND_PROXIES` to a comma-separated list for rotation. The list takes precedence.

### RSS Server Base URL
Override auto-detected RSS feed URLs:
```ini
# Edit /etc/systemd/system/bind-rss.service
Environment="BASE_URL=http://bind.mydomain.com"
```

### Web UI / RSS Port
For a native installation, change the Gunicorn `--bind` address in `bind-rss.service`. For containers, change the host-side port mapping while keeping container port 5050.

### Database path

The daemon and RSS server must share the same `BIND_DB_PATH`. Use a local, writable SQLite-compatible filesystem and mount persistent data at `/app/data` in Docker.

### Circuit Breaker Settings
Fine-tune Cloudflare resilience:
```ini
# Edit /etc/systemd/system/bind.service
Environment="CIRCUIT_BREAKER_THRESHOLD=5"      # Failures before tripping
Environment="CIRCUIT_BREAKER_COOLDOWN=600"     # Seconds to wait
```

### Job Timeout
Prevent a hung scrape job from blocking the scheduler indefinitely:
```ini
# Edit /etc/systemd/system/bind.service
Environment="BIND_JOB_TIMEOUT=3600"    # Seconds before the scheduler moves on
```
Default is 3600 seconds (1 hour). After a timeout the scheduler continues
normally; the timed-out job finishes in the background.

## How to Apply Changes

1. **Edit the service file:**
   ```bash
   pct enter <CTID>
   nano /etc/systemd/system/bind.service
   ```

2. **Reload systemd:**
   ```bash
   systemctl daemon-reload
   ```

3. **Restart the service:**
   ```bash
   systemctl restart bind
   # or for RSS changes:
   systemctl restart bind-rss
   ```

4. **Verify:**
   ```bash
   systemctl status bind
   journalctl -u bind -f
   ```

## Quick Examples

### Change Scraping Interval
Set `SCRAPE_INTERVAL` in Settings and restart the daemon. A custom service with an explicit `--interval` argument overrides this value.

### Change Target Site
```bash
pct enter <CTID>
nano /etc/systemd/system/bind.service

# Add this line under [Service]:
Environment="ABB_URL=http://new-audiobook-site.com"

# Reload and restart:
systemctl daemon-reload
systemctl restart bind
```

## RSS Feed Authentication

`/feed.xml` is **intentionally unauthenticated**. RSS consumers (torrent clients, feed readers)
cannot participate in session-cookie authentication, so requiring a session would break
every downstream client. Instead, `/feed.xml` is protected solely by the IP allowlist
(`BIND_IP_FILTER` / `BIND_ALLOWED_IPS`). Restrict the allowlist to trusted IPs or a
reverse-proxy address to limit who can reach the feed.

All JSON API endpoints under `/api/` (except `/api/login`, `/api/logout`, `/api/me`,
`/api/csrf-token`, and the first-time setup routes) require a valid session cookie.

### Trusted Proxies (`BIND_TRUSTED_PROXIES`)

The IP allowlist evaluates the *real* client IP. When BIND runs behind a reverse
proxy, the real client is carried in the `X-Forwarded-For` (XFF) header, but XFF
can be forged by anyone who can reach the proxy. BIND only trusts XFF hops that
come from a configured trusted-proxy set.

| Key | Default | Format |
|-----|---------|--------|
| `BIND_TRUSTED_PROXIES` | `127.0.0.1/32,::1/128` | Comma-separated CIDRs / IPs |

**Default behavior:** when unset, only loopback (`127.0.0.1`, `::1`) is trusted —
identical to BIND's historical behavior. This is correct for the common
loopback-proxy path (Cloudflare Tunnel → nginx on the same host → gunicorn).

**Parsing model (rightmost-untrusted):** BIND builds the chain
`[XFF entries…, TCP peer]` and walks it from the right, skipping every hop inside
`BIND_TRUSTED_PROXIES`. The first untrusted hop is treated as the real client.
This defeats both XFF spoofing (an attacker prepending a fake IP) and the
containerized-proxy fail-open mode (where the proxy's private IP would otherwise
be treated as every visitor).

**When to set it:**
- **Containerized / Docker-network proxy** (proxy in a separate container, or
  Docker's userland proxy): the TCP peer is the proxy's RFC-1918 address, not
  loopback. Add that source range, e.g. `BIND_TRUSTED_PROXIES=172.18.0.0/16`.
- **Cloudflare Tunnel:** put the `cloudflared` connector's source range in this
  key if it is not loopback. For Cloudflare deployments, the
  `CF-Connecting-IP` header is a more reliable single-hop source of the client
  IP than parsing XFF, and is a candidate for future first-class support.

A malformed XFF entry encountered during the walk is returned verbatim and fails
the allowlist (fail-closed), so the request is denied and the audit log records
exactly what the upstream sent.

`BIND_TRUSTED_PROXIES` and `BIND_ALLOWED_IPS` are admin-managed keys, read at
request time in this order:

1. The process environment (Docker `environment:`, a systemd `Environment=` or
   `EnvironmentFile=` line), when set to a non-empty value.
2. `config.env` in the data folder (`/app/data/config.env` in Docker,
   `/opt/bind/data/config.env` native). Edits apply within seconds, no restart.
3. The built-in default.

The environment wins so that existing deployments behave exactly as before and an
operator-pinned value can't be overridden by a file in the data volume. They are
intentionally **not** editable from the Settings UI: a UI save keeps their values
on disk. An entry that isn't a valid address or CIDR is skipped; if no
`BIND_ALLOWED_IPS` entry is valid, no client is allowed (fail closed).

### Secure Session Cookie (`BIND_COOKIE_SECURE`)

Controls the `Secure` attribute on the session cookie. When `true`, browsers only
send the cookie over HTTPS, never over a plain-HTTP hop.

| Key | Default | Format |
|-----|---------|--------|
| `BIND_COOKIE_SECURE` | `false` | `true` / `false` |

**Default (`false`)** suits the common LAN-over-HTTP homelab deployment, where the
session cookie must be sent over plain HTTP.

**Set `true`** if you front BIND with TLS — e.g. a Cloudflare Tunnel, an HTTPS
reverse proxy, or any setup where the browser reaches BIND over `https://`.
Without it, the session cookie can leak over an accidental plain-HTTP hop. Like
`BIND_TRUSTED_PROXIES`, this key is admin-managed (set it in `config.env` in the
data folder, or in the environment) and is intentionally **not** editable from the Settings UI; a UI save
preserves whatever value is already on disk.

## See Current Configuration

View active environment variables:
```bash
systemctl show bind --property=Environment
```

View complete service file:
```bash
systemctl cat bind
```

---

**Note**: All changes require systemd reload + service restart to take effect. Configuration is persistent across reboots.
