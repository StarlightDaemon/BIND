# BIND on UGREEN UGOS Pro

Status: **untested on this platform** (ARM: **tested by emulation only**). Checked locally on 2026-12-15 (see "Checked locally"). Written from documentation, guides and forum posts. Never run on a UGREEN NAS.

This package is one Compose file for the generic image `starlightdaemon/bind`, for a Project in the UGOS Pro Docker app.

## Check your model first

The default `latest` tag is amd64 only until 3.0.0 ships. For 64-bit ARM testing, [choose an arm64 image](../README.md#choosing-an-image) before starting the project. UGREEN says the DXP models that support Docker (DXP4800 Plus, DXP4800 Pro, DXP4800 GT, DXP2800 GT, DXP6800 Pro, DXP8800 Plus, DXP480T Plus) are x86-64 and fit. The DH4300 Plus supports Docker but is ARM64, so it needs the arm64 image. The DH2300 has no official Docker support. The model list is from a UGREEN page that mixes names (DXP6800 Pro and Ultra), so check your model on UGREEN's site.

## Install

1. Install **Docker** from the App Center. It creates a shared folder named `docker` (reported; confirm in the file manager).
2. In the file manager create `docker/bind/data`. Check the real path: it is usually `/volume1/docker/bind/data`, but the number can differ. Edit the file if it does. Do not tick "Only accessible for administrators" on the folder, because users report permission problems when it is ticked.
3. Open **Docker**, **Project**, **Create**. Name `bind`. Keep the storage path the wizard suggests, or pick a folder inside the Docker shared folder.
4. Paste `compose.yaml` and click **Deploy**. Docker pulls the image and starts it.
5. Open `http://<nas-ip>:5050`. On the first visit BIND asks for a [setup code](../../docs/TROUBLESHOOTING.md#setup-asks-for-a-code) and a new login. The code is in the container log: **Docker > Container**, the container `bind`, then **Log** (menu name not verified), or run `sudo docker logs bind` over SSH. Every start prints a new code until the login exists; use the newest. BIND collects nothing before that. By default it only answers requests from private network addresses.

UGREEN's own article says relative paths such as `./data` are created inside the Project folder. That is a simpler alternative to the absolute path: change the volume line to `./data:/app/data`. The file keeps the absolute path so the data sits in a folder you chose.

## Ports

UGOS Pro's own web interface uses 9999 (HTTP) and 9443 (HTTPS). Port 80 and 443 are taken by UGOS's web server, and 53 by its DNS service. Port 5050 is not named anywhere I found, so the file keeps it. UGREEN publishes no official port list; check with `ss -tlnp` over SSH if the project will not start. If 5050 is taken, the container is created but does not start ("address already in use" or "port is already allocated"); change only the left number, for example `"5051:5050"`.

## Folder permissions and user IDs

**Local disk only:** the data folder must be on a disk of this NAS, not on a network share (SMB or NFS) mounted from another machine. SQLite can damage its database there.

BIND runs as 1001:1001 by default. The container starts as root, gives `/app/data` to that user and then drops to it. The file leaves `PUID` and `PGID` alone because I found no UGREEN convention for them. Some users report that UGOS folders carry ACLs that block a container user, even when the screen shows the folder as accessible. If BIND stops with a message that the data folder is not writable (the container keeps restarting and the message is in its log), try one of these over SSH:

- `sudo setfacl -Rm u:1001:rwX /volume1/docker/bind/data`, then restart the project.
- Or run as your own user: add `PUID` and `PGID` (find them with `id <username>`), and give that user write access.

Do not make the folder world-writable unless nothing else works.

## Settings

Do not add app settings (target URL, scrape interval, proxies, login) as environment variables. Use BIND's Settings page. A variable set on the container locks that setting.

## Update

Stop the project, pull the image again and deploy again (exact button names not verified). Do not update App Center container apps this way, but this project is not one. Back up `docker/bind/` first.

## Not verified

- Nothing here has been run on a UGREEN NAS.
- That the Docker app creates a shared folder called `docker` at `/volume1/docker`.
- Whether UGOS Pro reserves port 5050.
- The names of the buttons in the Project screen.
- UID values of UGOS users, and how ACLs treat user 1001.
- Whether a developer route into App Center exists for container apps. UGREEN's developer documentation could not be read.

## Checked locally (2026-12-15)

On 2026-12-15 this Compose file was started on a Linux test machine with a rootless Docker, using a locally built image of the same code as the published one (the published image was not used). The image name, the port (bound to the test machine's own loopback address only), the container name and the host folder were changed for the test, and `SCRAPING_ENABLED=false` was added. UGOS's ACL-managed folders were imitated with the container's `CHOWN` capability dropped.

What was run:

- Folder owned by another user (1000:10, mode 770), default settings: BIND gave the folder to 1001:1001, ran as 1001:1001, was healthy, `/health` answered, and the key and database survived `down` and `up`.
- With the ownership change refused and the same folder: the container stopped with "the data folder /app/data is not writable by user 1001:1001" and kept restarting. Giving numeric user 1001 write access with an ACL (`setfacl -Rm u:1001:rwX`, the guide's first fix; applied on the test host to the user ID that 1001 has outside the container) made it start. Using `PUID: "1000"` and `PGID: "10"` on a folder owned by 1000:10 also worked, with no ownership change.
- The relative `./data` alternative started and wrote its data next to the Compose file.

What this does not prove: nothing ran on a UGREEN NAS or in the UGOS Pro Project screen; UGOS's real ACLs, user numbers and port use are unknown. The numbers 1000 and 10 are an example only. Only an x86-64 machine was used.

### Checklist for a test on a real UGREEN NAS

1. Record the model, CPU architecture, image tag, UGOS Pro version and Docker app version.
2. Check where the Docker shared folder really is; create `bind/data` in it.
3. **Docker > Project > Create**: paste the file, **Deploy**.
4. `http://<nas-ip>:5050` opens; `/health` answers; create the login. Note whether 5050 is free (`ss -tlnp`).
5. Over SSH: `ls -ln` and `getfacl` on the data folder, and `docker top bind`, show the owner, ACL and running user.
6. If "not writable" appears, try the `setfacl` command from this guide and note whether it works; try `PUID` and `PGID` from `id <username>` as the other route.
7. Stop and start the project: the login still works. Write down the real button names for update.

## Sources

- https://ai.ugreen.com/blogs/knowledge/docker-docker-compose-ugreen-nas (read 2026-12-15)
- https://ai.ugreen.com/pages/solution-software (read 2026-12-15)
- https://www.needtoknowit.com.au/blog/ugreen-nas-docker-containers-guide.md (third party, read 2026-12-15)
- https://help.nextcloud.com/t/nextcloud-docker-on-ugreen-dxp4800-ssd-hdd-403-forbidden-access-denied/244832 (search result, 2026-12-15)
- https://forum.syncthing.net/t/ugreen-ugos-docker-syncthing-watcher-permission-denied-while-scan-sync-works-root-cause-was-host-acl-blocking-inotify/26788 (read 2026-12-15)
- https://community.roonlabs.com/t/docker-install-on-ugreen-dxp4800-pro-not-writing-data-to-target-folder-ref-lunfe2/321625 (search result, 2026-12-15)
