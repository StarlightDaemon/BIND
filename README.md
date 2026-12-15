# BIND - Book Indexing Network Daemon

> [!WARNING]
> ## 🚧 Under reconstruction: BIND is becoming a Docker-first project
>
> **December 2026.** BIND is changing course. From here on it is developed and released as a **Docker image** for NAS operating systems (Unraid, TrueNAS Community Edition, OpenMediaVault, Synology DSM, MOS and more), and for anything else that runs Docker.
>
> - **Retired, effective now:** the Proxmox LXC installer, the shell installers, the update script and the systemd units. They have been removed from the repository. v2.2.0 is the last release that carries them.
> - **Expect breaking changes** on `main` and in the `latest` image while the rebuild is under way. Releases up to v2.2.0 are legacy.
> - **The plan:** [docs/ROADMAP.md](docs/ROADMAP.md).

[![CI](https://github.com/StarlightDaemon/BIND/actions/workflows/ci.yml/badge.svg)](https://github.com/StarlightDaemon/BIND/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/StarlightDaemon/BIND/branch/main/graph/badge.svg)](https://codecov.io/gh/StarlightDaemon/BIND)
[![Version](https://img.shields.io/badge/version-2.2.0-blue.svg)](https://github.com/StarlightDaemon/BIND/releases/tag/v2.2.0)
[![Python](https://img.shields.io/badge/python-3.11.5%2B-yellow.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/docker-starlightdaemon%2Fbind-2496ED.svg)](https://hub.docker.com/r/starlightdaemon/bind)
[![Status](https://img.shields.io/badge/status-pivoting%20to%20Docker--first-orange.svg)](docs/ROADMAP.md)

**v2.2.0 (legacy)** — Self-hosted audiobook metadata archival with SQLite storage, authentication, hybrid Cloudflare defense, metrics dashboard, and domain resilience probe.

## Features

### 📚 What it collects
- **Metadata Archival** - SQLite storage for collected release metadata
- **Automated Collection** - Daemon runs every 60 minutes, collecting new releases
- **Magnet Link Generation** - Complete magnet URIs with comprehensive tracker lists
- **SQLite Storage** - MagnetStore with FTS5 full-text search

### 🛡️ How it stays up
- **Cloudflare Defense** - Three-layer waterfall: curl_cffi TLS fingerprint → cloudscraper → proxy
- **Retry Engine** - Exponential back-off with circuit breaker; handles 429s and transient failures
- **Domain Resilience Probe** - Classifies target health: reachable / blocked / wrong content / unreachable
- **Self-Healing** - Deduplication and schema health monitoring; zero manual intervention

### 🌐 How you access it
- **RSS 2.0 Feed** - Valid XML feed compatible with all torrent clients
- **Web UI** - Full-text search across collected magnets
- **Metrics Dashboard** - Color-coded scrape history, 7/30-day counts, and success rate at `/metrics`
- **Settings UI** - Browser-based configuration at `/settings` — no file editing required

### 🔒 Security & deployment
- **Authentication** - Setup wizard, password protection, and brute-force lockout
- **Easy Deployment** - One Docker image: pull it, attach storage, run

## Deployment

BIND runs as a single Docker container. It is built for NAS operating systems and works on anything else that runs Docker.

| Platform | Status |
| --- | --- |
| Any Docker host (generic image and Compose) | Available now |
| Unraid | Template in [`unraid/bind.xml`](unraid/bind.xml); being reworked |
| TrueNAS Community Edition, OpenMediaVault, Synology DSM, MOS | Planned; see the [roadmap](docs/ROADMAP.md) |
| Proxmox LXC, shell installers, systemd, manual Python setup | **Retired.** Removed from the repository |

Hypervisors such as Proxmox can still run BIND through Docker in a VM or container, but they are not supported platforms.

> **⚠️ Security Note**: BIND includes a built-in authentication system (Setup Wizard, Password Protection, Bruteforce Lockout). However, for maximum security, we still recommend running behind a reverse proxy (nginx, Caddy, Cloudflare Tunnel) if exposing to the public internet.

## 🚀 Installation

### Docker

```bash
docker run -d \
  --name bind \
  --restart unless-stopped \
  -p 5050:5050 \
  -v bind_data:/app/data \
  starlightdaemon/bind:latest
```

Optional: add `-e PUID=1000 -e PGID=1000 -e TZ=America/Chicago` before the image name (see below).

### Docker Compose

```yaml
services:
  bind:
    image: starlightdaemon/bind:latest
    container_name: bind
    restart: unless-stopped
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

Then open `http://YOUR-HOST:5050/` and follow the setup wizard. The RSS feed is at `http://YOUR-HOST:5050/feed.xml`.

**Know before you install (current image, changing during the rebuild):**

- **Storage:** everything BIND keeps (database, settings, credentials, logs) is in `/app/data`. It is the only mount needed. To use a host folder in place of the named volume, mount it at `/app/data`.
- **User:** the container starts as root, gives `/app/data` to `PUID:PGID` (default `1001:1001`) and runs BIND as that user. Set `PUID` and `PGID` to the owner of your host folder. Or start with `--user UID:GID`; the folder must then already be writable by that user. See [Troubleshooting](docs/TROUBLESHOOTING.md).
- **Settings:** `UMASK` and `TZ` are also read at start ([Container settings](docs/CONFIGURATION.md#container-settings)).
- **Processor type:** the image is published for amd64 (Intel/AMD) only. ARM builds are planned. The image is about 300 MB.
- **Tags:** `latest` currently follows the `main` branch, so it will change during the rebuild. Tagged releases also publish a version tag (for example `2.2.0`); use one if you want to stay on a fixed release.

<details>
<summary><b>Build from source</b></summary>

```bash
git clone https://github.com/StarlightDaemon/BIND.git
cd BIND
docker compose up -d
```

This builds the same image as the published one (`docker/Dockerfile.single`) from your checkout and runs it as one container named `bind`. If you used the older two-container version of this Compose file, add `--build --remove-orphans` once; see [the migration notes](docs/MIGRATION.md#from-the-older-two-container-compose-file).

</details>

<details>
<summary><b>Coming from a native install (Proxmox LXC, installer scripts, manual setup)</b></summary>

Those install paths are retired. Your data is the `data/` folder of the old installation (`/opt/bind/data` for the installers): the database `bind.db`, `config.env`, `credentials.json` and `.secret_key`. Stop the old services, copy that folder's contents into the container's `/app/data` volume, and start the container. The container gives the folder to the right user itself (see `PUID` and `PGID`). The full steps are in [docs/MIGRATION.md](docs/MIGRATION.md).

If an older Docker container of yours mounted `/opt/bind/data`, check both `/app/data` and `/opt/bind/data` for existing state before recreating it; the correct target is `/app/data`.

</details>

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

```bash
docker pull starlightdaemon/bind:latest
docker stop bind && docker rm bind
# then run the same `docker run` command as before
```

With Compose:

```bash
docker compose pull && docker compose up -d
```

Your data stays in the `bind_data` volume (or the host folder you mounted). Back it up before updating: database changes are not undone by going back to an older image.

---

## Documentation

- **[Usage Guide](docs/USAGE.md)** - RSS setup, storage info, configuration
- **[Troubleshooting](docs/TROUBLESHOOTING.md)** - Common issues and solutions
- **[Architecture](docs/ARCHITECTURE.md)** - System design and data flow diagrams
- **[FAQ](docs/FAQ.md)** - Frequently asked questions
- **[Roadmap](docs/ROADMAP.md)** - The Docker-first plan: phases, platforms and support policy
- **[Releases](docs/RELEASES.md)** - Release notes for the legacy releases, v1.0 through v2.1
- **[Design System](docs/BIND_IMPLEMENTATION_GUIDE.md)** - Web UI theming reference

---

<details>
<summary><b>Dependencies</b></summary>

BIND uses 8 carefully chosen dependencies:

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
│   └── security.py             # Auth, setup wizard, brute-force lockout
├── docker/
│   ├── Dockerfile.single       # The one image recipe (published image and Compose build)
│   └── entrypoint.sh           # Starts and supervises both processes
├── unraid/
│   └── bind.xml                # Unraid template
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
- `BIND_PROXY` - HTTP/SOCKS5 proxy for scraping
- `BASE_URL` - RSS feed base URL override
- `BIND_DB_PATH` - SQLite database path (default: `data/bind.db`)
- `CIRCUIT_BREAKER_THRESHOLD` - Failures before circuit opens (default: 3)
- `CIRCUIT_BREAKER_COOLDOWN` - Cooldown period in seconds (default: 300)

**Configuration Sources (Precedence Order):**
1. **CLI Flags** (e.g. `--interval 120` manually) - Highest priority
2. **Environment Variables** (`docker run -e`, Compose `environment:`)
3. **`config.env`** in the data folder (written by the Settings page)
4. **Defaults** (Hardcoded fallback)

**To change configuration:**
- **Web UI**: Go to `http://YOUR-IP:5050/settings` (Recommended)
- **Environment variables**: set them on the container (Advanced). A value set this way overrides the Settings page.

`BIND_ALLOWED_IPS` and `BIND_TRUSTED_PROXIES` can go in `config.env` in the data folder (an environment variable with the same name wins; the Settings page never changes them). `BIND_PROXY_COOLDOWN` and `FLASK_SECRET_KEY` are read only from the process environment: set them as environment variables on the container.

**Environment Variables (Reference)**

| Variable | Default | Description |
|----------|---------|-------------|
| `BIND_PROXY` | `None` | Optional HTTP/SOCKS5 proxy (e.g., `socks5://user:pass@host:1080`) |
| `ABB_URL` | `http://audiobookbay.lu` | Target domain (change if site moves) |
| `BASE_URL` | Auto-detected | Override RSS feed base URL |
| `BIND_DB_PATH` | `data/bind.db` | Path to SQLite database (in the image: `/app/data/bind.db`) |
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

# Checks CI runs
ruff check src/ tests/
ruff format --check src/ tests/
mypy src/
pip-audit -r requirements.txt
```

---

## About

**Lightweight and focused**: ~1,700 lines of code, 8 dependencies, minimal resource usage.

BIND archives publicly available audiobook metadata for digital preservation and personal library indexing while respecting intellectual property rights.
