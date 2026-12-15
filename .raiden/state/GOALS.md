# Goals

## Current Phase: Docker-first pivot (D-006)

BIND v2.2.0 is the last native-install release. Active goals:

- Deliver one foundational Docker image and platform packages for NAS operating systems, following `docs/ROADMAP.md`.
- Retire the native install tree.
- Maintain SQLite backend stability; monitor for schema drift or FTS5 edge cases.
- Keep Cloudflare-resistance layers current as upstream anti-bot measures evolve.
- Maintain CI passing on all commits.

## Deferred / Future

- Performance tuning for very large datasets (>100k records) — not yet a practical concern post-SQLite.
- Additional torrent source adapters beyond current scope — operator decision required.
