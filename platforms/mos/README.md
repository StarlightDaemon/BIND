# BIND on MOS

Preliminary amd64 templates. MOS Hub discovery and installation still need a MOS trial.
Read the [installation guide](INSTALL.md) before starting. Use Docker first.
The nested source directory is for development. Hub expects files at a repository root.

## Pending MOS verification

Check path selection on a non-cache pool, the icon, category, terminal, stop timeout and the launch link on a remapped port. Compare the Docker [IP] and Compose [ADDRESS] tokens with a template exported by MOS. Trial the alternative webui key separately. Verify required variable editing, long bind syntax, generated service names, reboot, updates and reinstall before listing Compose.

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

## Build a trial package

From the BIND root use Python 3.11+ and Docker Compose v2 or later. The builder reads committed HEAD, so commit template changes before testing. Choose a new destination outside the checkout. The following example uses the December 20 trial image and proposed repository coordinates. It makes no network calls and cannot publish.

```sh
python3 platforms/mos/check_package.py -v
python3 platforms/mos/package.py ../mos-trial --repo StarlightDaemon/BIND-MOS \
  --branch main --image starlightdaemon/bind@sha256:a4921cccc5acbb7ca6929f483a969ff43182e2b2c1e6ab62fc824074f8062d2f
```

Append `--compose` for the alternative trial. Set APP_DATA before launching it. The builder generates public defaults without reading any environment file. Save stdout outside the package and compare inventories between builds. Repository links are prospective until hosted. A valid digest or fixed version identifies a build, it does not establish release approval or MOS compatibility.
