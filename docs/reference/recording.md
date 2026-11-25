---
title: Notebook recordings
description: Read a finite set of notebook states, replay cell outputs, and verify named reads and their media in Python or a browser.
---

# Notebook recordings

A recording stores a notebook's cell outputs and named variable reads for
each recorded input vector. Open its directory to select a state by alias
or by its complete inputs. In the
[report fixture](https://github.com/marimo-team/marimo-export/tree/main/protocols/recording/fixtures/report),
the weekly report has `days = 7` and a named read `total` containing
the JSON number `42`.

## Read in Python

Run this example at the repository root with `marimo-export` installed:

```python
import json

from marimo_export.recording import open_recording

recording = open_recording("protocols/recording/fixtures/report")
weekly = recording.state("weekly")
print(json.loads(recording.media(weekly.reads["total"].media)))  # 42

fortnight = recording.resolve({"days": 14})
print(json.loads(recording.media(fortnight.reads["total"].media)))  # 84
recording.verify()
```

`recording.manifest` describes the available states and their inputs.
`recording.default_state` opens the default state. A state contains the
notebook snapshot, control bindings, widget models, named reads, logical
files, and application extensions. Read the `notebook` event sequence to
inspect each recorded cell's output and console items even when the author
declared no named reads. An unknown alias or input vector raises `KeyError`.
`RecordingError` reports an invalid document or referenced file.

## Read in a browser

Serve the fixture directory at `/report/` under the page's origin. Use HTTPS
or localhost so the browser can verify digests with the
[Web Crypto API](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto/digest).

```ts
import { openRecording } from "@marimo-team/marimo-export/recording";

const recording = await openRecording(new URL("/report/", location.href));
const state = await recording.state({ days: 7 });
const bytes = await recording.media(state.reads.total.media);
console.log(JSON.parse(new TextDecoder().decode(bytes))); // 42
await recording.verify();
```

Pass the directory URL to `openRecording()`. It fetches `recording.json`.
Calling `state()` reads the default state, and `state(selection)` takes an
alias or complete vector. An unknown selection rejects with `RangeError`.
Use `{ signal }` on an individual read to cancel its fetch.

The reader checks referenced state and media bytes against their recorded
size and SHA-256 digest. `verify()` traverses all states, including media in
application extensions. Rendering a notebook's interactive content can run
code with access to the page.

## Application data

`extensions` is available on the manifest and each state. Look up an
application's dotted namespace to read its portable JSON `data` and its
named `media` references. For example, `weekly.extensions["org.example.report"]`
holds the report title and a preview. Pass `extension.media["preview"]` to
`recording.media()` to retrieve its SVG bytes.

The [recording v1 specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md)
defines the directory layout, state selection, extension boundary, and
validation rules.
