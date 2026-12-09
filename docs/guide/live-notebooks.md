---
title: "Use a running notebook"
description: "Inspect, read values from, and capture a running marimo notebook from a terminal or AI agent."
---

# Use a running notebook

Read one typed value from a notebook file or a running
[marimo](https://marimo.io/) session without writing a recording, or capture a
recording from the running session. Each command works from a terminal or an AI
agent.

Run `marimo-export read` on a notebook file to print one variable:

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

Pass `--json` for a single machine-readable JSON envelope (suited to scripts
and agents), or pass `-o FILE` to save binary media such as PNG or Arrow bytes
to disk:

```bash
uv run marimo-export read report.py summary --pointer /label --json
uv run marimo-export read finance.py performance --accept image/png -o chart.png
```

## Discover and read from a running host

A marimo server that another process started is a
[borrowed host](../concepts/hosts-and-adapters#owned-hosts-vs-borrowed-hosts).
List the local hosts and their notebook IDs with `marimo-export hosts`:

```bash
uv run marimo-export hosts
```

```text
a4f2d13c-3d5c-40ea-a8c8-f0223e87beee  marimo  http://127.0.0.1:2718/api/marimo/v1
  nb-38e4abx70ytj0k7b  report
```

Each host line shows the host ID, name, and API URL. Each indented line shows a
notebook ID and name. Pass `--host` and `--notebook-id` in place of a notebook
path to read from that notebook:

```bash
uv run marimo-export read summary \
  --host a4f2d13c-3d5c-40ea-a8c8-f0223e87beee \
  --notebook-id nb-38e4abx70ytj0k7b \
  --pointer /label
```

The notebook must already have run its cells, for example because it is open
in the marimo editor. Before that, the read fails with `not_found` because the
notebook has no variables yet.

## Capture states from a running host

Record states from the running notebook, with the values its session already
computed. A recording plan with control states writes controls through the
marimo editor, so export the editor access token first. marimo prints it as
`access_token` in the editor URL.

```bash
export MARIMO_EXPORT_ACCESS_TOKEN="your-editor-access-token"
uv run marimo-export capture a4f2d13c-3d5c-40ea-a8c8-f0223e87beee nb-38e4abx70ytj0k7b \
  --plan report.plan.yaml \
  --output dist/report
```

```text
Recorded 2 states at .../dist/report (default weekly).
```

`capture` writes the controls the notebook grants and restores their baseline
values when it finishes or is cancelled. Without the token, a plan with control
states fails with `unsupported_operation`. A plan that declares `ordinary`
inputs fails with `forbidden`, because ordinary inputs edit defining cells on
an owned private copy. Record those plans with `marimo-export record`.

## Build a static app with the bundled agent skill

`marimo-export` bundles the `notebook-to-static-app` agent skill and a
project scaffold script. Locate the installed skill directory from Python using
`marimo_export.agent.agent_skill()`:

```bash
SCAFFOLD_PATH="$(uv run python -c 'from marimo_export.agent import agent_skill; print(agent_skill() / "scripts" / "scaffold_app.py")')"
uv run python "$SCAFFOLD_PATH" \
  --notebook /absolute/path/to/report.py \
  --output /absolute/path/to/report-app
```

The scaffold creates a self-contained [uv](https://docs.astral.sh/uv/) and
[Vite](https://vite.dev/) workspace outside the notebook's folder, copies any
[PEP 723](https://peps.python.org/pep-0723/) inline script dependencies (Python
dependencies declared in a notebook's `# /// script` header) into
`pyproject.toml`, and wires up `plan.yaml` and a starter TypeScript viewer.

For every CLI option and exit code, see the
[Command-line interface](../reference/cli). To call `read()` asynchronously
from Python, see [Python API: Read a live value](../reference/python-api#read-a-live-value).
