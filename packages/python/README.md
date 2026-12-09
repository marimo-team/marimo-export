<p align="center">
  <a href="https://marimo-team.github.io/marimo-export/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://marimo-team.github.io/marimo-export/brand/marimo-export-lockup-stacked-dark.svg">
      <img alt="marimo-export" src="https://marimo-team.github.io/marimo-export/brand/marimo-export-lockup-stacked-light.svg" width="300">
    </picture>
  </a>
</p>

# marimo-export

marimo-export exports selected states of a [marimo](https://marimo.io/) reactive Python notebook through marimo's [Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md). A **recording** holds the notebook's cell outputs, named reads, and content-addressed media files so Python programs and browser apps can open any state after the host exits.

Install `marimo-export` on Python 3.10 to 3.14 with `uv add marimo-export`. To run the example below, install `marimo` in a Python 3.11 to 3.14 notebook environment and run the CLI there. The host executes notebook code with its normal filesystem, environment, and network permissions.

## Create the notebook

Save this as `report.py`. The `days` slider chooses a reporting window, `summary` holds a dictionary, and `report` formats Markdown.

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

Save this recording plan as `report.plan.yaml`.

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

The empty `weekly` state row inherits the slider's baseline value (`7`), and `monthly` sets `days` to `30`. Each state stores `summary` as `application/json` and `report` in marimo's display form. Setting `outputs: []` keeps notebook structure and named reads while omitting cell output and console items.

## Record, verify, and read

```bash
mkdir -p dist
uv run marimo-export record report.py --plan report.plan.yaml --output dist/report
# Recorded 2 states at .../dist/report (default weekly).
uv run marimo-export verify dist/report
# Verified 2 states at .../dist/report (default weekly).
```

To inspect a single variable directly from a notebook file or live host without writing a recording, run `marimo-export read report.py summary --pointer /label`.

Open the recording and read the `monthly` state in Python:

```python
from marimo_export import open_recording

report = open_recording("dist/report")
monthly = report.state("monthly")
print(monthly.read("summary").json())
# {'days': 30, 'label': 'Last 30 days'}
```

`dist/report/recording.json` indexes the content-addressed state documents in `states/` and media files in `media/`.

Read the [CLI reference](https://marimo-team.github.io/marimo-export/reference/cli), [Python API](https://marimo-team.github.io/marimo-export/reference/python-api), [Recording format](https://marimo-team.github.io/marimo-export/reference/recording), and [recording v1 specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md).
