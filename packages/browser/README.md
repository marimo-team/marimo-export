# @marimo-team/marimo-export

Open a notebook recording in a browser, select an input state, and read the bytes of a named value. A [marimo](https://marimo.io/) notebook can produce the recording in Python. Serve its directory alongside the application.

```ts
import { openRecording } from "@marimo-team/marimo-export";

const recording = await openRecording("./report/");
const weekly = await recording.state("weekly");
const total = await recording.media(weekly.reads.total!.media);
console.log(JSON.parse(new TextDecoder().decode(total)));
```

The [report fixture](https://github.com/marimo-team/marimo-export/tree/main/protocols/recording/fixtures/report) prints `42`. Pass a complete input vector such as `{ days: 14 }` to `recording.state()` to resolve a state by its inputs, or call it with no argument for the default state.

Opening fetches `recording.json`. Each state or media read checks the declared size and SHA-256 digest using the browser's [Web Crypto API](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto/digest), which requires HTTPS or localhost. Call `await recording.verify()` to check every referenced state and media file, including application extension media.

The notebook snapshot keeps cell executions and the selected outputs and console records. The application chooses how to display them. [Recording reference](https://marimo-team.github.io/marimo-export/reference/recording)

## Read a value in browser Python

Import `buildReadCode` from `@marimo-team/marimo-export/read-program` to prepare the Python code for a host's `runtime.execute` operation. For example, this request reads the `total` key of the variable `summary` as JSON:

```ts
import { buildReadCode } from "@marimo-team/marimo-export/read-program";

const code = buildReadCode({
  nonce: crypto.randomUUID(),
  name: "summary",
  tokens: ["total"],
  accept: ["application/json"],
  size: null,
  limit: 65536,
  start: 0,
  slice: 65536,
});
```

The returned code displays an `application/json` envelope for an explicit media read. Match its `read` field to the request nonce. A `bytes` envelope carries a base64 slice, its start offset, and the size and SHA-256 of the complete representation. An `error` envelope carries a code and message. The subpath exports the `ReadProgramEnvelope` TypeScript type. An accepted `*/*` displays the Python value using the runtime's native renderer.

The same subpath exports `readProgramSource`, the standalone Python source defining `read_value(namespace, request)`. Bundlers that load raw assets can resolve `@marimo-team/marimo-export/read-program.py` in the published package.
