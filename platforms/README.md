# Platform packages

This folder holds thin install packages for running BIND on NAS and home-server platforms.

**One image, thin packages.** BIND ships as one generic Docker image, `starlightdaemon/bind`. There is no per-platform image. A package here is only a template, a Compose file and a short install guide that tells a platform how to run that one image. Packages do not change how BIND works. App settings (target URL, scrape interval, proxies, login) live on BIND's Settings page. A package must not set them as variables, because a variable set on the container locks that setting.

## Choosing an image

The packages default to `starlightdaemon/bind:latest`. Until 3.0.0 ships, this tag points to an older amd64-only build. The 3.0.0 release candidates and `edge` include both amd64 and arm64. The arm64 image is tested by emulation only, and no NAS platform has been confirmed on real hardware yet.

For a 64-bit ARM test on a Docker host that accepts Compose, change the service's `image:` to `starlightdaemon/bind:edge` before starting it, or select a [specific candidate](../docs/RELEASING.md#what-gets-published-and-when) for a repeatable test. A candidate may predate fixes on `edge`. Use separate storage and a free host port. Data that a 3.0.0-rc.3 or later image has used must not go back to a pre-3.0 `latest`, which cannot read its login file; [check an image](../docs/MIGRATION.md#check-an-image-before-switching) before changing tags, and keep the image that matches each backup. Add `SCRAPING_ENABLED: "false"` to the service's environment for an offline trial. The CasaOS and MOS Compose catalog entries still list only amd64. There is no 32-bit ARM image.

## Status

| Platform | Files | Status |
| --- | --- | --- |
| Any Docker host | [`generic/`](generic/) (`compose.yaml`, `README.md`) | Checked locally (2026-12-15). The image itself is smoke-tested (`docker/smoke-test.sh`). |
| Unraid | [`unraid/`](unraid/) (`bind.xml`, `check-locally.sh`, `README.md`) | **Untested on this platform.** Checked locally; the trial on real hardware is pending |
| TrueNAS Community Edition | [`truenas-ce/`](truenas-ce/) (`compose.yaml`, `README.md`) | **Untested on this platform.** Checked locally |
| Synology DSM | [`synology-dsm/`](synology-dsm/) (`compose.yaml`, `README.md`) | **Untested on this platform.** Checked locally |
| OpenMediaVault | [`openmediavault/`](openmediavault/) (`bind.yml`, `README.md`) | **Untested on this platform.** Checked locally |
| MOS | [`mos/`](mos/) ([install](mos/INSTALL.md), [trial builder](mos/README.md#build-a-trial-package)) | **Untested on this platform.** Docker and Compose checked locally including upgrades; MOS trial pending |
| CasaOS and ZimaOS | [`casaos/`](casaos/) (`docker-compose.yml`, `README.md`) | **Untested on this platform.** Checked locally |
| QNAP Container Station | [`qnap/`](qnap/) (`compose.yaml`, `README.md`) | **Untested on this platform.** Checked locally |
| UGREEN UGOS Pro | [`ugreen/`](ugreen/) (`compose.yaml`, `README.md`) | **Untested on this platform.** Checked locally |

**Checked locally** means the package's Compose file, or the `docker run` command its template describes, was started on a Linux test machine with a locally built image under that platform's usual conditions (its user and group IDs, the owner of its data folder), and the app came up healthy and kept its data across a restart. It says nothing about the platform's own screens, file systems or update handling. Each guide has a "Checked locally" section with the details and a checklist for a test on the real system.

**Untested on this platform** stays on a package until someone confirms it on real hardware; then it says "tested on" with the platform's version. Each guide says what was not verified.

**ARM: tested by emulation only.** The arm64 image has not run on real ARM hardware.

**Local disk only.** On every platform the data folder must be on a disk of the machine that runs BIND, not on a network share (SMB or NFS).

The old template `unraid/bind.xml` in the repository root was removed in December 2026. `platforms/unraid/bind.xml` replaces it.

The shared icon is [`unraid/icon.png`](unraid/icon.png) (drawn from `unraid/icon.svg`). It is a first draft; replace both files to change it everywhere.

Getting listed in a platform's app store is a separate step from having a package here, and several stores want things the project does not have yet (a stable version tag, hardware validation, a repository of their own). [`NEXT.md`](NEXT.md) has the short version.

What to build next is in [`NEXT.md`](NEXT.md). The overall plan is in the roadmap, [`docs/ROADMAP.md`](../docs/ROADMAP.md).
