# BIND — Open Loops

<!-- Statuses: open · deferred · held: <who> · no-action · accepted · closed. Each active item: ID, status, gate owner, next step or restart condition, evidence. IDs never change or get reused. Entries below stay in their original order. -->

## Active

- **P2 · open · gate: none (needs ARM hardware)** · Foundational image. Done and on `main` since 2026-12-15 (`fcfade7`): `PUID`/`PGID`, any `--user`, one data mount (logs under `/app/data/logs`), blank variables ignored, compilers out of the final image (698 MB to 297 MB), OCI labels, `TZ`/`UMASK`, `docker/smoke-test.sh`, `platforms/generic/compose.yaml`. Done 2026-12-15 on the next branch: one Dockerfile (D-007), container-set settings shown as locked on the Settings page, a locked-down start (no capabilities) added to the smoke test. A review on 2026-12-15 fixed a root loop on `PUID=00`, the health check under `HTTP_PROXY`, the ownership repair for entries inside the data folder, and the dashboard's enable button when scraping is switched off on the container. The arm64 build, the smoke test in CI and the wait for the tests came with P3 on 2026-12-16. A browser walkthrough the same day led to two more fixes: scraping switched off now means no contact with the target site (a manual run was started anyway), and the web page got phone navigation and layout fixes. Left: a run on real ARM hardware.
- **P3 · open · gate: owner (tags and releases)** · In the workflows since 2026-12-16 with the owner's go-ahead for a 3.0.0 release candidate (`docker-publish.yml`, `ci.yml`, `docker/start-check.sh`; procedure in `docs/RELEASING.md`): `edge` for `main`, version tags for releases, arm64, and the tests, smoke test and arm64 start check before any push. arm64 is checked in an emulator only. Left: the 3.0.0 release itself after testing a release candidate, and the optional GitHub Container Registry mirror. Earlier wording of this loop: Release channels: `latest` only for tagged releases, `edge` for `main`, branch test tags, optional GitHub Container Registry mirror. The Docker Hub repository was private until the owner made it public on 2026-12-15. Checked the same day: `starlightdaemon/bind:latest` pulls without a login (amd64, built from `fcfade7`) and passes `docker/smoke-test.sh`. Several app stores also need the first fixed version tag (3.0.0).
- **P4 · open · gate: none per platform; real-hardware testing only on Unraid; every store submission is the owner's** · Platform packages. In `platforms/`, all preliminary: Unraid, TrueNAS Community Edition, OpenMediaVault, Synology DSM, MOS (on `main`), and CasaOS/ZimaOS, QNAP Container Station, UGREEN UGOS Pro plus a first-draft icon (2026-12-15). The store submission routes were researched in December 2026; `platforms/NEXT.md` has the summary of what each store needs first. Checked locally on 2026-12-15 (all nine packages started with a locally built image under each platform's usual user IDs and folder ownership; healthy, data kept across restarts; no package file needed a fix): each guide has a "Checked locally" section and a real-system checklist, and `platforms/unraid/check-locally.sh` repeats the Unraid run. A read-only root file system needs writable `/tmp`. The ownership repair now checks entries inside the data folder as well (smoke test 8). The owner runs the Unraid template on real hardware, then the drafts are corrected from feedback. MOS work paused after [local packaging and container checks](../../platforms/mos/README.md#checked-locally-on-2026-12-22) on 2026-12-22. Resume with an owner-approved disposable MOS VM trial. Verify the actual installer, pool mapping, launch URL, update and recovery before listing.
- **P5 · deferred · gate: owner** · Hand-off to a download client. Restarts when: the owner scopes it (which clients, what is sent, safety rules).
- **F-J3 · open · gate: none (ordinary work)** · Three local validator copies need a coordinated dependency update. A two-file migration passed isolated synthetic checks. See [remaining validation](#f-j3--governance-validator-zod-3-high-advisory-needs-a-major-bump-open).
- **F6 · deferred · gate: owner** · [Local browser tests](../../frontend/tests/README.md) now cover the December regressions. Broader component coverage and CI integration still await scoping.
- **F-D24-1 through F-D24-4 · open · gate: none for local corrections** · [Deployment and data checks](#2026-12-24-follow-up). Correct the Unraid trial instructions before use. The P4 platform gates remain in force.
- No-action information findings: F-A6, F-A9, F-A10. All other entries are closed.

## 2026-12-24 follow-up

Local checks of c5a51b3, following the twelve December 23 corrections. No hardware trial or release.

| ID | Status | Evidence and next check |
| --- | --- | --- |
| F-D24-1 | open | The Unraid checklist requests a separate test path and port, then uses the default path in a recursive ownership command and 5050 for direct access. Use the actual test container, mapped folder and port throughout. Stop on a mismatch or lock error. Confirm the saved template retains the candidate image and mount before re-adding. Test instructions against nondefault values. |
| F-D24-2 | open | In a disposable container the entrypoint accepted writable data and log directories owned by 99:100 while a nested synthetic log owned by 0:0 with mode 0600 stayed unwritable. Check the existing log files during restore and test an actionable diagnostic. Avoid a blanket recursive ownership change. |
| F-D24-3 | open | In a scheduled job stub, queue a manual trigger and then switch collection off before returning. The same tick dispatched another callback with the live flag already false. Recheck it before manual dispatch. Test the disabled path, a normal manual request and a trigger coinciding with enable. |
| F-D24-4 | open | A synthetic daily file containing an invalid UTF-8 byte imported a replacement character and reported completion. A date-shaped filename for February 31 also imported. Define the hold or rejection policy, preserve originals and test retry counts. The verified count includes existing hashes. |

## 2026-12-23 working set review

The review covered 18b1cc0, including the MOS package. All twelve local corrections are complete on this branch at bd52021. P4 still covers real platform trials, including what the MOS form sends for blank IDs. P3 covers releases. Browser checks use a production bundle and synthetic API responses.

| ID | Status | Correction and regression evidence |
| --- | --- | --- |
| F-D23-1 | closed | Serialize settings reads, merges and replacement across workers. Send only edited fields. `test_config_lock.py` covers setup, dashboard, competing saves, protection changes and timeouts. |
| F-D23-2 | closed | Block settings writes until loaded. Test retry, saved tracker clearing and draft preservation in `test_forms23.py`. |
| F-D23-3 | closed | Drop stale responses and expose retries. `test_views23.py` reverses responses, navigates history and injects failures on four pages. |
| F-D23-4 | closed | Distinguish valid empty runs, partial saves, failures and timeouts. Daemon, storage, scraper and Metrics tests verify item counts, history migration and rendering. |
| F-D23-5 | closed | Bound startup and reload to 15–1440 minutes. `test_bind_daemon.py` exercises the CLI, environment, file and reload under a watchdog. |
| F-D23-6 | closed | Keep raw titles, hold ambiguous encodings for an explicit choice and reject malformed hashes. See [import guide](../../docs/legacy-import.md) and `test_migrate.py`. |
| F-D23-7 | closed | MOS Compose requires explicit IDs. The Docker template warns about blank values. `check_package.py` checks both templates and the guide. Actual ownership on MOS remains under P4. |
| F-D23-8 | closed | Document different Compose volume names, image retention and a two-minute shutdown. Guide tests and a synthetic offline restore checked the local steps. A new host with an empty image store remains untested. |
| F-D23-9 | closed | Keep the proxy available after a missing page. Egress and retry tests distinguish HTTP 404 from transport failures. |
| F-D23-10 | closed | Align proxy and collection instructions with the UI. Scope account recovery to compatible versions. `test_operator_guides.py` checks instructions and examples. |
| F-D23-11 | closed | Browser tests cover form labels, help text, keyboard navigation and notification styles in both themes. |
| F-D23-12 | closed | Recover from a lost sign-in check or setup response. Browser tests cover password confirmation with sign-in off, rejected codes and replacing unseen backup codes. |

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

## F6 — broader frontend tests and CI [deferred]

- Opened during T1 when the frontend had no test suite.
- On 2026-12-23, 22 [local browser tests](../../frontend/tests/README.md) passed in Chromium with synthetic API responses. They run separately from pytest.
- Gate owner is the repository owner. Decide on wider component coverage and CI integration before expanding the test infrastructure.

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
- **2026-12-24 follow-up:** All three copies share the schema. The third has a distinct lockfile. A scratch type check with zod 4.6.7 failed on the one-argument record and the CLI's error access. An explicit string key and reading `error.issues` together passed the isolated type check. Synthetic positive and negative cases kept the same exit statuses as 3.25.76. An empty input directory still returns success.
- **Success condition:** Update both schema and CLI in each maintained copy, check each distinct dependency tree including the third copy's `diff`, verify the intended input directory is populated, run `npm run validate` and recheck advisories. Alternatively record an explicit acceptance in `DECISIONS.md`. Neither path is complete.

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
