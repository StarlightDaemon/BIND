# Next platforms

Status: planning note, 2026-12-14, from the platform survey. No packages exist for these yet. The popularity evidence is weak (GitHub stars and market-share snippets that disagree). Effort: S is a Compose file plus a short guide, M is a store or template format that needs hosting and testing.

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

## What helps every platform

Run-as support (`PUID`/`PGID` and `--user`) is done in the image. The arm64 build is still missing, and it blocks Synology Value and J models, Raspberry Pi owners on OpenMediaVault and umbrelOS, and ARM MOS.

## Not verified

Per-vendor user counts, ASUSTOR and TerraMaster model lists, QNAP's current Compose behaviour, the CasaOS store contribution rules and the Runtipi and Cosmos formats were not confirmed.
