# BIND on QNAP Container Station

Status: preliminary and untested, 2026-12-15. Written from documentation and community posts. Never run on a QNAP.

This package is one Compose file for the generic image `starlightdaemon/bind`, for a Container Station 3 application on QTS or QuTS hero.

## Check your model first

The image is **amd64 only today**. arm64 is planned. QNAP lists Docker support for 64-bit x86 and 64-bit ARM NAS (and some 32-bit ARM). x86 models (Intel and AMD) fit. ARM models need the arm64 image, and 32-bit ARM cannot run it at all. Over SSH, `uname -m` says `x86_64` (fits) or `aarch64` (wait for arm64). Which individual QNAP models are ARM was not checked.

## Install

1. Install **Container Station** from the App Center.
2. In **Control Panel > Shared Folders** check that a shared folder named `Container` exists. Container Station reportedly creates it on first start, but reports differ. If you cannot create it, the name may be reserved for Container Station. Create the subfolders `bind/data` inside it (File Station). Container Station will only accept folders that are real shared folders.
3. In Container Station open **Applications**, then **Create**. Name `bind` (1 to 32 characters: a-z, 0-9, hyphen, underscore).
4. Paste `compose.yaml`. Use **Validate**, then **Create**. In Advanced Settings you can set the default web URL port to 5050.
5. Open `http://<nas-ip>:5050`. BIND asks you to create a login on the first visit. By default it only answers requests from private network addresses.

## Ports

QNAP uses 8080 and 443 (NAS web), 80 (web server), 5000 and 5001 (WebDAV), 5002 to 5005 and 5100 (AMIZcloud), 5027 to 5029 (Qsirch), and 2376, 6443 and 61000 to 62000 for Container Station. 5050 is not in QNAP's published list, so the file keeps it. Other apps you installed may still use it. If `docker ps` shows a clash, change only the left number, for example `"5051:5050"`.

## Folder permissions and user IDs

BIND runs as 1001:1001 by default. The container starts as root, gives `/app/data` to that user and then drops to it. This file leaves `PUID` and `PGID` alone because QNAP has no clear convention: community posts disagree (the `admin` account is reported as 0:0, linuxserver's QNAP guide uses a separate user such as 500:100). If the change of owner is refused and BIND stops with a message that the data folder is not writable, find a user's numbers with `id <username>` over SSH, then either set `PUID` and `PGID` in the file, or set the owner once with `chown -R 1001:1001 /share/Container/bind/data`.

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

## Sources

- https://www.qnap.com/en/how-to/tutorial/con_show.php?cid=510 (read 2026-12-15)
- https://www.qnap.com/en/how-to/tutorial/con_show.php?cid=511 (read 2026-12-15)
- https://www.qnap.com/en/how-to/faq/article/what-network-ports-are-used-by-qts-quts-hero-and-qutscloud-systems (read 2026-12-15)
- https://community.qnap.com/t/container-station-env-files-for-a-docker-vs-ssh/1947 (read 2026-12-15)
- https://community.qnap.com/t/container-station-failed-to-create-container-filder/4184 (search result, 2026-12-15)
- https://www.linuxserver.io/2017/09/17/how-to-setup-containers-on-qnap (search result, 2026-12-15)
- https://www.qnap.com/en/software/container-station (read 2026-12-15)
