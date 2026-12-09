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

`recording.json` declares which cell outputs a reader can replay. `"all"`
retains output and console from all cells. An array of cell IDs selects their
outputs and console while retaining the notebook structure. An empty array
keeps the structure and named reads. The report fixture selects cell `c2`
and also records the named read `total`.

## Read in Python

Run this example at the repository root with `marimo-export` installed:

```python
from marimo_export import open_recording

recording = open_recording("protocols/recording/fixtures/report")
weekly = recording.state("weekly")
print(weekly.read("total").json())  # 42

fortnight = recording.state({"days": 14})
print(fortnight.read("total").json())  # 84
recording.verify()
```

`recording.default_state`, `recording.inputs`, `recording.states`,
`recording.provenance`, `recording.outputs`, and `recording.catalog` expose
the recording's metadata without exposing raw wire structures. Call
`recording.state()` for the default state, `recording.state("weekly")` for an
alias, or `recording.state({"days": 14})` for a complete input vector.

The returned `State` exposes `.names`, `.inputs`, `.read_names`,
`.read_problem_names`, and `.file_paths`. Call `state.read(name)` or
`state.file(path)` to obtain a verified `MediaValue` (`.bytes`, `.mimetype`,
`.size`, `.width`, `.height`, `.text()`, `.json()`). Inspect metadata without
fetching bytes through `state.read_meta(name)`, `state.read_problem(name)`,
and `state.file_meta(path)`. Call `state.snapshot()` to obtain a
`NotebookSnapshot` containing `.events`, `.controls`, and `.widgets` for
replaying cell output and console items even when no named reads were declared.

`ReadInfo` names the read's `variable`, `variable_id`, `pointer`,
`transform`, `accept`, `accepted`, `revision`, and `media`. `accepted` is
the `accept` entry that answered: a concrete media type for data, or `*/*`
for the notebook's display form. `ReadProblemInfo` has the same fields with
`problem` in place of `accepted` and `media`. `transform` is a `SourceInfo` with the
transform's `language` and `sha256`, or `None`.
`recording.provenance.rules` lists the `SourceInfo` of each rules source the
recorder applied, in session order.

### Replay by media preference

Pass `accept` to `state.read()` to request media types in preference order.
The reader returns the recorded answer only when it matches an entry:

```python
from marimo_export import open_recording

state = open_recording("protocols/recording/fixtures/values-only").state()
print(state.read("doubled", accept=["image/png", "application/json"]).json())  # 84
state.read("display", accept=["text/plain"])  # RecordingError: not_acceptable
```

A concrete type matches a read whose `accepted` equals it, and `*/*` or an
empty list matches only a display answer. `display` recorded `text/plain`
display media, so a request for `text/plain` data is refused with
`available == ("*/*",)`. A read problem answers every entry of its recorded
`accept`, or `*/*` when that list is empty, and raises `read_problem` with
an empty `available`. The
fixture's `missing` problem was recorded for
`["application/json", "text/plain"]`, so `accept=["text/plain"]` replays it
and `accept=["*/*"]` is refused with `available == ()`. Without `accept`,
`state.read(name)` returns the recorded answer.

`negotiate(accept, offers)` applies the same choice to a list of `accepted`
entries and returns the chosen index or `None`. `is_text(media_type)` returns
whether media of a type is UTF-8 text.

Reader failures raise `RecordingError` with a typed `.code`:

| Python `code`    | Meaning                                                                                                                                     |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `not_found`      | The recording, state alias, input vector, read name, file path, or extension media key is absent                                            |
| `integrity`      | A referenced state or media file is missing or disagrees with its declared size or SHA-256                                                  |
| `limit_exceeded` | A manifest, member, or verification closure exceeds its configured byte budget                                                              |
| `invalid_format` | A document or decoded media payload violates the format or UTF-8 / JSON rules                                                               |
| `read_problem`   | `state.read(name)` selected a read that recorded a host problem (in `.problem`, status 404, 406, or 413). `.available` is empty             |
| `not_acceptable` | `state.read(name, accept=...)` matched no entry. `.available` lists a read's `accepted` entry, and is empty for a read problem (status 406) |

## Read in a browser

Serve the fixture directory at `/report/` under the page's origin. Use HTTPS
or localhost so the browser can verify digests with the
[Web Crypto API](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto/digest).

```ts
import { openRecording } from "@marimo-team/marimo-export";

const recording = await openRecording(new URL("/report/", location.href));
const state = await recording.state({ days: 7 });
const total = await state.read("total");
console.log(total.json()); // 42
await recording.verify();
```

Pass a directory URL string, `URL`, or custom `RecordingLoader` to
`openRecording()`. Calling `state()` reads the default state, and
`state(selection)` takes an alias or complete input vector. Pass `{ signal }`
on `openRecording()`, `state()`, `read()`, `file()`, `extension.media()`, or
`verify()` to cancel a read. Pass `{ accept }` on `state.read()` to replay by
media preference, as `accept=` does in Python. `negotiate` and
`isTextMediaType` match Python's `negotiate` and `is_text`.

Reader failures reject with `RecordingError` carrying a typed `.code`:
`"not-found"`, `"integrity"`, `"limit-exceeded"`, `"invalid-format"`,
`"read-problem"` (with `.problem` and an empty `.available`),
`"not-acceptable"` (with `.available` and a 406 `.problem`), `"aborted"`, or
`"unsupported"`.

The reader checks referenced state and media bytes against their recorded
size and SHA-256 digest. `verify()` traverses all states, including media in
application extensions. Rendering a notebook's interactive content can run
code with access to the page.

## Read larger recordings

Opening a recording reads `recording.json`. Selecting a state fetches its
state document, which can include large inline cell outputs. Reading a named
read, notebook file, or extension media fetches the corresponding
content-addressed file on demand. The default byte budgets are 16 MiB for a
manifest, 64 MiB for each state or media file, and 512 MiB across distinct
state and media files during `verify()`. Each budget accepts a nonnegative
safe integer. A zero budget permits zero bytes at that boundary.

To allow a 96 MiB state document, raise the per-member budget on the reader.
The other two budgets keep their defaults.

```python
from marimo_export import RecordingLimits, open_recording

recording = open_recording(
    "protocols/recording/fixtures/report",
    limits=RecordingLimits(member_bytes=96 * 1024**2),
)
```

In the browser, pass `{ limits: { memberBytes: 96 * 1024 ** 2 } }` to
`openRecording()`. Use `manifest_bytes` and `total_bytes` in Python or
`manifestBytes` and `totalBytes` in the browser to adjust the manifest
and verification budgets.

## Application data

`extension(namespace)` and `extensions()` are available on both `Recording`
and `State`. Look up an application's dotted namespace to obtain an
`ExtensionHandle` with its portable JSON `.data` and named media. For example,
`weekly.extension("org.example.report")` holds the report title in `.data`,
and `ext.media("preview")` retrieves the verified `MediaValue` for its SVG
bytes (`await ext.media("preview")` in TypeScript).

The [recording v1 specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md)
defines the directory layout, state selection, extension boundary, and
validation rules.
