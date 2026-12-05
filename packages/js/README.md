# @marimo-team/marimo-export

Open a notebook recording in JavaScript or a browser, select an input state, and read named values, files, or extensions. A [marimo](https://marimo.io/) notebook can produce the recording in Python. Serve its directory alongside the application, or supply a custom `RecordingLoader`.

```ts
import { openRecording } from "@marimo-team/marimo-export";

// Relative paths resolve against document.baseURI in browsers; pass an absolute URL elsewhere.
const recording = await openRecording(new URL("./report/", location.href));
const weekly = await recording.state("weekly");
const total = await weekly.read("total");
console.log(total.json());
```

The [report fixture](https://github.com/marimo-team/marimo-export/tree/main/protocols/recording/fixtures/report) prints `42`. Pass a complete input vector such as `{ days: 14 }` to `recording.state()` to resolve a state by its inputs, or call it with no argument for the default state.

Opening fetches `recording.json`. Each state, read, file, or extension media load checks the declared size and SHA-256 digest using the [Web Crypto API](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto/digest), which requires HTTPS or localhost in browsers. Call `await recording.verify()` to check every referenced state and media file, including application extension media.

`state.snapshot()` exposes cell executions, selected outputs and console records, control bindings, and widget snapshots. The application chooses how to display them. [Recording reference](https://marimo-team.github.io/marimo-export/reference/recording)

## Portable JSON

Import strict portable JSON utilities from `@marimo-team/marimo-export/portable-json` (`parsePortableJson`, `parseStrictJson`, `portableJsonObject`, `portableJsonValue`).

## Internal read program

Import `buildReadCode` and `readProgramSource` from `@marimo-team/marimo-export/internal/read-program` to prepare the Python code for a host's `runtime.execute` operation. `buildReadCode(request, { transform, rules })` carries Python transform and rules sources into the read. Bundlers that load raw assets can resolve `@marimo-team/marimo-export/internal/read-program.py` in the published package.
