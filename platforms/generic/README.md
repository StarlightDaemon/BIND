# BIND on any Docker host

Status: untested as a package on real servers, 2026-12-14. ARM: **tested by emulation only**. The image itself is smoke-tested on the development branch. This Compose file has not been run on every kind of host.

This is the plain way to run BIND: pull the one image and start it. Use a Linux Docker host with Docker Compose and a matching image architecture. For hosts that are not NAS systems (a Linux server, a VM, a mini PC) it is unsupported but expected to work. The default `latest` tag is amd64 only until 3.0.0 ships. For 64-bit ARM testing, [choose an arm64 image](../README.md#choosing-an-image) before starting the project.

## Run it

```bash
mkdir bind && cd bind
# save compose.yaml here, then:
docker compose up -d
```

Open `http://<host-ip>:5050`. On the first visit BIND asks for a [setup code](../../docs/TROUBLESHOOTING.md#setup-asks-for-a-code) and a new login. The code is in the container log: run `docker logs bind`. Every start prints a new code until the login exists; use the newest. BIND collects nothing before that. By default it only answers requests from private network addresses.

## Data folder

BIND keeps everything (database, settings, credentials, logs) in `/app/data`. The file uses a named volume, which Compose names `<project>_bind_data` (with the folder above, `bind_bind_data`). The repository's own `docker-compose.yml`, which builds from source, uses `<project>_data` instead. To move an installation between the two files, follow [Switching Compose files](../../docs/MIGRATION.md#switching-between-the-source-build-and-the-published-image-compose-file); a plain switch starts empty. To use a host folder instead, switch the two lines marked in the file.

**Local disk only:** the volume or folder must be on a disk of the machine that runs Docker, not on a network share (SMB or NFS). SQLite can damage its database there.

With a host folder:

- If you leave `PUID` and `PGID` unset or blank, the container gives the folder to user and group 1001 when it starts.
- To use your own user, set `PUID` and `PGID` to its numbers (`id -u` and `id -g`).
- If you run the container with `user:` instead, the folder must already be writable by that user. The container then skips the ownership step.

## Settings

Do not set app settings (target URL, scrape interval, proxies, login) in this file. Use the Settings page in the app. A variable set on the container locks that setting, and the Settings page can no longer change it.

## Update

[Back up](../../docs/FAQ.md#how-do-i-back-up-bind) first; the backup keeps the current image for a rollback. Then:

```bash
docker compose pull
docker compose up -d
```

Never change `image:` to an older build. An installation that has run `3.0.0-rc.3`, a later candidate or `edge` must not return to a pre-3.0 `latest`, which cannot read its login file. [Check the image](../../docs/MIGRATION.md#check-an-image-before-switching) before changing the tag.

## Sources

- The image's own behaviour, as documented in the project's README.

## Not verified

- Only the image has been smoke-tested. This exact Compose file has not been run on a range of hosts.
- Behaviour on very old Docker or Compose versions is untested. The file avoids newer syntax on purpose.
