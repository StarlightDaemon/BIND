# BIND on OpenMediaVault

Status: **untested on this platform** (ARM: **tested by emulation only**). Checked locally on 2026-12-15 (see "Checked locally"). Written from documentation and the plugin's source. Never run on OpenMediaVault.

This package provides a Compose file and example environment settings for the **openmediavault-compose** plugin (omv-extras), for the generic image `starlightdaemon/bind`. Until 3.0.0 ships, `latest` is amd64 only. The `edge` image and 3.0.0 release candidates also support arm64 under emulation. Physical ARM testing is pending.

## Prerequisites

1. Install OMV-Extras, then the `openmediavault-compose` plugin (**System > Plugins**).
2. In **Services > Compose > Settings**, set the **Compose Files** shared folder and the **Data** shared folder. The Data folder is what `CHANGE_TO_COMPOSE_DATA_PATH` in the file turns into. Saving fails if the file uses that text and no Data folder is set.
3. Make a dedicated app user in the OMV web page (the OMV wiki calls it `appuser`) and give it access to the Data shared folder. Do not add it to the `docker` group. OMV users have group `users`, GID 100. Look up the numbers over SSH with `id appuser`.

## Install

1. **Services > Compose > Files > Create** (or **Add from URL** with a raw link to `bind.yml`). Name it `bind`.
2. Paste [bind.yml](bind.yml) into the file body.
3. Paste these lines into the env body, replacing the example numbers with the user and group IDs from `id appuser`. Leave the other settings empty.

   ```text
   BIND_PUID=1002
   BIND_PGID=100
   ```

4. Optionally set `TZ` once in **Edit global environment file**. It defaults to `Etc/UTC`.
5. Click **Check**, then **Up**. Open `http://<nas-ip>:5050`. On the first visit BIND asks for a [setup code](../../docs/TROUBLESHOOTING.md#setup-asks-for-a-code) and a new login. The code is in the container log: **Services > Compose > Files**, the log action, or run `docker logs bind` over SSH. Every start prints a new code until the login exists; use the newest. BIND collects nothing before that. By default it only answers requests from private network addresses.

**Local disk only:** the data folder must be on a disk of this NAS, not on a network share (SMB or NFS) mounted from another machine. SQLite can damage its database there.

The data is stored in `<Data shared folder>/bind/data`. The path is absolute on purpose. The plugin's backup skips relative `./` mounts. The `# BACKUP` comment on the volume line includes it in backups (the default size limit is 1 GB per volume).

## If something goes wrong

- The container keeps restarting: look at its log (**Services > Compose > Files**, the log action, or `docker logs bind`). Two messages come from BIND itself: "PUID and PGID must be numbers" (use numbers from `id appuser`, not the name) and "the data folder /app/data is not writable" (the folder is owned by someone else and the owner could not be changed; set `BIND_PUID` and `BIND_PGID` to the folder's owner).
- Empty `BIND_PUID` and `BIND_PGID` mean 1001:1001, and BIND gives the data folder to that user when it starts. If your app user is a different one, set the numbers.
- The container is created but not running, with "port is already allocated" or "address already in use": another service uses port 5050. Change only the left number in `ports` (for example `"5051:5050"`).

## Notes on the file

- Ports are written as literal `5050:5050` because the plugin builds its web link from literal ports.
- There is no `env_file:` line. The plugin passes the env files itself.
- Every `${...}` has a default, so the plugin's Check does not report missing variables. The PUID and PGID variables are named `BIND_PUID` and `BIND_PGID` so they do not collide with variables other apps put in the global file.
- Do not add app settings (target URL, scrape interval, proxies, login) here. Use BIND's Settings page. A variable set on the container locks that setting.
- No health check is set. The image has its own.

## Update

Use **Services > Compose > Schedule** with the Update action, or **Pull** then **Up** on the file. If a backup job is also enabled, it runs first and stops the container, which is safe for SQLite. With the `latest` tag an update picks up new images.

## Checked locally (2026-12-15)

On 2026-12-15 this Compose file was started on a Linux test machine with a rootless Docker, using a locally built image of the same code as the published one (the published image was not used). The image name, the port (bound to the test machine's own loopback address only), the container name and the data path were changed for the test, and `SCRAPING_ENABLED=false` was added so the app contacted nothing. Nothing else in the file was changed.

What was run:

- The data folder was prepared like an OMV shared folder (owner root, group `users` 100, mode 2775). The env file was used with the placeholder replaced by that path, the way the plugin does it, in three forms: `BIND_PUID=1002` and `BIND_PGID=100` (the wiki's example numbers), both left empty, and no env file at all.
- With 1002 and 100: the container became healthy in about 6 seconds, `/health` answered, the app processes ran as 1002, and the files in `bind/data` belonged to 1002:100. The `bind` folder above it was created by Docker and belongs to root.
- With both empty (or no env file): it ran as 1001:1001 and gave the folder to 1001:1001, even when the folder was owned by another user before. So an empty value does not "keep the folder's owner"; set the two numbers.
- Taking the container down and up again kept the database content and the generated secret key.
- A text value such as `BIND_PUID=appuser` makes the container stop at once with the message "PUID and PGID must be numbers", and the restart policy keeps restarting it. Use the numbers from `id appuser`.
- A second copy on the same host port failed to start ("port is already allocated"); the first one was not affected.

What this does not prove: nothing ran on OpenMediaVault, with the plugin's own Check, Up, backup and update actions, with real omv-extras shared folders (ACLs, `docker` group), or with the published image. Only an x86-64 machine was used.

### Checklist for a test on a real OMV machine

1. Install omv-extras and the Compose plugin; set the Compose Files and Data shared folders.
2. Create the app user and note its numbers with `id appuser`.
3. Create the file `bind` from `bind.yml`, with both IDs in the env body as shown above. Press **Check**: no warning about missing variables or the Data folder.
4. Press **Up**. Confirm the container is healthy, and that `http://<nas-ip>:5050/health` answers.
5. Over SSH, `ls -ln <Data folder>/bind/data` shows your numbers as owner; `docker top bind` shows the same user.
6. Create the login in the web page, then **Down** and **Up**: the login still works.
7. Run **Pull**, then **Up**, and a backup job once; confirm the container restarts and the data is still there.
8. Note the OMV and plugin versions, and then change the status line at the top of this guide.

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
