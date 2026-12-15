# BIND on OpenMediaVault

Status: preliminary and untested, 2026-12-14. Written from documentation and the plugin's source. Never run on OpenMediaVault.

This package is a Compose file and an env file for the **openmediavault-compose** plugin (omv-extras), for the generic image `starlightdaemon/bind`. The image is amd64 only today. OMV 8 supports amd64 and arm64 only, so Raspberry Pi owners need the planned arm64 image.

## Prerequisites

1. Install OMV-Extras, then the `openmediavault-compose` plugin (**System > Plugins**).
2. In **Services > Compose > Settings**, set the **Compose Files** shared folder and the **Data** shared folder. The Data folder is what `CHANGE_TO_COMPOSE_DATA_PATH` in the file turns into. Saving fails if the file uses that text and no Data folder is set.
3. Make a dedicated app user in the OMV web page (the OMV wiki calls it `appuser`) and give it access to the Data shared folder. Do not add it to the `docker` group. OMV users have group `users`, GID 100. Look up the numbers over SSH with `id appuser`.

## Install

1. **Services > Compose > Files > Create** (or **Add from URL** with a raw link to `bind.yml`). Name it `bind`.
2. Paste `bind.yml` into the file body and `bind.env` into the env body.
3. In the env body, set `BIND_PUID` and `BIND_PGID` to your app user's IDs. Leave the rest empty.
4. Optionally set `TZ` once in **Edit global environment file**. It defaults to `Etc/UTC`.
5. Click **Check**, then **Up**. Open `http://<nas-ip>:5050`. BIND asks you to create a login on the first visit. By default it only answers requests from private network addresses.

The data is stored in `<Data shared folder>/bind/data`. The path is absolute on purpose. The plugin's backup skips relative `./` mounts. The `# BACKUP` comment on the volume line includes it in backups (the default size limit is 1 GB per volume).

## Notes on the file

- Ports are written as literal `5050:5050` because the plugin builds its web link from literal ports.
- There is no `env_file:` line. The plugin passes the env files itself.
- Every `${...}` has a default, so the plugin's Check does not report missing variables. The PUID and PGID variables are named `BIND_PUID` and `BIND_PGID` so they do not collide with variables other apps put in the global file.
- Do not add app settings (target URL, scrape interval, proxies, login) here. Use BIND's Settings page. A variable set on the container locks that setting.
- No health check is set. The image has its own.

## Update

Use **Services > Compose > Schedule** with the Update action, or **Pull** then **Up** on the file. If a backup job is also enabled, it runs first and stops the container, which is safe for SQLite. With the `latest` tag an update picks up new images.

## Submitting an example upstream (later)

Not started. The plugin's "Add from example" list is downloaded from `OpenMediaVault-Plugin-Developers/packages`, folder `compose-files/`. What it would take, as read from that repository on 2026-12-15:

- A pull request that adds one folder `compose-files/bind/` with four files: `bind` (a PNG icon with no extension, 256x256 or smaller), `bind.yml` (starting with `---` and a `# Date:` line, with comment links to the GitHub and Docker Hub pages), `bind.env` (may be empty) and `readme` (a short description). The icon does not exist yet.
- The recent merged SolidPing pull request added only those four files. A maintainer added the `list.json` entry in a separate commit, so a pull request does not need to edit `list.json`. This is observed from the history, not a written rule.
- The README there says not to run any `.sh` files when submitting.
- There is no contribution guide and no written acceptance rule. Small and little-known apps have been merged within hours when the author was the app's own author. A maintainer hesitated over a closed-source, paid app, so keep the example free of that kind of doubt.
- Until then, users can use **Add from URL** with a raw link, or paste the text.

## Sources

- https://wiki.omv-extras.org/doku.php?id=omv7:omv7_plugins:docker_compose
- https://wiki.omv-extras.org/doku.php?id=omv8:omv8_plugins:docker_compose
- https://wiki.omv-extras.org/doku.php?id=omv7:docker_in_omv
- https://github.com/OpenMediaVault-Plugin-Developers/openmediavault-compose (`compose.inc`, `omv-compose-run`, `omv-compose-backup`, `omv-compose-update`, read on the `main` branch)
- https://github.com/OpenMediaVault-Plugin-Developers/packages (installer, `compose-files/` and its README)
- https://github.com/OpenMediaVault-Plugin-Developers/packages/pulls (pull requests 57, 58, 61, read 2026-12-15)
- https://www.cnx-software.com/2025/12/26/openmediavault-8-omv8-synchrony-released-for-64-bit-x86-amd64-and-arm-arm64-platforms-only/

## Not verified

- Nothing here has been run on OpenMediaVault.
- The plugin source was read on `main`, which may be newer than the build you have. The `${{ uid:"..." }}` and `${{ tz }}` tokens are in that source but not on the wiki. They are not used here.
- The OMV wiki's user ID 1002 is an example, not a rule.
- Whether UID 1001 already belongs to another OMV user.
- Whether the maintainers accept this particular app. No written criteria exist; only the merge history was read.
- The exact OMV 7 support for 32-bit ARM.
- Whether later `--env-file` entries override earlier ones, as assumed for Compose.
