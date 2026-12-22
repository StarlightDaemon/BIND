# BIND for MOS

Preliminary amd64 trial. MOS Hub installation is unverified. [BIND](https://github.com/StarlightDaemon/BIND) indexes audiobook metadata and serves a searchable web page and RSS feed from one container.

## Before starting

Enable Docker in MOS. Create a dedicated local folder such as `/mnt/main/appdata/bind` on your actual pool. Check the resolved path before starting. Never mount the pool or shared appdata parent. Startup can recursively change ownership. Use positive PUID and PGID matching the folder owner, normally 500 and 500. The container starts as root and then drops privileges.

Choose **one** installation method. Keep first setup on a trusted private network. For an offline trial add `SCRAPING_ENABLED=false` to the container environment before starting. This locks scraping off until removed and the container recreated. Normal starts can contact the scrape target. Leave login, scraping options and proxies in Settings. BIND generates its own key. Only configure BASE_URL separately when using a reverse proxy.

## Docker

In Docker → Add container, load BIND if available or enter the fields manually. Check the image selected by the template. The source draft uses `starlightdaemon/bind:latest`, which can predate the trial build. For repeatable tests select the specific qualified image. Use bridge networking, no privileged mode, TCP host port 5050 to container 5050 and the chosen writable folder to `/app/data`. Replace the cache example. Set PUID, PGID and TZ (default Etc/UTC). Use `--restart=unless-stopped --stop-timeout=120` as extra parameters.

## Manual Compose

Use the [BIND Compose source](https://github.com/StarlightDaemon/BIND/tree/main/platforms/mos/compose/bind) matching your package or the supplied compose.yaml when included. In Docker → Create Compose Stack paste the YAML, confirm the image and enter these stack variables, replacing the path first. No private environment file is needed.

```
APP_DATA=/mnt/main/appdata/bind
PORT=5050
PUID=500
PGID=500
TZ=Etc/UTC
```

Missing or empty APP_DATA stops rendering. If the installer cannot supply variables or rejects the bind syntax, use Docker. To remap change only the host port, for example to 15050.

## Verify and maintain

Open `http://<mos-ip>:<host-port>/` immediately and create the administrator account. Check /health, sign in and test /feed.xml on the same port. Keep access private. If the launch button fails, try the address directly and [report](https://github.com/StarlightDaemon/BIND/issues) the MOS version and installation method without private settings.

Before updating or switching methods, stop the app, disable the old writer and take a protected snapshot of the entire data folder. Record the original image and IDs. Recreate with the selected version and same folder and IDs. Verify login, settings, search and RSS. Unexpected setup means stop and check your mount. To recover, stop the replacement and restore the matching snapshot into a separate empty folder with the previous image. Preserve the failed state separately. Never run two containers against the same database.
