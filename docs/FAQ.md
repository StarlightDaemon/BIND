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
- **Minimum**: Linux with Python 3.11.5 or newer and SQLite FTS5 with the trigram tokenizer. Use a maintained Python release for new installations. Building the web UI requires Node.js 24 and npm.
- **Recommended**: Proxmox LXC with 4GB disk, 512MB RAM, 1 CPU core
- **Docker**: Docker + docker-compose

### Can I run this on Windows/Mac?
The Python runtime uses POSIX file locking. Use a Linux container on Windows. The systemd installers target Linux. On macOS, use Docker or install manually with a compatible Python and SQLite build.

### How long does installation take?
~2 minutes on Proxmox LXC (automated installer).

### Can I customize the container specs during install?
Yes. The installer prompts for:
- Container ID
- Hostname
- Disk size
- RAM
- Network (DHCP or static IP)

---

## Usage

### How often does BIND check for new audiobooks?
Every 60 minutes by default. Set the interval in Settings and restart the daemon to apply it.

### Where are magnet links stored?
BIND stores them in the SQLite database selected by `BIND_DB_PATH`, normally `data/bind.db`.

### How do I access the RSS feed?
Navigate to `http://YOUR-CONTAINER-IP:5050/feed.xml` in your torrent client's RSS reader.

### Can I change the RSS port?
Yes. Edit `/etc/systemd/system/bind-rss.service` and change the port, then:
```bash
systemctl daemon-reload
systemctl restart bind-rss.service
```

### How do I view collected magnets?
- **Web UI**: http://YOUR-CONTAINER-IP:5050/
- **RSS Feed**: http://YOUR-CONTAINER-IP:5050/feed.xml

---

## Storage

### How much disk space do I need?
- **Base install**: ~2GB (Debian + BIND + venv)
- **Per 100k magnets**: ~35-40MB
- **Recommended**: 4GB (provides safety margin)

### How do I back up BIND?
For a filesystem backup, stop both services (or containers), copy the entire data directory to private backup storage, then restart both services. This preserves the SQLite database with any WAL files, credentials and session state. Include any separate configuration or non-default database path. For a database-only backup while running, use SQLite’s online backup facility.

---

## Updates

### How do I update BIND?
```bash
pct enter <container-id>
cd /opt/bind
bash scripts/update.sh
```

The script fast-forwards the source, refreshes Python dependencies and frontend assets, and checks both services. It attempts to rebuild and restart the previous tagged revision if the update fails. Take a data backup or snapshot first.

### Can I test updates before applying?
Not currently. The update script updates in-place. Consider taking a container snapshot first:
```bash
pct snapshot <container-id> before-update
```

---

## Troubleshooting

### RSS feed shows no magnets
1. Check if daemon is running: `systemctl status bind.service`
2. Check the configured database path and that the daemon can write to its directory
3. Check daemon logs: `journalctl -u bind.service -f`

### Web UI not accessible
1. Check RSS service: `systemctl status bind-rss.service`
2. Check port is open: `ss -tulpn | grep 5050`
3. Check firewall rules (if any)

### Port 5050 already in use
Find what's using it:
```bash
ss -tulpn | grep 5050
```
Either stop that service or change BIND's port.

### Services won't start after reboot
Check if services are enabled:
```bash
systemctl is-enabled bind.service
systemctl is-enabled bind-rss.service
```

If not:
```bash
systemctl enable bind.service bind-rss.service
```

---

## Performance

### How much CPU does BIND use?
- Idle: <1%
- Scraping: ~5-10% (brief spike every 60 min)

### How much RAM does BIND use?
- Daemon: 50-100MB
- RSS server: 30-50MB
- Total: <150MB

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
Set the scrape interval in Settings and restart the daemon. An explicit CLI interval in a custom service takes precedence.

### Can I add other audiobook sources?
Not without code changes. BIND is designed specifically for AudioBookBay. Adding other sources requires modifying the scraper.

### Can I run BIND on a different port?
Yes. Edit `bind-rss.service` and change the port. Don't forget to update firewall rules.

### Is there a Docker Compose file?
Yes! See `docker-compose.yml` in the repository.

### Can I expose BIND to the internet?
Complete the initial administrator setup on a trusted network. The web UI has built-in authentication. Restrict network access to the feed and put public-facing deployments behind a TLS reverse proxy. See [Configuration](CONFIGURATION.md).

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
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m src.bind daemon   # interval comes from SCRAPE_INTERVAL
```

### Can I add features?
Yes! See `docs/ROADMAP.md` for planned features.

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
