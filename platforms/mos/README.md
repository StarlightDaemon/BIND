# BIND on MOS

Status: preliminary and untested, 2026-12-14. Written from MOS's documentation and the source of its API. Never run on MOS.

MOS is young (public alpha in 2025, version 0.6.4-stable on 2026-12-05) and still changing, so the template format may change. This folder holds two drafts for the generic image `starlightdaemon/bind` (amd64 only today). MOS on ARM is experimental, and BIND has no arm64 image yet.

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
