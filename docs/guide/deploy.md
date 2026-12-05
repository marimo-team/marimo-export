---
title: "Export in CI and deploy"
description: "Automate recording and verification in CI, upload static files in safe rollout order, and set HTTP cache headers."
---

# Export in CI and deploy

How do you rebuild recordings in CI and deploy them without breaking active
visitors? Run `record --replace` and `verify` before building your site, then
upload `states/` and `media/` before `recording.json`.

```bash
uv run marimo-export record report.py --plan report.plan.yaml --output public/recording --replace --json
uv run marimo-export verify public/recording --json
```

```json
{ "ok": true, "result": { "path": ".../public/recording", "states": 2, "default": "weekly" } }
```

## Run record and verify in CI

Create the parent of `--output` first, pass `--no-share-cache` to isolate the
cache from the checkout, and use `--events` for line-by-line JSON progress:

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

Both commands return structured exit codes on failure. See
[Command-line interface: Exit status](../reference/cli#exit-status).

## Deploy files and set HTTP cache headers

Host the full recording folder beside your app and open `./recording/` relative
to `document.baseURI`:

```text
reports/
  index.html
  recording/
    recording.json
    states/<sha256>.json
    media/<sha256>
```

Serve files byte-for-byte over HTTPS (disable proxy transforms that modify JSON)
and configure [CORS](https://developer.mozilla.org/en-US/docs/Web/HTTP/CORS) for
cross-origin hosting. Because `states/` and `media/` paths are content hashes,
their bytes never change:

1. Upload new `media/` and `states/` files before `recording.json` (or deploy
   atomically) so readers never fetch a manifest pointing to missing files.
2. Keep prior files reachable during rollout for open browser tabs.
3. Cache `states/` and `media/` forever:
   `Cache-Control: public, max-age=31536000, immutable`.
4. Revalidate `recording.json`: `Cache-Control: no-cache`.

## Restrict access to private recordings

SHA-256 checks verify integrity, never authorization. Apply identical auth rules
across `recording.json`, `states/`, and `media/`. See
[Verification and trust](../concepts/integrity-and-trust).

Next: check [Troubleshooting](troubleshooting) when a build or browser load
fails.
