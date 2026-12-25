# Next platforms

Status: planning note, 2026-12-14, from the platform survey. First drafts of the three recommended packages exist since 2026-12-15 (`casaos/`, `qnap/`, `ugreen/`), all untested on their platform and checked locally only. The popularity evidence is weak (GitHub stars and market-share snippets that disagree). Effort: S is a Compose file plus a short guide, M is a store or template format that needs hosting and testing.

## Recommended order

1. **ZimaOS / CasaOS** (effort S-M). The largest community of the open options (CasaOS has about 38,000 GitHub stars). One Compose file with an `x-casaos` block. Anyone can host a third-party store and users import its URL, so no vendor approval is needed. CasaOS also runs on plain Debian and Raspberry Pi OS, which would need the arm64 image.
2. **QNAP Container Station** (effort S for Compose, M for the template JSON). Large installed base. It accepts pasted Compose and a custom template URL with no approval. Constraint: the Compose screen reportedly does not support `.env` files, so values must be written inline (UNVERIFIED for current versions).
3. **UGREEN UGOS Pro** (effort S). Fast-growing, enthusiast-heavy. The Docker app has a Project screen that takes standard Compose. A guide and a Compose file with a `/volume1/docker/bind` style path are enough. Docker support depends on the model.

## Runners-up

- **umbrelOS** (M). Open community stores, but it needs an arm64 image for Raspberry Pi, an `app_proxy` setup, and a decision about a second login.
- **TerraMaster** (S as a Compose project guide). TOS reserves port 5050, so the host port must be remapped, for example `5051:5050`. A store package would be L because of vendor review.
- **ASUSTOR** (S, guide only). Compose through Portainer. No discoverability.
- **Rockstor, Runtipi, Cosmos Cloud** (M each, small user bases).
- **HexOS** needs no work of its own: it runs TrueNAS apps.

## Getting listed in app stores

A package in this folder lets someone install BIND by hand. Being listed in a platform's own store is a further step. What each one needs, from reading the stores' repositories and rules in December 2026 (nothing has been submitted anywhere):

| Store | Who approves | What it needs first |
| --- | --- | --- |
| Unraid Community Applications | Unraid's moderators, through a submission portal | A test on real hardware, an icon, a `ca_profile.xml`, a repository layout the portal accepts (possibly a small repository of its own), `latest` meaning "last release" |
| TrueNAS apps catalog | The catalog maintainers, by pull request | A fixed version tag (the catalog pins a tag and its digest), a test run of the catalog's own checks |
| OpenMediaVault Compose examples | The plugin maintainers, by pull request | A test on OpenMediaVault, a small icon |
| MOS Hub | Nobody: users add a repository address | [Build the trial directory](mos/README.md#build-a-trial-package), verify both routes in MOS, then prepare a dedicated root repository |
| CasaOS and ZimaOS store | The store maintainers, by pull request; or nobody for a self-hosted store | A fixed version tag and arm64 for the official store; a repository of its own for a self-hosted store |
| QNAP, UGREEN, Synology | No open store route for container apps (UGREEN has a developer programme that needs authorization; not verified) | A tested guide and Compose file is the whole job |

## What helps every platform

Run-as support (`PUID`/`PGID` and `--user`) is done in the image. The [release candidates and edge builds](README.md#choosing-an-image) include arm64. Physical ARM testing and a stable 3.0.0 tag are still pending. Check each catalog’s architecture requirements before changing template metadata.

## Not verified

Per-vendor user counts, ASUSTOR and TerraMaster model lists, QNAP's current Compose behaviour, the CasaOS store contribution rules and the Runtipi and Cosmos formats were not confirmed.
