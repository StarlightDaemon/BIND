# BIND on MOS

**Untested on this platform** (ARM: **tested by emulation only**). The templates list amd64. MOS Hub discovery and installation still need a MOS trial.
Read the [installation guide](INSTALL.md) before starting. Use Docker first.
The nested source directory is for development. Hub expects files at a repository root.

## Pending MOS verification

Run these only in an owner-approved disposable MOS VM until listing is decided. Check path selection on a non-cache pool, the icon, category, terminal, stop timeout and the launch link on a remapped port. Compare the Docker [IP] and Compose [ADDRESS] tokens with a template exported by MOS. Trial the alternative webui key separately. Verify required variable editing, long bind syntax, generated service names, reboot, updates and reinstall before listing Compose.

Blank IDs need their own check. The image treats a blank PUID or PGID as unset and runs as 1001:1001, while the Compose stack refuses blank values. Record whether the MOS Docker form lets you clear either field, and what it sends. After installation record `realpath` of the selected folder, `ls -ldn` of it and its entries, and the process user in `docker top`. Do not assume `/mnt/cache` exists.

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

From the BIND root use Python 3.11+ and Docker Compose v2 or later. The checks read the working tree. The builder reads committed HEAD and refuses to run while `platforms/mos`, the icon or the license differ from it, so the printed revision identifies the builder and every template. Choose a new destination outside the checkout. The following example uses the December 20 trial image and proposed repository coordinates. It makes no network calls and cannot publish.

```sh
python3 platforms/mos/check_package.py -v
python3 platforms/mos/package.py ../mos-trial --repo StarlightDaemon/BIND-MOS \
  --branch main --image starlightdaemon/bind@sha256:a4921cccc5acbb7ca6929f483a969ff43182e2b2c1e6ab62fc824074f8062d2f
```

Append `--compose` for the alternative trial. Set APP_DATA, PUID and PGID before launching it. The builder generates public defaults without reading any environment file. Save stdout outside the package and compare inventories between builds. Repository links are prospective until hosted. A valid digest or fixed version identifies a build, it does not establish release approval or MOS compatibility.

## Checked locally on 2026-12-22

A fresh export produced identical Docker-only and optional Compose package inventories to the working checkout. Both configurations ran on rootless Docker 29.9.2 with Compose 5.6.1 on amd64 using the digest above. The test used isolated names, a local bridge, loopback-only ports, temporary folders and SCRAPING_ENABLED=false. The Docker run used the fields from BIND.json. The Compose run used the rendered service with test overrides. Neither went through the MOS installer.

- Both ran as 500:500 by default and 1201:1301 with an override on host port 15050. Setup, login, sign-out, settings, RSS and search passed with synthetic records.
- Recreating, switching routes with the old container removed, and upgrading from 3.0.0-rc.3 preserved the account and data. Restoring the stopped synthetic database with the original image and retained account also passed. In a separate run we moved the entire stopped test directory aside and verified it again in a fresh location after interrupting a replacement. This tested directory recovery without copying credentials.
- Occupied ports, read-only folders and invalid IDs caused startup failures as expected. Corrected runs succeeded. The test disabled restart on negative cases. Both routes had a 120-second stop allowance. Only idle shutdown was measured.

These checks leave Hub installation, remapping in the MOS interface, platform updates, restart after host reboot and ARM behavior unverified.

Since the December 23 review the Compose file refuses blank or missing PUID and PGID instead of substituting 500, so a cleared field cannot silently select a different owner. The Docker template cannot express that guard. Its field descriptions warn that a blank ID means 1001.
