# Usage Guide

## RSS Feed Setup

The feed is at `http://your-server:5050/feed.xml`.

### qBittorrent
1. View → RSS Reader (Alt+S)
2. Right-click → New subscription
3. URL: `http://your-server:5050/feed.xml`
4. Set up auto-download rules

### BiglyBT
1. Install RSS Feed Scanner plugin
2. Add feed URL
3. Configure auto-download

### Transmission/Deluge
Similar RSS subscription process - add feed URL in RSS settings.

---

## Storage

BIND stores release metadata in SQLite at `/app/data/bind.db` inside the container. Mount a volume or host folder at `/app/data` so it survives updates. The daemon and the web server share it. The same folder holds your settings (`config.env`), credentials and tracker list. For backup instructions, see the [FAQ](FAQ.md).

## How It Works

BIND does not contact the target site before the administrator account exists ([setup needs a code from the container log](TROUBLESHOOTING.md#setup-asks-for-a-code)). After first-run setup it collects nothing until you choose **Begin Archiving** on the dashboard; the Settings page has no scraping switch (see [Configuration](CONFIGURATION.md#what-applies-without-a-restart)). The daemon then scrapes release metadata on a configurable interval (60 minutes by default). The RSS server reads the most recent 100 entries, generates magnet URIs with trackers, and serves them at `/feed.xml` on port 5050. Change the interval on the Settings page; the daemon picks it up within seconds and uses it from its next scrape. No restart is needed.

## Monitoring

Open **Metrics** for the last 30 collection runs. **Empty** means the feed was readable and nothing new was found, including a run of duplicates. A missing or unusable feed, low disk space or a run where every new item failed shows **failure**. A **partial** run saved some items and failed on others. **Timeout** means the job reached its time limit. Check the new and failed item counts and the daemon log for details. The success percentage counts only runs that saved new items with no recorded failures. Older runs have no recorded failed-item count and show zero.

**Health Check**:
```bash
curl http://localhost:5050/health
```

**Response**:
```json
{
  "status": "ok",
  "magnet_count": 8,
  "last_date": "2026-01-03",
  "daemon": "online"
}
```

**View Logs**:
```bash
docker logs -f bind
```
Both the daemon and the web server write to the container log. The daemon and the security audit log are also kept as files in `/app/data/logs` (`bind.log`, `security.log`) and shown on the web UI's logs page. `security.log` keeps the newest 10,000 lines (it is trimmed once it passes about 2 MiB); the logs page shows the newest 1,000.
