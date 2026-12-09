# Create the app workspace

Use the bundled scaffold script to create a Python environment and a static
browser project for a notebook. Point `NOTEBOOK_PATH` at the notebook file and
choose an empty output directory outside the notebook's folder. The owned host
makes a private copy of the notebook folder when recording starts.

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
[pnpm](https://pnpm.io/) installs the browser project dependencies. The
scaffold copies any [PEP 723](https://peps.python.org/pep-0723/) inline script
metadata (dependencies declared inside a notebook's `# /// script` header) into
`pyproject.toml`. Add any extra packages needed for your named reads there,
such as `vl-convert-python` to render Vega-Lite charts as SVG or PNG, and keep
the generated lockfiles with the app.

A published `marimo-export` release selects matching Python and browser package
versions, and a preview release selects the corresponding GitHub release
assets. Inside a `marimo-export` checkout, the scaffold builds the local
sources and copies the artifacts into `vendor/`. Pass `--python-package PATH`
and `--browser-package PATH` to use an existing wheel and browser tarball.

## Record a notebook

Inspect the notebook's cells, variables, and controls, then record with the
generated `plan.yaml` (which starts by capturing all cell outputs in the
baseline state):

```bash
uv run marimo-export inspect "$NOTEBOOK_PATH" --json
uv run marimo-export record "$NOTEBOOK_PATH" --output public/recording --plan plan.yaml
uv run marimo-export verify public/recording
```

For a notebook with a `days` control and a `summary` dictionary, declare two
state rows and a named JSON read in `plan.yaml`:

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

To vary a plain Python variable instead of a control, add its name to
`ordinary` in `plan.yaml`. Run `marimo-export record` again with `--replace` to
replace an existing destination after verification. Set `outputs: all` to keep
every cell output and console entry, list explicit cell IDs from `inspect` to
keep selected displays, or set `outputs: []` to keep only the notebook
snapshot structure and named reads.

The browser app opens `public/recording/recording.json` through the
[browser reader](contracts.md). Keep `recording.json`, `states/`, and `media/`
together.

## Serve the app

```bash
pnpm run typecheck
pnpm run build
pnpm run preview
```

Open the URL printed by [Vite](https://vite.dev/) and confirm that every state
displays its expected values. Deploy `dist/` on an HTTPS static host so
[Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto),
the browser cryptography API used for SHA-256 verification, is available.
