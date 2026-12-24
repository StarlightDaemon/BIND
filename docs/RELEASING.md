# Releasing BIND

For maintainers. How a version of BIND gets from the `main` branch to users. Tags and releases are the owner's decision; nothing here runs by itself.

## What gets published, and when

The workflow `.github/workflows/docker-publish.yml` builds the image for amd64 and arm64 and pushes it to Docker Hub as `starlightdaemon/bind`.

| Event | Tags pushed | Who should use them |
| --- | --- | --- |
| A push to `main` | `edge` | Testers. Unreleased work. |
| A pre-release tag, for example `v3.0.0-rc.1` | `3.0.0-rc.1` | Testers who want one fixed build. |
| A version tag, for example `v3.0.0` | `3.0.0`, `3.0`, `latest` | Everyone. |
| A manual run from a branch (Actions, Docker Publish, Run workflow) | `test-<name>` | Trying one change on a real NAS before it merges. |

Before anything is pushed, the workflow runs the tests, runs `docker/smoke-test.sh` on the amd64 image and `docker/start-check.sh` on the arm64 image. If one fails, no tag moves.

Tag names must look like `v1.2.3` or `v1.2.3-something`. Other tags (`v3`, `v3.0`) do not start the workflow. Push version tags one after the other, not together: two runs at the same moment can race for `latest`.

The tests include Python dependency audits for both requirements files. A newly published advisory for a dependency therefore stops every publish, `edge` included, until the dependency is updated.

When this scheme first went live, the existing `latest` stayed where it was (the last `main` build of December 2026) and moves again with the first stable version tag. Release candidates leave it unchanged.

## Before a release

1. `main` is green: the CI run and the Docker Publish run for the newest commit both passed.
2. The `edge` image was pulled and tried on at least one real system. For a release that changes start-up, storage or user handling, that means the checklist in `platforms/unraid/README.md`.
3. `CHANGELOG.md`: the "Unreleased" section says what changed, and its upgrade notes are complete.
4. For a large release, publish a release candidate first: tag `vX.Y.Z-rc.1` on `main`, wait for the workflow, test that exact tag. It does not move `latest`.
5. Rehearse what users will do, with the exact candidate: a fresh install, an upgrade from the image `latest` names at that moment and from the previous candidate, and a rollback with the [backup and restore steps](FAQ.md#how-do-i-back-up-bind). Run the restore once on a Docker with an empty image store (a fresh VM or a separate rootless daemon), so it depends only on the backup's `image.tar`. Check the [image comparison](MIGRATION.md#check-an-image-before-switching) on both. Record the digests used. Only then change the image that guides recommend.

## The release commit

One commit on `main` (through a branch, as usual):

1. Set the version in `pyproject.toml` and `src/__init__.py`, then run `uv lock` so `uv.lock` carries the same version. A release candidate uses the Python spelling (`3.0.0rc1` for the tag `v3.0.0-rc.1`).
2. In `CHANGELOG.md`, rename "Unreleased" to the version and date, and start a new empty "Unreleased" section above it.
3. Search for sentences that describe the time before this release and correct them: `rg -n -i 'until 3\.0|3\.0 in progress|is released|amd64 only|release candidate|pre-3\.0' README.md docs platforms`. `tests/test_operator_guides.py` checks some of these guides offline; update it with them.
4. Packages that name a fixed version: `platforms/casaos/docker-compose.yml` (`x-casaos.version` and, if the store wants it, the image tag).
5. Run the local checks (tests, Ruff, mypy, an image build and `docker/smoke-test.sh`).

### Check the built image

The requirements audits omit packaging tools inherited from the Python base image. Check the installed versions after building the local image. These commands use Bash and `pip-audit` on the host. The container runs offline and only lists packages.

```bash
set -o pipefail
docker run --rm --pull=never --network none -e SCRAPING_ENABLED=false \
  --entrypoint python bind:local-test -m pip list --format=freeze |
  pip-audit --no-deps --disable-pip -r /dev/stdin
```

Review advisories against the installed versions, including the pins in the `python-base` stage of `docker/Dockerfile.single`. This checks Python packages only. It does not scan operating system packages.

## Tagging

1. Tag the release commit: `git tag -a vX.Y.Z -m "BIND X.Y.Z"` and push the tag.
2. Wait for the Docker Publish run for the tag.
3. Check what was published:
   - `docker buildx imagetools inspect starlightdaemon/bind:X.Y.Z` lists both `linux/amd64` and `linux/arm64`.
   - `docker pull starlightdaemon/bind:X.Y.Z` and `docker/smoke-test.sh starlightdaemon/bind:X.Y.Z` pass.
   - For stable releases, `latest` and `X.Y` have the same digest as `X.Y.Z`. For a release candidate, verify the exact pre-release tag and confirm that `latest` stayed unchanged.
4. Create the GitHub release for the tag with the changelog section as its text.

## After a release

- Docker Hub: the description and overview still match the README.
- App stores that pin a version (the TrueNAS apps catalog, the official CasaOS store) need the new tag in their own files.
- If a release turns out to be broken: fix forward with a new patch version. Do not move or delete a published version tag; users and stores may have pinned it.

## The optional mirror on GitHub Container Registry

Set the repository variable `PUBLISH_GHCR` to `true`. From the next run the same tags are also pushed to `ghcr.io/starlightdaemon/bind`. The package is private after its first push; make it public once in the package settings.
