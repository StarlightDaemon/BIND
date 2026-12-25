# BIND on CasaOS and ZimaOS

Status: **untested on this platform** (ARM: **tested by emulation only**). Written from documentation. Never run on CasaOS or ZimaOS. The Compose file has since been started locally with a locally built image (see "Checked locally"); it has not run on CasaOS or ZimaOS.

This package is one Compose file with an `x-casaos` block for the generic image `starlightdaemon/bind`. You can paste it into the "customized app" screen. The same file is the starting point for a store entry later.

## Before you start

- Check the machine is x86-64. ZimaOS runs on x86-64 hardware (ZimaBoard, ZimaBlade, ZimaCube and generic PCs). The catalog entry specifies amd64. For a 64-bit Raspberry Pi, see the [manual Compose testing notes](../README.md#choosing-an-image).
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

Then open `http://<device-ip>:5050`. On the first visit BIND asks for a [setup code](../../docs/TROUBLESHOOTING.md#setup-asks-for-a-code) and a new login. The code is in the container log: open the app's settings, then **Terminal & Logs** and **Logs** (menu name not verified), or run `docker logs bind` over SSH. Every start prints a new code until the login exists; use the newest. BIND collects nothing before that. By default it only answers requests from private network addresses.

## Data folder and permissions

**Local disk only:** the data folder must be on a disk of this NAS, not on a network share (SMB or NFS) mounted from another machine. SQLite can damage its database there.

BIND keeps everything in `/app/data`, which is `/DATA/AppData/bind/data` on the device. Back that folder up. The container starts as root, gives `/app/data` to `PUID:PGID` and then drops to that user, so a folder that Docker creates as root is fine.

The file passes `$PUID`, `$PGID` and `$TZ`, the same way the official Jellyfin app does. If your version does not fill them in, the value is blank, which BIND treats as not set, and it runs as 1001:1001.

## Checked locally

On 2026-12-15 `docker-compose.yml` was run on a Linux machine with Docker, using a local build of the image, not the published image and not CasaOS or ZimaOS. Scraping was switched off, and the port was bound to 127.0.0.1 only. Changed for the test: image, container name, port and data path.

- With `PUID=1000`, `PGID=1000` and `TZ` filled in (as the platforms typically do): healthy, `/health` answered, all processes ran as 1000:1000, files belonged to 1000:1000, the time zone applied, and the data and generated secret key survived `down` and `up`.
- With all three left blank: also healthy, and BIND ran as its defaults, 1001:1001 and UTC, with the same data kept across `down` and `up`.
- Nothing needed fixing. The Compose file passes `docker compose config -q`.

What this proves: the container starts and keeps its data with the user IDs CasaOS and ZimaOS usually give, and blank values are harmless. What it does not prove: that custom import accepts the file, reads `x-casaos`, fills in `$PUID`, `$PGID` and `$TZ`, or shows the icon. The package stays untested on this platform.

## Checklist for a test on ZimaOS or CasaOS (or a virtual machine)

1. Use an x86-64 system. Open the custom install screen and import `docker-compose.yml`.
2. Does it accept the file, including the top-level `name:` and `x-casaos` block? Are title, icon and port 5050 shown?
3. Are `PUID`, `PGID` and `TZ` filled in? If not, does the app still start?
4. Install. Is the app healthy, and does its tile open `http://<device-ip>:5050` and show the first-visit login page?
5. Check the data folder `/DATA/AppData/bind/data`: owner (`ls -ln`) and the presence of `.secret_key`.
6. Stop, remove and re-install with the same folder. Are the login and settings kept?
7. Note which menu names you used and update this file.

## Settings

Do not add app settings (target URL, scrape interval, proxies, login) as environment variables. Use the Settings page in BIND. A variable set on the container locks that setting.

## Update

The file uses the `latest` tag, which stays on the earlier amd64 build until 3.0.0 ships and then tracks stable releases. The `edge` tag follows the main branch. Pull the new image by re-creating or updating the app (the exact action name is not verified). Fixed release candidate tags are available for testing. Stable 3.0.0 is still pending. In a store, `latest` also disables the store's update check.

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
