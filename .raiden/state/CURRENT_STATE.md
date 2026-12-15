# BIND — Current State

## Status

Pivoting to a Docker-first project (D-006, 2026-12-14). The native install tree is removed (P1); the foundational image work (P2) is next.
Version v2.2.0 shipped 2026-06-21 and is the last native-install release; the first Docker-first release is proposed as 3.0.0.

## Branch

The default branch is main. See Git history for its current revision.

## Test Suite

590 tests passed locally on Python 3.13 (2026-12-14, after the native install tree was removed). Branch coverage measurement was enabled. Total coverage was 94.57%.

## Recent Work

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
