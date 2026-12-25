# BIND for MOS

Status: **untested on this platform** (ARM: **tested by emulation only**; the templates list amd64). MOS Hub installation is unverified: try it on a disposable MOS virtual machine or spare system before using it with real data. [BIND](https://github.com/StarlightDaemon/BIND) indexes audiobook metadata and serves a searchable web page and RSS feed from one container.

## Before starting

Enable Docker in MOS. **Local disk only:** the folder must be on a disk of this machine, not on a network share (SMB or NFS). Create a dedicated, empty folder on your actual pool, for example `/mnt/main/appdata/bind`. The `/mnt/cache/appdata/bind` path in the template is only an example: your system may have no pool named `cache`, and Docker creates a missing host folder by itself, as root and possibly on the wrong disk. From a MOS terminal, check the folder before starting:

```sh
realpath /mnt/main/appdata/bind
ls -ldn /mnt/main/appdata/bind
```

`realpath` must print the same dedicated folder. Never use the pool, the shared appdata parent or a folder that holds other data. Startup can recursively change ownership of everything inside it.

PUID and PGID are **required** numbers. Use the owner and group shown by `ls -ldn` (third and fourth columns), normally 500 and 500. Never leave either field blank. A blank Docker field makes the image fall back to 1001:1001 and give the whole folder to that user. The Compose stack refuses blank values. The container starts as root and then drops to PUID:PGID.

Choose **one** installation method. Keep first setup on a trusted private network. For an offline trial add `SCRAPING_ENABLED=false` to the container environment before starting. This locks scraping off until removed and the container recreated. BIND does not contact the scrape target before the administrator account exists. Leave login, scraping options and proxies in Settings. BIND generates its own key.

## Choose the image

For a trial, use the exact image named by your trial package: a digest (`starlightdaemon/bind@sha256:…`) or a fixed version. Record it. The source template's `latest` moves without notice and stays on an older pre-3.0 build until 3.0.0 is released; `edge` changes with every main build. Neither gives a repeatable test.

## Docker

In Docker → Add container, load BIND if available or enter the fields manually. Replace the image with the specific one you chose. Use bridge networking, no privileged mode, TCP host port 5050 to container 5050 and your checked folder to `/app/data`. Replace the cache example. Keep PUID and PGID filled in and set TZ (default Etc/UTC). Use `--restart=unless-stopped --stop-timeout=120` as extra parameters so a running scrape can finish when the container stops.

## Manual Compose

Use the compose.yaml supplied with your trial package. It names the pinned image. The source draft names `latest`. In Docker → Create Compose Stack paste the YAML, confirm the image and enter these stack variables, replacing the path and IDs with your checked values. No private environment file is needed.

```
APP_DATA=/mnt/main/appdata/bind
PORT=5050
PUID=500
PGID=500
TZ=Etc/UTC
```

A missing or empty APP_DATA, PUID or PGID stops rendering. If the installer cannot supply variables or rejects the bind syntax, use Docker. To remap change only the host port, for example to 15050. The stack keeps a two-minute stop allowance.

## Verify after the first start

Open `http://<mos-ip>:<host-port>/`. On the first visit BIND asks for a setup code and a new administrator account. The code is in the container log: use the log entry in the container's menu on the Docker page (menu name not verified), or run `docker logs <container-name>` in a MOS terminal. Every start prints a new code until the account exists; use the newest. BIND collects nothing before that. Check /health, sign in and test /feed.xml on the same port. Keep access private. If the launch button fails, try the address directly and [report](https://github.com/StarlightDaemon/BIND/issues) the MOS version and installation method without private settings.

Then confirm the folder and owner:

```sh
ls -ldn /mnt/main/appdata/bind
ls -ln /mnt/main/appdata/bind
docker top <container-name>
```

The folder should contain `bind.db` and `logs`, owned by your PUID and PGID. `docker top` should list the BIND processes under that user ID (the first `tini` process stays root). An owner of 1001 means an ID field was blank: stop the container, correct PUID and PGID, and recreate it. A missing `bind.db` means the container uses another path: stop and check the mount before anyone creates an account.

## Update and recovery

Before updating or switching methods:

1. Record the running image: `docker inspect -f '{{.Config.Image}} {{.Image}}' <container-name>`.
2. Keep it under a local name so cleanup cannot remove it, for example `docker tag <image-id> bind-rollback:before-update`. To keep it offline as well, `docker image save -o <backup-folder>/bind-rollback.tar bind-rollback:before-update`.
3. Stop the app (allow the full two minutes), disable the old writer and take a protected snapshot of the entire data folder.

Update to a specific image, never to an older one. Images before 3.0.0-rc.3 cannot read the login file written by rc.3 and later, so do not switch an rc.3 or newer installation to `latest` while `latest` is still a pre-3.0 build. Recreate with the same folder, IDs and stop allowance. Verify login, settings, search and RSS. Unexpected setup means stop and check your mount.

To recover, stop the replacement and restore the matching snapshot into a separate empty folder. Start it with the retained image (`bind-rollback:before-update`, or `docker image load -i <backup-folder>/bind-rollback.tar` first if it is gone) and the same IDs. Preserve the failed state separately. Never run two containers against the same database.

On 3.0.0-rc.3 and later, a forgotten password can be reset from the container's terminal with `python -m src.admin reset-password`. Older images do not have this command.
