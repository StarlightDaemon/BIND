# Moving from a native install to Docker

The Proxmox LXC installer, the shell installers and the systemd units were retired in December 2026 (decision D-006). This page moves an existing native install to the Docker image. Your collected magnets, login and settings carry over.

## What to carry over

For the installers, everything lives under `/opt/bind` on the old system.

| Old location | What it is | Carry over |
| --- | --- | --- |
| `/opt/bind/data/bind.db` | SQLite database (also copy `bind.db-wal` and `bind.db-shm` if present) | Yes |
| `/opt/bind/data/credentials.json` | Your login (username and password hash) | Yes |
| `/opt/bind/data/.secret_key` | Session signing key | Yes (expect to sign in again after upgrading) |
| `/opt/bind/data/trackers.json` | Your tracker list | Yes |
| `/opt/bind/data/config.env` | Settings saved by the Settings page | Yes |
| `/opt/bind/config.env` | Only exists if you created it by hand | See below |
| `/opt/bind/logs/` | `bind.log`, `security.log` | No. Not needed; new logs start fresh. |

The Settings page kept its file inside `data/`, so it comes along with the folder. If you also created `/opt/bind/config.env` by hand, the old install read that file instead: copy it over the one in the data folder (step 2). The container reads `/app/data/config.env`. A manual install in another folder uses that folder's `data/` in the same way.

**Version 2.2.0 and older:** these versions kept `credentials.json` and `config.env` one level up, in `/opt/bind/` itself, not in `data/`. If `/opt/bind/credentials.json` exists, copy it into the new data folder as well (step 2). Without it the new container shows the first-run setup page; your magnets are still there.

Files such as `.trigger` and `.enable-scraping` are short-lived markers. Leave them behind.

## Steps

1. **Stop the old services** so the database is not written while you copy it:
   ```bash
   sudo systemctl stop bind bind-rss
   ```
   For an LXC container, run this inside the container, or stop the container.

2. **Make a copy of the data** on the machine that will run Docker. Pick a folder, for example `/srv/bind-data`. **Local disk only:** not on a network share (SMB or NFS), where SQLite can damage the database:
   ```bash
   mkdir -p /srv/bind-data
   cp -a /opt/bind/data/. /srv/bind-data/
   ```
   Only if you had a hand-made `/opt/bind/config.env`:
   ```bash
   cp -a /opt/bind/config.env /srv/bind-data/config.env
   ```
   Only if the login file is in `/opt/bind/` (version 2.2.0 and older):
   ```bash
   cp -a /opt/bind/credentials.json /srv/bind-data/credentials.json
   ```
   If the old system is another machine, copy with `scp` or `rsync` instead. Keep the old data folder until the new one works.

3. **Leave the settings file as it is.** It may hold a `BIND_DB_PATH` line from the old install. The container ignores that line: the image sets the variable itself, and a variable set on the container beats the file.

4. **File ownership.** No manual `chown` is needed. On start, the container gives the folder to `PUID:PGID` (default `1001:1001`). To keep the folder's current owner, add `-e PUID=<uid> -e PGID=<gid>` to the command in step 5. See [Container settings](CONFIGURATION.md#container-settings).

5. **Start the container** with the folder mounted at `/app/data`:
   ```bash
   docker run -d \
     --name bind \
     --restart unless-stopped \
     --stop-timeout 120 \
     -p 5050:5050 \
     -v /srv/bind-data:/app/data \
     starlightdaemon/bind:latest
   ```
   `latest` is amd64 only until 3.0.0 is released. `--stop-timeout 120` gives a running scrape two minutes to finish when the container stops; Docker's default is 10 seconds.

6. **Verify.**
   ```bash
   curl http://localhost:5050/health
   docker logs --tail 50 bind
   ```
   `/health` should return `"status": "ok"` with your old `magnet_count`. Then open `http://YOUR-HOST:5050/` and log in with your old username and password. You should see the setup wizard (which asks for a [setup code](TROUBLESHOOTING.md#setup-asks-for-a-code)) only if `credentials.json` did not come across. Until that is solved BIND collects nothing, and your archive stays as it is.

7. **Update clients.** If the address or port changed, update the RSS feed URL (`/feed.xml`) in your torrent client.

Once it works, keep the old folder as a backup for a while, then remove the old install with your platform's tools (see [Removing BIND](CLEANUP_GUIDE.md)).

## Using a Docker volume instead of a folder

Copy the files into a named volume with a throwaway container:
```bash
docker volume create bind_data
docker run --rm -v bind_data:/data -v /srv/bind-data:/src:ro alpine sh -c 'cp -a /src/. /data/'
```
Then start BIND with `-v bind_data:/app/data`. The container sets the ownership of the volume on start (see `PUID` and `PGID`).

## From the older two-container Compose file

Until December 2026 the repository's `docker-compose.yml` ran two containers, `bind-daemon` and `bind-rss`, with a `data` volume and a `logs` volume. It now builds the same image as the published one and runs one container named `bind` with the `data` volume only.

**Before replacing either container**

1. Stop both old containers without removing them. Back up the data volume and check its name. Keep the original Compose project name, including any `name:`, `COMPOSE_PROJECT_NAME` or `-p` override, so Compose reuses that volume.
2. For 2.2.0 or older, [copy the login and saved settings](#from-a-docker-container-of-version-220-or-older) from `bind-rss` into that volume now. Verify the copies before continuing. Removing the old web container destroys its private files.
3. Check that the only obsolete services in this project are the two old BIND containers. The command below removes **all** orphan containers in the project.

After updating your checkout, run this in its folder with the original project name:
```bash
docker compose up -d --build --remove-orphans
```
`--remove-orphans` stops and removes the two old containers. If the old web container is still running, it holds port 5050 and prevents the new one from starting.

- Confirm the original magnet count and login before retiring your backup. An unexpected setup page is a reason to stop and recheck the volume and login file.
- Logs now live in the data volume, under `logs/`. The old `logs` volume is no longer used. List it with `docker volume ls` (its name ends in `_logs`) and remove it with `docker volume rm` when you no longer want the old log files.

## From a Docker container of version 2.2.0 or older

This applies to the image tags `2.2.0` and older, and to a Compose checkout of that age. These versions wrote the login (`credentials.json`) and the saved settings (`config.env`) into the container itself, at `/app/`, not into the data volume. A new container on the old volume therefore has your magnets and trackers, but shows the first-run setup page and default settings.

To keep the login and settings, copy the two files out **before you remove the old container** (a stopped container is fine). Use a fresh private directory outside the checkout so you cannot accidentally import a stale settings file. With the two-container Compose file the container to copy from is `bind-rss`:
```bash
mkdir -m 700 bind-transfer && cd bind-transfer &&
  docker cp OLD-CONTAINER:/app/credentials.json ./credentials.json &&
  docker cp OLD-CONTAINER:/app/config.env ./config.env
```
`config.env` only exists if you saved settings; skip it if the command says there is no such file. Stop if the login copy failed. Replace `bind_data` below with the **existing** volume name or absolute bind-mount path. Copy the files and check that they match before starting the new container:
```bash
docker run --rm -v bind_data:/data -v "$PWD":/src:ro alpine sh -ec '
  cp /src/credentials.json /data/
  cmp /src/credentials.json /data/credentials.json
  if [ -f /src/config.env ]; then
    cp /src/config.env /data/
    cmp /src/config.env /data/config.env
  fi
'
```
If any command fails, keep the old container and correct the error before continuing. The new container sets the files' owner on start. Delete the two copies in your current folder afterwards: `credentials.json` holds your password hash.

If the old container is already gone, nothing else is lost: start the new container, read the [setup code](TROUBLESHOOTING.md#setup-asks-for-a-code) in its log (`docker logs bind`) and create the account again. The archive is kept. BIND collects nothing until the account exists; afterwards set your settings again and choose **Begin Archiving** on the dashboard.

## From a release candidate that never had an account

If you ran `3.0.0-rc.3` or older without creating the administrator account, BIND collected anyway. Newer versions wait: with sign-in on, they collect nothing and do not contact the target site until the account exists. The archive and the settings are kept, the feed keeps serving what is already archived, and the container log says all this at every start. Create the account with the [setup code](TROUBLESHOOTING.md#setup-asks-for-a-code) from the log, then choose **Begin Archiving** on the dashboard. An installation that has an account starts and collects as before and never shows a code.

## If an older Docker container used `/opt/bind/data`

Some earlier Docker setups mounted a volume at `/opt/bind/data`. Check both `/app/data` and `/opt/bind/data` in the old container for existing state before you remove it. The correct mount for the current image is `/app/data`.

If a volume is still mounted there, the container log now says so at start: look for `your data seems to be mounted at /opt/bind/data`. Change the mount target to `/app/data` and recreate the container.

## Check an image before switching

Pulling a tag does not change a running container, so you can compare images first. This prints the BIND version inside the running image and the candidate, and whether each has the admin command added in 3.0.0-rc.3. Replace `NEW-TAG` with the tag you intend to use; for a digest, write `starlightdaemon/bind@sha256:…` in both places. After the pull the check runs offline, without your data.

```bash
docker pull starlightdaemon/bind:NEW-TAG
for image in "$(docker inspect -f '{{.Image}}' bind)" starlightdaemon/bind:NEW-TAG; do
  docker run --rm --pull=never --network none --entrypoint python "$image" -c \
    'import importlib.util, src; print(src.__version__, "admin command:", importlib.util.find_spec("src.admin") is not None)'
done
```

Stop if the candidate prints a lower version, if it lacks the admin command while the running image has it, or if the command fails for the candidate. If it fails only for the running image, compare `docker image inspect -f '{{.Created}}'` of both and do not switch to the older one. Versions use the Python spelling (`3.0.0rc3` is 3.0.0-rc.3). An image from before 3.0.0-rc.3 cannot read the login file that rc.3 and later write. This matters for `latest`, which stays on a pre-3.0 build until 3.0.0 is released. Keep an rc.3 or newer installation on a fixed candidate or `edge` until then.

## Switching between the source build and the published-image Compose file

The repository's `docker-compose.yml` (build from source) names its volume `data`, and [`platforms/generic/compose.yaml`](../platforms/generic/compose.yaml) (published image) names it `bind_data`. Compose adds the project name, so with the same project they become `<project>_data` and `<project>_bind_data`, two different volumes. The project name defaults to the folder name unless `name:`, `COMPOSE_PROJECT_NAME` or `-p` sets it. A plain switch therefore starts an empty BIND, which asks for first-run setup.

1. [Back up](FAQ.md#how-do-i-back-up-bind) the running installation.
2. Find the real mount of the running container:
   ```bash
   docker inspect -f '{{range .Mounts}}{{.Type}} {{.Name}} {{.Source}} -> {{.Destination}}{{println}}{{end}}' bind
   ```
3. In the file you are switching to, point its volume at that existing one. For the published-image file:
   ```yaml
   volumes:
     bind_data:
       external: true
       name: bind-source_data # the Name printed in step 2
   ```
   For the source file the key is `data:` instead of `bind_data:`. If the type in step 2 is `bind`, the data is a host folder: use its Source path as the host side of the `/app/data` mount instead.
4. Compare before starting. In the new folder run `docker compose config` and check that the `name:` under `volumes:` matches step 2. Check that the volume holds the database, using the current image offline:
   ```bash
   docker run --rm --pull=never --network none -v bind-source_data:/data:ro \
     --entrypoint ls "$(docker inspect -f '{{.Image}}' bind)" -ln /data
   ```
5. Both files name the container `bind`. Stop and remove the old one with `docker compose down` in the old folder. Never add `-v`, which deletes the project's own volumes. Then run `docker compose up -d` in the new folder.
6. Confirm the login and magnet count. An unexpected setup page means the wrong volume: stop at once and recheck step 3.

`external: true` also keeps `docker compose down -v` in the new folder from deleting the volume.

## Going back to 3.0.0-rc.2 or older after upgrading

Starting with 3.0.0-rc.3, the login file `credentials.json` has a new format (version 4: the password is stored as an Argon2id hash, and sign-in sessions are recorded in it). Older BIND versions refuse a file in the new format, and then nobody can sign in.

Before upgrading, keep a [verified backup](FAQ.md#how-do-i-back-up-bind) for that upgrade. To roll back, stop the new container, restore that snapshot to separate empty storage and use the matching old image. The backup keeps that image as `bind-rollback:…` and in `image.tar`. Pulling a tag again is no substitute: the tag may now name a different build. Keep the newer volume untouched. Changes made after the backup will be absent from the restored version.

For a login-only rollback to an image that reads `/app/data/credentials.json`, BIND keeps the **first** older login file as `credentials.json.pre-v4`. A second upgrade does not refresh this copy. It may contain a superseded password or even an older account. Use it only if you know it belongs to the intended pre-upgrade state. With the container stopped and a backup secured, restore it as `credentials.json` on the rollback copy. This does not reverse database or settings changes. Versions 2.2.0 and older used [different file locations](#from-a-docker-container-of-version-220-or-older).

## Daily magnet text files

For archives of `magnets_YYYY-MM-DD.txt` files from older versions, follow [the legacy import guide](legacy-import.md). Preserve the original files. Review ambiguous titles before choosing how to interpret them.
