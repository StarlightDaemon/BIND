# BIND browser regression tests

These tests exercise the production React bundle with Chromium and Python Playwright. Each test gets a new browser context. The harness serves the local build and intercepts API requests with synthetic responses. It requires no running BIND server, scrape target, account or Docker daemon.

From the repository root, build the UI and prepare a separate test environment once.

```sh
(cd frontend && npm ci && npm run build)
python3 -m venv .venv-ui
.venv-ui/bin/python -m pip install playwright==1.66.1
.venv-ui/bin/python -m playwright install chromium
```

Run the suite after each build.

```sh
.venv-ui/bin/python -m unittest discover -s frontend/tests -v
```

To use a locally installed Chromium or Chrome for Testing, set `BIND_TEST_CHROME` to its executable path and skip the browser download. Python's backend pytest suite runs separately. These browser checks are local and do not change the CI workflow.
