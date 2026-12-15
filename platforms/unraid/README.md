# BIND on Unraid

Status: preliminary and untested, 2026-12-14. This template has not been run on Unraid yet. The owner has Unraid hardware and will test it first. It is written from Unraid's documentation and source code.

This is a Docker template for the single generic image `starlightdaemon/bind`. It does not install anything else. The image is amd64 only today, which matches Unraid.

The icon (`icon.png`, drawn from `icon.svg`, 512 by 512) is a first draft and can be replaced by the owner's own artwork under the same file name. The template points at its address on the `main` branch, so Unraid shows a default icon until this folder is on `main`. The other platform packages use the same file.

## What the template sets

- Port 5050 for the web page and the RSS feed.
- One data folder, `/mnt/user/appdata/bind`, mounted at `/app/data`.
- `PUID=99`, `PGID=100` and `UMASK=022`, so the files belong to Unraid's `nobody:users`. These are in Advanced View.
- Optional, empty, Advanced fields: public base URL, secret key (masked), allowed IPs, trusted proxies. Empty fields are sent to the container as blank values. BIND treats a blank value as "not set".
- No `TZ` field. Unraid passes the server time zone to every container itself.
- No app settings such as the scrape interval or the target URL. A value set on the container locks that setting on the app's Settings page, so those are left to the Settings page.

## Private install (before the template is in Community Applications)

1. Get the file `bind.xml` from this folder onto the Unraid flash drive, in the folder `/boot/config/plugins/dockerMan/templates-user/`. Name the copy `my-bind.xml`. Two ways:
   - Over SMB: export the `flash` share, open it, go to `config/plugins/dockerMan/templates-user/` (create the folder if it is missing) and copy the file in.
   - In the Unraid web terminal, once the file is on `main`:

     ```bash
     mkdir -p /boot/config/plugins/dockerMan/templates-user
     curl -L -o /boot/config/plugins/dockerMan/templates-user/my-bind.xml \
       https://raw.githubusercontent.com/StarlightDaemon/BIND/main/platforms/unraid/bind.xml
     ```

2. Open the **Docker** tab and press **Add Container**. Reload the page if it was already open.
3. In the **Template** drop-down, choose `bind` under "User templates".
4. Check the fields. Switch on **Advanced View** (top right) to see PUID, PGID, UMASK and the optional fields. Leave the optional fields empty.
5. Press **Apply**. Unraid pulls the image and creates the container. It creates `/mnt/user/appdata/bind` first if it is missing.
6. Click the container icon and choose **WebUI**, or open `http://<unraid-ip>:5050`. BIND asks you to create a login on the first visit.

The "Template repositories" box in Docker settings no longer exists in current Unraid, so the flash-drive folder is the way to test a template that is not yet in Community Applications. To change the template, edit the file on the flash drive, reload **Add Container** and pick it again.

## What to check afterwards

- The Docker tab shows the container as started, then healthy (the image has a built-in health check).
- The web page opens from another computer on your network, and the first-visit login screen appears.
- The data folder holds files owned by `99:100`. In the terminal: `ls -ln /mnt/user/appdata/bind`.
- Change a setting on the app's Settings page, restart the container and confirm the change is still there.
- Remove and re-add the container from the saved template. The data and the login must survive.
- Press **Check for updates** in the Docker tab. With the `latest` tag, Unraid shows "update ready" when a new image is published.
- If the container stops at once, read its log. A message about the data folder not being writable means the folder belongs to another user. Fix it with `chown -R 99:100 /mnt/user/appdata/bind`.

Please report what you saw, including the Unraid version, in an issue on the project's GitHub page.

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
- The old `unraid/bind.xml` in the repository root is superseded by this file and will be removed once this template has been tested.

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

- Nothing in this template has been run on Unraid.
- The Unraid behaviour above comes from the `master` (development) branch of Unraid's web interface source, not from a released 7.x or 6.12 build.
- Whether the "Template" drop-down in current 7.x still lists files in `templates-user` was read from source, not seen on a screen.
- Whether the file name must start with `my-` for editing and deleting in every version.
- Whether Unraid gives a new host folder mode 0777 or a reduced mode, and how it treats an existing folder owned by someone else. BIND fixes the owner itself when it starts as root.
- Whether SQLite works well on `/mnt/user` (Unraid's FUSE layer). If you see "database is locked", try `/mnt/cache/appdata/bind` or a pool path instead. No official guidance was found.
- Whether the `bash` console shell is available in the image was assumed from the entrypoint script.
- Unraid 6.12 behaviour is the same as 7.x: unconfirmed. No `MinVer` is set.
