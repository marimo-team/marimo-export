---
title: "Get started"
description: "Record two states of a local report and read the monthly summary in Python."
---

# Get started

The quickstart records a seven-day and a thirty-day report. A Python or
browser application can read either report after the notebook host exits.

## Install the recorder and notebook host

Use [uv](https://docs.astral.sh/uv/), a Python package and environment manager,
to create a project for the [marimo](https://marimo.io/) reactive notebook.

```bash
mkdir notebook-recording
cd notebook-recording
uv init --bare --no-workspace --python 3.13
uv add marimo-export marimo
```

The recorder starts the `marimo` executable on the environment's `PATH`.
See [compatibility](../reference/compatibility#python-and-marimo) for the
tested release. Notebook code runs with that process's file and network
access. Review the notebook before recording it.

## Create the notebook

Save this as `report.py`. The slider selects a reporting window. The notebook
derives the variable `summary` and displays `report` as Markdown.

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

Put the following state selection in `report.plan.yaml`.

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

The empty `weekly` row takes the slider's initial value, `7`. The `monthly`
row sets it to `30`. Each state stores `summary` as JSON and `report` in marimo’s own rendering. With `outputs: []`, the recording
keeps the notebook structure and reads and skips cell output and console items.

## Record the notebook

```bash
mkdir -p dist
uv run marimo-export record report.py --plan report.plan.yaml --output dist/report
uv run marimo-export verify dist/report
```

The CLI opens a private copy of the notebook folder, runs the notebook,
applies the states, and verifies the recording before publishing it.
Pass `--replace` on a subsequent run to replace an existing destination.

```text
dist/report/
  recording.json
  states/<sha256>.json
  media/<sha256>
```

## Read the monthly state

Put the reader in `read_report.py`.

```python
import json

from marimo_export.recording import open_recording

report = open_recording("dist/report")
monthly = report.state("monthly")
print(json.loads(report.media(monthly.reads["summary"].media)))
```

Run `uv run python read_report.py` to print the monthly summary.

```text
{'days': 30, 'label': 'Last 30 days'}
```

The quickstart application reads the same directory. Switch between the
reports to inspect the recorded summary and rendered report together.

<StaticApp example="quickstart" />

[Choose more states](choose-states) or [read the recording in a browser](browser-applications).
