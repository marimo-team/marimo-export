---
title: "Use a running notebook"
description: "Read single values from a notebook file or running marimo session, capture states from a live host, and scaffold a static app."
---

# Use a running notebook

Want to grab one typed value from a notebook in a shell script or AI agent, or
capture states straight from an open [marimo](https://marimo.io/) editor? Use
`read`, `hosts`, and `capture`.

Read one variable from a notebook file without writing a recording:

```bash
uv run marimo-export read report.py summary --pointer /label
```

```text
Variable  summary
Pointer   /label
Revision  08e4698a-6ad1-49ff-bc4c-448b229ba252 update 0
Media     application/json, 13 B

"Last 7 days"
```

Add `--json` for a single JSON envelope in scripts or agents, or `-o FILE` to
save binary media:

```bash
uv run marimo-export read report.py summary --pointer /label --json
uv run marimo-export read finance.py performance --accept image/png -o chart.png
```

## Read from a running marimo session

List local running [borrowed hosts](../concepts/hosts-and-adapters#owned-hosts-vs-borrowed-hosts)
and their notebook IDs:

```bash
uv run marimo-export hosts
```

```text
a4f2d13c-3d5c-40ea-a8c8-f0223e87beee  marimo  http://127.0.0.1:2718/api/marimo/v1
  nb-38e4abx70ytj0k7b  report
```

Pass `--host` and `--notebook-id` in place of a notebook file:

```bash
uv run marimo-export read summary \
  --host a4f2d13c-3d5c-40ea-a8c8-f0223e87beee \
  --notebook-id nb-38e4abx70ytj0k7b \
  --pointer /label
```

The notebook must already have run its cells (for example, opened in the marimo
editor), or `read` fails with `not_found`.

## Capture states from a running session

`capture` records states from the running session's live memory. If your plan
changes UI controls, export the editor's `access_token` from the marimo URL
first:

```bash
export MARIMO_EXPORT_ACCESS_TOKEN="your-editor-access-token"
uv run marimo-export capture a4f2d13c-3d5c-40ea-a8c8-f0223e87beee nb-38e4abx70ytj0k7b \
  --plan report.plan.yaml \
  --output dist/report
```

```text
Recorded 2 states at .../dist/report (default weekly).
```

`capture` restores changed controls when finished or cancelled. Without the
token, control states fail with `unsupported_operation`. Plans with `ordinary`
inputs fail with `forbidden` because they require an owned private copy
(`marimo-export record`).

## Capture from a remote host

`capture` and `read --host` also take a host API URL, such as a
[marimohub](https://github.com/marimo-team/marimohub) deployment. Export the
host's bearer token and pass a notebook ID from its catalog:

```bash
export MARIMO_EXPORT_HOST_TOKEN="your-host-token"
uv run marimo-export capture https://hub.example.com/api/host/v1 project:analysis \
  --plan report.plan.yaml \
  --output dist/analysis \
  --timeout 300
```

The URL must use `https` so the token stays encrypted on the network. A host
that starts runtimes on demand can hold a request open until the notebook's
runtime is ready. Set `--timeout` above that start time.
`MARIMO_EXPORT_ACCESS_TOKEN` applies to API URLs that end in `/api/marimo/v1`. [Hosts configured by URL](../concepts/hosts-and-adapters#hosts-configured-by-url)
lists what a host outside marimo's editor server can record.

## Scaffold a static web app with AI assistants

`marimo-export` bundles the `notebook-to-static-app` agent skill and scaffold
script, and publishes LLM-ready doc indexes at
[llms.txt](https://marimo-team.github.io/marimo-export/llms.txt) and
[llms-full.txt](https://marimo-team.github.io/marimo-export/llms-full.txt).

Generate a standalone [uv](https://docs.astral.sh/uv/) and
[Vite](https://vite.dev/) app outside your notebook folder (copying any
[PEP 723](https://peps.python.org/pep-0723/) `# /// script` dependencies into
`pyproject.toml`):

```bash
SCAFFOLD_PATH="$(uv run python -c 'from marimo_export.agent import agent_skill; print(agent_skill() / "scripts" / "scaffold_app.py")')"
uv run python "$SCAFFOLD_PATH" \
  --notebook /absolute/path/to/report.py \
  --output /absolute/path/to/report-app
```

Next: load a recording directly in TypeScript in
[Use a recording in a browser app](browser-applications).
