# Record a report window

The app reads the same notebook at two slider values, weekly (7) and monthly
(30). Each state has a JSON summary and the notebook's rendered report.

From the repository root:

```bash
make bootstrap
cd examples/quickstart
pnpm run record
pnpm run verify:recording
pnpm dev
```

Open the URL printed by [Vite](https://vite.dev/) and choose **Monthly**. The
page shows "Last 30 days". The notebook's frontend renders its Markdown as
HTML; the page reads those bytes alongside the JSON summary.

[report.plan.yaml](report.plan.yaml) declares the state aliases and value
reads. The recorder fills the weekly row with the slider's current value.
The [application](src/main.ts) opens `public/recording/recording.json`,
reads a state by name, and fetches that state's media.

Read the same result in Python after recording:

```python
import json
from marimo_export.recording import open_recording

recording = open_recording("public/recording")
summary = recording.state("monthly").reads["summary"]
print(json.loads(recording.media(summary.media)))
# {'days': 30, 'label': 'Last 30 days'}
```
