# Export a report window

This example exports one notebook's results at two `days` control values, `weekly` (7)
and `monthly` (30). Each state stores a JSON `summary` named read and a
`report` named read in marimo's display form.

From the repository root:

```bash
pnpm install
uv sync
cd examples/quickstart
pnpm run record
pnpm run verify:recording
pnpm run dev
```

Open the URL printed by [Vite](https://vite.dev/) and choose **Monthly**. The
page displays "Last 30 days". In marimo, `mo.md()` produces HTML-formatted
`text/markdown` media, which the page parses alongside the JSON summary.

[report.plan.yaml](report.plan.yaml) declares the state aliases and named
reads. The recorder fills the empty `weekly` state row with the baseline slider
value. The [browser application](src/main.ts) opens `public/recording/`,
selects a state by alias, and reads that state's verified media.

Read the same recording in Python after capture:

```python
from marimo_export import open_recording

recording = open_recording("public/recording")
print(recording.state("monthly").read("summary").json())
# {'days': 30, 'label': 'Last 30 days'}
```
