# BIND on Unraid

Status: **untested on this platform** (ARM: **tested by emulation only**). The template is written from Unraid's documentation and source code. Its values were checked against a locally built image on 2026-12-15 (see "Checked locally"), but the template has not been loaded into Unraid. The owner has Unraid hardware and will test it first.

This is a Docker template for the single generic image `starlightdaemon/bind`. It does not install anything else. The default `latest` tag is amd64 only until 3.0.0 ships. The `edge` tag and release candidates include both amd64 and arm64.

The icon (`icon.png`, drawn from `icon.svg`, 512 by 512) is a first draft and can be replaced by the owner's own artwork under the same file name. The template points at the icon on the `main` branch. The other platform packages use the same file.

## What the template sets

- Port 5050 for the web page and the RSS feed.
- One data folder, `/mnt/user/appdata/bind`, mounted at `/app/data`. **Local disk only:** keep it on a pool or disk of this server, not on a network share mounted under `/mnt/remotes`.
- `PUID=99`, `PGID=100` and `UMASK=022`, so the files belong to Unraid's `nobody:users`. These are in Advanced View. Keep PUID and PGID filled in: clearing PUID means BIND runs as 1001 and clearing PGID selects group 1001. The two defaults apply independently.
- Optional, empty, Advanced fields: public base URL, secret key (masked), allowed IPs, trusted proxies. Empty fields are sent to the container as blank values. BIND treats a blank value as "not set".
- No `TZ` field. Unraid passes the server time zone to every container itself.
- Extra Parameters: `--restart=unless-stopped --stop-timeout=120`. When one of its two processes fails, BIND stops the container and relies on Docker to start it again; Unraid sets no restart policy itself. Docker then also starts BIND with the server, whatever the Autostart switch says, unless you stopped it yourself. BIND finishes a running scrape before it stops; without the second value, Docker ends the container after 10 seconds.
- No app settings such as the scrape interval or the target URL. A value set on the container locks that setting on the app's Settings page, so those are left to the Settings page.

## Private install (before the template is in Community Applications)

For a pre-release trial, read the [checklist](#test-on-your-unraid-server-checklist) first. Its container name, data folder, host port and image replace the template's defaults **before** you press **Apply**.

If `my-bind.xml` already exists in the folder below, it may hold the settings of an existing install. Stop and do not replace it.

1. Get the file `bind.xml` from this folder onto the Unraid flash drive, in the folder `/boot/config/plugins/dockerMan/templates-user/`. Name the copy `my-bind.xml`. Two ways:
   - Over SMB: export the `flash` share, open it, go to `config/plugins/dockerMan/templates-user/` (create the folder if it is missing) and copy the file in.
   - In the Unraid web terminal, once the file is on `main`:

     ```bash
     mkdir -p /boot/config/plugins/dockerMan/templates-user
     if [ -e /boot/config/plugins/dockerMan/templates-user/my-bind.xml ]; then
       echo "my-bind.xml already exists; not replacing it."
     else
       curl -fL -o /boot/config/plugins/dockerMan/templates-user/my-bind.xml \
         https://raw.githubusercontent.com/StarlightDaemon/BIND/main/platforms/unraid/bind.xml
     fi
     ```

2. Open the **Docker** tab and press **Add Container**. Reload the page if it was already open.
3. In the **Template** drop-down, choose `bind` under "User templates".
4. Check the fields. Switch on **Advanced View** (top right) to see PUID, PGID, UMASK and the optional fields. Leave the optional fields empty.
5. Verify the chosen data path before pressing **Apply**. Unraid pulls the image and creates the container, which may start immediately.
6. Click the container icon and choose **WebUI**, or open `http://<unraid-ip>:<chosen-host-port>`. On the first visit BIND asks for a [setup code](../../docs/TROUBLESHOOTING.md#setup-asks-for-a-code) and a new login. The code is in the container log: click the container icon on the **Docker** tab and choose **Logs**, or run `docker logs bind` in the web terminal. Every start prints a new code until the login exists; use the newest. BIND collects nothing before that.

The "Template repositories" box in Docker settings no longer exists in current Unraid, so the flash-drive folder is the way to test a template that is not yet in Community Applications. To change the template, edit the file on the flash drive, reload **Add Container** and pick it again.

## Checked locally

Date: 2026-12-15. Run with `check-locally.sh` in this folder, against a locally built image (not the published one), on a Linux machine with rootless Docker. The script reads `bind.xml` and builds the `docker run` command the way Unraid's Docker manager does (bridge network, `TZ`, `HOST_OS`, `HOST_HOSTNAME`, `HOST_CONTAINERNAME`, every Variable including the blank ones as `-e NAME=`, the port, the data path), with test-only changes: the local image, the port bound to `127.0.0.1`, a scratch folder made like a fresh Unraid appdata folder (owner 99:100, mode 0777) instead of `/mnt/user/appdata/bind`, and scraping switched off.

Result: all checks passed.

- The container became healthy and `/health` answered on the published port.
- The app's processes ran as user 99 (the init process `tini` stays root by design). Files in the data folder were owned by `99:100`.
- The blank optional fields locked nothing: no app setting was pinned by the container, the allowed-IP and proxy values read as unset, the web page was reachable from a private address, and the log showed the default scrape interval and an automatically created secret key.
- Removing the container and creating it again from the same command kept the data and left the secret key file unchanged.
- Starting with `PUID=1234`, `PGID=5678` re-owned the folder to that pair.
- A data folder owned by root was handed back to `99:100` and started normally.

What this proves: the template's values, run as Unraid would pass them, work with the image. What it does not prove: anything about Unraid itself. The template was not loaded into Unraid, the Docker tab, the WebUI link, the update indicator, the file system under `/mnt/user` and Unraid's real folder creation were not seen, and the published image and its tags were not used. The package stays untested on this platform until the checklist below is done on an Unraid server.

## Test on your Unraid server (checklist)

Only the owner of the server runs this trial. Keep it isolated from existing installations. Confirm the name and port are unused, no other share or pool path points to the same storage, and the trial folder is empty **before** starting. The image may change ownership inside its mounted folder on first start.

Before pressing **Apply**, change these in the form and write each one down:

| Field | What to enter | Your value |
| --- | --- | --- |
| **Name** | A separate container name, for example `bind-trial` | ______ |
| **Repository** | `starlightdaemon/bind:edge` for the current main build, or the exact candidate tag. The default `latest` tag stays on the previous build until a stable release. | ______ |
| **Data Folder** | A new, empty folder used for nothing else. BIND changes the owner of the folder it is given. | ______ |
| **WebUI Port** (host side) | An unused port other than the default. The container side stays 5050. | ______ |

In Advanced View, explicitly set and record **PUID** and **PGID** for the chosen trial folder. Do not leave either blank. For this trial, add a variable `SCRAPING_ENABLED` with the value `false` (**Add another Path, Port, Variable, Label or Device**). This locks that setting, so use a different setting for the persistence check.

In the Unraid web terminal, fill in your three values. The commands below use them and stop if one is empty:

```bash
name=''   # Name
data=''   # Data Folder
port=''   # WebUI Port, host side
```

**Stop** if anything does not match what you wrote down, or if the log shows a permission error or "database is locked". Verify the trial container identity before stopping it in the Docker tab. Record what you saw. Do not change ownership or permissions, and do not try another data path.

Write down as you go: the Unraid version (Main tab, bottom of the page, or Tools > System), and the answer to each line.

- [ ] Unraid version: ______
- [ ] After **Apply**, the Docker tab shows the container started, then healthy. (Note the time it took.)
- [ ] The container uses your data folder and port. Check both before going on:

  ```bash
  echo "Checking ${name:?}, expected ${data:?} and port ${port:?}" &&
    docker inspect --format '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.Source}}{{end}}{{end}}' "${name:?}" &&
    docker port "${name:?}" 5050/tcp
  ```

- [ ] Record the image tag, digest and revision. Match the revision to the intended commit.

  ```bash
  docker inspect --format '{{.Config.Image}}' "${name:?}" &&
    image_id=$(docker inspect --format '{{.Image}}' "${name:?}") &&
    docker image inspect --format '{{json .RepoDigests}} {{index .Config.Labels "org.opencontainers.image.revision"}}' "${image_id:?}"
  ```

- [ ] Ownership must match the recorded PUID and PGID on the folder and files, including logs. Write down the folder's owner and mode, and any message in the container log about the data folder. If the folder existed before the first start, note its owner and mode then too.

  ```bash
  ls -ldn -- "${data:?}" &&
    ls -ln -- "${data:?}" "${data:?}/logs"
  ```

- [ ] **WebUI** in the container menu opens the page on your test port, and so does `http://<unraid-ip>:<your-test-port>` from another computer on your network. Write down whether the first-visit login screen (create a login) appeared.
- [ ] Find the setup code in the container's **Logs**, create the login with it, then change one setting on the app's Settings page and restart the trial container: the login and the setting are still there.
- [ ] Open the saved template for the trial (Add Container, User templates, the entry with your test name). Before going on, confirm that it keeps your **Name**, candidate **Repository**, **Data Folder**, host port, PUID, PGID and `SCRAPING_ENABLED=false`. If any differ, stop and do not remove the container.
- [ ] Remove the trial container (keep its data folder), then add it again from that saved template. Check the values again before **Apply**. Repeat the mount, port and image identity checks before signing in. Stop if a moving tag changed the image or setup appears again. Confirm the data and login survive. Write down yes or no.
- [ ] Press **Check for updates** in the Docker tab. Write down what the trial container's update column says (up to date, update ready, or "not available"). Record which tag you used. A moving tag such as `edge` may have a newer build. Do not apply an update during the trial.
- [ ] Open the container log. Write down any warnings or errors.
- [ ] Open the template's fields in Advanced View: do PUID, PGID, UMASK and the four optional fields show, with the optional ones empty and the secret key masked?

Keep the test record private. Redact host paths, addresses, account details and log contents before sharing any results.

## Community Applications submission (later)

Not started. Do this only after the private test passes. Points from the research, with the ones that could not be confirmed marked:

- A public GitHub repository, not archived, with an OSI-approved `LICENSE` (this repository has MIT).
- A `ca_profile.xml` in the repository root with a non-empty `<Profile>`, and a real icon (a placeholder is rejected).
- One XML file per template, with `TemplateURL` set to its raw GitHub URL. The portal may expect templates in a `templates/` folder. Whether it scans another folder, and whether one repository can serve several products, is UNVERIFIED. A separate small repository for the template may be needed.
- Run Validate and Scan on `https://ca.unraid.net/submit` after each change, then submit for review.
- The `Category` tokens in this template (`MediaApp:Books` and `Tools:`) both appear in the category list of Unraid's own Add Container page (webgui source, read 2026-12-15), so they are valid values. Whether they are the best fit is a judgement call. `Downloaders:` is another candidate. The Application Categorizer plugin's own list was not readable (the page shows only "Other" and "Plugins").
- Icon size, format and rules are not stated anywhere the research found. Use a square, static image. Animated icons are not allowed. UNVERIFIED.
- Whether a GitHub issues link is accepted as `Support`, or whether reviewers expect an Unraid forum thread, is UNVERIFIED. A forum thread is the safer choice.
- Old policy (a locked forum thread): two-factor authentication on the GitHub and Docker Hub accounts, no closed-source apps, no duplicate Docker Hub repositories. Whether the new portal still applies this is UNVERIFIED.
- The name `bind` may clash with the DNS server of the same name. Whether Community Applications enforces unique names is UNVERIFIED.
- If an AI assistant helped write the template, note that one third-party template repository turned a contributor away for disclosing it. No official statement was found.
- The old `unraid/bind.xml` in the repository root was removed in December 2026; this file replaces it. If Unraid still has a template pointing at the old address, add BIND again from this one (the data folder is reused).

## Sources

- https://docs.unraid.net/unraid-os/using-unraid-to/run-docker-containers/managing-and-customizing-containers
- https://forums.unraid.net/topic/112170-allow-template-repositories-to-be-hosted-from-other-sources/
- https://forums.unraid.net/topic/114809-i-want-to-make-my-own-private-template-repository-but-it-doesnt-work
- https://forums.unraid.net/topic/38619-docker-template-xml-schema/
- https://forums.unraid.net/topic/87144-ca-application-policies-notes/
- https://ca.unraid.net/submit/help and its pages `repository-xml`, `repository-info-xml`, `xml-field-reference`, `builders`
- https://raw.githubusercontent.com/unraid/unraid-community-apps-starter/main/templates/example-app.xml
- https://raw.githubusercontent.com/unraid/webgui/master/emhttp/plugins/dynamix.docker.manager/include/Helpers.php (development branch)
- https://raw.githubusercontent.com/unraid/webgui/master/emhttp/plugins/dynamix.docker.manager/include/DockerClient.php (development branch)
- https://docs.seerr.dev/getting-started/third-parties/unraid/

## Not verified

- Nothing in this template has been run on Unraid. The local check (2026-12-15) used Docker on Linux with a locally built image, not Unraid.
- The Unraid behaviour above comes from the `master` (development) branch of Unraid's web interface source, not from a released 7.x or 6.12 build.
- Whether the "Template" drop-down in current 7.x still lists files in `templates-user` was read from source, not seen on a screen.
- Whether the file name must start with `my-` for editing and deleting in every version.
- Whether Unraid gives a new host folder mode 0777 or a reduced mode, and how it treats an existing folder owned by someone else. BIND fixes the owner itself when it starts as root.
- Whether SQLite works well on `/mnt/user` (Unraid's FUSE layer). If you see "database is locked", stop, record it and report it. No official guidance was found.
- Whether the `bash` console shell is available in the image was assumed from the entrypoint script.
- Unraid 6.12 behaviour is the same as 7.x: unconfirmed. No `MinVer` is set.
