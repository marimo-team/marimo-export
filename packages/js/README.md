# @marimo-team/marimo-export

Open a [marimo](https://marimo.io/) notebook recording in JavaScript or a browser, select a state by alias or complete input vector, and read verified named reads, files, or extensions with zero runtime dependencies.

```bash
pnpm add @marimo-team/marimo-export
```

```ts
import { openRecording } from "@marimo-team/marimo-export";

// Relative paths resolve against document.baseURI in browsers. Pass an absolute URL elsewhere.
const recording = await openRecording(new URL("./report/", location.href));
const weekly = await recording.state("weekly");
const total = await weekly.read("total");
console.log(total.json()); // 42
```

With the [report fixture](https://github.com/marimo-team/marimo-export/tree/main/protocols/recording/fixtures/report), this prints `42`. Pass a complete input vector such as `{ days: 14 }` to `recording.state()` to look up a state by inputs, or omit the argument for the default state. Supply a custom `RecordingLoader` to read from non-HTTP storage.

Opening fetches `recording.json`. Each state document, named read, file, or extension media checks its declared byte length and SHA-256 digest via [Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto) (requires HTTPS or `localhost` in browsers). Call `await recording.verify()` to check every referenced state and media file, including extension media. `state.snapshot()` exposes cell executions, selected cell outputs and console records, control bindings, and widget snapshots.

## Subpath exports

- `@marimo-team/marimo-export/portable-json`: Strict portable JSON utilities (`parsePortableJson`, `parseStrictJson`, `portableJsonObject`, `portableJsonValue`, `MAX_JSON_DEPTH`, `MAX_JSON_VALUES`).
- `@marimo-team/marimo-export/internal/read-program`: `buildReadCode(request, { transform, rules })` and `readProgramSource` for browser or Pyodide hosts running `runtime.execute`. Raw Python source is also exported at `@marimo-team/marimo-export/internal/read-program.py`.

Read the [Browser API](https://marimo-team.github.io/marimo-export/reference/browser-api) and [Recording format](https://marimo-team.github.io/marimo-export/reference/recording).
