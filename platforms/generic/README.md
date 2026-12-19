# BIND on any Docker host

Status: preliminary and untested as a package, 2026-12-14. The image itself is smoke-tested on the development branch. This Compose file has not been run on every kind of host.

This is the plain way to run BIND: pull the one image and start it. Use a Linux Docker host with Docker Compose and a matching image architecture. For hosts that are not NAS systems (a Linux server, a VM, a mini PC) it is unsupported but expected to work. The default `latest` tag is amd64 only until 3.0.0 ships. For 64-bit ARM testing, [choose an arm64 image](../README.md#choosing-an-image) before starting the project.

## Run it

```bash
mkdir bind && cd bind
# save compose.yaml here, then:
docker compose up -d
```

Open `http://<host-ip>:5050`. BIND asks you to create a login on the first visit. By default it only answers requests from private network addresses.

## Data folder

BIND keeps everything (database, settings, credentials, logs) in `/app/data`. The file uses a named volume. To use a host folder instead, switch the two lines marked in the file.

With a host folder:

- If you leave `PUID` and `PGID` unset, the container gives the folder to user and group 1001 when it starts.
- To use your own user, set `PUID` and `PGID` to its numbers (`id -u` and `id -g`).
- If you run the container with `user:` instead, the folder must already be writable by that user. The container then skips the ownership step.

## Settings

Do not set app settings (target URL, scrape interval, proxies, login) in this file. Use the Settings page in the app. A variable set on the container locks that setting, and the Settings page can no longer change it.

## Update

```bash
docker compose pull
docker compose up -d
```

## Sources

- The image's own behaviour, as documented in the project's README.

## Not verified

- Only the image has been smoke-tested. This exact Compose file has not been run on a range of hosts.
- Behaviour on very old Docker or Compose versions is untested. The file avoids newer syntax on purpose.
