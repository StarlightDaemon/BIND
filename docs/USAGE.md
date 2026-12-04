# Usage Guide

## RSS Feed Setup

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

BIND stores release metadata in SQLite. The database defaults to `data/bind.db`; the daemon and RSS server share it. For backup instructions, see the [FAQ](FAQ.md).

## How It Works

The daemon scrapes release metadata on a configurable interval (60 minutes by default). The RSS server reads the most recent 100 entries, generates magnet URIs with trackers, and serves them at `/feed.xml` on port 5050. Change the interval in Settings and restart the daemon.

## Monitoring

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
# Daemon logs
journalctl -u bind.service -f

# RSS server logs
journalctl -u bind-rss.service -f
```
