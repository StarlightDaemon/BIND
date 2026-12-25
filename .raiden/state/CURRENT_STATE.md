# BIND — Current State

## Status

BIND is Docker-first (D-006). Version 2.2.0 was the last native release. The sign-in changes shipped in 3.0.0-rc.3 at `0ffe05c`. The release workflow builds amd64 and arm64, with an emulated arm64 start check. Stable 3.0.0 and real NAS validation are pending. See `docs/RELEASING.md`.

## Branch

The default branch is main. See Git history for its current revision.

## Test Suite

On 2026-12-25, on the branch with the last fixes before 3.0.0, 1,706 tests passed on Python 3.13.5 (96% coverage) with only the loopback network, 28 browser tests passed on a production bundle, and Ruff, mypy, TypeScript and ten MOS package checks passed. The suite refuses to contact other machines and fails when a test tries; before that, `test_api_stats.py` made one real reachability request per run. All thirteen smoke checks and the start check passed with networking off on an amd64 image made by laying the changed files over a cached one; the local Unraid check, which needs a published port, last passed at aca5d6f. A clean image build, arm64, real NFS and platform trials remain outstanding.

On 2026-12-24, 1,265 tests passed on Python 3.13.5 at 8fd9e7a (96.05% coverage, no frontend rebuild). Ruff, mypy, shell syntax and ShellCheck at warning level passed. All twelve smoke checks and the amd64 start check passed with networking disabled on a cached local image updated with the changed runtime files. A clean image build and platform trials remain outstanding.

On 2026-12-23, 1,246 tests passed with built assets on Python 3.13.5 (95.63% coverage). All 22 [browser regressions](../../frontend/tests/README.md) passed using the production bundle and synthetic API responses. Ruff, mypy, TypeScript, Vite, ten MOS package checks and Python and npm dependency audits passed. On amd64 the updated source and UI on the cached c83cf22 runtime passed all eleven smoke checks and the start check. A synthetic restore verified a new volume and image reload using the same local image store. A full image rebuild, arm64, real NAS trials and GitHub checks remain unverified for these changes.

## Recent Work

- 2026-12-24: the last fixes before 3.0.0 are built locally: tolerant feed reading, removed pages, settings on network folders, the setup code (D-008), the container's own health check, damaged settings, proxy wording, Unraid restart policy and test labels. The [changelog](../../CHANGELOG.md) describes each. Not merged, released or tried on a real device.

- 2026-12-24: [Four local corrections](OPEN_LOOPS.md#2026-12-24-follow-up) cover the Unraid trial guide, restored log permissions, manual collection while disabled and warnings for damaged legacy imports. Eight Compose templates rendered with required inputs. F-J3 remains open after an isolated validator migration check. The Unraid trial belongs to the owner and MOS remains on hold.

- 2026-12-23: The [twelve local corrections](OPEN_LOOPS.md#2026-12-23-working-set-review) from the review of 18b1cc0 are integrated at bd52021. MOS Compose now requires explicit PUID and PGID. Review the [migration steps](../../docs/MIGRATION.md) before changing installations. No release or deployment.

- 2026-12-22: P4 MOS templates use consistent ownership defaults and explicit Compose storage. A local builder stages Docker and optional Compose directories from committed files. [Local results](../../platforms/mos/README.md#checked-locally-on-2026-12-22) cover synthetic data on amd64. MOS Hub remains untested and unpublished.

- 2026-12-19: PR #14 merged at `72aaee5`. Main CI and Docker Publish passed. Both platform image revisions match the merge. Chrome verified the delayed sign-out retry across navigation on the published amd64 build. Legacy import, search after restart, upgrade, rollback and WAL recovery passed. The platform follow-up clarifies ARM image selection (b123d74) and fixes the Unraid log check (F-D19-11). Physical Unraid and ARM validation remain open.

- 2026-12-19: PR #13 merged at `3d6b512`. Main CI passed. The follow-up keeps sign-out progress and retry visible across page navigation (F-D19-10). A local backup rehearsal recovered a committed record present only in the SQLite write-ahead log and verified full-text search.

- 2026-12-19: PR #12 merged at `e50eb27`. CI 35 and Docker Publish 26 passed. The published amd64 edge image passed the smoke suite, rc.2 upgrade, proxy and QR sign-in, and database recovery checks. Eight Compose configurations passed local startup and replacement with temporary storage and networking disabled. The follow-up addresses sign-out, settings, Unraid test isolation and recovery (F-D19-6 to F-D19-9). Chrome verified retry after interrupted sign-out, separate tab saves and immediate proxy masking.

- 2026-12-19: PR #11 merged at `01aa9f0`. The follow-up aligns all 27 Python runtime pins (F-D19-5). The local amd64 build passed eleven smoke checks. A disposable account in Chrome completed setup and sign-in through a local reverse proxy. A software QR reader decoded the rendered enrollment code, and a fresh mobile-sized browser signed in with a new authenticator code. Real device and NAS testing remain open.
- 2026-12-19: corrected proxy warning redaction, import verification, scheduler error handling, XML output, migration instructions and Docker packaging tools. See S2 and F-D19-1 through F-D19-5 in OPEN_LOOPS.md. The earlier rc.2 upgrade and rollback test used `credentials.json.pre-v4`.
- 2026-12-17 (merged and tagged as 3.0.0-rc.3): sign-in hardening (loop S1). One shared password check; the password (and code) needed to turn off sign-in or the IP filter; password rules by length and a common-password list; Argon2id with credentials version 4; server-side sessions with idle and absolute limits and a devices list; remembered browsers with their own lockout bucket; optional two-step sign-in with backup codes; the `python -m src.admin` command; proxy passwords masked; Origin check on POST; more response headers; larger security log. An independent review found six issues (three medium, three low); all were fixed with regression tests.
- 2026-12-17: the first-run log notice (no administrator account yet) merged to `main`. Release candidates `3.0.0-rc.1` and `3.0.0-rc.2` were published on 2026-12-16.
- 2026-12-15: P1, P2 and the first platform drafts merged to `main`. Then, on a branch: one Dockerfile (D-007; the Compose file builds and runs the published image's recipe), container-set settings shown as locked on the Settings page, drafts for CasaOS/ZimaOS, QNAP and UGREEN, a first-draft icon, store submission routes researched. The Docker Hub repository was found to refuse anonymous pulls (owner action, see P3). Later the same day, on a further branch: every platform package checked locally (see P4). The owner made the Docker Hub repository public; the published `latest` image (built from `fcfade7`) pulls without a login and passes the smoke test.
- 2026-12-14 P2: the image honours `PUID`/`PGID` and `--user`, keeps everything under `/app/data`, ignores blank variables and is 297 MB (was 698 MB). Smoke test script added. P4: platform research done, draft packages in `platforms/`.
- 2026-12-14 P1: native install tree removed (installers, update and cleanup scripts, systemd units, `/opt/bind` code paths; closes F-M2). The daemon applies a saved scrape interval and saved scraper settings without a restart. User docs rewritten for Docker; `docs/MIGRATION.md` added.
- 2026-12-14 Docker-first decision recorded (D-006). Roadmap rewritten as the pivot plan, README given a pivot banner and Docker-only install text, loops P0 to P5 opened. Native install paths are retired and await removal (P1).
- 2026-12-11 maintenance audit: per-IP lockout fix, `config.env` security keys honoured, doc corrections (F-M1 to F-M3). 588 tests passed locally.

- 2026-12-03 repository review addressed authentication, scraper and configuration boundaries, SQLite upgrades, daemon liveness and deployment safety. See the December review entries in OPEN_LOOPS.md and the upgrade notes in CHANGELOG.md. The supported Python floor is 3.11.5.

- CI health repair: ruff format violation (F1) fixed in src/rss_server.py and
  tests/test_auth_matrix.py; GitHub Actions bumped to node24-targeting major
  versions (F7) — CI verified green (commit c752f8a, 2026-06-21)
- Wave 5-B: LiveConfig — live-reload config without daemon restart,
  env-seed pattern removed from bind.py and rss_server.py (2026-06-14)
- Waves 1-4: security hardening, config, egress, retry improvements
  (2026-06-04 through 2026-06-14)
- Remediation branch remediation/waves-4-6 merged to main and deleted
  (2026-06-14)
- Audit v4.2 run 2026-06-22 at commit 7af0456: 10 findings (F-A1 through F-A10),
  0 critical/high. F-A1 maps to deferred F6. F-A6/F-A9/F-A10 info findings —
  no action. F-A2/F-A3/F-A4/F-A5/F-A7 resolved in documentation cleanup
  commit 86b23ab. F-A8 resolved by local deletion of .venv.broken-wsl/
  (192 MB, gitignored — no commit needed).
- Serena project config and memory layer added: .serena/project.yml and
  .serena/memories/ surfaced for version control (commit a885c94, 2026-07-01).
- Frontend: react-router-dom raised to ^7.18.5 (react-router 7.18.3 -> 7.18.5)
  to clear two high and one moderate react-router advisory; none reach BIND,
  a client-only SPA with no SSR. `npm audit` clean. Closed loop F-J5
  (commit 58df681, 2026-12-03).

## Open Loops

See the Active section in OPEN_LOOPS.md for current work.
