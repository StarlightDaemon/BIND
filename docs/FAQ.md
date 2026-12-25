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
- A machine that runs Docker (or a NAS operating system with Docker support) on an amd64 (Intel/AMD) processor. ARM (arm64) builds exist as `edge` and as 3.0.0 release candidates, tested by emulation only; `latest` gets arm64 with the 3.0.0 release.
- Roughly 300 MB of disk for the image, plus the data volume. The data must be on a local disk only, not on a network share. About 150 MB of RAM in use.
- Supported platforms are NAS operating systems (Unraid, TrueNAS Community Edition, OpenMediaVault, Synology DSM, MOS, CasaOS/ZimaOS, QNAP and UGREEN). Their install packages are in [`platforms/`](../platforms/README.md); all are untested on their platform, which means checked on a test machine but not yet confirmed on the real one. Anything else that runs Docker should work but is unsupported. See the [roadmap](ROADMAP.md).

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
Before an update, keep the image that matches your data and back up the **actual mount** of the running container. Compose often prefixes the volume name with its project name. Guessing the name with `-v` can create and back up an empty volume. A moving tag such as `latest` or `edge` can point elsewhere after the next pull, and a cleanup can then delete the old image, so the backup keeps it under a local name and as an archive (about 300 MB).

For a 2.2.0 or older install, [rescue the old login and settings](MIGRATION.md#from-a-docker-container-of-version-220-or-older) first. Check [older mount paths](MIGRATION.md#if-an-older-docker-container-used-optbinddata) as well. The example below assumes one running BIND container named `bind`, a database at `/app/data/bind.db` and a private current directory outside the checkout and data folder. Stop any other writers first. Stopping waits up to the container's stop timeout (120 seconds in the documented setups) for a running scrape.

```bash
(
  set -eu
  umask 077
  backup=$(mktemp -d "$PWD/bind-backup.XXXXXXXX")
  echo "Backup directory: $backup"
  docker inspect -f '{{.Config.Image}} {{.Image}}' bind > "$backup/image.txt"
  image=$(docker inspect -f '{{.Image}}' bind)
  docker image inspect -f '{{json .RepoDigests}}' "$image" > "$backup/digests.txt"
  rollback="bind-rollback:$(basename "$backup")"
  docker tag "$image" "$rollback"
  echo "$rollback" > "$backup/rollback-tag.txt"
  docker image save -o "$backup/image.tar" "$rollback"
  test "$(docker inspect -f '{{.State.Running}}' bind)" = true
  docker stop -t 120 bind
  trap 'docker start bind >/dev/null' EXIT
  docker run --rm --pull=never --network none --volumes-from bind:ro \
    --entrypoint sh "$image" -ec 'cd /app/data && test -s bind.db && tar czf - .' \
    > "$backup/data.tar.gz"
  tar tzf "$backup/data.tar.gz" > "$backup/files.txt"
  grep -Fxq ./bind.db "$backup/files.txt"
  echo "Database found in readable archive. Test a restore before upgrading."
)
```

The image steps run before the container stops, so a failure there leaves BIND running. If `docker image save` fails on a Docker that keeps multi-platform images, add `--platform` with your platform, for example `--platform linux/amd64`, where your Docker supports it. Confirm the container restarted. If the final message is missing, treat the archive as incomplete and check the mount and free space. Keep the entire backup private, including the file list. The archive can contain login records, session keys, proxy settings and logs. Keep a protected copy off the Docker host. `digests.txt` lists the registry digests of the image where Docker knows them. The `bind-rollback:` tag keeps the image through pulls and ordinary dangling-image cleanup. An aggressive prune can still remove it, so retain the image archive. Remove the tag with `docker image rm` once you no longer need to roll back.

### How do I restore a backup safely?

Use a trusted backup and the matching image recorded in `image.txt`. Set `backup` to the directory printed above. If the image is no longer present locally, the commands load it from `image.tar` without contacting a registry, then check that it is the recorded image. Restore into **new** storage to keep the existing data available for recovery.

```bash
(
  set -eu
  image=$(awk '{print $2}' "$backup/image.txt")
  if ! docker image inspect "$image" > /dev/null 2>&1; then
    docker image load -i "$backup/image.tar"
  fi
  test "$(docker image inspect -f '{{.Id}}' "$image")" = "$image"
  restored=$(docker volume create)
  echo "New restore volume: $restored"
  docker run --rm -i --pull=never --network none -v "$restored:/restore" \
    --entrypoint sh "$image" -ec 'cd /restore && tar xzf - && test -s bind.db' \
    < "$backup/data.tar.gz"
  docker run --rm --pull=never --network none -v "$restored:/restore" \
    --entrypoint python "$image" -c '
import sqlite3
db = sqlite3.connect("file:/restore/bind.db?mode=rw", uri=True)
if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
    raise SystemExit("Database check failed")
print("Restored magnet count:", db.execute("SELECT count(*) FROM magnets").fetchone()[0])
'
)
```

If the ID check fails after loading, the archive holds a different build than the one recorded: stop and compare `digests.txt` before using it. Do not replace the recorded image with a fresh pull of the same tag. Compare the count with the original. Keep access isolated and scraping disabled for a test start. Verify login and settings before switching the installation to the restored volume at `/app/data`. Restoring a snapshot can bring back older passwords, sessions, remembered browsers and two-step settings. On rc.3 or later, use `python -m src.admin sign-out-all` inside the restored container and recheck access before reopening it. For a version downgrade, read [the rollback notes](MIGRATION.md#going-back-to-300-rc2-or-older-after-upgrading) first.

Before starting the restored copy, check the mount and the user and group BIND will run as. If `logs/bind.log` or `logs/security.log` exists, it must be a writable regular file for that user. The entrypoint rejects symbolic links, directories and unwritable logs, including for one-off commands. Missing logs are fine. If startup stops, the container log names the affected file. Preserve the original backup and correct only the affected path in the restored copy.

---

## Updates

### How do I update BIND?

Follow [Updating BIND](../README.md#updating-bind) for your installation type. Back up and test a restore before replacing containers.

### Can I test updates before applying?

Yes. Use a separate copy of the restored volume, a different container name and a loopback-only port. Set `SCRAPING_ENABLED=false`. Never point two running installations at the same data folder.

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
Complete the initial administrator setup on a trusted network first. Creating the account needs the [setup code](TROUBLESHOOTING.md#setup-asks-for-a-code) from the container log. Images up to `3.0.0-rc.3` have no such code: with them the first person to open the web page creates the account, so never expose the port before that is done. The web UI has built-in authentication. Restrict network access to the feed and put public-facing deployments behind a TLS reverse proxy. A proxy that runs as another container must be listed in `BIND_TRUSTED_PROXIES`. If it is not, BIND sees every visitor as the proxy: the IP allowlist stops working, and one person's wrong passwords lock everyone out. BIND writes a warning to the container log when it notices this. See [Configuration](CONFIGURATION.md#trusted-proxies-bind_trusted_proxies).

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
