---
title: "Read a recording in a browser"
description: "Serve a recording, select a state, and display a named JSON read in a page."
---

# Read a recording in a browser

The [quickstart](getting-started) produces `dist/report` with a named JSON
read called `summary`. Copy this directory into a site's public files as
`recording/`, preserving `recording.json`, `states/`, and `media/`.
Install the browser reader:

```bash
pnpm add @marimo-team/marimo-export
```

In a browser module served by your application, open the directory relative
to the page.

```ts
import { openRecording } from "@marimo-team/marimo-export";

const recording = await openRecording(new URL("./recording/", document.baseURI));
const monthly = await recording.state("monthly");
const bytes = await recording.media(monthly.reads.summary.media);
const summary = JSON.parse(new TextDecoder().decode(bytes));
const heading = document.createElement("h1");
heading.textContent = summary.label;
document.body.append(heading);
```

The heading reads “Last 30 days”. The reader fetches and validates each
state document and media file as requested. SHA-256 verification uses
[Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto),
so serve the application over HTTPS or localhost. The page's origin must be
permitted to fetch the recording if the files are hosted elsewhere.

## Change state

Populate a control from `recording.manifest.states`. To resolve a complete
input vector, call `await recording.state({days: 7})`. The reader fetches the matching state document.

When a second selection arrives before the first finishes, abort the first
request with an [AbortController](https://developer.mozilla.org/en-US/docs/Web/API/AbortController).
Pass its `signal` to both `state()` and `media()` and check it before
updating the page. Your application owns presentation, decoder choice,
and cleanup.

[Try the market dashboard](market-dashboard) for an interactive application
that uses a table and chart from the same selected state.
