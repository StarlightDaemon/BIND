# Troubleshooting Guide

The commands below assume the container is named `bind`. Change the name if yours differs.

## Container Issues

### Container exits or restarts in a loop
```bash
docker ps -a --filter name=bind
docker logs --tail 100 bind
```
One container runs two processes (the daemon and the web server). If either one stops, the container exits so Docker can restart it. The log shows which one failed.

### "Permission denied" or database errors on start
The container runs as user ID 1001. A host folder mounted at `/app/data` must be writable by that user:
```bash
sudo chown -R 1001:1001 /path/to/bind-data
```
Named volumes need no change. Choosing the user ID is planned; see the [roadmap](ROADMAP.md).

### "exec format error"
The image is built for amd64 (Intel/AMD) only. ARM builds are planned.

### Container shows "unhealthy"
```bash
docker inspect --format '{{json .State.Health}}' bind
docker exec bind python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:5050/health').read())"
```

---

## Runtime Issues

### RSS feed or web UI not accessible
```bash
docker ps --filter name=bind          # is it running, and is 5050 published?
curl http://localhost:5050/health     # run on the Docker host
curl http://localhost:5050/feed.xml
```
If these work on the host but not from another machine, check the port mapping (`-p 5050:5050`), your firewall and the IP allowlist (`BIND_ALLOWED_IPS`, see [Configuration](CONFIGURATION.md)). A request from an address outside the allowlist is refused.

### No magnets collected
```bash
docker logs --tail 100 bind
docker exec bind ls -lh /app/data/bind.db
```
Check that scraping is enabled on the Settings page, and that the target URL is reachable from the container. The log shows each scrape and its result.

### Settings changes do not seem to apply
A variable set on the container (`docker run -e`, Compose `environment:`) beats the Settings page. Remove it from the container definition and recreate the container. See [Configuration](CONFIGURATION.md).

### Port 5050 already in use
Change the host side of the mapping, for example `-p 8080:5050`. The port inside the container stays 5050.

### Logged out after every restart
Sessions are signed with a key saved in `/app/data/.secret_key`. If the data folder is not persistent, the key is lost on each recreate. Mount `/app/data` as a volume or folder.

### Update went wrong
Go back to the previous image tag and recreate the container. Database changes are not undone by an older image, so restore your backup of the data folder if the database was changed. See the [FAQ](FAQ.md) for backups.

### BiglyBT XML parsing error
Fixed in recent versions (ampersands are escaped). Update the image.
