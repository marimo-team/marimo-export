<p align="center">
  <a href="https://marimo-team.github.io/marimo-export/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://marimo-team.github.io/marimo-export/brand/marimo-export-lockup-stacked-dark.svg">
      <img alt="marimo-export" src="https://marimo-team.github.io/marimo-export/brand/marimo-export-lockup-stacked-light.svg" width="300">
    </picture>
  </a>
</p>

# marimo-export

marimo-export records selected states of a [marimo](https://marimo.io/)
reactive Python notebook. A **recording** contains the notebook's cell results,
the values you choose to read, and the media bytes they reference. Python
programs and browser applications can select any recorded state after the
notebook shuts down.

Install the package in a Python 3.10–3.14 environment with
`uv add marimo-export`. To record the example, add `marimo` to a
Python 3.11–3.14 notebook environment and run the CLI there. The host
executes notebook code with access to its files, credentials, and network.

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

## Record and read

```bash
mkdir -p dist
uv run marimo-export record report.py --plan report.plan.yaml --output dist/report
uv run marimo-export verify dist/report
```

```python
import json

from marimo_export.recording import open_recording

report = open_recording("dist/report")
monthly = report.state("monthly")
print(json.loads(report.media(monthly.reads["summary"].media)))
# {'days': 30, 'label': 'Last 30 days'}
```

Open `dist/report/recording.json` to find the state documents and media in
`states/` and `media/`. Each file is addressed by its content hash.

Read the [CLI reference](https://marimo-team.github.io/marimo-export/reference/cli),
[Python API](https://marimo-team.github.io/marimo-export/reference/python-api),
and [recording specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md).
