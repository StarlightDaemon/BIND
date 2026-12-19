# BIND on MOS

Status: preliminary and untested, 2026-12-14. Written from MOS's documentation and the source of its API. Never run on MOS. The Compose file has since been started locally with a locally built image (see "Checked locally"); it has not run on MOS.

MOS is young (public alpha in 2025, version 0.6.4-stable on 2026-12-05) and still changing, so the template format may change. This folder holds two drafts for the generic image `starlightdaemon/bind`. The Compose template lists amd64. MOS on ARM is experimental. See [image selection](../README.md#choosing-an-image) for the distinction between template support and arm64 image availability.

## What is here

- `docker/BIND.json`: a Docker template for MOS Hub. This is the better fit, because BIND is one image with one folder.
- `compose/bind/`: a Compose template (`compose.yaml`, `.env`, `template.json`) as an alternative.
- `maintainer.json`: required by MOS Hub in a template repository.

Both templates point at the shared icon, `platforms/unraid/icon.png` (a first draft), at its address on the `main` branch.

## Layout MOS Hub expects

A MOS Hub repository is any public git repository with `docker/*.json`, `compose/<app>/{compose.yaml,.env,template.json}`, `images/` and a `maintainer.json` in the root. The files here follow that layout inside `platforms/mos/`, but MOS Hub expects them at the repository root. So this folder cannot be added to MOS Hub as it is. A separate small repository, or a copy of this folder at the root of one, is needed. That is a decision for later.

## Try it by hand (no repository needed)

Docker template: in MOS go to **Docker**, **Add container**, and fill in the same values as in `docker/BIND.json`: image `starlightdaemon/bind:latest`, port 5050, path `/mnt/<your pool>/appdata/bind` to `/app/data`, variables `PUID` and `PGID`.

Compose template: **Docker**, **Create Compose Stack**. Paste `compose.yaml` and `.env`, and set the Web UI URL to `http://[IP]:5050`.

1. Enable the Docker service first and set the AppData folder (**Docker**, **Docker Service**). The Docker folder must be a real path under a pool.
2. Change the host path if your pool is not called `cache`. Whether MOS rewrites `/mnt/cache` for you is not verified.
3. Make sure the folder is writable. The container starts as root and gives it to `PUID:PGID`. 500 is the MOS docs' recommendation for templates.
4. Open `http://<mos-ip>:5050`. BIND asks you to create a login on the first visit. By default it only answers requests from private network addresses.

Do not add app settings (target URL, scrape interval, proxies, login) as variables. Use BIND's Settings page. A variable set on the container locks that setting.

## Format points and how sure they are

| Part | Status |
| --- | --- |
| Docker template keys (`name`, `repo`, `paths`, `ports`, `variables`, and so on) | Copied from real templates in a community repository. The schema that MOS validates against is not published, so which keys are required is UNVERIFIED. |
| `category` value `Utilities` | From the case-sensitive list in the API source. The list is read from source, not tested. |
| `web_ui_url` with `[IP]` and `[PORT:5050]` | Seen in real templates. Not tested. |
| `icon` | Real templates and the docs differ (a URL in some, an icon identifier in the UI form). UNVERIFIED which MOS Hub reads. |
| Compose `template.json` Web UI key | The docs use `webui` with `{IP}`. A community repository uses `web_ui_url` with `[ADDRESS]` and `[PORT:n]`. The API accepts both. Which one the Hub installer reads is UNVERIFIED, so both are in the file. |
| `architecture` | Documented for plugin and compose templates, not seen in docker templates. It is set to `amd64` in the compose template only. |
| Whether `.env` values are shown for editing at install time | UNVERIFIED. |
| `maintainer.json` | Required by the docs. Its keys are from the docs. |

## Checked locally

On 2026-12-15 both templates were run on a Linux machine with Docker, using a local build of the image, not the published image and not MOS. Scraping was switched off, and ports were bound to 127.0.0.1 only.

- **Compose template** (`compose/bind/compose.yaml` and `.env`): started with `docker compose`, with `PUID=500`, `PGID=500` and a data folder owned by 500:500. Healthy, `/health` answered, all processes ran as 500:500, files in the data folder belonged to 500:500, and the data and the generated secret key were the same after `down` and `up`.
- **Docker template** (`docker/BIND.json`): the equivalent `docker run` (same port, path, `PUID`, `PGID`, `TZ`, and the two optional variables left blank). The data folder was owned by root to start with. Healthy, processes ran as 500:500, the folder was handed to 500:500, and the secret key survived removing and re-creating the container.
- Nothing needed fixing. All JSON files parse and the Compose file passes `docker compose config -q`.

What this proves: the container starts and keeps its data under MOS's conventions (500:500, a host folder, port 5050), and blank optional variables are harmless. What it does not prove: that MOS reads these files, shows the fields, rewrites the pool path, or installs and updates them. The format of the template itself is still unverified. The package stays preliminary.

## Checklist for a test on MOS (or a MOS virtual machine)

1. Enable Docker and set the AppData folder. Check the pool name, and change `/mnt/cache` in the template if needed.
2. Add the template repository (or fill in **Add container** by hand) and refresh. Does BIND appear under **Docker > MOS Hub**, with its icon and category?
3. Install. Are all fields shown (port, path, `PUID`, `PGID`, `TZ`, the two optional ones), and is the Compose `.env` shown?
4. Is the container healthy? Does the Web UI button open `http://<mos-ip>:5050`? Does the first-visit login page appear?
5. Which owner does the data folder have (`ls -ln`)? Is `.secret_key` there?
6. Stop, remove and re-install with the same folder. Are the login and settings kept?
7. Does the update check work with the `latest` tag?
8. Write the result in the project's notes and update this file.

## Adding a repository to MOS Hub (later)

- Self-hosted: users add the repository's git URL in **Settings > System Configuration > MOS Hub Settings** and refresh. No approval is documented.
- The default list comes from `https://mos-official.net/known-repos.json`. The docs say to announce a repository in the `#moshub-community-repositories` channel on MOS's Discord. How an entry is added to that file is UNVERIFIED.
- The docs ask for the standard appdata path `/mnt/cache/appdata/<app>`, `PUID` and `PGID` 500, and a test on a clean MOS install. A MOS virtual machine is documented for testing.

## Sources

- https://mos-official.net/en/
- https://mos-official.net/known-repos.json
- https://github.com/mos-nas/mos-docs (Docker, MOS Hub and Network Ports pages)
- https://github.com/mos-nas/mos-docs/blob/master/docs/MOS-Hub/Creating-Your-Own-MOS-Hub-Repository.md
- https://github.com/mos-nas/mos-api (`hub.service.js`, `dockercompose.service.js`, `dockercompose.routes.js`)
- https://github.com/ich777/mos-templates (`docker/Jellyfin.json`, `docker/NZBGet.json`)
- https://github.com/s3ppo/docker_json_templates (compose examples)
- https://github.com/mos-nas/mos-releases

## Not verified

- Nothing here has been run on MOS.
- The Docker template schema and its required keys.
- Which Web UI key and which icon form the Hub reads.
- Whether MOS maps `/mnt/cache/appdata/...` to your pool, and which user ID MOS gives to new folders. The 500 value is the docs' advice with no stated reason.
- Whether MOS shows `.env` values at install time.
- How a repository gets into `known-repos.json`.
- The docs say parts were written with AI tools and may be wrong. Where the API source and the docs differ, the source was preferred.
- The format may change before MOS 1.0.
