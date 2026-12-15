# Platform packages

This folder holds thin install packages for running BIND on NAS and home-server platforms.

**One image, thin packages.** BIND ships as one generic Docker image, `starlightdaemon/bind`. There is no per-platform image. A package here is only a template, a Compose file and a short install guide that tells a platform how to run that one image. Packages do not change how BIND works. App settings (target URL, scrape interval, proxies, login) live on BIND's Settings page. A package must not set them as variables, because a variable set on the container locks that setting.

The image is amd64 only today. arm64 is planned.

## Status

| Platform | Files | Status |
| --- | --- | --- |
| Any Docker host | [`generic/`](generic/) (`compose.yaml`, `README.md`) | The Compose file passes `docker compose config` but has not been run as written. The image itself is smoke-tested (`docker/smoke-test.sh`). |
| Unraid | [`unraid/`](unraid/) (`bind.xml`, `README.md`) | Testable now (owner has hardware), not yet run with this template |
| TrueNAS Community Edition | [`truenas-ce/`](truenas-ce/) (`compose.yaml`, `README.md`) | Preliminary: written from documentation, never run on the platform |
| Synology DSM | [`synology-dsm/`](synology-dsm/) (`compose.yaml`, `README.md`) | Preliminary: written from documentation, never run on the platform |
| OpenMediaVault | [`openmediavault/`](openmediavault/) (`bind.yml`, `bind.env`, `README.md`) | Preliminary: written from documentation, never run on the platform |
| MOS | [`mos/`](mos/) (`docker/BIND.json`, `compose/bind/`, `maintainer.json`, `README.md`) | Preliminary: written from documentation, never run on the platform |

**Preliminary** stays on a package until someone confirms it on real hardware. Each guide says what was not verified.

The old template `unraid/bind.xml` in the repository root is superseded by `platforms/unraid/bind.xml`. It will be removed once the new template has been tested.

What to build next is in [`NEXT.md`](NEXT.md). The overall plan is in the roadmap, [`docs/ROADMAP.md`](../docs/ROADMAP.md).
