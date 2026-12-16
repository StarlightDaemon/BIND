# Frequently Asked Questions

## General

### What is BIND?
BIND (Book Indexing Network Daemon) is an automated system that archives audiobook metadata from AudioBookBay. It collects magnet links, stores their metadata in SQLite, and serves them via RSS feed to your torrent client.

### Is this the same as BIND DNS server?
No. BIND DNS is a nameserver. This BIND is an audiobook archival tool. Completely different projects with the same acronym.

### Does BIND download audiobooks?
No. BIND only archives **metadata** (magnet links). Your torrent client downloads the actual audiobooks using those magnet links.

### Is BIND legal?
BIND archives publicly available metadata (magnet links), which is legal. However, downloading copyrighted content may not be legal in your jurisdiction. BIND is for archival and educational purposes only. Use responsibly.

---

## Installation

### What are the system requirements?
- A machine that runs Docker (or a NAS operating system with Docker support) on an amd64 (Intel/AMD) processor. ARM (arm64) builds exist as `edge` and as 3.0.0 release candidates, checked in an emulator only; `latest` gets arm64 with the 3.0.0 release.
- Roughly 300 MB of disk for the image, plus the data volume. About 150 MB of RAM in use.
- Supported platforms are NAS operating systems (Unraid, TrueNAS Community Edition, OpenMediaVault, Synology DSM, MOS, CasaOS/ZimaOS, QNAP and UGREEN). Their install packages are in [`platforms/`](../platforms/README.md); all are preliminary, which means checked on a test machine but not yet confirmed on the real platform. Anything else that runs Docker should work but is unsupported. See the [roadmap](ROADMAP.md).

### Can I run this on Windows/Mac?
Yes, through Docker Desktop, which runs Linux containers. This is unsupported but should work.

### Can I still use the Proxmox LXC installer?
No. The LXC installer, shell installers and systemd units were retired in December 2026 (decision D-006). v2.2.0 is the last release that carries them. To move an existing install to Docker, see [Moving from a native install to Docker](MIGRATION.md).

### How long does installation take?
About a minute: pull the image and start the container. See the [README](../README.md).

---

## Usage

### How often does BIND check for new audiobooks?
Every 60 minutes by default. Set the interval on the Settings page; the daemon picks it up within seconds and uses it from its next scrape.

### Where are magnet links stored?
BIND stores them in a SQLite database at `/app/data/bind.db` inside the container (the data volume you mounted).

### How do I access the RSS feed?
Navigate to `http://YOUR-HOST-IP:5050/feed.xml` in your torrent client's RSS reader.

### Can I change the RSS port?
Yes, on the host side. The container always listens on 5050. Change the port mapping, for example `-p 8080:5050`, and recreate the container.

### How do I view collected magnets?
- **Web UI**: http://YOUR-HOST-IP:5050/
- **RSS Feed**: http://YOUR-HOST-IP:5050/feed.xml

---

## Storage

### How much disk space do I need?
- **Image**: about 300 MB
- **Per 100k magnets**: ~35-40MB of database
- **Recommended**: a few GB free for the Docker storage and the data volume

### How do I back up BIND?
Stop the container, copy the whole data folder (or volume) to private backup storage, then start the container again. This preserves the SQLite database with its WAL files, credentials, settings and session key. For a named volume:
```bash
docker stop bind
docker run --rm -v bind_data:/data -v "$PWD":/backup alpine tar czf /backup/bind-data.tar.gz -C /data .
docker start bind
```
For a database-only backup while running, use SQLite's online backup facility.

---

## Updates

### How do I update BIND?
```bash
docker pull starlightdaemon/bind:latest
docker stop bind && docker rm bind
# then run the same `docker run` command as before
```
With Compose: `docker compose pull && docker compose up -d`. Your data stays in the volume. Back it up first: database changes are not undone by going back to an older image. `latest` is the newest release (until 3.0.0 is out: the last December 2026 build of `main`). `edge` follows the `main` branch. Use a version tag to stay on a fixed release.

### Can I test updates before applying?
Not directly. Back up the data folder, then try the new image. To go back, recreate the container with the old tag and restore the backup.

---

## Troubleshooting

See the [Troubleshooting guide](TROUBLESHOOTING.md). Start with `docker logs bind`.

---

## Performance

### How much CPU does BIND use?
- Idle: <1%
- Scraping: ~5-10% (brief spike every 60 min)

### How much RAM does BIND use?
- Daemon: 50-100MB
- RSS server: 30-50MB
- Total: <150MB (both run in the one container)

### Does BIND slow down my system?
No. BIND is very lightweight and only scrapes once per hour.

### Can I run multiple instances?
Technically yes, but not recommended. Use one BIND instance per site/source.

---

## Torrent Clients

### Which torrent clients work with BIND?
Any client with RSS support:
- qBittorrent ✅
- BiglyBT ✅
- Transmission ✅
- Deluge ✅
- ruTorrent ✅

### How do I set up auto-download in qBittorrent?
1. View → RSS Reader (Alt+S)
2. Right-click → New subscription
3. Add feed URL: `http://BIND-IP:5050/feed.xml`
4. Right-click feed → Download Rule
5. Set filters and auto-download

### Can I filter which audiobooks to download?
Yes, in your torrent client's RSS rules. BIND provides all magnets; your client filters.

---

## Advanced

### Can I change the scraping interval?
Set it on the Settings page. The daemon picks it up within seconds; no restart is needed. A `SCRAPE_INTERVAL` variable set on the container takes precedence.

### Can I add other audiobook sources?
Not without code changes. BIND is designed specifically for AudioBookBay. Adding other sources requires modifying the scraper.

### Can I run BIND on a different port?
Yes. Change the host side of the port mapping (`-p 8080:5050`). Don't forget to update firewall rules.

### Is there a Docker Compose file?
Yes. The README has a Compose example that pulls the published image. The `docker-compose.yml` in the repository builds the same image from source and runs it as one container.

### Can I expose BIND to the internet?
Complete the initial administrator setup on a trusted network first. The first person to open the web page creates the administrator account, so open it right after you start the container, and do not expose the port to the internet before that. The web UI has built-in authentication. Restrict network access to the feed and put public-facing deployments behind a TLS reverse proxy. A proxy that runs as another container must be listed in `BIND_TRUSTED_PROXIES`. If it is not, BIND sees every visitor as the proxy: the IP allowlist stops working, and one person's wrong passwords lock everyone out. BIND writes a warning to the container log when it notices this. See [Configuration](CONFIGURATION.md#trusted-proxies-bind_trusted_proxies).

---

## Development

### Can I contribute to BIND?
Yes! BIND is open source (MIT license). Pull requests welcome on GitHub.

### Where are the source files?
- `src/bind.py` - Main daemon
- `src/rss_server.py` - RSS server and web UI
- `src/core/scraper.py` - AudioBookBay scraper

### How do I run BIND for development?
```bash
git clone https://github.com/StarlightDaemon/BIND.git
cd BIND
docker compose up -d --build
```
For running tests and checks, see the Development section of the [README](../README.md).

### Can I add features?
Yes! See the [roadmap](ROADMAP.md) for planned features.

---

## Miscellaneous

### Why is it called BIND?
**B**ook **I**ndexing **N**etwork **D**aemon. It archives (indexes) book metadata.

### Is BIND actively maintained?
Yes. Check GitHub for latest updates and releases.

### Where can I get help?
- Check [Troubleshooting](TROUBLESHOOTING.md)
- Check [Usage Guide](USAGE.md)
- Open a GitHub issue
- Review existing GitHub issues

### Can I donate/support the project?
BIND is a free, open-source homelab tool. No donations accepted. If you find it useful, star the repo on GitHub!
