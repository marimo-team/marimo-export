---
title: "Browser API"
description: "Open a recording directory or custom loader, select states, read verified media, and cancel requests."
---

# Browser API

Install `@marimo-team/marimo-export` in your JavaScript or browser
application. Serve its recording through HTTPS or localhost to use
[Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto).

```ts
import { openRecording } from "@marimo-team/marimo-export";

const report = await openRecording(new URL("./recording/", document.baseURI));
const state = await report.state("monthly");
const summary = await state.read("summary");
console.log(summary.json());
```

For the [quickstart recording](../guide/getting-started) this prints the
monthly summary.

## `openRecording()` and `Recording`

| Member                                                | Contract                                                                                                                |
| ----------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `openRecording(source, { fetch?, limits?, signal? })` | Reads and validates `recording.json` from a directory URL string, `URL`, or `RecordingLoader`, resolving to `Recording` |
| `recording.defaultState`                              | Default state alias                                                                                                     |
| `recording.inputs`                                    | Map of input names to `"control"` or `"ordinary"`                                                                       |
| `recording.states`                                    | Readonly array of `StateDescriptor` (`{ names, inputs }`)                                                               |
| `recording.provenance`                                | `{ notebookId, source, documentEtag, rules }`. `rules` lists each rules source's `SourceInfo` in session order          |
| `recording.outputs`                                   | `"all"` or readonly array of selected cell IDs                                                                          |
| `recording.catalog`                                   | Readonly array of recorded host catalog `Event` records                                                                 |
| `recording.state(selection?, { signal? })`            | Fetches and validates the default state, an alias string, or a complete input vector object, resolving to `State`       |
| `recording.extension<T>(namespace)`                   | Returns `ExtensionHandle<T>` for a manifest-level dotted namespace, or `undefined`                                      |
| `recording.extensions()`                              | Readonly array of manifest-level extension namespaces                                                                   |
| `recording.verify({ signal? })`                       | Checks every referenced state and media file, including extension media                                                 |
| `valueKey(value)`                                     | Canonical equality key of a portable JSON value, matching how `recording.state(inputs)` compares vectors                |

Pass a `RecordingLoader` (`{ read(path, { maxBytes, expectedBytes?, signal? }): Promise<Uint8Array> }`)
as `source` to read from custom storage such as in-memory archives, Electron
IPC, or Node filesystems instead of HTTP `fetch`.

## `State`, `MediaValue`, and `ExtensionHandle`

| Member                                        | Contract                                                                                                        |
| --------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `state.names`, `state.inputs`                 | State aliases and complete portable JSON input vector                                                           |
| `state.readNames`                             | Readonly array of recorded read names                                                                           |
| `state.readProblemNames`                      | Readonly array of read names that recorded a host problem                                                       |
| `state.filePaths`                             | Readonly array of recorded logical notebook file paths                                                          |
| `state.read(name, { accept?, signal? })`      | Resolves to verified `MediaValue`. [Replays by `accept`](#replay-by-media-preference) when given                |
| `state.readMeta(name)`                        | Returns `ReadInfo` or `undefined`                                                                               |
| `state.readProblem(name)`                     | Returns `ReadProblemInfo` or `undefined`                                                                        |
| `state.file(path, { signal? })`               | Resolves to verified `MediaValue` for a recorded notebook file, or rejects with `RecordingError("not-found")`   |
| `state.fileMeta(path)`                        | Returns `MediaInfo` (`mimetype`, `size`, `width?`, `height?`) or `undefined`                                    |
| `state.extension<T>(namespace)`               | Returns `ExtensionHandle<T>` for a state-level dotted namespace, or `undefined`                                 |
| `state.extensions()`                          | Readonly array of state-level extension namespaces                                                              |
| `state.snapshot()`                            | Returns `NotebookSnapshot` (`{ events, controls, widgets }`)                                                    |
| `media.bytes`, `media.mimetype`, `media.size` | Verified `Uint8Array`, concrete media type, byte length, and optional `width` / `height`                        |
| `media.text()`, `media.json()`                | Decodes verified bytes as UTF-8 text or parsed JSON                                                             |
| `extension.data`, `extension.mediaNames`      | Extension JSON payload and media keys; call `extension.media(name, { signal? })` or `extension.mediaMeta(name)` |

`ReadInfo` has `variable`, `variableId`, `pointer`, optional `transform`,
`accept`, `accepted`, `revision`, and `media`. `ReadProblemInfo` has the same
fields with `problem` in place of `accepted` and `media`. `accepted` is the `accept` entry
that answered: a concrete media type for data, or `*/*` for the notebook's
display form. `transform` is a `SourceInfo` (`{ language, sha256 }`) and is
absent for a read without a transform.

Use `media.mimetype` to choose a decoder. `isTextMediaType(mediaType)`
returns whether media of a type is UTF-8 text, so `media.text()` applies. Rendering HTML, creating a browser
image, displaying notebook output, and mounting a widget belong to the
application. [Verification and trust](../concepts/integrity-and-trust) covers
the authority you grant that content.

## Replay by media preference

```ts
import { negotiate, openRecording } from "@marimo-team/marimo-export";

const recording = await openRecording(new URL("./values-only/", document.baseURI));
const state = await recording.state();
const doubled = await state.read("doubled", { accept: ["image/png", "application/json"] });
console.log(doubled.json()); // 84
console.log(negotiate(["*/*"], ["application/json", "*/*"])); // 1
```

With `accept`, `state.read()` walks the entries in order. A concrete type
matches a read whose `accepted` equals it, and `*/*` or an empty array
matches only a display answer. A read problem matches every entry of its
recorded `accept`, or `*/*` when that list is empty, and rejects with
`"read-problem"`, whose `error.available` is empty. No match rejects with `"not-acceptable"`, whose
`error.available` lists the read's `accepted` entry, or nothing for a read
problem, and whose `error.problem` is a 406 `ReadProblem` a server can return
as is. Without `accept`,
`state.read()` resolves to the recorded answer.

`negotiate(accept, offers): number | undefined` is the same choice as a pure
function. Each offer is an `accepted` entry, or an entry of a read
problem's `accept`. It returns the index of the
first offer equal to the earliest matching entry, or `undefined`. Entries
compare case-insensitively.

## Errors and budgets

Reader failures reject with `RecordingError`, which carries a typed `code`:
`"not-found"`, `"integrity"`, `"limit-exceeded"`, `"invalid-format"`,
`"read-problem"`, `"not-acceptable"`, `"aborted"`, or `"unsupported"`. When
`code` is `"read-problem"`, `error.problem` carries the recorded
`ReadProblem`.

Override the default `manifestBytes`, `memberBytes`, or `totalBytes` in
`limits` when a recording needs a different budget. See the [wire and reader
reference](recording) for defaults and cross-language semantics.

## Package entry points

| Entry point                                           | Purpose                                                                                                        |
| ----------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `@marimo-team/marimo-export`                          | Recording reader (`openRecording`, `negotiate`, `isTextMediaType`, `valueKey`, `RecordingError`, public types) |
| `@marimo-team/marimo-export/portable-json`            | Strict portable JSON parser, converter, limits, and types                                                      |
| `@marimo-team/marimo-export/internal/read-program`    | `buildReadCode()` and `readProgramSource` for browser notebook runtimes                                        |
| `@marimo-team/marimo-export/internal/read-program.py` | Raw UTF-8 Python source of the read program for asset pipelines                                                |
