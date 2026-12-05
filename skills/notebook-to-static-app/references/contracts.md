# Read a notebook recording

`openRecording(directory)` opens the manifest. `state(alias)` reads a state
document, and `media(ref)` fetches bytes and verifies their recorded length
and SHA-256 digest. Use the [recording format](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md)
to inspect cell output, console and control records.

For the `days` read in the [report plan](workflow.md), the monthly state
yields the JSON number `30`:

```ts
import { openRecording } from "@marimo-team/marimo-export/recording";

const base = new URL("./recording/", document.baseURI);
const recording = await openRecording(base);
const monthly = await recording.state("monthly");
const days = monthly.reads.days;
if (!days || days.media.mimetype !== "application/json") {
  throw new Error("The monthly report needs its JSON days value.");
}
const bytes = await recording.media(days.media);
console.log(JSON.parse(new TextDecoder().decode(bytes)));
```

Pass a complete input vector such as `{ days: 7 }` to `state()` to select
by inputs. `recording.manifest.states` supplies the input vectors and
their aliases. Compute all the media for a newly selected state before
replacing related values on screen. Pass an `AbortSignal` to state and
media reads when a later choice supersedes an in-flight request.

A recorded chart requested as `image/png` can be shown with a browser
`Blob` and an image element. An interactive plot can use an application
library that understands its recorded data. For example, a browser app
can decode an Arrow stream with [Apache Arrow](https://arrow.apache.org/docs/js/)
or render a Vega-Lite specification with [Vega-Embed](https://vega.github.io/vega-embed/).
Install the library in the browser project when its display uses it.

Application code controls how notebook HTML and widget code execute on the
page. Keep untrusted content as text or use a sandboxed frame. Publish the
recording with the app under its configured base path.
