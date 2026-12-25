# BIND - Book Indexing Network Daemon

[![CI](https://github.com/StarlightDaemon/BIND/actions/workflows/ci.yml/badge.svg)](https://github.com/StarlightDaemon/BIND/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/StarlightDaemon/BIND/branch/main/graph/badge.svg)](https://codecov.io/gh/StarlightDaemon/BIND)
[![Docker](https://img.shields.io/badge/docker-starlightdaemon%2Fbind-2496ED.svg)](https://hub.docker.com/r/starlightdaemon/bind)
[![Python](https://img.shields.io/badge/python-3.11.5%2B-yellow.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/status-Docker--first%2C%203.0%20in%20progress-orange.svg)](docs/ROADMAP.md)

BIND is a self-hosted audiobook metadata archiver. It collects release metadata on a schedule, stores it in SQLite, and serves it as an RSS feed and a searchable web page. It runs as **one Docker container**: pull the image, attach one folder for storage, open the web page.

> [!NOTE]
> **BIND is a Docker-first project since December 2026.** The Docker image is the product. The older install paths (Proxmox LXC installer, shell installers, systemd units) were removed; v2.2.0 is the last release that carried them, and [docs/MIGRATION.md](docs/MIGRATION.md) explains how to move such an install into a container. The first release of the new line will be 3.0.0. The `edge` image follows `main`. Until 3.0.0 ships, `latest` stays on an earlier amd64 build. The new sign-in features and admin command require `3.0.0-rc.3` or later. The plan is in [docs/ROADMAP.md](docs/ROADMAP.md).

## Quick start

BIND collects nothing and does not contact the target site until you have created the administrator account. Then review Settings and choose **Begin Archiving** on the dashboard.

```bash
docker run -d \
  --name bind \
  --restart unless-stopped \
  --stop-timeout 120 \
  -p 5050:5050 \
  -v bind_data:/app/data \
  starlightdaemon/bind:latest
```

Open `http://YOUR-HOST:5050/` and create the administrator account. The page asks for a **setup code**, which only the container log shows:

```bash
docker logs bind
```

Every start prints a new code until the account exists; the newest one counts. On a NAS, open the container's log in its container manager (each [platform guide](platforms/README.md) says where). Images up to `3.0.0-rc.3`, and `latest` until 3.0.0 is released, do not have the code yet: there the first person to open the page creates the account, so do it straight away and before anyone else can reach the port. Those images also start collecting at once, unless `SCRAPING_ENABLED=false` is set on the container.

The password needs 12 to 256 characters; a commonly used password, or one that contains the user name, is refused. The RSS feed is at `http://YOUR-HOST:5050/feed.xml`. Everything else (target site, scrape interval, proxy) is set on the Settings page in the web interface.

With Docker Compose, use [`platforms/generic/compose.yaml`](platforms/generic/compose.yaml):

```yaml
services:
  bind:
    image: starlightdaemon/bind:latest
    container_name: bind
    restart: unless-stopped
    stop_grace_period: 2m
    ports:
      - "5050:5050"
    volumes:
      - bind_data:/app/data
    # environment:            # optional; example values
    #   PUID: "1000"
    #   PGID: "1000"
    #   TZ: America/Chicago

volumes:
  bind_data:
```

## Install on a NAS platform

Every platform runs the same image. A platform package is only a template or Compose file for that platform's own screens, plus a short guide. All of them are in [`platforms/`](platforms/README.md).

| Platform | Package and guide | Status |
| --- | --- | --- |
| Any Docker host | [`platforms/generic/`](platforms/generic/) | Checked locally |
| Unraid | [`platforms/unraid/`](platforms/unraid/) (Docker template) | **Untested on this platform**; checked locally, hardware test pending |
| TrueNAS Community Edition | [`platforms/truenas-ce/`](platforms/truenas-ce/) (custom app, Compose) | **Untested on this platform**; checked locally |
| OpenMediaVault | [`platforms/openmediavault/`](platforms/openmediavault/) (Compose plugin) | **Untested on this platform**; checked locally |
| Synology DSM | [`platforms/synology-dsm/`](platforms/synology-dsm/) (Container Manager project) | **Untested on this platform**; checked locally |
| MOS | [`platforms/mos/`](platforms/mos/) (Docker and Compose templates) | **Untested on this platform**; checked locally |
| CasaOS and ZimaOS | [`platforms/casaos/`](platforms/casaos/) (custom install) | **Untested on this platform**; checked locally |
| QNAP Container Station | [`platforms/qnap/`](platforms/qnap/) (Compose application) | **Untested on this platform**; checked locally |
| UGREEN UGOS Pro | [`platforms/ugreen/`](platforms/ugreen/) (Docker project) | **Untested on this platform**; checked locally |

What the status words mean:

- **Checked locally:** the package was started on a Linux test machine under that platform's usual user IDs and folder ownership, and BIND came up healthy and kept its data across a restart. The image itself passes [`docker/smoke-test.sh`](docker/smoke-test.sh).
- **Untested on this platform:** nobody has confirmed the package on the real platform yet. After such a test it says "tested on" with the version. Each guide has a checklist for that test; reports are welcome as GitHub issues.
- BIND is not listed in any platform's app store yet. You install it by hand with the package and its guide.

Proxmox LXC, the shell installers, systemd and a manual Python setup are retired. A hypervisor such as Proxmox can still run BIND through Docker in a VM, but it is not a supported platform.

## Know before you install

- **Storage:** everything BIND keeps (database, settings, credentials, logs) is in `/app/data`. It is the only mount needed. **Local disk only:** keep it on a disk of the machine that runs Docker, not on a network share (SMB or NFS), where SQLite can damage its database. To use a host folder in place of the named volume, mount it at `/app/data`.
- **User:** the container starts as root, gives `/app/data` to `PUID:PGID` (default `1001:1001`) and runs BIND as that user. Set `PUID` and `PGID` to the owner of your host folder. Or start with `--user UID:GID`; the folder must then already be writable by that user. See [Troubleshooting](docs/TROUBLESHOOTING.md).
- **Container settings:** `PUID`, `PGID`, `UMASK` and `TZ` are read at start ([Container settings](docs/CONFIGURATION.md#container-settings)). App settings belong on the Settings page. If you set one as a container variable instead, the Settings page shows it as locked until you remove the variable.
- **Processor type:** `latest` is amd64 (Intel/AMD) only until 3.0.0 is released. The `edge` tag and the 3.0.0 release candidates are also built for arm64; the arm64 build is **tested by emulation only** and has not yet run on real ARM hardware. The image is about 300 MB.
- **Tags:** use `latest`. Until 3.0.0 is released it is the last build of the `main` branch from December 2026; after that, `latest` means the newest release. `edge` follows the `main` branch (unreleased work, also built for arm64), and `3.0.0`-style tags will stay on one release. The version tags up to `2.2.0` are the legacy image: it runs as one fixed user, ignores `PUID` and `PGID`, and this page does not describe it. An installation that has run `3.0.0-rc.3`, a later candidate or `edge` must not go back to a pre-3.0 `latest`: older builds cannot read its login file. [Check an image](docs/MIGRATION.md#check-an-image-before-switching) before switching tags.
- **Security:** BIND has its own login (set up on the first visit) with brute-force lockout. On `3.0.0-rc.3` and later, reset a forgotten password from the Docker host with `docker exec -it bind python -m src.admin reset-password` (see [Troubleshooting](docs/TROUBLESHOOTING.md#forgot-the-password-or-locked-out-the-admin-command)). Creating the administrator account needs the setup code from the container log. If you expose BIND to the internet, put it behind a reverse proxy (nginx, Caddy, Cloudflare Tunnel). A proxy that runs as another container must be listed in `BIND_TRUSTED_PROXIES` (see [Configuration](docs/CONFIGURATION.md#trusted-proxies-bind_trusted_proxies)). If it is not, BIND sees every visitor as the proxy: the IP allowlist stops working, and one person's wrong passwords lock everyone out.

<details>
<summary><b>Build from source</b></summary>

For an existing two-container installation, follow [the migration steps](docs/MIGRATION.md#from-the-older-two-container-compose-file) before starting the new container. The commands below are for a fresh checkout.

```bash
git clone https://github.com/StarlightDaemon/BIND.git
cd BIND
docker compose up -d
```

This builds the same image as the published one (`docker/Dockerfile.single`) from your checkout and runs it as one container named `bind`.

</details>

<details>
<summary><b>Coming from a native install (Proxmox LXC, installer scripts, manual setup)</b></summary>

Those install paths are retired. Your data is the `data/` folder of the old installation (`/opt/bind/data` for the installers): the database `bind.db`, `config.env`, `credentials.json` and `.secret_key`. Stop the old services, copy that folder's contents into the container's `/app/data` volume, and start the container. The container gives the folder to the right user itself (see `PUID` and `PGID`). The full steps are in [docs/MIGRATION.md](docs/MIGRATION.md).

If an older Docker container of yours mounted `/opt/bind/data`, check both `/app/data` and `/opt/bind/data` for existing state before recreating it; the correct target is `/app/data`. A container of version 2.2.0 or older kept the login and settings inside the container, not in the volume: copy them out before you remove it, as described in the [upgrade page](docs/MIGRATION.md#from-a-docker-container-of-version-220-or-older).

</details>

---

## Features

### 📚 What it collects
- **Metadata Archival** - SQLite storage for collected release metadata
- **Automated Collection** - The daemon collects new releases every 60 minutes by default (adjustable from 15 minutes to 24 hours)
- **Magnet Link Generation** - Complete magnet URIs with comprehensive tracker lists
- **SQLite Storage** - MagnetStore with FTS5 full-text search

### 🛡️ How it stays up
- **Cloudflare Defense** - Three-layer waterfall: direct request with a browser TLS fingerprint (curl_cffi) → if that fails, the same through a proxy (if one is set) → cloudscraper
- **Retry Engine** - Exponential back-off with circuit breaker; handles 429s and transient failures
- **Domain Resilience Probe** - Classifies target health: reachable / blocked / wrong content / unreachable
- **Self-Healing** - Deduplication and schema health monitoring; zero manual intervention

### 🌐 How you access it
- **RSS 2.0 Feed** - Valid XML feed compatible with all torrent clients
- **Web UI** - Full-text search across collected magnets
- **Metrics Dashboard** - Color-coded scrape history, 7/30-day counts, and success rate at `/metrics`
- **Settings UI** - Browser-based configuration at `/settings` — no file editing required

### 🔒 Security & deployment
- **Authentication** - Setup wizard with a one-time code from the container log, password protection, brute-force lockout, optional two-step sign-in (authenticator app codes and backup codes), and a list of signed-in devices
- **One image** - The same Docker image on every platform, one data folder, and user and group IDs you choose

---

## Adding to qBittorrent

1. In qBittorrent go to **RSS** → **Add feed** and enter your feed URL:
   ```
   http://YOUR-BIND-IP:5050/feed.xml
   ```

2. Open **RSS Downloader** → create a new rule:
   - **Must Contain:** `.*`
   - **Use Regular Expressions:** checked
   - **Save to:** your audiobook download path
   - **Apply Rule to Feeds:** check your BIND feed

3. Click **Save**, then right-click the feed → **Update** to populate existing items.

> ⚠️ **VPN-bound containers (e.g. binhex/qbittorrentvpn on Unraid):** The container needs outbound access to port 5050 on your LAN. Add `VPN_OUTPUT_PORTS=5050` as an environment variable in the container template and recreate it. `LAN_NETWORK` alone is not sufficient with WireGuard — `VPN_OUTPUT_PORTS` is required for the container to initiate outbound connections to local services.

---

## Updating BIND

**Before replacing anything**, [back up and test a restore](docs/FAQ.md#how-do-i-back-up-bind). The backup also keeps the current image under a local `bind-rollback:` name and in an archive, so a pull or cleanup cannot take away the build that matches your data. Record your current image, mount, project name and run options. For older installations, check the [migration steps](docs/MIGRATION.md) first. Version 2.2.0 and older may keep login and settings inside the container. Removing it can destroy your only copy.

Never move to an older build. [Check the new image](docs/MIGRATION.md#check-an-image-before-switching) first, especially before changing tags.

- **Published image with Compose** — Keep the same Compose file, project name and volume. Run `docker compose pull && docker compose up -d`.
- **Source checkout** — Update the checkout, then run `docker compose up -d --build`. For the older two-container layout, follow the [dedicated upgrade steps](docs/MIGRATION.md#from-the-older-two-container-compose-file) instead.
- **Switching between the source checkout and the published-image Compose file** — The two files name their volume differently, so a plain switch starts an empty installation. Follow [Switching Compose files](docs/MIGRATION.md#switching-between-the-source-build-and-the-published-image-compose-file).
- **Docker run** — Pull the intended tag, then stop and rename the old container to keep it for recovery. Recreate `bind` with the original run options (including `--stop-timeout 120`), the new image and the same data mount. Keep the old container stopped.
- **NAS app manager** — Use the platform guide's update action and retain the existing data path.

Check the login, magnet count and settings after the upgrade. If you see an unexpected setup screen, stop and check the mount. [Rolling back](docs/MIGRATION.md#going-back-to-300-rc2-or-older-after-upgrading) may require restoring the matching pre-upgrade backup.

---

## Documentation

- **[Usage Guide](docs/USAGE.md)** - RSS setup, storage info, configuration
- **[Troubleshooting](docs/TROUBLESHOOTING.md)** - Common issues and solutions
- **[Architecture](docs/ARCHITECTURE.md)** - System design and data flow diagrams
- **[FAQ](docs/FAQ.md)** - Frequently asked questions
- **[Platform packages](platforms/README.md)** - Install guides for Unraid, TrueNAS, OpenMediaVault, Synology and others
- **[Configuration](docs/CONFIGURATION.md)** - Container settings and app settings
- **[Migration](docs/MIGRATION.md)** - Moving a native install or an older Compose setup into the image
- **[Roadmap](docs/ROADMAP.md)** - The Docker-first plan: phases, platforms and support policy
- **[Releases](docs/RELEASES.md)** - Release notes for the legacy releases, v1.0 through v2.1
- **[Design System](docs/BIND_IMPLEMENTATION_GUIDE.md)** - Web UI theming reference (for contributors)
- **[Releasing](docs/RELEASING.md)** - How versions and image tags are published (for maintainers)

---

<details>
<summary><b>Dependencies</b></summary>

BIND's main dependencies:

| Package | Purpose |
|---------|---------|
| **curl_cffi** | TLS fingerprinting for Cloudflare bypass (Layer 1) |
| **cloudscraper** | Fallback Cloudflare bypass (Layer 2) |
| **beautifulsoup4** | Parses HTML to extract magnet links |
| **lxml** | Fast XML/HTML parser backend for BeautifulSoup |
| **click** | Command-line interface framework |
| **schedule** | Lightweight daemon scheduling (cron alternative) |
| **flask** | RSS server and web UI |
| **gunicorn** | WSGI server |

All dependencies are actively maintained and essential to BIND's functionality.

</details>

<details>
<summary><b>Project Structure</b></summary>

```
BIND/
├── src/
│   ├── core/
│   │   ├── scraper.py          # Hybrid Waterfall scraper (curl_cffi → cloudscraper)
│   │   ├── storage.py          # MagnetStore — SQLite + FTS5
│   │   ├── retry.py            # RetryEngine — exponential back-off
│   │   ├── magnet.py           # Magnet URI construction
│   │   ├── egress_manager.py   # Proxy / egress routing
│   │   ├── tracker_manager.py  # Tracker list management
│   │   ├── schema_monitor.py   # DB schema health checks
│   │   └── migrate.py          # SQLite migrations
│   ├── bind.py                 # Daemon with circuit breaker & deduplication
│   ├── rss_server.py           # RSS feed + Web UI + Settings UI
│   ├── config_manager.py       # Environment / config.env loading
│   ├── security.py             # Auth, setup wizard, brute-force lockout
│   ├── setup_code.py           # The first-run setup code printed in the container log
│   └── healthcheck.py          # Daemon heartbeat check (behind /health)
├── docker/
│   ├── Dockerfile.single       # The one image recipe (published image and Compose build)
│   ├── entrypoint.sh           # Sets the user (PUID/PGID), then starts and supervises both processes
│   └── smoke-test.sh           # Checks a built image
├── platforms/                  # One folder per NAS platform: template or Compose file, plus a guide
├── frontend/                   # Web UI source (TypeScript, Vite)
├── tests/                      # pytest suite
├── scripts/
│   └── build-frontend.sh       # Builds the web UI from a checkout
└── requirements.txt            # Pinned dependencies
```

</details>

<details>
<summary><b>Configuration (Environment Variables)</b></summary>

Most settings are saved by the Settings page to `config.env` in the data folder (`/app/data/config.env` in the container); environment variables override them. See [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) for complete guide.

**Common settings:**
- `ABB_URL` - Target domain (default: `http://audiobookbay.lu`)
- `BIND_PROXY` - HTTP/SOCKS5 proxy. BIND contacts the source directly first and uses this proxy only if that fails. It does not hide your address.
- `BASE_URL` - RSS feed base URL override
- `CIRCUIT_BREAKER_THRESHOLD` - Failures before circuit opens (default: 3)
- `CIRCUIT_BREAKER_COOLDOWN` - Cooldown period in seconds (default: 300)

**Configuration Sources (Precedence Order):**
1. **Environment variables** (`docker run -e`, Compose `environment:`) - highest priority
2. **`config.env`** in the data folder (written by the Settings page)
3. **Defaults** (built in)

**To change configuration:**
- **Web UI**: Go to `http://YOUR-IP:5050/settings` (Recommended)
- **Environment variables**: set them on the container (Advanced). A value set this way overrides the Settings page, and the page shows that setting as locked. Remove the variable and recreate the container to change it in the browser again.

`BIND_ALLOWED_IPS` and `BIND_TRUSTED_PROXIES` can go in `config.env` in the data folder (an environment variable with the same name wins; the Settings page never changes them). `BIND_PROXY_COOLDOWN` and `FLASK_SECRET_KEY` are read only from the process environment: set them as environment variables on the container.

**Environment Variables (Reference)**

| Variable | Default | Description |
|----------|---------|-------------|
| `BIND_PROXY` | `None` | Optional HTTP/SOCKS5 proxy (e.g., `socks5://user:pass@host:1080`), used only when the direct request fails. It does not hide your address |
| `ABB_URL` | `http://audiobookbay.lu` | Target domain (change if site moves) |
| `BASE_URL` | Auto-detected | Override RSS feed base URL |
| `BIND_DB_PATH` | `/app/data/bind.db` in the image | Path to the SQLite database. Preset by the image; leave it alone |
| `CIRCUIT_BREAKER_THRESHOLD` | `3` | Failures before scraper pauses |
| `CIRCUIT_BREAKER_COOLDOWN` | `300` | Seconds to wait after pausing |

The port (5050) is not a setting: change the host side of the port mapping (for example `-p 8080:5050`). See `docs/CONFIGURATION.md`.

> **Security**: `credentials.json` and logs are ignored by git. Do not commit secrets.

</details>

---

<details>
<summary><b>Legal</b></summary>

**License**: MIT — For educational, archival, and preservation purposes.

### What BIND Does
- Archives publicly available metadata for digital preservation
- Creates local backups of torrent magnet links
- Supports audiobook collection management
- Stores metadata only (no copyrighted content)

### What BIND Does NOT Do
- Does not host, provide, or distribute copyrighted content
- Does not store or transmit actual audiobook files
- Does not facilitate piracy or copyright infringement
- Does not link directly to infringing material

### User Responsibility
Ensure compliance with copyright laws in your jurisdiction. BIND archives metadata only — not copyrighted works. Use only for public domain and legally distributable content.

**By using BIND, you agree to use it solely for legal, educational, and archival purposes in accordance with applicable laws.**

</details>

---

## Development

```bash
# Setup
git clone https://github.com/StarlightDaemon/BIND.git && cd BIND
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt   # or: uv sync --locked --extra dev

# Run Tests (coverage gate is set in pyproject.toml)
python -m pytest

# Run the web server outside the image: the setup code appears in the terminal
BIND_SETUP_CODE_HASH=$(python -m src.setup_code) gunicorn --bind 127.0.0.1:5050 src.rss_server:app

# Checks CI runs
ruff check src/ tests/
ruff format --check src/ tests/
mypy src/
pip-audit -r requirements.txt
pip-audit -r requirements-dev.txt
```

Docker and CI use the runtime pins in `requirements.txt`. After changing runtime dependencies in `pyproject.toml`, run `uv lock` and then the `uv export` command in the header of `requirements.txt`. Commit both generated files together. Run `python -m pytest tests/test_runtime_pins.py --no-cov` to check them.

---

## About

**Lightweight and focused**: one container, one data folder, a short list of dependencies.

BIND archives publicly available audiobook metadata for digital preservation and personal library indexing while respecting intellectual property rights.
