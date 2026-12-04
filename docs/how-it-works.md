---
title: "How marimo-export works"
description: "Follow one recording of the quickstart notebook through HTTP requests, static files on disk, and the browser reader."
aside: false
---

# How marimo-export works

You computed results in a notebook and want to show them later in a static page,
with no notebook server behind it. This page follows one recording of the
[quickstart](guide/getting-started) notebook.

Every path, HTTP status, revision, byte count, and hash prefix comes from one
run of `marimo-export record` on `report.py` with
[marimo](https://marimo.io/) 0.26.0. In the figures, `B` stands for the
notebook's API path, `/api/marimo/v1/notebooks/nb-nbh8tkby5vbkvbke`.

<FlowMap />

## Choose what to export

<Scrolly>
<ScrollyStep figure="notebook" number="1" caption="`summary` and `report` read `days`. Both rerun when the slider moves.">

### Which inputs change the results?

An export starts by naming the inputs that change a notebook's outputs.
`report.py` has one, a <EntityRef e="days">`days`</EntityRef> slider. The
<EntityRef e="summary">`summary`</EntityRef> dictionary and the Markdown
<EntityRef e="report">`report`</EntityRef> both read `days.value`.

</ScrollyStep>
<ScrollyStep figure="plan" number="2" caption="The plan resolves to two input vectors and keeps two named reads from each state.">

### How does the plan pick states and values?

A [recording plan](reference/recording-plan) lists the input combinations to
capture. Each one is a [state](concepts/states-and-inputs). `weekly: {}` assigns
no input, so it inherits the **baseline**, the slider's starting value of `7`.
`monthly` sets <EntityRef e="days">`days`</EntityRef> to `30`. The row names
become the **aliases** an app selects a state by.

Each [named read](concepts/outputs-and-representations) picks one variable and
the media type to save it in. `summary` asks for `application/json`. `report`
leaves `accept` out and keeps its **display form**, the rendering marimo shows.

</ScrollyStep>
</Scrolly>

## Drive a running notebook over HTTP

<Scrolly>
<ScrollyStep figure="run" number="3" caption="The host accepts the run with `202`. The stream reports it `queued`, `running`, and `completed`.">

### Who runs the Python code?

marimo does. `marimo-export record` starts `marimo edit` on a private copy of
the notebook folder and talks to it over
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md),
an HTTP protocol. That server is the [host](concepts/hosts-and-adapters). A host
in another language, such as R or JavaScript, can serve notebooks too, with a
registered [adapter](concepts/hosts-and-adapters#adapters-and-driver-slots) for
changing inputs and reading variables.

Commands go out as requests, and outcomes come back as records on a
[server-sent event](https://html.spec.whatwg.org/multipage/server-sent-events.html)
stream. Here the client runs all four cells, and the stream follows run
`run-3zhafeftg0n2nb7v` to outcome `succeeded`.

</ScrollyStep>
<ScrollyStep figure="variables" number="4" caption="Each variable record carries a revision: an execution id prefix and an update count.">

### How does a read pin down one exact value?

A variable can recompute during a recording, so the host gives each variable
record a **revision**: the execution that produced it and an update count. After
the first run, <EntityRef e="summary">`summary`</EntityRef> sits at
execution `e282c062`, update `0`. marimo-export binds every read to a revision
and checks that nothing changed before it saves a state.

</ScrollyStep>
</Scrolly>

## Record the `weekly` state

<Scrolly>
<ScrollyStep figure="reads" number="5" caption="The reads return 32 bytes of JSON and 172 bytes of rendered Markdown.">

### How do Python values leave the runtime?

`weekly` sets no inputs, so the recorder resolves the input vector `{"days":7}`
from the slider's starting value and sends no write.

It then takes a
[notebook snapshot](concepts/recordings#what-does-each-file-hold): one stream of
the notebook's current records, 17 after filtering out scratch work. For each
named read, the client posts a small Python program to `B/runtime/execute`. The
program runs beside the notebook's variables and returns bytes: 32 bytes of
`application/json` for <EntityRef e="summary">`summary`</EntityRef> and 172
bytes of `text/markdown` for <EntityRef e="report">`report`</EntityRef>.

</ScrollyStep>
<ScrollyStep figure="recheck" number="5" caption="The second snapshot keeps the same 17 records, and the `weekly` state document is staged.">

### How does the recorder know nothing changed mid-read?

If a variable changed while the reads ran, one state could mix values from two
runs. So the recorder streams the notebook's records again, and filtering out
scratch work leaves the same 17 records.

It then stages the 7,077-byte **state document** for `weekly`, whose SHA-256
digest starts with `3660c7f1c3b0`.

</ScrollyStep>
</Scrolly>

## Move the slider and record `monthly`

<Scrolly>
<ScrollyStep figure="write" number="6" caption="The editor accepts the write of 30 once the request carries the editor page's token.">

### How does marimo-export move the slider to 30?

Host Protocol v1 covers runtimes, runs, and documents. Writing a widget is
host-specific, so the built-in adapter binds a **driver** for it once it
recognizes a marimo host.

The driver posts `30` to marimo's editor endpoint. The first request gets `401`
because the endpoint expects the editor page's server token. The driver fetches
the token with `GET /`, repeats the POST, and gets `200` with
`{"success":true}`.

</ScrollyStep>
<ScrollyStep figure="revisions" number="7" caption="`days` advances to update 1. `summary` and `report` come from new executions.">

### How does the recorder know the notebook caught up?

Moving a control starts a reactive run. The driver queues a scratch run of
`pass` behind it and waits for that run to complete. By then the variable
records carry new revisions.

The same snapshot, read, and recheck cycle captures `monthly`: 34 bytes for
`summary`, 175 bytes for `report`, and a 7,489-byte state document with SHA-256
prefix `20cf08b9d5d3`.

</ScrollyStep>
</Scrolly>

Your `report.py` never changes. The CLI recorded on a private copy with
`restore=False` and reported `restoration: skipped`. Calling `record()` directly
defaults to `restore=True`, which
[restores](reference/recorder#restoring-inputs) every control the recorder
changed.

## Turn Python values into portable bytes

<Scrolly>
<ScrollyStep figure="encoding" number="8" caption="A data read encodes to the media type the plan asks for. A display read keeps marimo's rendering.">

### How does a read choose its bytes?

A notebook variable can be a dataframe, a figure, or a custom class that only
the notebook's environment can inspect, so the
[read program](reference/read-program) runs inside the runtime, beside the
value.

When `accept` lists media types, the program calls
[`represent()`](reference/python/values#represent) and encodes the value as the
first type it supports, which turns
<EntityRef e="summary">`summary`</EntityRef> into 32 bytes of JSON.
[Rules](reference/python/values#rules) convert richer types such as NumPy arrays
and Polars dataframes. With `accept` empty, marimo formats
<EntityRef e="report">`report`</EntityRef> as it formats a cell output and tags
the 172 bytes of rendered HTML as `text/markdown`.

</ScrollyStep>
</Scrolly>

## Verify files before publishing

<Scrolly>
<ScrollyStep figure="staged" number="9" caption="`recording.json` references two state documents, and each references two media files.">

### Why name files by their SHA-256 hash?

Naming each file by the
[SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) digest of its exact
bytes stores identical payloads once and exposes any altered byte. As each state
finishes, the recorder writes its state document and media files into a staging
folder beside the destination.

The **manifest**, `recording.json`, is written last. It maps aliases and input
vectors to state documents by digest and size, and each state document
references its media the same way. Starting from `recording.json`, a reader can
reach and verify every byte in the [recording](concepts/recordings).

</ScrollyStep>
<ScrollyStep figure="installed" number="9" caption="Every file verifies, and seven files are installed at `dist/report`.">

### What if a capture fails halfway through?

Any existing recording at `dist/report` stays intact. Before publishing, the
recorder opens the staged folder, validates the 981-byte manifest, and
[verifies](concepts/integrity-and-trust) each state document and its media
against their recorded sizes and digests. It follows manifest order, which lists
`monthly` first.

Only after every check passes does it install the files and shut down the host.

</ScrollyStep>
</Scrolly>

## Open the recording in a browser

<Scrolly>
<ScrollyStep figure="open" number="10" caption="Opening fetches the 981-byte manifest. Selecting `monthly` fetches one state document.">

### What loads when the page opens?

Only `recording.json`. With the directory on any static server,
`openRecording()` in
[`@marimo-team/marimo-export`](reference/browser-api) fetches and validates the
manifest and downloads nothing else.

`recording.state("monthly")` looks up the alias, fetches that one state
document, and verifies its byte length and SHA-256 digest with
[Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto), the
browser cryptography API (available on HTTPS and `localhost`).

</ScrollyStep>
<ScrollyStep figure="read" number="10" caption="Each read fetches one verified media file. Decoding stays in the browser.">

### How does the page get each value?

`monthly.read("summary")` fetches one media file and verifies it before
decoding. It returns a
[`MediaValue`](reference/browser-api#state-mediavalue-and-extensionhandle).
`json()` parses the 34 bytes into `{"days":30,"label":"Last 30 days"}`, and
`text()` decodes <EntityRef e="report">`report`</EntityRef> into its rendered
HTML.

Your app controls rendering. Python scripts open the same files with
`marimo-export`.

</ScrollyStep>
</Scrolly>

## Try the recorded app

The app below reads the quickstart recording built with these docs, with no
Python process running. Each button loads one state by alias and reads `summary`
and `report` from static files.

<StaticApp example="quickstart" />

Next: define your own states and outputs in
[Choose states and cell outputs](guide/choose-states).
