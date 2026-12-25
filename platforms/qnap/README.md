# BIND on QNAP Container Station

Status: **untested on this platform** (ARM: **tested by emulation only**). Checked locally on 2026-12-15 (see "Checked locally"). Written from documentation and community posts. Never run on a QNAP.

This package is one Compose file for the generic image `starlightdaemon/bind`, for a Container Station 3 application on QTS or QuTS hero.

## Check your model first

The default `latest` tag is amd64 only until 3.0.0 ships. For 64-bit ARM testing, [choose an arm64 image](../README.md#choosing-an-image) before starting the project. QNAP lists Docker support for 64-bit x86 and 64-bit ARM NAS (and some 32-bit ARM). x86 models (Intel and AMD) fit. ARM models need the arm64 image, and 32-bit ARM cannot run it at all. Over SSH, `uname -m` says `x86_64` (fits) or `aarch64` (requires an arm64 build). Which individual QNAP models are ARM was not checked.

## Install

1. Install **Container Station** from the App Center.
2. In **Control Panel > Shared Folders** check that a shared folder named `Container` exists. Container Station reportedly creates it on first start, but reports differ. If you cannot create it, the name may be reserved for Container Station. Create the subfolders `bind/data` inside it (File Station). Container Station will only accept folders that are real shared folders.
3. In Container Station open **Applications**, then **Create**. Name `bind` (1 to 32 characters: a-z, 0-9, hyphen, underscore).
4. Paste `compose.yaml`. Use **Validate**, then **Create**. In Advanced Settings you can set the default web URL port to 5050.
5. Open `http://<nas-ip>:5050`. On the first visit BIND asks for a [setup code](../../docs/TROUBLESHOOTING.md#setup-asks-for-a-code) and a new login. The code is in the container log: **Containers**, the container `bind`, then **Logs** (menu name not verified), or run `docker logs bind` over SSH. Every start prints a new code until the login exists; use the newest. BIND collects nothing before that. By default it only answers requests from private network addresses.

## Ports

QNAP uses 8080 and 443 (NAS web), 80 (web server), 5000 and 5001 (WebDAV), 5002 to 5005 and 5100 (AMIZcloud), 5027 to 5029 (Qsirch), and 2376, 6443 and 61000 to 62000 for Container Station. 5050 is not in QNAP's published list, so the file keeps it. Other apps you installed may still use it. If another service already uses it, the application is created but the container does not start (it stays in the "Created" state with "address already in use" or "port is already allocated" in its log or error message); change only the left number, for example `"5051:5050"`.

## Folder permissions and user IDs

**Local disk only:** the data folder must be on a disk of this NAS, not on a network share (SMB or NFS) mounted from another machine. SQLite can damage its database there.

BIND runs as 1001:1001 by default. The container starts as root, gives `/app/data` to that user and then drops to it. This file leaves `PUID` and `PGID` alone because QNAP has no clear convention: community posts disagree (the `admin` account is reported as 0:0, linuxserver's QNAP guide uses a separate user such as 500:100). If the change of owner is refused and BIND stops with a message that the data folder is not writable, find a user's numbers with `id <username>` over SSH (the container keeps restarting and the message is in its log), then either set `PUID` and `PGID` in the file, or set the owner once with `chown -R 1001:1001 /share/Container/bind/data`.

## Settings, `.env` and volumes

- Do not add app settings (target URL, scrape interval, proxies, login) as environment variables. Use BIND's Settings page. A variable set on the container locks that setting.
- The file has no `.env` and no named volume. Community reports say a `.env` file does not work from the Create screen (it works from SSH); use inline values. A named volume would work (Container Station can create them) but is harder to back up.

## Update

Container Station does not update application images by itself. Re-create the application after pulling the new image, or over SSH in the folder that holds the file: `docker compose pull` then `docker compose up -d`. The exact UI action is not verified. Back up `/share/Container/bind/` first.

## Custom app template (later)

Container Station can read a template list from a JSON file that you host (Preferences, App Templates). That is a separate, optional job and is not prepared here. This package does not include it.

## Not verified

- Nothing here has been run on a QNAP.
- That the `Container` shared folder exists or is created by Container Station on current QTS and QuTS hero.
- Which Compose version Container Station 3 uses (the file avoids `name:` and `version:`).
- Whether `chown` to 1001:1001 works on QNAP shared folders.
- Whether 5050 is free on a real system.
- Which models are ARM, and which of those support Docker.
- The Update steps in the UI.

## Checked locally (2026-12-15)

On 2026-12-15 this Compose file was started on a Linux test machine with a rootless Docker, using a locally built image of the same code as the published one (the published image was not used). The image name, the port (bound to the test machine's own loopback address only), the container name and the host folder were changed for the test, and `SCRAPING_ENABLED=false` was added.

What was run:

- Folder owned by root with mode 777, as an admin-made shared folder might be: healthy in about 6 seconds, `/health` answered, BIND gave the folder to 1001:1001 and ran as 1001:1001. The database and the secret key survived `down` and `up`. A missing `data` subfolder was also created, but only because the test Docker creates missing folders; QNAP's behaviour is not shown.
- With the ownership change refused (the container's `CHOWN` capability dropped) and a root-owned folder with mode 755: the container stopped with "the data folder /app/data is not writable by user 1001:1001" and kept restarting. With the folder owned by 500:100 and `PUID: "500"`, `PGID: "100"` it ran without any ownership change. With a root-owned folder and those two values it gave the folder to 500:100.
- A second copy on the same port failed to start ("address already in use"); the container stayed in the "Created" state, not running.

What this does not prove: nothing ran on a QNAP, in Container Station's Create screen (its Compose version, validation, port list), or on QNAP's shared folders. The numbers 500 and 100 are an example only. Only an x86-64 machine was used.

### Checklist for a test on a real QNAP

1. Record `uname -m`, the image tag, and the QTS or QuTS hero and Container Station versions.
2. Check the `Container` shared folder exists; create `bind/data` in it.
3. **Applications > Create**: paste the file, **Validate**, **Create**. Does the web URL port setting work?
4. `http://<nas-ip>:5050` opens; `/health` answers; create the login.
5. Over SSH: `ls -ln /share/Container/bind/data` and `docker top bind` show owner and running user. If "not writable" appears, try `chown -R 1001:1001` and note whether it works.
6. Stop and start the application: the login still works.
7. Try re-creating the application after a pull, and note the real UI steps.

## Sources

- https://www.qnap.com/en/how-to/tutorial/con_show.php?cid=510 (read 2026-12-15)
- https://www.qnap.com/en/how-to/tutorial/con_show.php?cid=511 (read 2026-12-15)
- https://www.qnap.com/en/how-to/faq/article/what-network-ports-are-used-by-qts-quts-hero-and-qutscloud-systems (read 2026-12-15)
- https://community.qnap.com/t/container-station-env-files-for-a-docker-vs-ssh/1947 (read 2026-12-15)
- https://community.qnap.com/t/container-station-failed-to-create-container-filder/4184 (search result, 2026-12-15)
- https://www.linuxserver.io/2017/09/17/how-to-setup-containers-on-qnap (search result, 2026-12-15)
- https://www.qnap.com/en/software/container-station (read 2026-12-15)
