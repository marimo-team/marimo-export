---
title: "Recording format"
description: "Recording v1 directory layout, byte budgets, replay rules, extensions, and cross-language reader contracts."
---

# Recording format

Recording v1 is a static, content-addressed directory format readable identically in Python and JavaScript after the host exits.

Open the [report fixture](https://github.com/marimo-team/marimo-export/tree/main/protocols/recording/fixtures/report) in either language:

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

- Read in Python: [Python API](python-api#open-recording)
- Read in a browser: [Browser API](browser-api)
- Wire schema and fixtures: [Recording v1 specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md)

## Directory layout

| Path                   | Contents                                                                                                                                                                                                                                   |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `recording.json`       | Manifest with format version `1`, provenance (including session `rules` identities), catalog snapshot, `outputs` selection, `inputs` map (`"control"` or `"ordinary"`), `states` entries, `default` alias, and manifest-level `extensions` |
| `states/<sha256>.json` | State document containing the notebook snapshot (events, control bindings, optional widget snapshot), named reads, optional read problems, referenced notebook files, and state-level `extensions`                                         |
| `media/<sha256>`       | Exact bytes of any named read, notebook file, or extension media, addressed by lowercase 64-hex [SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) digest                                                                         |

Manifests and state documents are UTF-8 JSON objects in [portable JSON](portable-json). Readers reject duplicate keys, unknown fields in protocol records, missing files, size mismatches, and SHA-256 mismatches.

`outputs` in `recording.json` holds the plan's [cell selection](recording-plan#cell-selection): `"all"`, or the array of cell IDs whose cell output and console each state retains. Structural notebook records stay for every cell under either selection.

## Byte budgets

Readers enforce nonnegative safe-integer byte limits on every file load and verification pass:

| Budget                                | Python field (`RecordingLimits`) | JavaScript field (`limits`) | Default                 |
| ------------------------------------- | -------------------------------- | --------------------------- | ----------------------- |
| Manifest (`recording.json`)           | `manifest_bytes`                 | `manifestBytes`             | `16,777,216` (16 MiB)   |
| Single state document or media file   | `member_bytes`                   | `memberBytes`               | `67,108,864` (64 MiB)   |
| Combined distinct files in `verify()` | `total_bytes`                    | `totalBytes`                | `536,870,912` (512 MiB) |

A budget of `0` permits zero bytes at that boundary.

### Read larger recordings

Opening a recording reads only `recording.json`. Selecting a state fetches its state document, and reading a named read, file, or extension media fetches only that `media/<sha256>` file. Raise `member_bytes` (or `memberBytes`) to open recordings with larger state documents or media files while keeping the other defaults:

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

Both readers implement identical media-preference replay when `accept` is passed to `state.read()`:

- A successful read offers its recorded `accepted` entry (a concrete media type for data, or `*/*` for display form). A concrete request never matches a display answer, and `*/*` never matches a concrete data answer.
- A recorded read problem (status 404, 406, or 413) offers every entry of its recorded `accept` list (or `*/*` when empty) and raises `read_problem` (`"read-problem"` in JS) with empty `available`.
- When no entry matches, `state.read()` raises `not_acceptable` (`"not-acceptable"` in JS) with `available` listing `(accepted,)` for a successful read or empty for a read problem, plus a 406 `ReadProblem`.
- Without `accept`, `state.read()` returns the recorded answer directly.

See [Replay by media preference](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md#replay-by-media-preference) in the recording v1 specification for full test vectors.

## Application extensions

Manifests and states store application-owned data under dotted namespaces of at least two labels (such as `org.example.report`). Each extension holds portable JSON `data` and a map of named `media` references stored in `media/<sha256>`.

Inspect extensions through `extension(namespace)` and `extensions()` on both `Recording` and `State` to get an `ExtensionHandle` exposing `namespace`, `data`, `media_names` (`mediaNames`), `media(name)`, and `media_meta(name)` (`mediaMeta(name)`). `verify()` always checks all manifest and state extension media regardless of whether the reader recognizes the namespace.

Full wire rules, JSON schemas, and cross-language validity cases live in the [Recording v1 specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md).
