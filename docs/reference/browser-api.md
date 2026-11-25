---
title: "Browser API"
description: "Open a recording directory, resolve state aliases and inputs, read verified bytes and cancel a fetch."
---

# Browser API

Install `@marimo-team/marimo-export` in your browser application. Serve its
recording through HTTPS or localhost to use
[Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto).

```ts
import { openRecording } from "@marimo-team/marimo-export";

const report = await openRecording(new URL("./recording/", document.baseURI));
const state = await report.state("monthly");
const read = state.reads.summary;
const bytes = await report.media(read.media);
console.log(JSON.parse(new TextDecoder().decode(bytes)));
```

For the [quickstart recording](../guide/getting-started) this prints the
monthly summary. The reader is also exported at
`@marimo-team/marimo-export/recording`.

| Call                                              | Result                                                                                                                                |
| ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `openRecording(base, {fetch?, signal?, limits?})` | Reads and validates `recording.json` relative to the recording directory URL and resolves to a `Recording`                            |
| `recording.manifest`                              | Manifest with provenance, input kinds, aliases, cell selection, and extension records                                                 |
| `recording.state(selection?, {signal?})`          | Fetches the default state, an alias, or the state matching a complete input vector. An absent selection key rejects with `RangeError` |
| `recording.media(ref, {signal?})`                 | Resolves to a `Uint8Array` after checking the declared size and digest                                                                |
| `recording.verify({signal?})`                     | Checks every referenced state and media file, including extension media                                                               |

Use the actual `mimetype` to choose a decoder. Decoding JSON, creating a
browser image, displaying notebook output, and mounting a widget belong to
the application. [Rendering and trust](../concepts/integrity-and-trust)
covers the authority you grant that content.

Override the default `manifestBytes`, `memberBytes`, or `totalBytes` in
`limits` when a recording needs a different budget. See the [wire and reader
reference](recording) for defaults and cross-language semantics.
