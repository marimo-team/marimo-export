---
title: "Recording format"
description: "Recording v1 directory layout, byte budgets, replay rules, extensions, and cross-language reader contracts."
---

# Recording format

Contract for Recording v1: the static, hash-addressed directory layout read
identically in Python and JavaScript.

Open the
[report fixture](https://github.com/marimo-team/marimo-export/tree/main/protocols/recording/fixtures/report)
in either language:

```python
from marimo_export import open_recording

recording = open_recording("protocols/recording/fixtures/report")
print(recording.state("weekly").read("total").json())  # 42
```

```ts
import { openRecording } from "@marimo-team/marimo-export";

const recording = await openRecording(new URL("/report/", location.href));
console.log((await (await recording.state("weekly")).read("total")).json()); // 42
```

- Python reader: [Python API](python-api#open-recording)
- Browser reader: [Browser API](browser-api)
- Wire schemas and fixtures:
  [Recording v1 specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md)

## Directory layout

| Path                   | Contents                                                                                                                                                                                                                      |
| ---------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `recording.json`       | Manifest: format version `1`, provenance (including session `rules` digests), catalog snapshot, `outputs` selection, `inputs` map (`"control"` or `"ordinary"`), `states` entries, `default` alias, manifest-level extensions |
| `states/<sha256>.json` | State document: notebook snapshot (events, control bindings, optional widget snapshot), named reads, optional read problems, referenced notebook files, state-level extensions                                                |
| `media/<sha256>`       | Exact bytes of any named read, notebook file, or extension media, named by lowercase 64-hex [SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) digest                                                                |

Manifests and state documents are UTF-8 JSON objects in
[portable JSON](portable-json). Readers reject duplicate keys, unknown protocol
fields, missing files, size mismatches, and SHA-256 mismatches.

`outputs` in `recording.json` holds the plan's
[cell selection](recording-plan#cell-selection): `"all"` or the list of cell IDs
whose output and console each state keeps. Structural records remain for all
cells.

## Byte budgets

Readers enforce nonnegative safe-integer byte limits on every load and
verification pass:

| Budget                                | Python field (`RecordingLimits`) | JavaScript field (`limits`) | Default                 |
| ------------------------------------- | -------------------------------- | --------------------------- | ----------------------- |
| Manifest (`recording.json`)           | `manifest_bytes`                 | `manifestBytes`             | `16,777,216` (16 MiB)   |
| Single state document or media file   | `member_bytes`                   | `memberBytes`               | `67,108,864` (64 MiB)   |
| Combined distinct files in `verify()` | `total_bytes`                    | `totalBytes`                | `536,870,912` (512 MiB) |

A budget of `0` allows zero bytes at that boundary.

### Read larger recordings

Opening a recording reads only `recording.json`, selecting a state fetches one
state document, and each read or file call fetches one `media/<sha256>` file.
Raise `member_bytes` (or `memberBytes`) to read larger files while keeping the
other defaults:

```python
from marimo_export import RecordingLimits, open_recording

recording = open_recording(
    "protocols/recording/fixtures/report",
    limits=RecordingLimits(member_bytes=96 * 1024**2),
)
```

```ts
import { openRecording } from "@marimo-team/marimo-export";

const recording = await openRecording(new URL("/report/", location.href), {
  limits: { memberBytes: 96 * 1024 ** 2 },
});
```

## Replay by media preference

When `accept` is passed to `state.read()`, both readers apply the same matching
rules:

- A successful read offers its recorded `accepted` entry (a concrete media type
  or `*/*` for display form). Concrete requests never match `*/*`, and `*/*`
  never matches concrete data.
- A recorded read problem (status 404, 406, or 413) offers every entry of its
  recorded `accept` list (or `*/*` when empty) and raises `read_problem`
  (`"read-problem"` in JS) with empty `available`.
- When nothing matches, `state.read()` raises `not_acceptable`
  (`"not-acceptable"` in JS) with `available` holding `(accepted,)` for a
  successful read or empty for a read problem, plus a 406 `ReadProblem`.
- Without `accept`, `state.read()` returns the recorded answer directly.

See
[Replay by media preference](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md#replay-by-media-preference)
for full test vectors.

## Application extensions

Manifests and states store application-owned data under dotted namespaces of at
least two labels (such as `org.example.report`). Each extension holds portable
JSON `data` and named `media` references stored in `media/<sha256>`.

Access extensions via `extension(namespace)` and `extensions()` on `Recording`
and `State` to get an `ExtensionHandle` exposing `namespace`, `data`,
`media_names` (`mediaNames`), `media(name)`, and `media_meta(name)`
(`mediaMeta(name)`). `verify()` checks all manifest and state extension media
even if the reader ignores the namespace.

Full JSON schemas and cross-language validity cases live in the
[Recording v1 specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md).
