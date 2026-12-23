# BIND — Open Loops

<!-- Statuses: open · deferred · held: <who> · no-action · accepted · closed. Each active item: ID, status, gate owner, next step or restart condition, evidence. IDs never change or get reused. Entries below stay in their original order. -->

## Active

- **P2 · open · gate: none (needs ARM hardware)** · Foundational image. Done and on `main` since 2026-12-15 (`fcfade7`): `PUID`/`PGID`, any `--user`, one data mount (logs under `/app/data/logs`), blank variables ignored, compilers out of the final image (698 MB to 297 MB), OCI labels, `TZ`/`UMASK`, `docker/smoke-test.sh`, `platforms/generic/compose.yaml`. Done 2026-12-15 on the next branch: one Dockerfile (D-007), container-set settings shown as locked on the Settings page, a locked-down start (no capabilities) added to the smoke test. A review on 2026-12-15 fixed a root loop on `PUID=00`, the health check under `HTTP_PROXY`, the ownership repair for entries inside the data folder, and the dashboard's enable button when scraping is switched off on the container. The arm64 build, the smoke test in CI and the wait for the tests came with P3 on 2026-12-16. A browser walkthrough the same day led to two more fixes: scraping switched off now means no contact with the target site (a manual run was started anyway), and the web page got phone navigation and layout fixes. Left: a run on real ARM hardware.
- **P3 · open · gate: owner (tags and releases)** · In the workflows since 2026-12-16 with the owner's go-ahead for a 3.0.0 release candidate (`docker-publish.yml`, `ci.yml`, `docker/start-check.sh`; procedure in `docs/RELEASING.md`): `edge` for `main`, version tags for releases, arm64, and the tests, smoke test and arm64 start check before any push. arm64 is checked in an emulator only. Left: the 3.0.0 release itself after testing a release candidate, and the optional GitHub Container Registry mirror. Earlier wording of this loop: Release channels: `latest` only for tagged releases, `edge` for `main`, branch test tags, optional GitHub Container Registry mirror. The Docker Hub repository was private until the owner made it public on 2026-12-15. Checked the same day: `starlightdaemon/bind:latest` pulls without a login (amd64, built from `fcfade7`) and passes `docker/smoke-test.sh`. Several app stores also need the first fixed version tag (3.0.0).
- **P4 · open · gate: none per platform; real-hardware testing only on Unraid; every store submission is the owner's** · Platform packages. In `platforms/`, all preliminary: Unraid, TrueNAS Community Edition, OpenMediaVault, Synology DSM, MOS (on `main`), and CasaOS/ZimaOS, QNAP Container Station, UGREEN UGOS Pro plus a first-draft icon (2026-12-15). The store submission routes were researched in December 2026; `platforms/NEXT.md` has the summary of what each store needs first. Checked locally on 2026-12-15 (all nine packages started with a locally built image under each platform's usual user IDs and folder ownership; healthy, data kept across restarts; no package file needed a fix): each guide has a "Checked locally" section and a real-system checklist, and `platforms/unraid/check-locally.sh` repeats the Unraid run. A read-only root file system needs writable `/tmp`. The ownership repair now checks entries inside the data folder as well (smoke test 8). The owner runs the Unraid template on real hardware, then the drafts are corrected from feedback. MOS work paused after [local packaging and container checks](../../platforms/mos/README.md#checked-locally-on-2026-12-22) on 2026-12-22. Resume with an owner-approved disposable MOS VM trial. Verify the actual installer, pool mapping, launch URL, update and recovery before listing.
- **P5 · deferred · gate: owner** · Hand-off to a download client. Restarts when: the owner scopes it (which clients, what is sent, safety rules).
- **F-J3 · open · gate: none (ordinary work)** · The governance validator's `zod` (^3) carries one high advisory (memory exhaustion on oversized collections, GHSA-mrhx-c7xc-m3w5). The fix is zod 4, a major bump, and the validator's `src/rules.ts` uses zod 3 APIs. Dev tooling only; not shipped, not in CI. Next step: migrate `rules.ts` to zod 4 and re-run `npm run validate`, or record acceptance. A third ignored validator under scripts/governance also reports zod (high) and diff (low). Include it when updating the local tooling. Details in the F-J3 entry below.
- **F6 · deferred · gate: owner** · The frontend has no tests. Restarts when: the owner holds the scoping conversation (test runner, fixtures, CI). Details in the F6 entry below.
- **F-D23-1 through F-D23-12 · open · gate: none for local corrections** · [December 23 review](#2026-12-23-working-set-review). Prioritize lost settings and tracker list changes. P4 still gates real platform trials and P3 gates releases.
- No-action information findings: F-A6, F-A9, F-A10. All other entries are closed.

## 2026-12-23 working set review

Reviewed 18b1cc0, including the local MOS package. The application and image sources match c83cf22. Each row describes an observed problem and the next check for a fix. The browser cases used synthetic responses with the built frontend. These checks do not decide the frontend test framework (F6).

| ID | Status | Evidence and next check |
| --- | --- | --- |
| F-D23-1 | open | In `src/rss_server.py`, two settings writes that read the same snapshot both reported success. Saving threshold 5 erased interval 90. Serialize read, merge and replacement across workers. Repeat with two disjoint changes and check both persist. |
| F-D23-2 | open | `SettingsPage.tsx` sent a blank tracker list after a failed settings load and a click on Update Trackers. The tracker manager saves that as zero entries. Block writes until loaded and test a failed load followed by retry. |
| F-D23-3 | open | In `MagnetsPage.tsx`, an earlier search replaced newer results. A failed request left stale rows or an empty message. Logs showed the previous file on tab failure and Metrics reported no runs on a 503. Test delays, errors, retry and browser Back with the displayed query and results checked together. |
| F-D23-4 | open | In `src/bind.py`, no feed response, low disk and all inserts failing each recorded the same empty outcome as a valid empty feed. Distinguish failures from no changes and cover partial saves in history tests. |
| F-D23-5 | open | A startup interval of zero or below stalled schedule creation before the first heartbeat. Apply the documented range to startup and reload. Test CLI, environment and file inputs with a bounded wait. |
| F-D23-6 | open | `src/core/migrate.py` misread literal ampersands and plus signs from the raw v1.0 writer. A 41-digit hash also occupied a valid 40-digit key. Test old and encoded titles, ambiguous lines and exact hash boundaries. Count unresolved items before reporting completion. |
| F-D23-7 | open | With blank IDs the MOS Compose file selected 500:500 and the image given blank Docker variables selected 1001:1001. Defaults agree. Document blank handling, check the selected data path, and verify actual form behavior under P4. |
| F-D23-8 | open | Root and generic Compose select different volume names even with the same project. The FAQ restore needs a retained local image and the migration command omits the two-minute stop timeout. Document switching and rollback with the actual mount, recoverable image and matching backup. Check candidate data compatibility before using a moving tag. |
| F-D23-9 | open | A simulated HTTP 404 removed the only healthy proxy from rotation for 1,800 seconds in `src/core/egress_manager.py`. Distinguish missing pages from transport failures and test both outcomes. |
| F-D23-10 | open | The Synology guide sends users to Settings for an admin-only trusted proxy key. The configuration guide implies a scraping switch that the page lacks. Scope setup and recovery steps to the selected image version. Check instructions against the corresponding UI and CLI. |
| F-D23-11 | open | In Chrome the Target URL field had no associated label. Notifications rendered with transparent backgrounds and no status stripe. Associate settings labels and help with inputs, render notices within the theme and check both color schemes. |
| F-D23-12 | open | A 503 during the session refresh after successful sign-in returned to the form without explanation. A successful password change with sign-in disabled cleared the fields without a message. Verify recovery after interrupted account changes, including a missed reply when enabling two-step sign-in. Preserve existing checks on reused codes. |

## F1 — ruff format CI failure [closed]

- **Opened:** 2026-06-08 (CI red since this date)
- **Cause:** `ruff format` drift in `src/rss_server.py` and `tests/test_auth_matrix.py`
- **Fix applied:** 2026-06-21 — ran `uv run ruff format src/ tests/`; both files
  reformatted, `ruff check src/ tests/` passes with no issues
- **Status:** closed — commit c752f8a, 2026-06-21

## F7 — node20 GitHub Actions deprecation [closed]

- **Opened:** June 2026 (forcing deadline: ~2026-06-16)
- **Cause:** all actions in ci.yml and docker-publish.yml pinned to node20-era
  major versions
- **Fix applied:** 2026-06-21 — bumped to node24-targeting major versions:
  - `actions/checkout` v4 → v7
  - `actions/setup-python` v5 → v6
  - `codecov/codecov-action` v4 → v7
  - `docker/login-action` v3 → v4
  - `docker/build-push-action` v6 → v7
  - `docker/metadata-action` v5 → v6
  - `docker/setup-buildx-action` v3 → v4
- **Status:** closed — commit c752f8a, 2026-06-21

## F8 — GitHub Actions pinned to mutable major tags [closed]

- **Opened:** as part of T3 audit
- **Cause:** all 7 actions in CI/build pipelines pinned to major versions that
  can update at minor/patch level without change to workflow YAML
- **Fix applied:** 2026-06-22 — SHA-pinned all 7 actions to immutable commit
  SHAs (e.g., `actions/checkout@<full-SHA>` instead of `v4`)
- **Status:** closed — commit f5f6685, 2026-06-22

## F9 — esbuild advisory GHSA-g7r4-m6w7-qqqr [closed]

- **Opened:** as part of T1 audit
- **Cause:** esbuild dependency vulnerable to arbitrary code execution;
  advisory recommended >=0.28.1
- **Fix applied:** 2026-06-22 — added npm overrides block to package.json
  forcing esbuild >=0.28.1 regardless of transitive dependency versions
- **Status:** closed — commit 93f033f, 2026-06-22

## F10 — config keys missing from config.env.example [closed]

- **Opened:** as part of T1 audit
- **Cause:** four config keys (SCRAPING_ENABLED, BIND_TRUSTED_PROXIES,
  BIND_PROXY_COOLDOWN, BIND_COOKIE_SECURE) read by the application but absent
  from the example config file, blocking accurate operator onboarding
- **Fix applied:** 2026-06-22 — added all four keys to config.env.example with
  comments, types, defaults, and explanatory text matching existing style:
  - SCRAPING_ENABLED: boolean, default true (controls scraper enable/disable)
  - BIND_PROXY_COOLDOWN: integer seconds, default 1800 (proxy reuse cooldown)
  - BIND_TRUSTED_PROXIES: CIDR list, default 127.0.0.1/32,::1/128 (X-Forwarded-For trust)
  - BIND_COOKIE_SECURE: boolean, default false (HTTPS-only cookie flag)
- **Status:** closed — this session, 2026-06-22

## F11 — stale merged branch feat/v2-completion [closed]

- **Opened:** as part of T4 housekeeping audit
- **Cause:** feature branch merged to main but not deleted from local/remote
  tracking; clutters branch list
- **Fix applied:** 2026-06-22 — deleted feat/v2-completion locally via git
  branch -d
- **Status:** closed — commit 9942e0e, 2026-06-22

## F12 — uv.lock and other tool files untracked [closed]

- **Opened:** as part of T3 audit
- **Cause:** uv.lock, skills-lock.json, and tool directories (.claude/,
  .serena/, .audits/) ignored in .gitignore despite being part of the
  project's reproducible build/tooling state
- **Fix applied:** 2026-06-22 — added uv.lock to tracked files; added .claude/,
  .serena/, skills-lock.json, .audits/ to .gitignore in a single pass
- **Status:** closed — commit f5f6685, 2026-06-22

## F13 — stale Dependabot PR #2 [closed]

- **Opened:** as part of T4 housekeeping audit
- **Cause:** Dependabot auto-PR to bump pytest to 9.0.3 has been open for
  weeks; pytest already at 9.0.3 in pyproject.toml
- **Fix applied:** 2026-06-22 — closed PR #2 as stale; no code change needed
- **Status:** closed — commit 9942e0e, 2026-06-22

## F14 — BIND_FULL_AUDIT_REPORT.md at repo root [closed]

- **Opened:** as part of T1 audit
- **Cause:** large audit report committed to repo root; should not persist in
  version control (audit artifacts belong in reports/coverage-prompts/ if
  needed; production code should not reference them)
- **Fix applied:** 2026-06-22 — removed BIND_FULL_AUDIT_REPORT.md via git rm
- **Status:** closed — commit 9942e0e, 2026-06-22

## F15 — nested data/magnets/magnets/ directory [closed]

- **Opened:** as part of T1 audit
- **Cause:** data/magnets/magnets/ double-nesting appeared suspicious (possible
  accidental nested directory creation or symlink issue)
- **Fix applied:** 2026-06-22 — diagnostic investigation confirmed not-a-bug;
  the nesting is a pre-SQLite artifact retained from an earlier data structure
  and no code references the nested path; safe to leave as-is
- **Status:** closed — no commit needed; documented as non-issue, 2026-06-22

## F16 — tool dirs .claude/ and .serena/ untracked [closed]

- **Opened:** as part of T3 audit
- **Cause:** local tool directories untracked; parallel to F12 (uv.lock,
  skills-lock.json)
- **Fix applied:** 2026-06-22 — added .claude/ and .serena/ to .gitignore in
  same pass as F12
- **Status:** closed — commit f5f6685, 2026-06-22

## F17 — Python test suite not executed locally [closed]

- **Opened:** as part of T1 audit
- **Cause:** audit context was macOS post-WSL2-migration; Python test suite
  expected to run locally but previously only tested in CI
- **Fix applied:** 2026-06-22 — no code change; remote CI verified passing; local
  testing now confirmed working post-migration
- **Status:** closed — no commit needed; migration confirmed functional,
  2026-06-22

## F18 — obsolete version: 3.8 field in docker-compose.yml [closed]

- **Opened:** as part of T4 housekeeping audit
- **Cause:** docker-compose.yml had leftover version field set to 3.8; current
  compose schemas do not enforce versioning this way; field is vestigial
- **Fix applied:** 2026-06-22 — removed version: 3.8 line from
  docker-compose.yml
- **Status:** closed — commit 9942e0e, 2026-06-22

## F19 — two Dockerfiles diverging without documentation [closed]

- **Opened:** as part of T3 audit
- **Cause:** `Dockerfile` (root, dual-container compose setup) and
  `docker/Dockerfile.single` (single-container production image) diverged
  in structure and tooling without topology comments or decision record
  explaining the split
- **Fix applied:** 2026-06-22 — added topology comment blocks to both files
  explaining intent (compose: two-service runtime; single: self-contained
  production image); added D-004 entry to DECISIONS.md deferring
  consolidation to future refactor pending scoping
- **Status:** closed — commit f5f6685, 2026-06-22

## F-Info — .audits/ not gitignored [closed]

- **Opened:** as part of T3 audit (informational finding)
- **Cause:** .audits/ directory (audit run artifacts) untracked and not in
  .gitignore; parallel to F12/F16
- **Fix applied:** 2026-06-22 — added .audits/ to .gitignore in same pass as
  F12/F16
- **Status:** closed — commit f5f6685, 2026-06-22

## F6 — frontend zero tests [deferred]

- **Opened:** as part of T1 audit
- **Cause:** 29 TypeScript/TSX files in the frontend codebase with zero test
  coverage; no test infrastructure (runner, fixtures, assertion libraries) in
  place; investment is significant
- **Deferred:** pending scoping conversation on test runner setup (Jest, Vitest,
  other), fixture patterns, and integration with CI. Sprawling effort requiring
  test infrastructure before any handoff prompt for coverage expansion can be
  authored.
- **Status:** deferred 2026-06-22 — scoping conversation required
- Gate: owner. Restarts when: the owner holds the scoping conversation (test runner, fixtures, CI integration).

## F-A2 — BIND_DB_PATH absent from config.env.example [closed]

- **Opened:** 2026-06-22 (audit v4.2)
- **Cause:** BIND_DB_PATH read by config_manager.py and healthcheck.py but absent
  from config.env.example; documented only in docker-compose.yml
- **Fix applied:** 2026-06-22 — added BIND_DB_PATH entry with comment to
  config.env.example, default data/bind.db, matching surrounding style
- **Status:** closed — commit 86b23ab, 2026-06-22

## F-A3 — CHANGELOG [Unreleased] section empty [closed]

- **Opened:** 2026-06-22 (audit v4.2)
- **Cause:** [Unreleased] section empty despite post-2.2.0 maintenance commits
  (F8-F19 fixes, T1-T4 batches) having landed after the release
- **Fix applied:** 2026-06-22 — populated [Unreleased] with 18 lines of entries
  covering T1-T4 batches, grouped as Changed/Fixed/Removed/Security per
  Keep-a-Changelog conventions; v2.x tag dates confirmed correct, no date changes
- **Status:** closed — commit 86b23ab, 2026-06-22

## F-A4 — Declared-state drift in CHANGELOG and OPEN_LOOPS [closed]

- **Opened:** 2026-06-22 (audit v4.2)
- **Cause:** Three version entries shared date 2026-06-04; OPEN_LOOPS F10 entry
  cited BIND_PROXY_COOLDOWN default of 300 (actual: 1800, set in
  egress_manager.py:37); CHANGELOG test-count figures differed from
  CURRENT_STATE
- **Fix applied:** 2026-06-22 — F10 BIND_PROXY_COOLDOWN default corrected 300
  to 1800; version dates confirmed correct from git tags (no date changes
  needed); test-count delta acknowledged as snapshot-in-time drift, no fix
- **Status:** closed — commit 86b23ab, 2026-06-22

## F-A5 — Incorrect Dockerfile references in OPEN_LOOPS F19 entry [closed]

- **Opened:** 2026-06-22 (audit v4.2)
- **Cause:** F19 entry referenced Dockerfile (production) and Dockerfile.dev
  (development); no Dockerfile.dev exists; actual files are root Dockerfile
  (dual-container compose) and docker/Dockerfile.single (single-container
  production image)
- **Fix applied:** 2026-06-22 — corrected F19 entry to reference actual
  filenames and their roles
- **Status:** closed — commit 86b23ab, 2026-06-22

## F-A6 — Python test suite not verifiable locally [no-action] [info]

- **Opened:** 2026-06-22 (audit v4.2)
- **Cause:** local env lacks timeout/gtimeout; system Python 3.9.6 below
  required 3.10; ruff/mypy/pytest off PATH
- **Disposition:** mitigated by green CI matrix (3.10/3.11/3.12); no local fix
  needed; parallel to prior F17
- **Status:** no-action — info finding confirmed 2026-06-22

## F-A7 — Proxmox LXC installer host prerequisites undocumented [closed]

- **Opened:** 2026-06-22 (audit v4.2)
- **Cause:** scripts/install-proxmox-lxc.sh invokes pct and curl without
  documenting them as host prerequisites in README
- **Fix applied:** 2026-06-22 — added blockquote prerequisites note to README
  Proxmox LXC section immediately after the one-liner install command
- **Status:** closed — commit 86b23ab, 2026-06-22

## F-A8 — .venv.broken-wsl/ broken virtualenv on disk [closed]

- **Opened:** 2026-06-22 (audit v4.2)
- **Cause:** broken WSL2-era virtualenv (Linux .so binaries, 192 MB) retained
  on disk after macOS migration; correctly gitignored but dead weight
- **Fix applied:** 2026-06-22 — verified gitignored, no open handles; deleted
  via rm -rf .venv.broken-wsl/; 192 MB reclaimed
- **Status:** closed — local deletion only, no commit needed (gitignored),
  2026-06-22

## F-A9 — Secrets on disk (credentials.json, .secret_key) [no-action] [info]

- **Opened:** 2026-06-22 (audit v4.2)
- **Cause:** data/credentials.json and data/.secret_key present on disk
- **Disposition:** both correctly gitignored; proper handling confirmed; no
  rotation or remediation required
- **Status:** no-action — info finding confirmed 2026-06-22

## F-A10 — Git history secret scan [no-action] [info]

- **Opened:** 2026-06-22 (audit v4.2)
- **Cause:** routine audit history scan
- **Disposition:** no secrets in working tree or history; credentials.json
  never tracked; clean
- **Status:** no-action — info finding confirmed 2026-06-22

## F-J2 — governance validator copies diverged; one carries a critical advisory [closed]

- **Opened:** 2026-07-26. This is **F2 from `.audits/BIND_AUDIT_2026-07-15.md`**
  (rated High there, and echoed in `FLEET_AUDIT_2026-07-15.md` §2). It is given
  the `F-J2` ID to keep it distinct from the older F1–F19 series, in which the
  `F2` slot is unused. Filed per framework decision `Raiden:D-0058` — audit
  findings rated Medium or higher become loops or are explicitly dispositioned.
  It had been recorded only in the audit report for eleven days.
- **Status:** closed 2026-11-24 (see Resolution below)
- **Gate:** none — ordinary work
- **Finding as originally recorded:** a prior session's record states
  `@types/node` was bumped `^18` → `^24` in **both** on-disk copies of the
  governance validator; the audit found the two copies had diverged, one
  showing an npm advisory of 1 critical.
- **Re-verified on disk 2026-07-26 — the finding holds, with a correction to
  where the divergence actually lives:**
  - The two `package.json` files are **identical** (both `"@types/node":
    "^24.0.0"`, byte-for-byte the same file). The documented bump did land in
    both.
  - The divergence is in the **lockfiles**, not the manifests:
    `.governance/validator/package-lock.json` is 68,970 bytes;
    `docs/reference/kits/starlight-governance-kit-v1.0.0/validator/package-lock.json`
    is 62,953. Different resolved trees from the same declared dependencies.
  - `npm audit --package-lock-only`, run today against each:
    - `.governance/validator` — **1 critical + 4 high** (critical: `vitest`;
      high: `vite`, `rollup`, `postcss`, `picomatch`).
    - `docs/reference/kits/.../validator` — **0 vulnerabilities.**
- **Mitigating context (real, and the reason this is not urgent):** both copies
  are untracked. `.governance/` is gitignored at `.gitignore:91`, and the kit
  copy was untracked by commit `9d5e17c`. Neither ships in the product, neither
  runs in CI, and the advisories are dev-dependency tooling. The exposure is to
  a developer running the validator locally on this machine, not to BIND's
  users.
- **Why it still matters:** two copies of the same tool, same manifest,
  materially different installed risk, and the *unaudited-clean* one is the
  archived reference kit while the *vulnerable* one is the live `.governance/`
  copy actually used. Nothing on disk explains why they differ, and because both
  are untracked, nothing propagates a fix.
- **Success condition:** either the two copies are reconciled to one resolved
  tree (regenerate `.governance/validator`'s lockfile and re-audit to 0
  critical), or the duplication is deliberately retired — one copy deleted and
  the remaining one named as canonical, recorded in `DECISIONS.md`. Either way
  `npm audit` on the surviving copy reports no critical advisory.
- **Resolution (2026-11-24):** recorded in `DECISIONS.md` D-005. Re-audited first:
  new advisories had landed since July, so *both* copies were vulnerable
  (working copy: 1 critical, 7 high, 1 moderate; kit copy: 4 high, 3 moderate).
  Ran `npm audit fix` on the working copy's lockfile (manifest unchanged, no
  breaking change) and copied the result to the kit copy, so both lockfiles are
  now byte-identical. `npm audit` now reports 0 critical, 1 high (zod, opened as
  F-J3). `npm ci` and `npm run validate` pass on the working copy. Old lockfiles
  are backed up in the BIND workspace `recovery` folder (outside Git). The kit
  copy's `node_modules` was not reinstalled, so it still holds the old install.

## F-J3 — governance validator: zod 3 high advisory needs a major bump [open]

- **Opened:** 2026-11-24, split from F-J2.
- **Status:** open
- **Gate:** none — ordinary work
- **Finding:** `npm audit` on the reconciled validator lockfile reports one high
  advisory, GHSA-mrhx-c7xc-m3w5 (zod below 4.6.6 can exhaust memory validating
  oversized constrained collections). The only fix is zod 4.6.7, a breaking
  change. Only `validator/src/rules.ts` imports zod. The validator checks the
  project's own token JSON files, so the exposure is a developer running it on
  hostile input, which does not happen here.
- **Mitigating context:** same as F-J2 — both copies are untracked, nothing
  ships, nothing runs in CI.
- **Success condition:** `rules.ts` migrated to zod 4 in both copies and
  `npm run validate` still passes, or the advisory is explicitly accepted and
  recorded in `DECISIONS.md`.

## F-J4 — uv.lock soupsieve 2.10 branch for older Python [closed]

- **Opened:** 2026-11-24, found while clearing the Dependabot alerts.
- **Status:** closed on 2026-12-03. Python 3.11.5 is the minimum. Both pip and uv resolve soupsieve 4.1.4 and the CI matrix exercises the minimum. The direct pin prevents plain pip from silently selecting the vulnerable version on older interpreters.
- **Gate:** none — ordinary work
- **Finding:** after the 2026-11-24 refresh, `uv.lock` splits soupsieve by Python
  version. The branch for Python 3.11.5 and newer is 4.1.3 (clean). The branch
  for older Python is 2.10, which `pip-audit` flags with CVE-2026-126190 (fixed
  in 4.0.0), CVE-2026-126191 and CVE-2026-126193 (both fixed in 3.0.2). Those
  fixed releases don't support the older Python, so a lockfile refresh can't
  clear them. Dependabot may keep these alerts open.
- **Mitigating context:** `uv.lock` isn't used by the Docker images (they
  install from `requirements.txt` on `python:3.11-slim`) or by CI. It matters
  to uv and native pip installs on Python 3.10 or 3.11.0 to 3.11.4 before the minimum was raised.
- **Success condition:** raise the project's minimum Python so the lock has a
  single clean soupsieve, or dismiss the alerts as accepted with the reason
  recorded in `DECISIONS.md`.

## F-J5 — react-router 7.18.3 advisories (GHSA-2rq8-3rm6-2w8f, GHSA-qhgm-jj2j-75wj, GHSA-mjj8-rxh9-q8f5) [closed]

- **Opened:** 2026-12-03, found by `npm audit` in `frontend/` while checking the
  Dependabot bumps.
- **Status:** closed 2026-12-03 — commit 58df681 on `claude/react-router-fix`
- **Gate:** none — ordinary work
- **Finding:** react-router and react-router-dom 7.18.3 carried two high
  advisories, GHSA-2rq8-3rm6-2w8f (denial of service through route-manifest path
  expansion during SSR document rendering) and GHSA-qhgm-jj2j-75wj (prototype
  pollution in the vendored turbo-stream deserializer), both `>=7.0.0 <7.18.5`,
  and one moderate, GHSA-mjj8-rxh9-q8f5 (XSS through `escapeHtml` in
  meta-refresh HTML attributes, `>=7.11.0 <7.18.4`).
- **Reachability:** none of the three reach BIND. The frontend uses only
  declarative `<BrowserRouter>`/`<Routes>` and hooks (no loaders, actions,
  data or framework mode, SSR or prerendering), and Flask serves the built
  `index.html` as a static file. The DoS needs server-side rendering, the
  turbo-stream decoder only runs in data/framework mode, and the XSS affects
  server-generated redirect HTML.
- **Fix applied:** 2026-12-03 — `react-router-dom` raised to `^7.18.5` (the
  first release that fixes all three) and `package-lock.json` refreshed:
  react-router-dom and react-router 7.18.3 → 7.18.5, set-cookie-parser
  2.7.2 → 2.7.3. `npm ci`, `npm run build` and the Python checks passed;
  `npm audit` reports 0 vulnerabilities.

## December 2026 repository review

| ID | Status | Finding and resolution | Evidence |
| --- | --- | --- | --- |
| F-R1 | closed | Concurrent requests could replace newly created credentials or overwrite later password and lockout changes. Credential publication and changes are now atomic. Password rotation revokes authenticated sessions, and web workers coordinate signing-key creation. | `178a551`, authentication tests |
| F-R2 | closed | Multiline settings could alter additional configuration entries. Writers now reject control characters and preserve existing administrator settings if reading fails. | `fa7f83b`, configuration tests |
| F-R3 | closed | Untrusted links and redirects could change scraper destinations. Remote responses and retry delays lacked bounds. Fetches now stay on the configured origin, allow its standard HTTP-to-HTTPS upgrade, cap decoded bodies at 8 MiB and bound retry waits. | `fa7f83b`, transport tests |
| F-R4 | closed | Non-atomic upgrades and import verification could leave inconsistent archive state. Transactions now cover schema changes and verify each imported batch before commit. | `fa7f83b`, storage and migration tests |
| F-R5 | closed | Host cleanup could destroy SQLite history or unrelated containers. Cleanup confirms service identity and preserves the full host installation for recovery. | `f8813da`, scripts/cleanup-proxmox-host.sh |
| F-R6 | closed | Native installation could expose proxy credentials, execute untrusted checkout content or silently downgrade dependencies. The installers validate the checkout, protect proxy settings, and build with the maintained pins. | `f8813da`, `5fe67a5`, `577a7ed` |
| F-R7 | closed | Docker builds copied local files, and documented storage mounts and ownership could prevent persistence. Both images copy runtime assets explicitly and initialize the documented data path. | `f8813da`, Docker recipes and installation guide |
| F-R8 | closed | Health reporting could mark long jobs offline or a stopped, disabled daemon online. Heartbeats refresh during jobs and both status checks enforce freshness. | `fa7f83b`, heartbeat and web dashboard tests |
| F-R9 | closed | Distinct blocked addresses grew the worker log cache indefinitely. Key and field limits, a bounded cache, and single-line audit encoding now constrain the log path. | `be1981b`, security tests |

## December 2026 maintenance audit

| ID | Status | Finding and resolution | Evidence |
| --- | --- | --- | --- |
| F-M1 | closed | `BIND_ALLOWED_IPS` and `BIND_TRUSTED_PROXIES` written to `config.env` were silently ignored, because only the process environment was read. They are now read from `config.env` in the data folder when the environment doesn't set them. | `dc2b0d5`, admin configuration tests |
| F-M2 | closed | `src/config_manager.py` preferred `/opt/bind/config.env` when it exists, and the systemd units load that file read-only. An operator who created it (as the old README advised) gets failing Settings saves and frozen values. Docs corrected in `2dd6e16`. Closed by removing the native install code and the `/opt/bind/config.env` lookup with it (P1, D-006). | `2dd6e16`, `644f6cf`; audit 2026-12-11 |
| F-M3 | closed | After a per-IP login lockout expired, one wrong password locked the address again, and once-locked addresses were never pruned. Fixed together with a race when clearing the account-wide lock. | `d6c0cb8`, security tests |

## Docker-first pivot (D-006)

Plan and phase detail: `docs/ROADMAP.md`. Open items are in Active above; P0 and P1 are closed.

| ID | Scope | Notes |
| --- | --- | --- |
| P0 | Plan and records | Closed 2026-12-14 (`0ff742d`). Docs and records only; no code change. |
| P1 | Retire the native install tree | Files: `scripts/install*.sh`, `scripts/update.sh`, `scripts/cleanup-proxmox-host.sh`, `deployment/*.service`; `/opt/bind` branches in `src/config_manager.py` and `src/security.py`; the systemd restart path in the settings code; related tests and docs. Closed 2026-12-14: files and code paths removed (`644f6cf`); the daemon now applies a saved interval and saved scraper settings itself, since nothing restarts it in a container (`2c24a40`); user docs rewritten for Docker and `docs/MIGRATION.md` added. 590 tests passed locally, 94.57% coverage. |
| P2 | Foundational image | Before (2026-12-14): amd64 only, 698 MB, fixed user 1001. After `7193b4b`: 297 MB, user chosen by `PUID`/`PGID` or `--user`, one mount; the smoke test passes on a local amd64 build. Phase 3 subsequently added arm64 builds and an emulated start check. |
| P3 | Release channels | The workflow is in place. Stable release approval remains with the owner. |
| P4 | Platform packages | One `platforms/<name>/` folder per platform. Packages not run on real hardware are labelled preliminary. |
| P5 | Download-client hand-off | Not designed. |

## 2026-12-19 review and release candidate follow-up

Closed here means resolved in this revision. Distribution still requires the release process.

| ID | Status | Evidence |
| --- | --- | --- |
| S1 | closed | Sign-in hardening reached main and v3.0.0-rc.3 at 0ffe05c. CI 31 and Docker Publish 23 and 24 passed. Test a real authenticator and reverse proxy during platform validation. |
| S2 | closed | 70d77d7. Retry warnings use exception classes. A malformed proxy address could expose user information during cooldown. Ambiguous URLs now produce a placeholder. Covered by tests/test_egress_manager.py. |
| F-D19-1 | closed | cb7d646. A missing input directory or unreadable dated file now stops migration. Skipped nonblank lines get a count warning. See tests/test_migrate.py. |
| F-D19-2 | closed | fed6c62. Compose upgrade guidance in docs/MIGRATION.md now protects container-only settings and login before orphan removal. |
| F-D19-3 | closed | 40b4c92. SQLite history failures no longer stop scheduling. XML-invalid legacy titles no longer break RSS. See tests/test_bind_daemon.py and tests/test_hardening.py. |
| F-D19-4 | closed | The Python base supplied pip 24.0 and setuptools 79.0.1 outside requirements.txt. The shared stage pins updated versions. pip check and a pip-audit scan of the installed amd64 inventory passed. See docker/Dockerfile.single and docs/RELEASING.md. |
| F-D19-5 | closed | Docker and CI now use the full runtime export from uv.lock. The lock matches the tested image for idna 3.22, pyparsing 3.3.4 and urllib3 2.8.1. The rebuilt amd64 Python inventory matched the previous one exactly. tests/test_runtime_pins.py checks direct and indirect pins. Automated installed-image and npm advisory checks remain a separate CI proposal requiring owner approval. |
| F-D19-6 | closed | b2fc317. Sign-out could report success after a failed session write or interrupted request. tests/test_sessions.py checks failure and retry. Chrome verified retry and reload after a dropped request. |
| F-D19-7 | closed | b2fc317. Settings submitted unrelated drafts and left saved proxy passwords visible. Forms now send separate fields and use the masked response. See tests/test_proxy_mask.py and SettingsPage.tsx. |
| F-D19-8 | closed | 48824bd. The Unraid helper could delete existing appdata or containers. It now owns a private directory and uses container IDs. Existing synthetic data and a pre-existing container survived success and port failure checks. |
| F-D19-9 | closed | ad62d9e. The old backup command could archive an empty volume. Tested docs/FAQ.md against a project-prefixed volume, empty data and a fresh restore. docs/MIGRATION.md covers stale pre-v4 copies. |
| F-D19-10 | closed | 62913c5. Navigating during sign-out could lose the failure dialog when the page remounted. AuthProvider now holds the request state. Chrome verified Settings to Metrics navigation with a delayed 503, a disabled pending button, retry and reload. |
| F-D19-11 | closed | 2b404af. The Unraid helper reported a missing default interval while its own log showed 60m. Reading the complete log stream avoids pipefail on early grep exit. A delayed synthetic stream accepted 60m and rejected 90m. Verified with the published amd64 image. |
