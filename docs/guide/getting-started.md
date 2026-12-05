---
title: "Get started"
description: "Export two states of a marimo notebook as static files, verify them, and read the monthly summary in Python."
---

# Get started

Export a seven-day and a thirty-day report from a local
[marimo](https://marimo.io/) notebook, verify the files, and read the monthly
summary in Python with no server running.

## Install marimo-export and marimo

Create a project with [uv](https://docs.astral.sh/uv/), a Python package and
environment manager. `marimo-export` runs on Python 3.10 to 3.14, and the tested
`marimo` 0.26.0 host requires Python 3.11 to 3.14.

```bash
mkdir notebook-recording
cd notebook-recording
uv init --bare --no-workspace --python 3.13
uv add marimo-export marimo
```

The recorder launches `marimo` from `PATH`. Notebook code executes with that
process's file and network permissions, so review notebooks before recording.
See [Compatibility](../reference/compatibility#python-and-marimo).

## Save a sample notebook

Save this notebook as `report.py`. Changing `days` recomputes `summary` and
`report`.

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

## Write a recording plan

Save this plan as `report.plan.yaml`:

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

`weekly` inherits the slider's starting value (`7`), and `monthly` sets `days`
to `30`. Each state stores `summary` as JSON data and `report` in display form,
while `outputs: []` omits raw cell outputs.

## Record and verify

Create `dist/`, then record and verify:

```bash
mkdir -p dist
uv run marimo-export record report.py --plan report.plan.yaml --output dist/report
uv run marimo-export verify dist/report
```

```text
Recorded 2 states at .../dist/report (default weekly).
Verified 2 states at .../dist/report (default weekly).
```

`record` runs marimo on a private folder copy so `report.py` stays untouched,
verifies every file, and shuts marimo down. Add `--replace` on later runs.

```text
dist/report/
  recording.json
  states/<sha256>.json
  media/<sha256>
```

## Read a state in Python

Save `read_report.py` and run `uv run python read_report.py`:

```python
from marimo_export import open_recording

report = open_recording("dist/report")
monthly = report.state("monthly")
print(monthly.read("summary").json())
```

```text
{'days': 30, 'label': 'Last 30 days'}
```

The app below opens the same recording in a browser, with no Python behind it.

<StaticApp example="quickstart" />

Next: trace what happened behind the scenes in
[How marimo-export works](../how-it-works).
