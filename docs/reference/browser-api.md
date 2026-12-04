---
title: "Browser API"
description: "Contracts for @marimo-team/marimo-export: openRecording, Recording, State, MediaValue, RecordingLoader, negotiate, and RecordingError."
---

# Browser API

Open a recording in JavaScript or a browser, select states by alias or input vector, decode verified media, and cancel stale requests. Serving recordings in a browser requires HTTPS or `localhost` so [Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto) (`crypto.subtle`) can verify SHA-256 digests.

```ts
import { openRecording } from "@marimo-team/marimo-export";

const report = await openRecording(new URL("./recording/", document.baseURI));
const state = await report.state("monthly");
const summary = await state.read("summary");
console.log(summary.json());
// { days: 30, label: "Last 30 days" }
```

## `openRecording()` and `Recording`

```ts
function openRecording(
  source: string | URL | RecordingLoader,
  options?: {
    readonly fetch?: typeof globalThis.fetch;
    readonly limits?: RecordingLimits;
    readonly signal?: AbortSignal;
  },
): Promise<Recording>;
```

Fetches and validates `recording.json` from a directory URL string, `URL`, or custom `RecordingLoader` (`{ read(path, { maxBytes, expectedBytes?, signal? }): Promise<Uint8Array> }`).

| Member                                     | Contract                                                                                                                          |
| ------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------- |
| `recording.defaultState`                   | Default state alias (`string`)                                                                                                    |
| `recording.inputs`                         | Map of input names to `"control"` or `"ordinary"`                                                                                 |
| `recording.states`                         | `ReadonlyArray<StateDescriptor>` (`{ names, inputs }`) in manifest order                                                          |
| `recording.provenance`                     | `{ notebookId, source, documentEtag, rules }` where `rules` is `ReadonlyArray<SourceInfo>` in session order                       |
| `recording.outputs`                        | `"all"` or `ReadonlyArray<string>` of selected cell IDs                                                                           |
| `recording.catalog`                        | `ReadonlyArray<Event>` of recorded host catalog events                                                                            |
| `recording.state(selection?, { signal? })` | Fetches and verifies the default state (omitted), an alias string, or a complete portable JSON input vector, resolving to `State` |
| `recording.extension<T>(namespace)`        | Returns `ExtensionHandle<T>` for a manifest-level dotted namespace, or `undefined`                                                |
| `recording.extensions()`                   | `ReadonlyArray<string>` of manifest-level extension namespaces                                                                    |
| `recording.verify({ signal? })`            | Checks every referenced state document and media file, including extension media                                                  |
| `valueKey(value)`                          | Canonical equality key of a portable JSON value, matching how `recording.state(inputs)` compares input vectors                    |

Pass a custom `RecordingLoader` to read recordings from non-HTTP storage such as Electron IPC, in-memory archives, or local Node filesystems.

## `State`, `MediaValue`, and `ExtensionHandle`

| Member                                                                       | Contract                                                                                                                                                                                                                                                                                                                             |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `state.names`, `state.inputs`                                                | `ReadonlyArray<string>` of aliases and complete portable JSON input vector                                                                                                                                                                                                                                                           |
| `state.readNames`                                                            | `ReadonlyArray<string>` of successful named reads                                                                                                                                                                                                                                                                                    |
| `state.readProblemNames`                                                     | `ReadonlyArray<string>` of named reads that recorded a host problem                                                                                                                                                                                                                                                                  |
| `state.filePaths`                                                            | `ReadonlyArray<string>` of recorded logical notebook file paths                                                                                                                                                                                                                                                                      |
| `state.read(name, { accept?, signal? })`                                     | Resolves to verified `MediaValue`. [Replays by `accept`](#replay-by-media-preference) when provided                                                                                                                                                                                                                                  |
| `state.readMeta(name)`                                                       | Returns `ReadInfo` or `undefined`                                                                                                                                                                                                                                                                                                    |
| `state.readProblem(name)`                                                    | Returns `ReadProblemInfo` or `undefined`                                                                                                                                                                                                                                                                                             |
| `state.file(path, { signal? })`                                              | Resolves to verified `MediaValue` for a recorded notebook file, or rejects with `RecordingError("not-found")`                                                                                                                                                                                                                        |
| `state.fileMeta(path)`                                                       | Returns `MediaInfo` (`{ mimetype, size, width?, height? }`) or `undefined`                                                                                                                                                                                                                                                           |
| `state.extension<T>(namespace)`                                              | Returns `ExtensionHandle<T>` for a state-level dotted namespace, or `undefined`                                                                                                                                                                                                                                                      |
| `state.extensions()`                                                         | `ReadonlyArray<string>` of state-level extension namespaces                                                                                                                                                                                                                                                                          |
| `state.snapshot()`                                                           | Returns `NotebookSnapshot` (`{ events, controls, widgets }`)                                                                                                                                                                                                                                                                         |
| `media.bytes`, `media.mimetype`, `media.size`, `media.width`, `media.height` | Verified `Uint8Array`, concrete media type, byte length, and optional CSS pixel `width` and `height`                                                                                                                                                                                                                                 |
| `media.text()`, `media.json()`                                               | Decodes verified bytes as UTF-8 text or [portable JSON](portable-json). `media.json()` returns a frozen value and rejects integers outside the safe integer range. Pass `structuredClone(media.json())` to a library that edits its input, such as Vega-Embed. Use `media.text()` with a lossless JSON parser for 64-bit integer IDs |
| `extension.namespace`, `extension.data`, `extension.mediaNames`              | Dotted namespace string, frozen JSON payload `T`, and media key array. Call `extension.media(name, { signal? })` or `extension.mediaMeta(name)`                                                                                                                                                                                      |

`ReadInfo` carries `variable`, `variableId`, `pointer`, optional `transform` (`SourceInfo`: `{ language, sha256 }`), `accept`, `accepted` (a concrete media type or `*/*` for display form), `revision` (`{ executionId, update }`), and `media`. `ReadProblemInfo` carries the same metadata with `problem` (`{ type, title, status, detail? }`) in place of `accepted` and `media`.

Use `media.mimetype` and `isTextMediaType(mediaType)` to choose between `media.text()` and binary decoders. Rendering HTML, SVG, or widgets belongs to the application. See [Verification and trust](../concepts/integrity-and-trust).

## Replay by media preference

```ts
function negotiate(accept: Iterable<string>, offers: ReadonlyArray<string>): number | undefined;
```

```ts
import { negotiate, openRecording } from "@marimo-team/marimo-export";

const recording = await openRecording(new URL("./values-only/", document.baseURI));
const state = await recording.state();
const doubled = await state.read("doubled", { accept: ["image/png", "application/json"] });
console.log(doubled.json()); // 84
console.log(negotiate(["*/*"], ["application/json", "*/*"])); // 1
```

With `accept`, `state.read(name, { accept })` answers only when an entry matches the recorded read, and rejects with `RecordingError("not-acceptable")` when none does. A recorded read problem rejects with `"read-problem"`, with or without `accept`. [Recording format](recording#replay-by-media-preference) lists the matching rules both readers share.

`negotiate(accept, offers)` applies the same match as a pure function and returns the index of the first matching offer or `undefined`.

## Errors and budgets

Reader failures reject with `RecordingError`, which carries `.code`, optional `.problem`, and optional `.available`:

| `RecordingError.code` | Cause                                                                                                                   |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `"not-found"`         | Manifest, state alias, input vector, read name, file path, or extension media key is absent                             |
| `"integrity"`         | State document or media file is missing or disagrees with its declared byte length, SHA-256 digest, or control values   |
| `"limit-exceeded"`    | Manifest, member file, or verification closure exceeds configured `limits`                                              |
| `"invalid-format"`    | Manifest, state document, selection object, or decoded media violates Recording v1, UTF-8, or portable JSON rules       |
| `"read-problem"`      | `state.read()` selected a recorded host problem (`.problem` has status 404, 406, or 413, `.available` is `[]`)          |
| `"not-acceptable"`    | `state.read(name, { accept })` matched no entry (`.available` lists offered entries, `.problem` is a 406 `ReadProblem`) |
| `"aborted"`           | The caller's `AbortSignal` aborted the fetch or hash check                                                              |
| `"unsupported"`       | `crypto.subtle` (Web Crypto SHA-256) is unavailable in the runtime context                                              |

Override byte budgets via `openRecording(source, { limits: { manifestBytes, memberBytes, totalBytes } })`. See [Recording format](recording#read-larger-recordings) for default budgets.

## Package entry points

| Entry point                                           | Purpose                                                                                                                   |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `@marimo-team/marimo-export`                          | Recording reader (`openRecording`, `negotiate`, `isTextMediaType`, `valueKey`, `RecordingError`, public TypeScript types) |
| `@marimo-team/marimo-export/portable-json`            | Strict portable JSON parser, converter, limits, and types                                                                 |
| `@marimo-team/marimo-export/internal/read-program`    | `buildReadCode()` and `readProgramSource` for browser notebook runtimes                                                   |
| `@marimo-team/marimo-export/internal/read-program.py` | Raw UTF-8 Python source of the read program for asset pipelines                                                           |
