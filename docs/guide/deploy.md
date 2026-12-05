---
title: "CI snapshots and deployment"
description: "Record and verify notebooks in CI, publish static recordings safely, and configure caching and CORS."
---

# CI snapshots and deployment

Automate notebook recording and verification in continuous integration, then
publish the recording alongside your static application with safe rollout order
and HTTP cache headers.

The core CI step records the notebook with `--replace` and verifies every
referenced file before publishing:

```bash
uv run marimo-export record report.py --plan report.plan.yaml --output public/recording --replace --json
uv run marimo-export verify public/recording --json
```

```json
{ "ok": true, "result": { "path": ".../public/recording", "states": 2, "default": "weekly" } }
```

## Automate recordings in CI

Run `record` and `verify` before building your static site. `record` needs the
parent of `--output` to exist. Pass `--no-share-cache` to keep the run's
computation cache separate from the checkout, and pass `--events` in place of
`--json` to stream one JSON progress line per transition for long-running
notebooks:

```yaml
jobs:
  publish:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - uses: pnpm/action-setup@v4
        with:
          version: 10
      - run: uv sync --locked
      - run: |
          mkdir -p public
          uv run marimo-export record report.py \
            --plan report.plan.yaml \
            --output public/recording \
            --replace \
            --no-share-cache \
            --events
      - run: uv run marimo-export verify public/recording --json
      - run: pnpm install --frozen-lockfile && pnpm run build
```

Both commands exit `0` on success and return structured nonzero codes on plan,
host, execution, or verification failures. See
[Command-line interface: Exit status](../reference/cli#exit-status) to handle
specific failure classes in CI scripts.

## Publish static files

Serve the complete recording directory beside your static application. For an
application hosted at `/reports/`, keep the files together under that prefix:

```text
reports/
  index.html
  recording/
    recording.json
    states/<sha256>.json
    media/<sha256>
```

Open `./recording/` relative to `document.baseURI` so the site works under any
deployment prefix. Configure your static host to serve files byte-for-byte
(without rewriting JSON or modifying whitespace) over HTTPS. When the page
fetches a recording from a different origin, enable
[CORS](https://developer.mozilla.org/en-US/docs/Web/HTTP/CORS) for the page's
origin.

## Cache headers and rollout order

Because `states/<sha256>.json` and `media/<sha256>` are named by their SHA-256
digest, their bytes never change at a given path:

1. Upload new files under `media/` and `states/` before uploading the new
   `recording.json`, or deploy the entire directory atomically so readers never
   fetch a manifest pointing to missing files.
2. Keep previously referenced files available during a rollout if open browser
   tabs may still hold the prior `recording.json`.
3. Set long immutable caching on `states/` and `media/`:
   `Cache-Control: public, max-age=31536000, immutable`.
4. Set short or revalidated caching on `recording.json` (for example,
   `Cache-Control: no-cache`) so readers pick up new recordings promptly.

## Protect private recordings

Digest verification checks consistency with the manifest and does not restrict
who can download the files. For private reports, enforce the same
authentication and authorization rules on `recording.json`, `states/`, and
`media/`. See [Verification and trust](../concepts/integrity-and-trust) for the
full trust model.
