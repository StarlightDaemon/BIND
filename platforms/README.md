# Platform packages

This folder holds thin install packages for running BIND on NAS and home-server platforms.

**One image, thin packages.** BIND ships as one generic Docker image, `starlightdaemon/bind`. There is no per-platform image. A package here is only a template, a Compose file and a short install guide that tells a platform how to run that one image. Packages do not change how BIND works. App settings (target URL, scrape interval, proxies, login) live on BIND's Settings page. A package must not set them as variables, because a variable set on the container locks that setting.

The `latest` image, which every package here uses, is amd64 only until 3.0.0 is released. The `edge` tag and the 3.0.0 release candidates are also built for arm64 (checked in an emulator only).

## Status

| Platform | Files | Status |
| --- | --- | --- |
| Any Docker host | [`generic/`](generic/) (`compose.yaml`, `README.md`) | Checked locally (2026-12-15). The image itself is smoke-tested (`docker/smoke-test.sh`). |
| Unraid | [`unraid/`](unraid/) (`bind.xml`, `check-locally.sh`, `README.md`) | Preliminary: checked locally, not yet run on Unraid. Testable now (owner has hardware). |
| TrueNAS Community Edition | [`truenas-ce/`](truenas-ce/) (`compose.yaml`, `README.md`) | Preliminary: checked locally, never run on the platform |
| Synology DSM | [`synology-dsm/`](synology-dsm/) (`compose.yaml`, `README.md`) | Preliminary: checked locally, never run on the platform |
| OpenMediaVault | [`openmediavault/`](openmediavault/) (`bind.yml`, `bind.env`, `README.md`) | Preliminary: checked locally, never run on the platform |
| MOS | [`mos/`](mos/) (`docker/BIND.json`, `compose/bind/`, `maintainer.json`, `README.md`) | Preliminary: checked locally, never run on the platform |
| CasaOS and ZimaOS | [`casaos/`](casaos/) (`docker-compose.yml`, `README.md`) | Preliminary: checked locally, never run on the platform |
| QNAP Container Station | [`qnap/`](qnap/) (`compose.yaml`, `README.md`) | Preliminary: checked locally, never run on the platform |
| UGREEN UGOS Pro | [`ugreen/`](ugreen/) (`compose.yaml`, `README.md`) | Preliminary: checked locally, never run on the platform |

**Checked locally** means the package's Compose file, or the `docker run` command its template describes, was started on a Linux test machine with a locally built image under that platform's usual conditions (its user and group IDs, the owner of its data folder), and the app came up healthy and kept its data across a restart. It says nothing about the platform's own screens, file systems or update handling. Each guide has a "Checked locally" section with the details and a checklist for a test on the real system.

**Preliminary** stays on a package until someone confirms it on real hardware. Each guide says what was not verified.

The old template `unraid/bind.xml` in the repository root was removed in December 2026. `platforms/unraid/bind.xml` replaces it.

The shared icon is [`unraid/icon.png`](unraid/icon.png) (drawn from `unraid/icon.svg`). It is a first draft; replace both files to change it everywhere.

Getting listed in a platform's app store is a separate step from having a package here, and several stores want things the project does not have yet (a fixed version tag, an arm64 image, a repository of their own). [`NEXT.md`](NEXT.md) has the short version.

What to build next is in [`NEXT.md`](NEXT.md). The overall plan is in the roadmap, [`docs/ROADMAP.md`](../docs/ROADMAP.md).
