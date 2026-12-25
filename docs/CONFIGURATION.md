# BIND Configuration Guide

BIND runs in a Docker container. Most settings are changed on the Settings page, which saves them to `/app/data/config.env` (in your data volume). Settings you do not change use built-in defaults.

## Where settings come from

Highest priority first:

1. **Container environment variables** (`docker run -e`, Compose `environment:`). A variable set here is pinned for the life of the container. The Settings page cannot override it.
2. **`/app/data/config.env`**, written by the Settings page.
3. **Built-in defaults.**

To change a pinned variable, edit the container definition and recreate the container:
```bash
docker stop bind && docker rm bind
# run the same `docker run` command again (keep --stop-timeout 120 and the same data mount), with the new -e value
```
With Compose: edit the file, then `docker compose up -d`.

## What applies without a restart

Values saved on the Settings page take effect without restarting anything:

- Authentication and IP-filter settings apply within seconds.
- While sign-in is on and no administrator account exists, BIND collects nothing and does not contact the target site, whatever `SCRAPING_ENABLED` says. The log says so.
- The Settings page has no scraping switch. Completing first-run setup saves `SCRAPING_ENABLED=false`, so a new installation collects nothing until you choose **Begin Archiving** on the dashboard (shown while scraping is off). That saves `SCRAPING_ENABLED=true` and the daemon starts within seconds. To stop collecting again, set the container variable `SCRAPING_ENABLED=false` and recreate the container, or change the line in `/app/data/config.env` while nobody is saving settings.
- "Require sign-in" (`BIND_AUTH_ENABLED`) and "IP filter" (`BIND_IP_FILTER`) are switches on the Access & Security tab that save at once. Turning either off opens a dialog that asks for your password first (and a code, with two-step sign-in on); Cancel leaves it on. A wrong password counts toward the sign-in lockout, and nothing is saved. Turning them back on needs no password. Both changes are written to the security log.
- The target URL, scrape interval, proxy and circuit-breaker settings are picked up by the daemon within seconds and used from its next scrape.

These need the container restarted or recreated:

- `BIND_DB_PATH`
- `FLASK_SECRET_KEY`
- `BIND_COOKIE_SECURE`
- `BIND_PROXY_COOLDOWN` (read only from the container environment)

## Container settings

These are container environment variables, not `config.env` keys. They are read only at container start; change them by recreating the container.

| Variable | Default | Meaning |
|---|---|---|
| `PUID` | `1001` | User ID BIND runs as. Set it to the owner of the host folder mounted at `/app/data`. |
| `PGID` | `1001` | Group ID BIND runs as. |
| `UMASK` | not set | Octal file creation mask, for example `022`. |
| `TZ` | not set | Time zone, for example `America/Chicago`. |
| `BIND_LOG_DIR` | `/app/data/logs` | Folder for `bind.log` and `security.log`. |
| `SCRAPING_ENABLED` | `true` | `false` starts BIND without collecting (the web page and feed still work). `true`, `yes`, `on` and `1` mean on, `false`, `no`, `off` and `0` mean off, in capital or small letters; any other word means off, and the log says so. Only this setting takes all these words: the sign-in and IP filter switches know `true` and `false`. While it is off BIND does not contact the target site at all: no scheduled scrape, no manual one, no reachability check. It is also a normal setting: if it is set here, the dashboard's enable button cannot change it. |

A blank variable (`NAME=`) counts as not set. For `PUID` and `PGID` that means 1001, whatever number a platform template showed before the field was cleared. If you start the container with `--user UID:GID` (or Compose `user:`), `PUID` and `PGID` are ignored and the data folder must already be writable by that user.

### If the settings file cannot be read

When `config.env` exists but cannot be read (wrong permissions, a disk or network folder error) or is damaged (empty, not UTF-8 text, control characters), BIND does not guess:

- It collects nothing, even if `SCRAPING_ENABLED=true` is set on the container.
- It keeps the last settings it read. After a restart there are none, so sign-in and the IP filter are on, and only the container itself may connect, unless `BIND_ALLOWED_IPS` is set on the container.
- It refuses to save settings, so the file is not overwritten.
- The container log says what is wrong and in which line.

Repair the file or restore it from a backup; BIND notices within seconds, without a restart. If you have no backup, delete the file to start again with the default settings (all private networks may connect). A missing file is not an error.

### Running with sign-in turned off

With `BIND_AUTH_ENABLED=false`, everyone who can reach the web page controls BIND. No account and no setup code are needed: the page opens directly, and collection follows `SCRAPING_ENABLED` (on by default). The log still prints a setup code at each start, because creating an account always needs it. If you turn sign-in on without an account, collection pauses and the page asks for the code; your archive and settings stay as they are.

## Available Settings

### Target Domain (`ABB_URL`)
Change the audiobook site URL if it moves domains. Use the Settings page, or pin it:
```bash
docker run -d --name bind --stop-timeout 120 -e ABB_URL=http://audiobookbay.new-domain ... starlightdaemon/bind:latest
```

### Proxy Settings
BIND contacts the source directly first and uses this proxy only if that fails. It does not hide your address. The reachability check at start and on the dashboard never uses the proxy. If the source must not see your address, route the whole container through a VPN; a proxy set here is not enough.

Set `BIND_PROXY` for one proxy URL, or `BIND_PROXIES` to a comma-separated list for rotation. The list takes precedence. Write the value without quotes. If the setting in use cannot name a proxy, BIND goes on collecting without it, or with the other entries of a list. The log and the Settings page then say which setting is wrong. Proxy credentials saved on the Settings page are stored in `config.env` in the data folder; keep that folder private. The Settings page shows a saved proxy password as `********` and never sends it to the browser. Saving the page with `********` left in place keeps the saved password, but only for the same scheme, user, host and port; for any other address, type the password again. `BIND_PROXY_COOLDOWN` (seconds a failed proxy stays out of rotation, default 1800) is read only from the container environment.

### RSS Server Base URL (`BASE_URL`)
Override auto-detected RSS feed URLs, for example `http://bind.mydomain.com`. On the Settings page it is **RSS Base URL Override** on the Scraping tab.

It also tells BIND which address the web page is opened at. Every save or sign-in on the web page (a POST) is refused with "This request came from a page on another address" unless the browser says it came from the address the request was sent to, from `BASE_URL`'s address, or (only from a proxy listed in `BIND_TRUSTED_PROXIES`) from the address in the proxy's `X-Forwarded-Host` header. The scheme (`http`/`https`) is not compared. If you open BIND through a reverse proxy that changes the host name and you see that message, set `BASE_URL` to the address you type in the browser, or list the proxy in `BIND_TRUSTED_PROXIES`.

### Web UI / RSS Port
The port is not a setting. The container always listens on 5050. Change the host side of the port mapping, for example `-p 8080:5050`.

### Database path (`BIND_DB_PATH`)
The image sets it to `/app/data/bind.db`. Leave it, and mount persistent storage at `/app/data`. **Local disk only:** the folder must be on a disk of the machine that runs Docker, not on a network share (SMB or NFS), where SQLite can damage the database. It must be writable by the container user (see [Container settings](#container-settings)).

### Circuit Breaker Settings
Fine-tune Cloudflare resilience:
- `CIRCUIT_BREAKER_THRESHOLD` (default 3): failures in a row before scraping pauses. A book page that the site has removed (404 or 410) does not count.
- `CIRCUIT_BREAKER_COOLDOWN` (default 300): seconds to wait.

### Job Timeout (`BIND_JOB_TIMEOUT`)
Prevents a hung scrape job from blocking the scheduler. Default is 3600 seconds (1 hour). After a timeout the scheduler continues normally; the timed-out job finishes in the background.

### Scrape Interval (`SCRAPE_INTERVAL`)
Minutes between scrapes, 15 to 1440. Default 60.

The daemon rejects a command-line `--interval` outside this range. An out-of-range integer in the container environment or saved file at startup produces an error in the log and uses 60 minutes. During a live reload, the daemon keeps the last valid interval until the file is corrected. A command-line override stays fixed until restart.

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
  loopback. Add the one address BIND sees for the proxy, e.g.
  `BIND_TRUSTED_PROXIES=172.18.0.1`, and not a whole range: every machine inside a
  trusted range can claim to be any visitor, which defeats the IP allowlist and the
  sign-in limits. BIND's log names the address when it notices a proxy that isn't
  listed. Give a proxy container a fixed address if it changes on every restart.
- **Cloudflare Tunnel:** put the `cloudflared` connector's address in this
  key if it is not loopback. For Cloudflare deployments, the
  `CF-Connecting-IP` header is a more reliable single-hop source of the client
  IP than parsing XFF, and is a candidate for future first-class support.

A malformed XFF entry encountered during the walk is returned verbatim and fails
the allowlist (fail-closed), so the request is denied and the audit log records
exactly what the upstream sent.

`BIND_TRUSTED_PROXIES` and `BIND_ALLOWED_IPS` are admin-managed keys, read at
request time in this order:

1. The container environment (`docker run -e`, Compose `environment:`), when set
   to a non-empty value.
2. `config.env` in the data folder (`/app/data/config.env`). Edits apply within
   seconds, no restart.
3. The built-in default.

The environment wins so that existing deployments behave exactly as before and an
operator-pinned value can't be overridden by a file in the data volume. They are
intentionally **not** editable from the Settings UI: a UI save keeps their values
on disk. An entry that isn't a valid address or CIDR is skipped; if no
`BIND_ALLOWED_IPS` entry is valid, no client is allowed (fail closed).

`BIND_ALLOWED_IPS` doesn't need an entry for the container itself: its own health check
can always read `/health`, and only that page. Requests passed on by a proxy never
count as the container's own.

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
data folder, or in the container environment) and is intentionally **not** editable from the Settings UI; a UI save
preserves whatever value is already on disk.

With `true`, BIND also sends `Strict-Transport-Security: max-age=31536000`: for a
year, browsers that saw it open this host name only over `https://`. Set it only
when BIND is really reached over HTTPS at that name.

## Signing in and sessions

The sign-in features in this section apply to `3.0.0-rc.3` and later. The pre-3.0.0 `latest` image still uses the earlier login system.

Each sign-in is a session that BIND records in `credentials.json` in the data folder.

- A session ends after **30 minutes** without anything you do on the page that reaches BIND (opening a page, saving, "Run Now"; switching tabs within a page does not count), and at the latest **7 days** after you signed in. Refreshes the page makes on its own (for example the dashboard's timer) do not keep a session alive. An open page checks once a minute whether it is still signed in; when it is not, it goes to the sign-in page, which says why you were signed out.
- **Sign out** ends the session on this browser only. Other browsers stay signed in.
- The **Devices** tab of the Settings page lists the signed-in browsers (browser and system, address, last activity), with this browser marked. You can sign out any other one, or **sign out everywhere** (it asks first), which ends every session, this one included.
- Changing the password signs out every session too.

**Remembered browsers.** A browser that signed in successfully is remembered for 90 days (a cookie named `bind_device`; it is kept while you use it). It never lets anyone in without the password. It only means that wrong passwords typed elsewhere cannot lock you out: after 5 wrong passwords from one address, that address waits 15 minutes, and after 25 from anywhere, every address waits; a remembered browser is not affected by either, and has its own limit of 5 wrong tries. Signing out keeps the browser remembered. Signing out that device from the devices list, "sign out everywhere" and a password change forget it. Remembered browsers without a session are listed on the same Devices tab, where you can forget them. If someone keeps every address locked out and you have no remembered browser, see [Locked out again and again](TROUBLESHOOTING.md#locked-out-again-and-again-a-lasting-attack).

None of this can be changed in the settings.

**Two-step sign-in (optional).** On the Settings page (Access & Security tab) you can turn on codes from an authenticator app (any app that supports TOTP, for example Aegis, 2FAS, Google Authenticator or a password manager). After that, signing in needs the password and then a 6-digit code from the app. Setting it up asks for your password, shows a QR code and the secret as text, and is finished by typing one code from the app within 15 minutes. You then get 10 backup codes (`xxxxx-xxxxx`), shown once, with buttons to copy them or save them as a text file: keep them somewhere safe. Turning it on signs out every other device and forgets every other remembered browser; the browser you turned it on in stays signed in. Each backup code works once, in place of an app code. A code typed wrong counts toward the sign-in lockout like a wrong password, and a code that was already used is refused.

With two-step sign-in on, turning off "Require sign-in" or the IP filter, changing the password, getting new backup codes and turning two-step sign-in off each ask for the password and a code. Changing the password leaves two-step sign-in on. Forgot the password or lost the phone and the backup codes? The admin command (`docker exec -it bind python -m src.admin ...`) resets the password, turns two-step sign-in off, signs everyone out or clears lockouts from the Docker host; see [Troubleshooting](TROUBLESHOOTING.md#forgot-the-password-or-locked-out-the-admin-command).

## See Current Configuration

The saved settings file:
```bash
docker exec bind cat /app/data/config.env
```

Variables set on the container:
```bash
docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' bind
```
(Do not paste this output publicly: it can include proxy passwords and `FLASK_SECRET_KEY`.)

A sample file with every key is in the repository as `config.env.example`.
