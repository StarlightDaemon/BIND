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
