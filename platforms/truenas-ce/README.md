# BIND on TrueNAS Community Edition

Status: **untested on this platform** (ARM: **tested by emulation only**). Written from documentation. Never run on TrueNAS.

This package is one Compose file for the generic image `starlightdaemon/bind` (amd64). There is no catalog app yet. Target systems are the Docker-based releases: 25.10 and later (the research saw 26 and 27.0 in the release notes).

## Before you start: the dataset

BIND keeps everything in `/app/data`. Use a host path on a dataset. A host path is the recommended storage for production. ixVolume storage is meant for tests.

1. Create a dataset, for example `apps/bind`, under your pool. Create it first: the install form cannot create one for you.
2. The container starts as root and gives the folder to `PUID:PGID` (568:568 in the file, the TrueNAS `apps` user). That change can be refused on ACL-managed datasets. A refused change is not fatal if the folder is already writable, so also give 568 write access yourself: **Datasets**, select the dataset, **Permissions**, **Edit**, then add an entry for user and group 568 with Modify or Full control, applied recursively. The exact button names are not verified.
3. **Local disk only:** use a dataset on a pool of this machine, not a network share (SMB or NFS). SQLite can damage its database there.

## Install via YAML

1. Open **Apps**, **Discover Apps**, the three-dot menu, then **Install via YAML**.
2. Name: `bind` (lowercase letters, digits and hyphens, starting with a letter. It cannot be changed later).
3. Paste `compose.yaml` into **Custom Config**. Change `POOL` and the dataset path. Change the host port if `30050` is taken.
4. Save. Open `http://<truenas-ip>:30050`. On the first visit BIND asks for a [setup code](../../docs/TROUBLESHOOTING.md#setup-asks-for-a-code) and a new login. The code is in the container log: **Apps**, the app, then the log button of its container under **Workloads** (button name not verified), or run `sudo docker logs <container>` in a shell (`sudo docker ps` shows the name). Every start prints a new code until the login exists; use the newest. BIND collects nothing before that. By default it only answers requests from private network addresses.

TrueNAS checks YAML syntax only. If the app stays stopped, look at its logs in the Apps list.

There is no Web UI button for YAML apps. The unofficial `x-portals` key seen in forum posts is not used here.

## Alternative: the Custom App form

Apps, Discover Apps, **Custom App**. Image `starlightdaemon/bind`, tag `latest`. Environment variables `PUID=568` and `PGID=568`. Port: container 5050 to a free host port. Portal: HTTP, path `/`. Storage: Host Path, mounted at `/app/data`, with **Enable ACL** and an entry for 568. Leave the Custom User at its default. The form gives you the Web UI button.

## Checked locally (2026-12-15)

Run on a Linux machine with Docker, not on TrueNAS, using a locally built image. `compose.yaml` was started with only these test changes: local image, loopback port, a scratch folder owned by 568:568 standing in for the dataset, and the scraper switched off.

- The app became healthy and `/health` answered. Its processes ran as 568:568 and everything in the data folder was owned by 568:568.
- After `down` and `up` the data and the generated secret key were unchanged.
- Dataset owned by root: the container gave the folder to 568:568 itself and started. When the ownership change is refused (simulated by dropping the CHOWN capability), the app starts only if 568 can already write to the folder (checked with a world-writable folder); otherwise it stops with a message naming the fix. That is why step 2 above asks you to grant 568 write access.
- The catalog draft's restrictions (user 568, all capabilities dropped, no-new-privileges) were also run by hand: healthy. See the catalog draft's notes.

This does not prove it works on TrueNAS. Not checked: the Install via YAML screen, how TrueNAS treats the Compose file, ZFS or ACL datasets, the Update button, access from other computers, and the published image.

The package stays **untested on this platform.**

## Checklist for a test on a real TrueNAS system or virtual machine

1. Use 25.10 or later. Create the dataset first. Note the exact permission screen labels and fix step 2 above.
2. Paste `compose.yaml` with your pool path. Does the form accept it? Does the app reach "Running"?
3. Does `http://<truenas-ip>:30050` open, and does the first-visit login appear? Is `/health` reachable?
4. In a shell: `docker exec <container> id` (expect 568) and `ls -ln` of the dataset (owner 568).
5. Does the chown work on the dataset, with and without an ACL? Does a refused chown still start the app once 568 has access?
6. Restart the app and reboot the system: do the login and data survive?
7. Does the Custom App form route work (the Web UI button)? Does the Update button work for a YAML app?
8. Is 30050, or port 5050, accepted?
9. Record the results here and change "untested on this platform" to "tested on" with the version only for what was confirmed.

## Settings

Do not add app settings (target URL, scrape interval, proxies, login) as environment variables. Use the Settings page in BIND. A variable set on the container locks that setting.

## Update

Change the tag or pull the image again, then restart the app from **Apps**. How the Update button behaves for YAML apps is not verified. Take a ZFS snapshot of the dataset before updating.

## Catalog submission (later)

Not started. The official catalog is `truenas/apps`. New apps go in `ix-dev/community/<app>/`. Points from the research:

- Required files: `app.yaml`, `ix_values.yaml`, `questions.yaml`, `README.md`, `templates/docker-compose.yaml`, `templates/test_values/basic-values.yaml`. The templates use TrueNAS's Jinja library.
- CI starts the app and waits up to 10 minutes for health. Host ports in the catalog must be unique.
- The guide asks apps to run as UID/GID 568 where possible, and says to prefer images on GHCR over Docker Hub. BIND is on Docker Hub only today. Publishing a GHCR copy would be a project decision.
- The library drops all Linux capabilities by default. BIND's entrypoint needs the CHOWN, SETUID and SETGID capabilities to give the folder away and drop to a user. A catalog version would either add those capabilities or run directly as 568 with `user:`, which the image supports.
- The guide wants a health check that works with tools in the image. BIND's built-in check uses Python, and the image has no curl or wget. Whether that is acceptable is unknown.
- TrueNAS "reserves the right to reject" apps. Whether a project with no TrueNAS maintainer is accepted is UNVERIFIED. Open an issue or Discussion first.
- The community train needs an icon and screenshots on the TrueNAS CDN. The reviewer uploads them.

## Sources

- https://apps.truenas.com/managing-apps/installing-custom-apps
- https://apps.truenas.com/getting-started/app-storage/
- https://apps.truenas.com/managing-apps/installing-apps
- https://www.truenas.com/docs/scale/25.10/scaleuireference/apps/
- https://www.truenas.com/docs/scale/25.10/scaleuireference/apps/installcustomappscreens/
- https://www.truenas.com/docs/scale/26/apps/installcustomappscreens/
- https://www.truenas.com/docs/scale/26/gettingstarted/versionnotes/
- https://www.truenas.com/docs/scale/27/gettingstarted/versionnotes/
- https://raw.githubusercontent.com/truenas/apps/master/CONTRIBUTIONS.md
- https://raw.githubusercontent.com/truenas/apps/master/library/2.3.22/container.py
- https://forums.truenas.com/t/ability-to-configure-portal-links-when-adding-docker-yaml/22372

## Not verified

- Nothing here has been run on TrueNAS.
- The 27.0.0 release date (2026-12-08) and the 26 to 27 rename come from one docs page. Confirm on the TrueNAS site.
- Whether Install via YAML keeps Docker's default capabilities, so the container's `chown` and user switch work. The catalog library drops them; custom YAML is passed to Compose as written, which suggests it keeps them.
- Whether a host port below 9000, or 5050, works. 30050 avoids the question.
- Exact labels of the dataset permission screens in 25.10 and later.
- Whether a top-level `name:` conflicts with the Name field. The file leaves it out.
- What the Update button does for YAML apps.
- Whether `x-portals` works. It is unsupported, so it is not used.
- How BIND's allowed-IP list sees client addresses behind Docker's bridge. Not tested.
