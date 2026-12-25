# BIND on Synology DSM

Status: **untested on this platform** (ARM: **tested by emulation only**). Checked locally on 2026-12-15 (see "Checked locally"). Written from documentation and third-party guides. Never run on a Synology.

This package is one Compose file for the generic image `starlightdaemon/bind`, for a Container Manager Project.

## Check your model first

The default `latest` tag is amd64 only until 3.0.0 ships. For 64-bit ARM testing, [choose an arm64 image](../README.md#choosing-an-image) before starting the project.

- Plus-series models (for example DS923+, DS224+) use Intel or AMD x86-64 and fit.
- Many cheaper Value and J models (for example DS124, DS223, DS423, DS223j) use ARM (aarch64). Check that your model supports Container Manager.
- 32-bit ARM models cannot run Container Manager at all.
- To check: enable SSH (Control Panel, Terminal & SNMP) and run `uname -m`. `x86_64` works. `aarch64` needs an arm64 build.

The model lists in the research are third-party and partly from search snippets, so treat them as a guide only.

## Requirements

- DSM 7.2 or later with the **Container Manager** package installed (Package Center). Container Manager ships Docker 24.0.2 and an older Compose. The file avoids newer syntax.

## Ports

DSM uses 5000 (HTTP) and 5001 (HTTPS) for its own web interface. BIND uses 5050 and is not known to clash, but this is not checked against the full DSM port list. If another service already uses 5050, the container is created but does not start ("port is already allocated" or "address already in use"); change only the left number, for example `"5051:5050"`. Do not change the port mapping to 5000 or 5001. If you turn on the DSM firewall, allow port 5050 from your network.

## Install

1. In File Station, create `/volume1/docker/bind/` and the subfolder `/volume1/docker/bind/data/`. The volume number may differ on your NAS. Container Manager does not create the subfolder, and the project fails if it is missing.
2. Open **Container Manager**, **Project**, **Create**. Project name `bind`. Path `/volume1/docker/bind`.
3. Source: create a new file and paste the contents of `compose.yaml`. If you changed the volume number, change it in the file too.
4. Skip the Web Station portal step. Finish. Container Manager pulls the image and starts it.
5. Open `http://<nas-ip>:5050`. On the first visit BIND asks for a [setup code](../../docs/TROUBLESHOOTING.md#setup-asks-for-a-code) and a new login. The code is in the container log: **Container Manager > Container**, the container `bind`, then **Log** (menu name not verified), or run `sudo docker logs bind` over SSH. Every start prints a new code until the login exists; use the newest. BIND collects nothing before that. By default it only answers requests from private network addresses.

The file uses an absolute path on purpose. Reports say relative paths such as `./data` do not work in the Project screen.

## Folder permissions (ACLs)

**Local disk only:** the data folder must be on a disk of this NAS, not on a network share (SMB or NFS) mounted from another machine. SQLite can damage its database there.

DSM shared folders carry Synology ACLs. Users report that a container then sees odd modes and cannot write, or that `chown` inside the container fails with "Operation not permitted".

By default the container starts as root and tries to give the data folder to 1001:1001. If DSM refuses, BIND carries on as long as the folder is writable by the user it runs as. If it stops with a message that the data folder is not writable (the container then keeps restarting; the message is in the project's container log), use one of these:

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

DSM can proxy a name to the container (Control Panel, Login Portal, Advanced, Reverse Proxy, to `localhost` port 5050). If you do:

- Set the address you open BIND at as **RSS Base URL Override** on the Scraping tab of BIND's Settings page (the `BASE_URL` setting).
- The trusted proxy is not on the Settings page; `BIND_TRUSTED_PROXIES` is managed by the administrator. Add a line such as `BIND_TRUSTED_PROXIES=172.18.0.1` to `/volume1/docker/bind/data/config.env` (it applies within seconds), or add it under `environment:` in the file and rebuild the project. Use the single address BIND sees for the proxy, not a whole range. With DSM's proxy reaching the published port on `localhost`, that is usually the gateway of the project's Docker network: `sudo docker network inspect bind_default --format '{{range .IPAM.Config}}{{.Gateway}}{{end}}'`. Confirm it in the security log on BIND's Logs page. See [Trusted proxies](../../docs/CONFIGURATION.md#trusted-proxies-bind_trusted_proxies).

The menu path, the network name and how BIND sees client addresses behind DSM's proxy are not tested.

## Update

Container Manager does not update Project images by itself. In the project folder over SSH:

```bash
sudo docker compose pull
sudo docker compose up -d
```

Or in the UI: stop the project, use the action that cleans or rebuilds it, and start it again. The menu names are not verified. Back up `/volume1/docker/bind/` before updating. The data is a single SQLite file inside `data/`.

## Checked locally (2026-12-15)

On 2026-12-15 this Compose file was started on a Linux test machine with a rootless Docker, using a locally built image of the same code as the published one (the published image was not used). The image name, the port (bound to the test machine's own loopback address only), the container name and the host folder were changed for the test, and `SCRAPING_ENABLED=false` was added. DSM's refusal to change the owner was simulated by dropping the container's `CHOWN` capability (`cap_drop: [CHOWN]`), with a folder owned by another user (1026:100).

What was run:

- Folder owned by 1026:100, mode 777, default settings: BIND printed "could not change the owner ... continuing", ran as 1001:1001, was healthy, and `/health` answered.
- Same folder, mode 755 (not writable for 1001): the container stopped at once with "the data folder /app/data is not writable by user 1001:1001" and the fix text, and the restart policy kept restarting it. The message is in the container log.
- Fixes: `PUID: "1026"` and `PGID: "100"` (no ownership change needed; files were then 1026:100); `user: "1026:100"` (same result); and setting the owner to 1001:1001 on the folder, as the guide says (healthy, files 1001:1001). The key and database survived `down` and `up`.
- The port clash was not run for this file; it behaved the same way for the other packages (see the QNAP and OpenMediaVault guides).

What this does not prove: nothing ran on a Synology, on DSM's own ACL handling, in the Container Manager Project screen, or with its Docker and Compose versions. Whether a missing `data` folder stops the project is not shown here (the test Docker creates a missing folder by itself). Only an x86-64 machine was used.

### Checklist for a test on a real Synology

1. Record `uname -m`, the image tag, and the DSM and Container Manager versions.
2. Create `/volume1/docker/bind/data` in File Station. Create the Project with the file and start it. Does it start with the folder missing (try once without it)?
3. Open `http://<nas-ip>:5050`, create the login. `curl http://<nas-ip>:5050/health` answers.
4. Over SSH: `ls -ln /volume1/docker/bind/data` and `docker top bind` (or `ps`) show which user the app runs as and which owner the files have.
5. If it stops with "not writable", try `sudo chown -R 1001:1001 /volume1/docker/bind/data`, or `PUID` and `PGID` from `id <username>`; note which worked.
6. Stop and start the Project: the login still works. Note whether port 5050 clashes with anything.
7. Try the update steps and write down the real menu names.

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
