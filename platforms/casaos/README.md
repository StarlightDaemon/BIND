# BIND on CasaOS and ZimaOS

Status: preliminary and untested, 2026-12-15. Written from documentation. Never run on CasaOS or ZimaOS.

This package is one Compose file with an `x-casaos` block for the generic image `starlightdaemon/bind` (amd64 only today; arm64 is planned). You can paste it into the "customized app" screen. The same file is the starting point for a store entry later.

## Before you start

- Check the machine is x86-64. ZimaOS runs on x86-64 hardware (ZimaBoard, ZimaBlade, ZimaCube and generic PCs). CasaOS on a Raspberry Pi needs the arm64 image, which does not exist yet.
- The icon address in the file points at `platforms/unraid/icon.png` in the repository on GitHub. It is a first-draft icon shared by all platform packages, and the address works once this folder is on the `main` branch.

## Install by custom install (import Compose)

The menu names come from community posts and may differ between versions.

ZimaOS:

1. Open the dashboard and click the **+** icon at the top right, then **Install a customized app**.
2. Click **Import** (top right of the pop-up), open the **Docker Compose** tab and paste the contents of `docker-compose.yml`.
3. Check the generated form: port 5050, data folder `/DATA/AppData/bind/data`. Then install.

CasaOS:

1. Open the **App Store**, then the custom install button at the top right (older versions show **Install a customized app** from the **+** menu).
2. Choose **Import**, paste `docker-compose.yml`, check the form and install.

Then open `http://<device-ip>:5050`. BIND asks you to create a login on the first visit. By default it only answers requests from private network addresses.

## Data folder and permissions

BIND keeps everything in `/app/data`, which is `/DATA/AppData/bind/data` on the device. Back that folder up. The container starts as root, gives `/app/data` to `PUID:PGID` and then drops to that user, so a folder that Docker creates as root is fine.

The file passes `$PUID`, `$PGID` and `$TZ`, the same way the official Jellyfin app does. If your version does not fill them in, the value is blank, which BIND treats as not set, and it runs as 1001:1001.

## Settings

Do not add app settings (target URL, scrape interval, proxies, login) as environment variables. Use the Settings page in BIND. A variable set on the container locks that setting.

## Update

The file uses the `latest` tag, which is rebuilt on every push to the main branch. Pull the new image by re-creating or updating the app (the exact action name is not verified). A fixed version tag (3.0.0 is planned) is not available yet. In a store, `latest` also disables the store's update check.

## Not verified

- Nothing here has been run on CasaOS or ZimaOS.
- Whether custom import reads the `x-casaos` block, and whether it accepts the top-level `name:`.
- Whether `$PUID`, `$PGID` and `$TZ` are filled in on import (they are in the official store).
- The exact menu names on current CasaOS and ZimaOS versions.
- Whether CasaOS and ZimaOS accept the icon (a 512 by 512 PNG).
- Whether CasaOS (not ZimaOS) is still maintained enough to be worth testing. Its repository was last pushed 2026-11-17.
- The `version: "latest"` value in `x-casaos` (the store format asks for a semver string).

## Sources

- https://github.com/IceWhaleTech/CasaOS-AppStore/blob/main/docs/specs/compose-and-x-casaos.md (read 2026-12-15)
- https://github.com/IceWhaleTech/CasaOS-AppStore/blob/main/Apps/Jellyfin/docker-compose.yml (read 2026-12-15)
- https://www.zimaspace.com/docs/developer/app-store-compose-x-casaos (read 2026-12-15)
- https://community.zimaspace.com/t/solved-cannot-build-custom-app-import-from-docker-compose/5977 (search result, 2026-12-15)
- https://shop.zimaspace.com/pages/zimaos-docker-compose-import-error-custom-app (search result, 2026-12-15)
