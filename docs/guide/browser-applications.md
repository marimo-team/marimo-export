---
title: "Use a recording in a browser app"
description: "Open a recording in TypeScript, switch states safely with AbortController, and decode JSON, Arrow, Vega-Lite, and PNG reads."
---

# Use a recording in a browser app

Open a static recording directly from browser TypeScript, verify every byte on
demand, and decode named reads without running Python.

Copy the `dist/report` directory from [Get started](getting-started) into your
site's public folder as `recording/` (keeping `recording.json`, `states/`, and
`media/` together), then install the browser reader:

```bash
pnpm add @marimo-team/marimo-export
```

Open `./recording/` relative to the page, select the `"monthly"` alias, and
display the `"summary"` read:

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

The page appends an `<h1>` containing `"Last 30 days"`. The reader verifies
each state document and media file with SHA-256 through
[Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto),
the browser cryptography API, so serve the page over HTTPS or localhost. When
the recording is hosted on another origin, enable
[CORS](https://developer.mozilla.org/en-US/docs/Web/HTTP/CORS) headers for the
page's origin.

## Switch states and cancel stale requests

Populate UI controls from `recording.states` and select a state by alias
(`"monthly"`) or by complete input vector (`{ days: 7 }`). When a reader clicks
rapidly between states, abort the superseded request with an
[AbortController](https://developer.mozilla.org/en-US/docs/Web/API/AbortController)
and pass its `signal` to both `recording.state()` and `state.read()`:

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
  const summary = media.json() as { label: string };
  target.textContent = summary.label;
}
```

Passing `{ accept: ["application/json"] }` verifies that the recorded read
matches the media type your renderer expects.

## Decode tables, charts, and images

`@marimo-team/marimo-export` delivers verified bytes and leaves presentation to
your application:

- **Tables** (`application/vnd.apache.arrow.stream`): decode `media.bytes` with
  [Flechette](https://github.com/uwdata/flechette) or
  [Apache Arrow JS](https://arrow.apache.org/docs/js/).
- **Charts** (`application/json` for [Vega-Lite](https://vega.github.io/vega-lite/)
  specifications): pass `media.json()` to
  [Vega-Embed](https://vega.github.io/vega-embed/).
- **Images** (`image/png` or `image/svg+xml`): build a `Blob` from
  `media.bytes`, attach `URL.createObjectURL(blob)` to an `<img>`, and call
  `URL.revokeObjectURL(url)` when switching states or unloading the page.

`media.json()` validates portable JSON, which limits integers to JavaScript's
safe integer range (`+/- 2^53 - 1`). For payloads containing 64-bit integer
IDs, call `media.text()` and parse it with a lossless JSON parser.

Explore a complete multi-format app in [Market dashboard](market-dashboard),
prepare production hosting in [CI snapshots and deployment](deploy), or look up
every method in the [Browser API](../reference/browser-api).
