---
title: "Get started"
description: "Record two states of a local report and read the monthly summary in Python."
---

# Get started

Record a seven-day and a thirty-day report from a local [marimo](https://marimo.io/)
notebook, verify the resulting files, and read the monthly summary in Python
after the host exits.

## Install the recorder and notebook host

Use [uv](https://docs.astral.sh/uv/), a Python package and environment manager,
to create a project containing both `marimo-export` and `marimo`. `marimo-export`
supports Python 3.10 to 3.14, and the tested `marimo` 0.26.0 host requires
Python 3.11 to 3.14.

```bash
mkdir notebook-recording
cd notebook-recording
uv init --bare --no-workspace --python 3.13
uv add marimo-export marimo
```

The recorder starts the `marimo` executable on the environment's `PATH`. See
[Compatibility](../reference/compatibility#python-and-marimo) for tested
versions. Notebook code runs with that process's file and network access, so
review the notebook before recording it.

## Create the notebook

Save this notebook as `report.py`. The `days` slider chooses a reporting window,
`summary` holds structured data, and `report` renders Markdown.

<!-- quickstart-source: report.py -->

```python
import marimo

app = marimo.App()


@app.cell
def _():
    import marimo as mo

    return (mo,)


@app.cell
def _(mo):
    days = mo.ui.slider(1, 30, value=7, label="Days")
    days
    return (days,)


@app.cell
def _(days):
    summary = {"days": days.value, "label": f"Last {days.value} days"}
    summary
    return (summary,)


@app.cell
def _(days, mo, summary):
    report = mo.md(f"## {summary['label']}\n\nSelected window: **{days.value} days**")
    report
    return (report,)


if __name__ == "__main__":
    app.run()
```

## Choose what to record

Save the following recording plan as `report.plan.yaml`.

<!-- quickstart-source: report.plan.yaml -->

```yaml
default_state: weekly
states:
  weekly: {}
  monthly:
    days: 30
outputs: []
widgets: false
reads:
  summary: { variable: summary, accept: [application/json] }
  report: { variable: report }
```

The empty `weekly` state row inherits the baseline slider value, `7`. The
`monthly` state row sets `days` to `30`. Each state stores `summary` as
`application/json` and `report` in marimo's display form. Setting `outputs: []`
keeps the notebook snapshot structure and named reads while omitting cell
outputs and console items.

## Record the notebook

```bash
mkdir -p dist
uv run marimo-export record report.py --plan report.plan.yaml --output dist/report
uv run marimo-export verify dist/report
```

The CLI runs a private copy of the notebook folder on an owned host, captures
both states, and verifies the complete recording before publishing it. Pass
`--replace` on later runs to replace an existing destination.

```text
Recorded 2 states at .../dist/report (default weekly).
Verified 2 states at .../dist/report (default weekly).
```

The published directory holds the manifest, content-addressed state documents,
and media files:

```text
dist/report/
  recording.json
  states/<sha256>.json
  media/<sha256>
```

## Read the monthly state

Save this script as `read_report.py`.

```python
from marimo_export import open_recording

report = open_recording("dist/report")
monthly = report.state("monthly")
print(monthly.read("summary").json())
```

Run `uv run python read_report.py` to print the monthly summary without
starting marimo:

```text
{'days': 30, 'label': 'Last 30 days'}
```

The quickstart browser app reads the same recording. Switch between the states
below to inspect the JSON summary and rendered report together.

<StaticApp example="quickstart" />

## Using AI assistants

Point coding agents at the site's LLM-ready indexes at
[llms.txt](https://marimo-team.github.io/marimo-export/llms.txt) and
[llms-full.txt](https://marimo-team.github.io/marimo-export/llms-full.txt).
To query a live notebook or scaffold a static app from an agent, see
[Use a running notebook](live-notebooks).

Next, [choose states and matrices](choose-states),
[read values with transforms and rules](read-values), or
[use a recording in a browser app](browser-applications).
