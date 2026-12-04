# Read a notebook recording

`openRecording(directory)` loads the manifest (`recording.json`).
`recording.state(alias)` opens one state document, and `state.read(name)` or
`state.file(path)` fetches media bytes and verifies their recorded length and
SHA-256 digest through
[Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto),
the browser cryptography API. Call `state.snapshot()` and consult the
[recording format](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md)
to inspect cell outputs, console entries, control bindings, and widget
snapshots.

For the `days` named read in the [recording plan](workflow.md), pass
`{ accept: ["application/json"], signal }` to pin the expected media type and
support cancellation. The `monthly` state yields `30`:

```ts
import { openRecording } from "@marimo-team/marimo-export";

const base = new URL("./recording/", document.baseURI);
const recording = await openRecording(base);
const controller = new AbortController();
const { signal } = controller;

const monthly = await recording.state("monthly", { signal });
const days = await monthly.read("days", { accept: ["application/json"], signal });
console.log(days.json());
// 30
```

Pass a complete input vector such as `{ days: 7 }` to `recording.state()` to
select by inputs instead of an alias. `recording.states` lists every state's
aliases and input vector, and `recording.defaultState` names the default alias.
Fetch all required media for a newly selected state before updating related DOM
elements. Pass an `AbortSignal` to both `recording.state()` and `state.read()`
so a newer selection cancels superseded network requests.

Render binary or structured media with an application decoder matching its
media type:

- Show an `image/png` read with a browser `Blob`, `URL.createObjectURL()`, and
  an `<img>` element, revoking old object URLs on state changes.
- Decode an `application/vnd.apache.arrow.stream` table with
  [Flechette](https://github.com/uwdata/flechette) or
  [Apache Arrow JS](https://arrow.apache.org/docs/js/), columnar Arrow table
  readers for JavaScript.
- Render a [Vega-Lite](https://vega.github.io/vega-lite/) declarative chart
  specification (`application/json`) with
  [Vega-Embed](https://vega.github.io/vega-embed/).

Install any decoder package in the browser project. Application code decides
how notebook HTML and widget snapshots execute on the page, so render untrusted
content as plain text with `textContent` or isolate it in a sandboxed iframe.
Publish the recording directory alongside the app under its configured base
path.
