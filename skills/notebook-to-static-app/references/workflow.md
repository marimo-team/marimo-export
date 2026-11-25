# Create the app workspace

Use the installed skill's scaffold to create a Python project and a static
browser application. Point `NOTEBOOK_PATH` at the notebook and choose an empty
app directory outside its folder. The recording host makes a private copy of
the notebook folder when it starts.

```bash
NOTEBOOK_PATH=/absolute/path/to/report.py
STATIC_APP_DIR=/absolute/path/to/report-app
SCAFFOLD_PATH="$(python -c 'from marimo_export.agent import agent_skill; print(agent_skill() / "scripts" / "scaffold_app.py")')"
python "$SCAFFOLD_PATH" --notebook "$NOTEBOOK_PATH" --output "$STATIC_APP_DIR"
cd "$STATIC_APP_DIR"
uv sync
pnpm install
```

[uv](https://docs.astral.sh/uv/) installs the Python environment and
[pnpm](https://pnpm.io/) installs the browser project's dependencies. The
scaffold copies the notebook's [inline script dependencies](https://peps.python.org/pep-0723/)
into `pyproject.toml`. Declare additional packages there for representations
your plan requests, such as `vl-convert-python` for a Vega-Lite image. Keep
the generated lockfiles with the app.

A published marimo-export installation selects its matching Python and
browser releases. A preview uses the corresponding GitHub release assets.
Inside a marimo-export checkout the scaffold packages the current sources
and copies the artifacts under `vendor/`. To use an existing wheel and
browser tarball, pass `--python-package PATH` and `--browser-package PATH`.

## Record a notebook

Inspect the running results, then record with the generated `plan.yaml`.
The initial plan selects all cell outputs in the current notebook state.

```bash
uv run marimo-export inspect "$NOTEBOOK_PATH" --json
uv run marimo-export record "$NOTEBOOK_PATH" --output public/recording --plan plan.yaml
uv run marimo-export verify public/recording
```

For example, a notebook with a slider named `days` and a dictionary named
`summary` can supply a report with a JSON value for each slider position.
Write this `plan.yaml`:

```yaml
default_state: weekly
states:
  weekly: { days: 7 }
  monthly: { days: 30 }
outputs: []
reads:
  days:
    variable: summary
    pointer: /days
    accept: [application/json]
```

Run `record` again with `--replace` to publish the new recording. Choose
`outputs: all` for every cell's output and console, or a list of cell IDs
to retain selected displays. Named reads are available independently of
the selected cell outputs.

The static page opens `public/recording/recording.json` through the
[browser reader](contracts.md). Keep its referenced state documents and
media files beside it.

## Serve the app

```bash
pnpm run typecheck
pnpm run build
pnpm exec vp preview --host 127.0.0.1
```

Open the URL printed by Vite. Confirm that each state displays its expected
values. Deploy `dist/` on an HTTPS static host. HTTPS or localhost provides
the browser cryptography API used to verify recorded bytes.
