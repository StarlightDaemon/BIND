# BIND on Synology DSM

Status: preliminary and untested, 2026-12-14. Written from documentation and third-party guides. Never run on a Synology.

This package is one Compose file for the generic image `starlightdaemon/bind`, for a Container Manager Project.

## Check your model first

The image is **amd64 only today**. arm64 is planned.

- Plus-series models (for example DS923+, DS224+) use Intel or AMD x86-64 and fit.
- Many cheaper Value and J models (for example DS124, DS223, DS423, DS223j) use ARM (aarch64). They cannot run BIND until the arm64 image exists.
- 32-bit ARM models cannot run Container Manager at all.
- To check: enable SSH (Control Panel, Terminal & SNMP) and run `uname -m`. `x86_64` works. `aarch64` has to wait for the arm64 image.

The model lists in the research are third-party and partly from search snippets, so treat them as a guide only.

## Requirements

- DSM 7.2 or later with the **Container Manager** package installed (Package Center). Container Manager ships Docker 24.0.2 and an older Compose. The file avoids newer syntax.

## Ports

DSM uses 5000 (HTTP) and 5001 (HTTPS) for its own web interface. BIND uses 5050 and is not known to clash, but this is not checked against the full DSM port list. Do not change the port mapping to 5000 or 5001. If you turn on the DSM firewall, allow port 5050 from your network.

## Install

1. In File Station, create `/volume1/docker/bind/` and the subfolder `/volume1/docker/bind/data/`. The volume number may differ on your NAS. Container Manager does not create the subfolder, and the project fails if it is missing.
2. Open **Container Manager**, **Project**, **Create**. Project name `bind`. Path `/volume1/docker/bind`.
3. Source: create a new file and paste the contents of `compose.yaml`. If you changed the volume number, change it in the file too.
4. Skip the Web Station portal step. Finish. Container Manager pulls the image and starts it.
5. Open `http://<nas-ip>:5050`. BIND asks you to create a login on the first visit. By default it only answers requests from private network addresses.

The file uses an absolute path on purpose. Reports say relative paths such as `./data` do not work in the Project screen.

## Folder permissions (ACLs)

DSM shared folders carry Synology ACLs. Users report that a container then sees odd modes and cannot write, or that `chown` inside the container fails with "Operation not permitted".

By default the container starts as root and tries to give the data folder to 1001:1001. If DSM refuses, BIND carries on as long as the folder is writable by the user it runs as. If it stops with a message that the data folder is not writable, use one of these:

- Set the owner once over SSH, then restart the project:

  ```bash
  sudo chown -R 1001:1001 /volume1/docker/bind/data
  ls -ln /volume1/docker/bind
  ```

- Or run as your own DSM user. Find the numbers with `id <username>` (often a user ID near 1026 and group 100, but check). Uncomment `PUID` and `PGID` in the file, set those numbers, and give that user write access to the folder. You can instead use `user: "UID:GID"` in Compose. Then the container does not change owners at all, so the folder must already be writable by that user.

Do not "fix" this with a world-writable folder unless nothing else works.

## Settings

Do not add app settings (target URL, scrape interval, proxies, login) as environment variables. Use the Settings page in BIND. A variable set on the container locks that setting.

## Reverse proxy

DSM can proxy a name to the container (Control Panel, Login Portal, Advanced, Reverse Proxy, to `localhost` port 5050). If you do, set the base URL and trusted proxy on BIND's Settings page. The menu path is not verified. How BIND sees client addresses behind the proxy is not tested.

## Update

Container Manager does not update Project images by itself. In the project folder over SSH:

```bash
sudo docker compose pull
sudo docker compose up -d
```

Or in the UI: stop the project, use the action that cleans or rebuilds it, and start it again. The menu names are not verified. Back up `/volume1/docker/bind/` before updating. The data is a single SQLite file inside `data/`.

## Sources

- https://www.synology.com/api/releaseNote/findChangeLog?identify=ContainerManager&lang=en-us
- https://www.synology.com/api/releaseNote/findChangeLog?identify=DSM&lang=en-us
- https://help.synology.com/developer-guide/resource_acquisition/docker-project.html
- https://www.wundertech.net/how-to-use-docker-on-a-synology-nas
- https://hometechops.com/self-hosting/docker-on-synology-container-manager
- https://docs.synocommunity.com/reference/model-architecture/
- https://docs.synocommunity.com/reference/architectures/
- https://mariushosting.com/can-i-run-docker-on-my-synology-nas/
- https://forum.syncthing.net/t/permission-denied-on-synology-nas/22277
- https://argobox.pages.dev/posts/2025-03-17-docker-permissions-demystified

## Not verified

- Nothing here has been run on a Synology.
- Synology's own Knowledge Center pages could not be read. The Project screen steps come from third-party guides.
- The full official list of models that support Container Manager.
- The Compose version in current Container Manager builds. 2.5.1 is documented only for a 2023 build. The file avoids `name:` and `version:` for that reason.
- Whether relative bind paths work, and whether a file named `compose.yaml` is picked up (the screen writes `docker-compose.yml`).
- Whether UID 1001 collides with a DSM account.
- The common user ID 1026 and group 100 are community habit, not a Synology document.
- Menu names for the DSM firewall, reverse proxy and the Project update actions.
- How DSM ACLs treat a numeric user that is not a DSM account.
