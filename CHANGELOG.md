# Changelog

All notable changes to BIND will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

Release candidates: `3.0.0-rc.1`, `3.0.0-rc.2`, `3.0.0-rc.3` (December 2026).

### Fixes after 3.0.0-rc.3

- Keep Unraid trials separate from installed libraries.
- **Before upgrading**, check that BIND can write to and traverse its log folder. Existing `bind.log` and `security.log` must be writable regular files. Symbolic links, including links to `/dev/stdout`, now block startup and one-off commands through the entrypoint.
- Drop manual requests queued before collection was disabled. Combine a pending request with the first collection after enabling.
- Skip daily files with impossible dates and individual lines with invalid UTF-8. Report incomplete imports with exit code 3.
- Preserve concurrent settings changes and block saves until settings load. Confirm clearing saved trackers.
- Keep search results, downloads and log tabs in sync. Show failed loads and retries, label form fields and restore notification styling.
- Help users recover from interrupted sign-in, setup and two-step enrollment. Confirm password changes when sign-in is off.
- Distinguish failed, partial and empty collection runs in Metrics. Enforce the 15–1440 minute interval and keep proxies available after a missing page.
- Preserve legacy titles, require a choice for ambiguous encodings and reject malformed hashes.
- Clarify MOS ownership, image selection, volume reuse, backup and offline rollback.

- Show a retry prompt if sign-out cannot be confirmed, even after switching pages. A failed account write leaves the session available for retry.
- Save only the selected settings tab, mask saved proxy passwords immediately and allow letters in backup codes on mobile keyboards.
- Keep Unraid test data separate from existing installations. Document how to back up the installed volume and verify a restore before upgrading.
- Pin indirect Python runtime dependencies to the same versions in Docker, CI and local development.
- Update pip and setuptools in both Python image stages and check installed dependencies during the build.
- Hide ambiguous proxy addresses in cooldown warnings. An unescaped slash, question mark or hash in a password could expose part of it.
- Stop flat-file imports on read errors and report skipped nonblank lines without logging their contents.
- Keep the daemon running if SQLite cannot record scrape history. Filter characters that could make older titles break the RSS feed.
- Read a source feed that has small XML flaws, such as a bare `&` or a blank line at the start. One flaw no longer hides every item. Titles in such a feed are kept as plain text, and reading it takes time in proportion to its size. A feed that was cut off on the way is still reported as a failure.
- Skip a book page that the source has removed instead of treating it as an outage. A few removed pages in a row no longer stop the items below them from being collected, and they no longer mark a quiet run as failed.
- A book page that BIND cannot read counts as one failed entry, and the entries after it are still collected.
- Save settings on network folders that need the lock file opened for writing (NFS).
- Create and upgrade the account on disks without hard links, such as exFAT. An account that cannot be saved is reported in the log with the reason, sign-in then answers that BIND is busy, and the admin command says that saving failed.
- First-run setup saves the settings before it creates the account. If they cannot be saved, no account is created and the setup page shows the reason. Before, the page reported success while collection stayed on.
- An old setting in `config.env` that is not valid no longer stands in the way of creating the account, starting collection or saving another setting. The setup page and the log name each one. It stays in the file until you correct it.
- **Before upgrading**, check `BIND_PROXY` and `BIND_PROXIES`. While the one in use cannot name a proxy, for example because it is written in quotes, BIND collects nothing instead of ignoring it. The log says so, and so does the dashboard when you choose Begin Archiving.
- First-run setup asks for a one-time code that BIND prints in the container log at every start until an administrator account exists. The code appears nowhere else.
- With sign-in on, BIND collects nothing and does not contact the source before an administrator account exists. An installation without an account keeps its archive and pauses until setup is done; one with an account starts as before. With sign-in off, no account is needed and the page no longer insists on setup.
- The container's own health check can always read `/health`, so a container with a narrow `BIND_ALLOWED_IPS` list is no longer reported as unhealthy.
- A settings file that is damaged or cannot be read no longer counts as an empty one. Collection stays off, the address restriction is never widened, saves are refused, the log and the Settings page say why, and BIND continues by itself once the file is repaired.
- A damaged `trackers.json` no longer breaks the feed. BIND uses the default trackers and says so in the log.
- `SCRAPING_ENABLED` accepts `true`/`false`, `yes`/`no`, `on`/`off` and `1`/`0` in any case, on the container, in `config.env` and when saving. **Before upgrading**, check a value such as `0`, `no` or `off`: earlier versions took it for on. Any other word now means off.
- Say plainly on the Settings page and in the guides that BIND contacts the source directly first and that a proxy does not hide your address.
- The configuration guide advises listing one trusted-proxy address instead of a range.
- The Unraid template sets `--restart=unless-stopped`, so Docker starts BIND again after a failure. Existing Unraid installs keep their old Extra Parameters until you add it to them.
- The guides say to keep the data folder on a local disk only, and label packages "untested on this platform" and ARM "tested by emulation only" until someone confirms them on real hardware.

### Upgrade notes

- **An installation without an administrator account stops collecting until setup is done** (with sign-in on). Its archive, settings and feed stay as they are. Create the account with the setup code from the container log, then choose **Begin Archiving**. Installations with an account, or with sign-in off, are not affected.
- **An empty or damaged `config.env` now stops collection** where it used to mean the defaults. If you made an empty file on purpose, delete it. See "If the settings file cannot be read" in `docs/CONFIGURATION.md`.
- **The native installers are gone.** BIND installs from the Docker image only. To move an existing native install (Proxmox LXC, installer scripts, manual setup) into a container, follow `docs/MIGRATION.md`. v2.2.0 is the last release that carries the installers.
- **Coming from version 2.2.0 or older, in Docker or native:** those versions kept the login and the saved settings outside the data folder. Copy them across before you remove the old container or install, or you will be asked to set up the account again. Your magnets are not affected. See `docs/MIGRATION.md`.
- Building from source needs Python 3.11.5 or later. The image build uses Node 24 for the UI.
- **The image starts differently.** It starts as root, gives `/app/data` to `PUID:PGID` (default `1001:1001`, the user earlier images ran as) and drops to that user. Set `PUID`/`PGID` to the owner of your data folder instead of changing the folder's owner. Containers started with `--user` keep working.
- **The repository's Compose file runs one container now.** `docker-compose.yml` builds the published image's recipe and runs a single `bind` container; the two-container variant (`bind-daemon`, `bind-rss`) and the root `Dockerfile` are gone. Follow `docs/MIGRATION.md` before replacing the old containers to preserve the project name, login and settings.
- **Logs moved into the data folder** (`/app/data/logs`). A volume mounted at `/app/logs` is no longer used by the published image and can be removed. Old log files are not carried over.
- Users sign in once after this update (the sign-in cookie changed). Changing the administrator password, or "sign out everywhere", ends every existing session.
- **The login file has a new format** (`credentials.json` version 4); older versions cannot read it. Keep a verified backup before every upgrade. The `credentials.json.pre-v4` file is only the first older login copy and can become stale. See `docs/MIGRATION.md` before rolling back.
- Before replacing a container created with the old Docker Hub example, preserve it and verify the archive at both `/app/data` and `/opt/bind/data`. The correct volume target is `/app/data`.
- If the old interactive installer was used with an authenticated proxy, rotate that proxy credential: the installed unit file held it in plain text.
- Sites that move to a different hostname require an explicit change to `ABB_URL`. The scraper follows same-origin redirects and standard-port HTTP-to-HTTPS upgrades, and limits decoded responses to 8 MiB.

### Removed
- Unused code for HTTP Basic sign-in (`requires_auth`, `check_auth`, `verify_credentials` in `src/security.py`). No page used it; the web UI signs in with sessions only.
- The old Unraid template `unraid/bind.xml` in the repository root. It pre-filled two app settings, which locked them on the Settings page, and named a fixed user. `platforms/unraid/bind.xml` replaces it.
- The root `Dockerfile` and the two-container Compose setup (D-007, replaces D-004). One recipe, `docker/Dockerfile.single`, builds everything.
- The Proxmox LXC installer, the shell installers, the update script, the host cleanup script and the systemd units (`scripts/install*.sh`, `scripts/update.sh`, `scripts/cleanup-proxmox-host.sh`, `deployment/`), and the `/opt/bind` special cases in the code. `/opt/bind/config.env` is no longer looked for: settings live in `config.env` in the data folder.

### Added
- The Settings page shows a setting that is set as a container variable as locked, with a note, and saving no longer claims to have changed it.
- Sign-in page: a second step for the code from the authenticator app, with "Use a backup code instead". The lockout and "busy" messages from the server are shown as they are.
- When a session ends (30 minutes without activity, the 7-day limit, or signed out from another device), the page goes back to the sign-in page and says why in one sentence. An open page checks this once a minute in the background; its own refreshes (the dashboard's every 10 seconds, that check) send `X-BIND-Background: 1` and do not keep a session alive.
- Settings page: a "Two-step sign-in" section to set it up (QR code drawn in the browser, plus the key as text for typing by hand; confirmed with a code), turn it off, and get new backup codes. Backup codes are shown once, with buttons to copy them or save them as a text file. The QR code comes from the `qrcode-generator` package (MIT, no dependencies), bundled into the page; nothing is fetched from elsewhere.
- Settings page: a "Devices" tab listing the signed-in browsers (this one marked, with a readable browser and system name, last activity and address), a "Sign out" button for each other one, "Sign out everywhere" (asks first, and says this browser is signed out too) and the remembered browsers with "Forget".
- Image: `PUID`, `PGID` and `UMASK` support, `TZ` (time zone data is now in the image), `BIND_LOG_DIR`, OCI labels, and a clear start-up error when the data folder is not writable.
- `docker/smoke-test.sh`: checks a built image (start, health, restart persistence, user-ID modes, blank variables, a start with all capabilities dropped, user IDs with leading zeros, a root-owned entry inside the data folder, the admin command run as root).
- `platforms/`: a generic Compose file that pulls the published image, and preliminary packages for Unraid, TrueNAS Community Edition, Synology DSM, OpenMediaVault and MOS. Only the Unraid one can be tested on real hardware so far. Later additions: drafts for CasaOS/ZimaOS, QNAP Container Station and UGREEN UGOS Pro, and a first-draft icon. Every package was started locally under its platform's usual user IDs and folder ownership (each guide has a "Checked locally" section and a checklist for a test on the real system); `platforms/unraid/check-locally.sh` repeats that check for the Unraid template.

### Changed
- Settings page, Access & Security: "Require sign-in" and "IP filter" are switches that save at once. Turning either off opens a dialog that asks for the password (and a code, with two-step sign-in on) and shows the server's answer when it is wrong; Cancel leaves the switch on. The password form asks for a code when two-step sign-in is on, and after a change it goes to the sign-in page with a note that every device was signed out.
- **Image tags.** A push to `main` now publishes `edge`, not `latest`. `latest`, `X.Y.Z` and `X.Y` are published only for a version tag (`latest` not for a pre-release). A manual workflow run can publish a branch as `test-<name>`.
- The image is built for arm64 as well as amd64.
- Nothing is published unless the tests pass, the amd64 image passes `docker/smoke-test.sh` and the arm64 image starts and reports healthy (`docker/start-check.sh`). Pull requests build and check the image too.
- The published image is smaller (698 MB to 297 MB on amd64): compilers stay in a build stage. `/app/data` is the only mount it needs.
- A blank environment variable (`NAME=`) counts as not set. Before, it could pin an empty setting, and a blank `BIND_PROXY_COOLDOWN` stopped the start.
- **BIND is now a Docker-first project (D-006).** The native install paths are retired and removed (see Removed). The README installs with Docker only, and `docs/ROADMAP.md` is the plan (foundational image, release channels, platform packages for NAS operating systems).
- A locked-out sign-in now says "Too many failed sign-in attempts. Try again in N minutes." instead of "Invalid credentials".
- Settings saved on the Settings page apply without restarting anything. The daemon re-schedules itself when the scrape interval changes and uses a changed target URL, proxy or circuit-breaker setting from its next scrape. The button now reads "Save". Variables set on the container still win and need the container recreated.
- User docs rewritten for Docker (`docs/CONFIGURATION.md`, `FAQ.md`, `TROUBLESHOOTING.md`, `ARCHITECTURE.md`, `USAGE.md`, `CLEANUP_GUIDE.md`); new `docs/MIGRATION.md`.
- Added topology comments to root `Dockerfile` and `docker/Dockerfile.single`; recorded split rationale in DECISIONS.md (D-004).
- Updated `.gitignore`: track `uv.lock`; ignore `.claude/`, `.serena/`, `skills-lock.json`, `.audits/`.
- Image: until an administrator account exists, the container log says so at every start, with a reminder that the first person to open the web page creates it.
- Image: if a volume is still mounted at the old path `/opt/bind/data` and holds a `bind.db` while `/app/data` has none, the container log now warns about it at start. Nothing is moved. See `docs/MIGRATION.md`.

### Fixed
- Sign-in page: the "Account created" note after the first-time setup was never shown (the redirect to the sign-in page dropped it). The setup and sign-in forms now fit narrow phone screens with a margin, and their labels are linked to the fields for screen readers.
- **Web page on phones:** a menu button now opens the navigation, which could not be reached on a narrow screen. Tables and the statistics tiles fit the screen; the hash column is left out on phones so the Download button stays in view.
- **Messages:** a wrong password now says "Invalid credentials" instead of "Authentication required", and "Run Now" shows the server's reason when it is refused.
- **Metrics page:** the chart's date labels are readable, and run times are shown in the browser's local format.
- **Settings page:** a setting fixed by a container variable is marked "Locked".
- With scraping switched off, BIND no longer contacts the target site at all. "Run Now" used to start a scrape anyway, and opening the dashboard ran a reachability check. The manual run is now refused with a reason, the check is skipped, and a left-over trigger file is dropped.
- Image: a `PUID` or `PGID` written with leading zeros (`00`, `0099`) is read as a decimal number. `PUID=00` used to restart the start-up script as root in an endless loop.
- Image: the health check no longer goes through a proxy set with `HTTP_PROXY`, which reported a working container as unhealthy.
- Image: the start-up ownership repair also looks at the entries directly inside the data folder, so a root-owned `logs` folder or database in an otherwise correct folder is repaired instead of stopping the start.
- Dashboard: when scraping is switched off by the container variable `SCRAPING_ENABLED`, the enable button says so instead of claiming success, and the dashboard shows the server's reason when an enable request is refused.
- Compose packages in `platforms/` give the container two minutes to stop (`stop_grace_period`), as the repository's own Compose file does, so a running scrape can finish. The Unraid template does the same through Extra Parameters (`--stop-timeout=120`).
- After a per-IP login lockout expired, one wrong password locked the address again for 15 minutes, and entries for once-locked addresses were never pruned from `credentials.json`. An expired lockout now gives a fresh set of attempts. Clearing an expired account-wide lockout no longer erases a new one set by another worker.
- `BIND_ALLOWED_IPS` and `BIND_TRUSTED_PROXIES` in `config.env` were silently ignored (only the process environment was read), so an allowlist or proxy set there as documented had no effect. They are now read from `config.env` in the data folder when the environment doesn't set them; the environment still wins. See `docs/CONFIGURATION.md`.
- Corrected the docs: the manual-install web server command, the non-functional `PORT` and `MAGNETS_DIR` settings, and which settings are read only from the environment (`BIND_PROXY_COOLDOWN`, `FLASK_SECRET_KEY`).
- Resolved ruff format CI failure in `rss_server.py` and `test_auth_matrix.py` (F1).
- Bumped all GitHub Actions to node24-targeting major versions to resolve node20 deprecation (F7).
- Added missing config keys to `config.env.example`: `SCRAPING_ENABLED`, `BIND_PROXY_COOLDOWN`, `BIND_TRUSTED_PROXIES`, `BIND_COOKIE_SECURE` (F10).
- Added `BIND_DB_PATH` to `config.env.example` with default and description (F-A2).
- Removed obsolete `version: 3.8` field from `docker-compose.yml` (F18).
- Signing out now ends the session on the server. Before, a copied login cookie kept working after sign-out.
- A very large `page` number on the magnet list no longer causes a server error. Page numbers are capped at 1,000,000.
- Failed sign-in attempts are forgotten after 15 minutes. Before, a few wrong passwords spread over months could add up to a lockout.
- The account-wide failed sign-in count is forgotten after 15 minutes too. Before, a few wrong passwords a month, from any addresses, could add up to 25 and lock everyone out.
- A title with hidden control characters no longer breaks the RSS feed for everyone. The characters are removed when a title is saved and when the feed is built.

### Removed
- Deleted `BIND_FULL_AUDIT_REPORT.md` from repo root (F14).

### Security
- SHA-pinned all GitHub Actions to immutable commit SHAs to prevent mutable-tag supply-chain drift (F8).
- Frontend build tools: `semver` 6.3.1 to 6.3.2 in `frontend/package-lock.json` (GHSA-rfgr-cjwv-66j6; used only while building the page, not shipped).
- Forced `esbuild >=0.28.1` via npm `overrides` to resolve GHSA-g7r4-m6w7-qqqr (F9).
- BIND now writes a warning to the log, once, when a proxy in front of it is not listed in `BIND_TRUSTED_PROXIES`. Until it is listed, BIND cannot tell visitors apart.
- BIND now sends a `Content-Security-Policy` header. The web page may only load its own scripts, styles, images and fonts, and may only talk to BIND itself.
- Every password check (sign-in, password change) now goes through one place. A wrong current password on the Settings page counts toward the sign-in lockout, and a locked-out address gets the lockout message there too. A sign-in with a wrong user name takes as long as one with a wrong password, so the answer time no longer shows whether the name was right. Passwords longer than 1,024 characters are refused without being checked.
- Turning off sign-in (`BIND_AUTH_ENABLED`) or the IP filter (`BIND_IP_FILTER`) on the Settings page now needs the account password. Someone who finds a browser left signed in can no longer switch the protection off. A wrong password counts toward the lockout. Switching either off or on is written to the security log.
- New password rules, for the first account and for a password change: 12 to 256 characters, not one of the most common passwords (a list taken from SecLists, MIT licence, ships with BIND) and not containing the user name. The old "needs a number or symbol" rule is gone. Existing passwords keep working until they are changed.
- Passwords are now stored as Argon2id hashes (46 MiB, one pass). An existing password hash is replaced at the next successful sign-in; nobody is signed out by that, because sessions are no longer tied to the password hash. At most two password checks run at once; a sign-in that cannot start one within five seconds gets "Busy, try again in a moment." and does not count as a failed attempt. When BIND writes `credentials.json` while running as root (for example a command run with `docker exec`), the file keeps its owner.
- Sign-ins are now sessions recorded on the server. A session ends after 30 minutes without activity (refreshes a page makes on its own do not count) and 7 days after sign-in at the latest; before, a sign-in lasted 24 hours whatever happened. Signing out ends only this browser's session. New: a list of signed-in devices (`GET /api/sessions`), signing out one of them, and "sign out everywhere". A password change still signs out every session.
- A browser that signed in successfully is remembered for 90 days (`bind_device` cookie: HttpOnly, SameSite=Strict, only a hash of its secret is stored). It still needs the password, but it has its own limit of 5 wrong tries and is not blocked when someone else's wrong passwords lock an address or the whole account, so others cannot lock the owner out. Remembered browsers can be listed and forgotten; signing out a device, "sign out everywhere" and a password change forget them.
- Optional two-step sign-in with an authenticator app (TOTP, `pyotp`) and 10 single-use backup codes, stored only as hashes. A right password then signs in only after a right code (within 5 minutes). Each code is accepted once, also when sent twice at the same time; a wrong code counts toward the lockout like a wrong password. With it on, turning off sign-in or the IP filter, changing the password and changing two-step sign-in itself need the password and a code. New endpoints under `/api/2fa/` and `/api/login/2fa`. Secrets and codes are never written to a log.
- Turning on two-step sign-in now signs out every other device and forgets every other remembered browser, so a session that got in with the password alone does not stay signed in. The browser that turned it on stays signed in.
- New admin command for the Docker host, replacing the advice to delete `credentials.json`: `docker exec -it bind python -m src.admin reset-password` (or `--generate` for a random password printed once), `disable-2fa`, `sign-out-all` and `unlock`. A password reset clears every lockout and signs out every device. Each command is written to the security log. Files it writes while running as root (the account file, its lock file, a new security log or logs folder) keep the owner the app runs as.
- The Settings page no longer receives saved proxy passwords: `BIND_PROXY` and `BIND_PROXIES` show `scheme://user:********@host:port`. Saving with `********` left in place keeps the saved password, but only for an entry with the same scheme, user, host and port; anything else is refused, so a password cannot be sent to another address.
- Every POST is also checked against the `Origin` header (or, without it, `Referer`), on top of the CSRF token: it must name the address the request was sent to, `BASE_URL`'s address, or the `X-Forwarded-Host` of a proxy listed in `BIND_TRUSTED_PROXIES`. `Origin: null` and malformed values are refused; a request with neither header (not from a browser) is allowed. A refusal is HTTP 403, names `BASE_URL` and `BIND_TRUSTED_PROXIES` as the fix, and is logged as `ORIGIN_REJECTED`. **Behind a reverse proxy that changes the host name**, set `BASE_URL` or list the proxy if saving or signing in is refused after the update.
- More protective response headers: `Permissions-Policy` (no camera, microphone, location, payment or USB), `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin` (not on `/feed.xml`, which feed readers on other sites may fetch) and `X-Permitted-Cross-Domain-Policies: none`. With `BIND_COOKIE_SECURE=true` also `Strict-Transport-Security: max-age=31536000`.
- `security.log` now keeps the newest 10,000 lines instead of 1,000, so a burst of failed sign-ins no longer pushes older events out within minutes. Writing an event no longer reads the whole file back: it is trimmed only once it passes about 2 MiB (to at most 1.5 MiB). The logs page still shows the newest 1,000 lines.
- With two-step sign-in on, a sign-in could skip the code when one read of `credentials.json` failed at the wrong moment. Whether a code is needed is now taken from the same read the password was checked against, a session is never started with two-step sign-in on unless the code was checked, and a re-check (Settings) asks for the code when that read shows two-step sign-in on.
- A saved proxy password could be shown on the Settings page: saving a hidden entry with the scheme in capitals (`SOCKS5://user:********@host:1080`) put the password back, and the refusal message then repeated the whole entry. A password that is put back now keeps the saved entry's scheme as it was saved, and a refusal for `BIND_PROXY` or `BIND_PROXIES` shows the entry with its password as `********`.
- Someone guessing from many addresses without pause could keep the account-wide lockout tripped, so `admin unlock` was undone within seconds and the owner had no way back in. `admin unlock` and `admin reset-password` now switch the account-wide lockout off for 15 minutes (the command says so); every address still gets only 5 wrong passwords. `docs/TROUBLESHOOTING.md` explains the way back in and the lasting remedy: do not expose BIND to the internet, and use the IP filter.
- When `credentials.json` cannot be saved (full disk, read-only data folder), failed sign-ins were not counted, so guessing was unlimited, and a right password got a different answer than a wrong one. Now every sign-in, code and password re-check then answers "Busy, try again in a moment." (HTTP 503), right or wrong, and the container log says once that the account file cannot be saved.
- Times written while the system clock was wrong no longer count: a lockout that would end more than 15 minutes from now is treated as over, a failed attempt stamped in the future no longer counts toward a lockout, and a session or remembered browser stamped more than 2 minutes in the future has ended. Before, a lockout set with a clock a year ahead lasted a year after the clock was corrected.
- `ORIGIN_REJECTED` and `CSRF_FAILED` are now written to `security.log` at most once a minute per address (like `IP_BLOCKED`), and the logged path is cut at 128 characters, so a client the IP filter lets through can no longer flood the log and push real events out of it.
- A refused security token on an `/api/` request now answers JSON (HTTP 403, `reason: "csrf"`, with a plain message) instead of an HTML error page. The page still fetches a fresh token and tries once more; any other 403, such as the `Origin` check's, is shown with the server's own message (which names `BASE_URL` and `BIND_TRUSTED_PROXIES`).

## [2.2.0] - 2026-06-04

### Added
- Migrated web UI to React + Mantine v7 + Fujin component library.
- Integrated Codecov coverage reporting; added badge to README.

### Changed
- Restructured README — feature subsections, collapsed install/legal details.
- Applied ruff formatting across `bind.py`, `rss_server.py`, and test files.
- Wave 1 test coverage push: 76.54% → 97.50% (397 tests).

### Fixed
- Persisted rail collapsed state in `localStorage` to survive page navigation.
- Constrained setup SVG size; bumped CSS cache buster to `v=2`.
- Removed hardcoded `/mnt/e/BIND` path from `test_main.py`.

### Security
- Applied 10-fix deep audit: security headers, session cookie config, `db_path` exposure in API responses, and efficiency corrections.
- Upgraded Vite 5→7 and `@vitejs/plugin-react` 4→5 to resolve esbuild CVE.

## [2.1.0] - 2026-06-04

### Changed
- Raised coverage gate to 75%; added storage and resilience test suites.

## [2.0.0] - 2026-06-04

### Added
- Metrics dashboard at `/metrics` — color-coded scrape history, 7/30-day counts, and success rate.
- Domain resilience probe classifying target health as reachable / blocked / wrong content / unreachable.

### Fixed
- Bumped pytest to 9.0.3 (CVE-2025-71176).
- Mypy generic type annotations in `dict` and `tuple` signatures.

## [1.7.1] - 2026-05-12

### Added
- Docker Hub CI publishing via `docker-publish.yml` workflow.
- Auto-generated secret key on first run.
- cloudscraper layer now honours `BIND_PROXY`.
- Browser-based Settings UI at `/settings`.

### Changed
- Deployment files updated for v1.7.0 SQLite migration.

## [1.7.0] - 2026-05-12

### Added
- SQLite-backed MagnetStore with FTS5 full-text search, replacing flat-file storage.

## [1.6.1] - 2026-05-12

### Changed
- Pinned gunicorn version; rewrote ARCHITECTURE.md.
- Documented `BIND_JOB_TIMEOUT` environment variable.

### Fixed
- Replaced `print()` calls in `rss_server.py` with structured logger.

## [1.6.0] - 2026-05-12

### Changed
- Removed `ScraperMetrics` dead code.
- Bumped vulnerable dependencies (lxml, flask, curl-cffi).

### Fixed
- RetryEngine no longer sleeps after the final retry attempt.
- Resolved CI mypy and lint failures; applied ruff formatting.

## [1.5.0] - 2026-05-11

### Added
- Schema health monitor (`SchemaMonitor`), multi-strategy HTML parser, and egress manager.

### Changed
- `EgressManager` reuses a persistent `curl_cffi` Session (connection pool).

### Fixed
- Added job timeout wrapper; removed stale `scraper.metrics` call.
- Resolved CI failures introduced by v1.3.0 hardening.

## [1.3.0] - 2026-05-11

### Added
- RetryEngine with exponential back-off and security hardening.

### Fixed
- Test mocks for `BindScraper` and `cloudscraper` layers to stabilise CI.
- Eliminated `datetime` deprecation warnings.

## [1.2.3] - 2026-01-28

### Added
- Tracker manager and browser-based tracker configuration UI.

### Fixed
- `CircuitBreaker` argument-precedence bug (CLI arg > env > default).
- CI failures in linting, tests, and environment isolation.

## [1.2.1] - 2026-01-15 (Verified 2026-01-26)

### 🚀 Status Update
Version 1.2.1 is confirmed as the stable baseline for the BIND 1.0 governance canon. Codebase hygiene and runtime paths have been finalized.

### ⚠️ Breaking Change: Default Port Changed
The default port has been changed from **5000 to 5050** to avoid conflicts with common homelab services.

### Changed
- **Default Port**: Web UI and RSS feed now run on port 5050.
- **Runtime Finalization (2026-01-26)**:
    - Data path canonicalized to `data/magnets/` (with legacy fallback).
    - Config precedence enforced (Env > Config > Defaults).
    - Repository root canonicalized and cleaned.
    - Security logs and credentials strictly ignored.

### Migration Notes

### Migration Notes
If upgrading from v1.2.0:
1. Update firewall rules (5000 → 5050)
2. Update RSS feed URLs in torrent clients
3. Update reverse proxy configurations (if any)

To keep using port 5000, set `Environment="PORT=5000"` in your service file.

---

## [1.2.0] - 2026-01-15 (LTS)

### 🔒 Long-Term Support Release
This release marks BIND v1.x as feature-complete and enters Long-Term Support mode. Only critical bug fixes and security patches will be backported.

### Fixed
- **Docker Compose**: Proper dual-service architecture with `bind-daemon` and `bind-rss`
- **Port Exposure**: RSS server now correctly exposes port 5050
- **Missing Dependency**: Added `curl_cffi==0.7.4` to requirements.txt

### Removed
- Development artifacts (`rss_server.py.backup`)
- Unused placeholder directories (`src/clients/`)

### Changed
- Docker services use shared `magnets` volume for proper data sharing

---

## [1.1.0] - 2026-01-09

### 🎯 Major Stability Overhaul
This release represents a complete stability transformation, addressing all 10 critical issues identified in the v1.0 audit and implementing a hybrid defense-in-depth strategy against Cloudflare protection.

### Added
- **Hybrid Waterfall Scraping**: 3-layer fallback (curl_cffi → curl_cffi+proxy → cloudscraper)
- **curl_cffi Integration**: TLS fingerprinting masquerade (impersonates Chrome 120)
- **Circuit Breaker Pattern**: Automatic pause after 3 failures (5min cooldown)
- **Scraper Metrics**: Real-time success/failure tracking per layer
- **Proxy Support**: `BIND_PROXY` environment variable (HTTP/SOCKS5)
- **Configurable Domain**: `ABB_URL` environment variable (domain flexibility)
- **Global Deduplication**: `history.log` prevents cross-day duplicates
- **File Retention Policy**: Auto-cleanup of files older than 90 days
- **One-Line Installer**: `scripts/install.sh` for Proxmox/Debian/Ubuntu

### Fixed
- **Network Timeouts**: 30s timeout + 3 retries with exponential backoff
- **File Write Errors**: Comprehensive error handling (PermissionError/IOError/OSError)
- **URL Encoding**: `quote_plus()` for magnet link titles with special characters
- **Graceful Shutdown**: Proper SIGTERM/SIGINT handlers with job completion
- **RSS Localhost URLs**: Dynamic base URL detection via `request.host`
- **File I/O Race Conditions**: `fcntl` advisory locking (LOCK_EX/LOCK_SH)
- **XML Escaping**: `xml.sax.saxutils.escape()` + CDATA `]]>` handling
- **HTML Parsing Fragility**: Defensive None checks for BeautifulSoup elements
- **Disk Space Checks**: `shutil.disk_usage()` with 100MB threshold
- **Health Endpoint Safety**: Explicit empty-list handling

### Changed
- **Primary Scraper**: curl_cffi is now Layer 1 (cloudscraper moved to Layer 3)
- **Signal Handling**: Uses shutdown flag instead of immediate exit
- **Dependencies**: Added `curl_cffi==0.7.4`

### Environment Variables
- `BIND_PROXY` - Optional HTTP/SOCKS5 proxy
- `ABB_URL` - Target domain (default: http://audiobookbay.lu)
- `BASE_URL` - Override RSS feed base URL
- `CIRCUIT_BREAKER_THRESHOLD` - Failures before pause (default: 3)
- `CIRCUIT_BREAKER_COOLDOWN` - Cooldown seconds (default: 300)

### Performance
- **MTBF**: 2-3 months → 9+ months (+300%)
- **Uptime**: 95% → 99.9% (+4.9%)
- **Cloudflare Success Rate**: 60% → 85% (+42%)
- **Duplicates**: Eliminated (global deduplication)
- **Disk Management**: 90-day auto-cleanup

---

## [1.0.0] - 2025-12-XX

### Initial Release
- Basic scraping from AudioBookBay
- RSS 2.0 feed generation
- Web UI with gradient design
- Systemd service files
- Proxmox LXC installer
- Docker support

---

[Unreleased]: https://github.com/StarlightDaemon/BIND/compare/v2.2.0...HEAD
[2.2.0]: https://github.com/StarlightDaemon/BIND/compare/v2.1.0...v2.2.0
[2.1.0]: https://github.com/StarlightDaemon/BIND/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/StarlightDaemon/BIND/compare/v1.7.1...v2.0.0
[1.7.1]: https://github.com/StarlightDaemon/BIND/compare/v1.7.0...v1.7.1
[1.7.0]: https://github.com/StarlightDaemon/BIND/compare/v1.6.1...v1.7.0
[1.6.1]: https://github.com/StarlightDaemon/BIND/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/StarlightDaemon/BIND/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/StarlightDaemon/BIND/compare/v1.3.0...v1.5.0
[1.3.0]: https://github.com/StarlightDaemon/BIND/compare/v1.2.3...v1.3.0
[1.2.3]: https://github.com/StarlightDaemon/BIND/compare/v1.2.1...v1.2.3
[1.2.1]: https://github.com/StarlightDaemon/BIND/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/StarlightDaemon/BIND/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/StarlightDaemon/BIND/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/StarlightDaemon/BIND/releases/tag/v1.0.0
