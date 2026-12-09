---
title: "Use a recording in a browser app"
description: "Open a recording in browser TypeScript, cancel stale state loads with AbortController, and decode JSON, Arrow, Vega-Lite, and PNG reads."
---

# Use a recording in a browser app

How do you open a recording in a web app with zero Python in the browser? Copy
the recording directory (`recording.json`, `states/`, and `media/`) into your
site's public folder, install `@marimo-team/marimo-export`, and call
`openRecording()`.

```bash
pnpm add @marimo-team/marimo-export
```

```ts
import { openRecording } from "@marimo-team/marimo-export";

const recording = await openRecording(new URL("./recording/", document.baseURI));
const monthly = await recording.state("monthly");
const summary = (await monthly.read("summary", { accept: ["application/json"] })).json() as {
  label: string;
};

const heading = document.createElement("h1");
heading.textContent = summary.label;
document.body.append(heading);
```

Resolving `./recording/` against `document.baseURI` works at any subpath. Files
are verified via
[Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto),
which browsers expose only on HTTPS or `localhost`. Enable
[CORS](https://developer.mozilla.org/en-US/docs/Web/HTTP/CORS) if hosting the
recording on another origin.

## Switch states without stale overwrites

Populate controls from `recording.states` and select states by alias
(`"monthly"`) or complete input vector (`{ days: 7 }`). Cancel superseded clicks
with an
[AbortController](https://developer.mozilla.org/en-US/docs/Web/API/AbortController)
passed to both `recording.state()` and `state.read()`:

```ts
import type { Recording } from "@marimo-team/marimo-export";

let active: AbortController | undefined;

async function showState(recording: Recording, alias: string, target: HTMLElement): Promise<void> {
  active?.abort();
  const controller = new AbortController();
  active = controller;
  const { signal } = controller;

  const state = await recording.state(alias, { signal });
  const media = await state.read("summary", { accept: ["application/json"], signal });
  if (signal.aborted) {
    return;
  }
  target.textContent = (media.json() as { label: string }).label;
}
```

Passing `{ accept: ["application/json"] }` verifies the recorded read matches
what your component expects.

## Decode tables, charts, and images

`@marimo-team/marimo-export` returns verified bytes so your app picks its own
decoders:

- **Tables** (`application/vnd.apache.arrow.stream`): decode `media.bytes` with
  [Flechette](https://github.com/uwdata/flechette) or
  [Apache Arrow JS](https://arrow.apache.org/docs/js/).
- **Charts** (`application/json` [Vega-Lite](https://vega.github.io/vega-lite/)
  specs): pass `structuredClone(media.json())` to
  [Vega-Embed](https://vega.github.io/vega-embed/) because `media.json()` is
  frozen.
- **Images** (`image/png` or `image/svg+xml`): wrap `media.bytes` in a `Blob`,
  assign `URL.createObjectURL(blob)` to an `<img>`, and call
  `URL.revokeObjectURL(url)` on switch or unload.

`media.json()` caps integers at JavaScript's safe integer range (`+/- 2^53 - 1`).
For 64-bit integer IDs, call `media.text()` with a lossless JSON parser.

Next: see a full multi-format viewer in [Market dashboard](market-dashboard), or
check every method in [Browser API](../reference/browser-api).
