---
title: Build and capture
description: Choose the producer that owns the notebook, prepare missing states, and write one notebook export whose bytes were verified before commit.
---

# Build and capture

Use `build` when a saved notebook file is the source of truth. Use `capture`
when a running marimo session already owns the environment or current baseline.

| Starting point       | Command                 | Producer ownership after the command                     |
| -------------------- | ----------------------- | -------------------------------------------------------- |
| Saved notebook       | `marimo-export build`   | The managed server, session, and process tree are closed |
| Running edit session | `marimo-export capture` | The borrowed server and session remain active            |

Both commands use the same `ExportSpec`, export repository, state preparation,
verification, and notebook export format.

## Build from a saved notebook

Build the deterministic quickstart from the repository root:

```bash
mkdir -p dist
uv run marimo-export build examples/quickstart/report.py \
  --spec examples/quickstart/report.export.yaml \
  --output dist/quickstart
```

`build` validates the destination before notebook execution. It plans the
relation, prepares missing states, stages the notebook export, verifies
`index.json` and every declared asset, then commits the directory.

::: warning Replacement owns the complete destination
`--replace` installs the staged export as the complete destination directory.
It removes files that exist only in the old directory, including permitted root
sidecars. Move application-owned files outside the export directory before
replacement.
:::

Add `--replace` when the destination already exists:

```bash
uv run marimo-export build examples/quickstart/report.py \
  --spec examples/quickstart/report.export.yaml \
  --output dist/quickstart \
  --replace \
  --jsonl
```

JSON Lines output contains ordered `progress` records followed by one `result`
or `error` record. Use `--json` when automation needs one terminal object and no
progress stream.

### Grant access to the notebook directory

A file build requires a regular notebook file in a real writable parent
directory. It creates a temporary copy beside that file while marimo-export
checks that the authored source stays stable. Cleanup removes the copy and
closes the owned server, session, and process tree. The authored notebook
remains byte-for-byte unchanged.

The producer starts the working copy through marimo's local
[host protocol](https://github.com/marimo-team/marimo/blob/cfc323fa2/protocols/host/spec.md),
which lets it run the notebook and stop its runtime. The initial notebook
run and the selected state runs use the current producer environment. They can read files, import packages, access credentials, and make
network requests available to that process. Review notebook code with the same
care as any Python program before building it.

Each state run finishes every available authored cell after producing the
selected output dependencies. An unrelated enabled cell failure fails the
complete producer operation.

The destination parent must already exist and be writable. Staging occurs
beside the destination so the final directory can be installed atomically on a
supporting filesystem. `--replace` checks that an existing destination has not
changed since preflight before it commits the replacement.

## Inspect reuse before preparation

Run `plan` against the same repository used by `build`:

```bash
uv run marimo-export plan examples/quickstart/report.py \
  --spec examples/quickstart/report.export.yaml \
  --json
```

The repository looks up one exact requested relation through three hashes:

```text
producer identity + output-plan identity + ExportSpec identity
```

The producer identity covers the notebook source and document, the installed
marimo-export implementation, Python and platform facts, and the distributions
and local modules that the notebook imports. [What the producer environment
covers](../concepts/preparation-and-reuse#what-the-producer-environment-covers)
defines that scope. The output-plan
identity covers the output declarations. The ExportSpec identity covers the
complete requested relation.

This combined value is the repository identity used for exact lookup.
`ExportPlan.identity` carries that value. A committed notebook export has a
separate export identity, which is the SHA-256 digest of its canonical
`index.json`.

When the repository contains that exact verified generation, `plan`, `prepare`,
and `build` reuse it before a notebook process starts. marimo-export still
rechecks the file producer identity and verifies the selected repository
artifact.

Exact reuse also means the notebook performs no data refresh and imports no
exporter module. A different output destination does not change the repository
identity. Declare a custom exporter module that the notebook never imports in
the notebook's `[tool.marimo-export] imports` metadata. When freshness depends
on mutable files or services, include a version or digest in notebook source, an
exported input, or the affected cell's marimo computation-cache key.
A separate export repository forces notebook startup, but a matching marimo
computation-cache key can still restore a prior cell result.

When the exact generation is absent, planning compares state fingerprints under
the same producer and output plan. It reuses matching prepared states and runs
the missing states. Common changes behave as follows:

| Change                                                 | Preparation result                                    |
| ------------------------------------------------------ | ----------------------------------------------------- |
| Exact repeat                                           | Reuse the complete generation before notebook startup |
| Change the default alias                               | Reuse matching states and assemble a new generation   |
| Add one state without changing inferred input names    | Prepare the new fingerprint and reuse matching states |
| Remove one state without changing inferred input names | Assemble a generation from matching remaining states  |
| Change an output declaration                           | Create a new output-plan scope                        |
| Change notebook or producer environment                | Create a new producer scope                           |

Adding a state-row key can expand the inferred input-name set. Removing the last
row that names an input can shrink it. Either change rewrites every complete
input vector and can invalidate prepared-state reuse for every state.

Observations do not make an exact export stale because they are authoring
evidence, not published states. Update the `ExportSpec` when an observed vector
should enter the exported relation.

Source, environment, implementation, or live-document drift during preparation
fails the operation before generation commit. The repository preserves its
previous current generation. A state that completed before a later failure can
remain reusable for the next attempt.

## Retain the prepared export from Python

Use `prepare()` when an application needs the leased export generation
before deciding where to write it:

```python
from marimo_export import ExportSpec, prepare

spec = ExportSpec.from_file("examples/quickstart/report.export.yaml")

with prepare("examples/quickstart/report.py", spec=spec) as prepared:
    notebook_export = prepared.open()
    print(notebook_export.default_state.output("summary").json())
    prepared.write("dist/quickstart", replace=True)
```

The `PreparedExport` owns a generation lease. Keep the handle open while reading
its files. `prepared.asset(relative)` creates file-scoped access with an
independently owned generation lease, so one open asset handle protects the
complete export generation from retention. Close each asset handle after its
file consumer or HTTP response finishes.

## Capture a running session

Start the quickstart notebook in one terminal:

```bash
uv run marimo edit examples/quickstart/report.py \
  --headless \
  --no-token \
  --port 2718
```

The server binds to `127.0.0.1` by default. `--no-token` is scoped to this local
loopback example. Keep authentication enabled for any server reachable by
another machine. Open the printed URL and wait for the notebook to finish its
initial run.

List the sessions from another terminal:

```bash
uv run marimo-export inspect http://127.0.0.1:2718 --json
```

Inspect the selected session when you need its current frontend input values,
definition names, or cell IDs:

```bash
uv run marimo-export inspect http://127.0.0.1:2718 \
  --session SESSION_ID \
  --json
```

Capture and write the quickstart relation:

```bash
uv run marimo-export capture http://127.0.0.1:2718 \
  --session SESSION_ID \
  --spec examples/quickstart/report.export.yaml \
  --output dist/quickstart \
  --replace \
  --jsonl
```

The server process and selected edit session belong to the caller. `capture`
borrows them, runs each missing state in a transient child, downloads and
verifies the result, and leaves the server and parent session active. State
overrides stay inside the child run, so the current parent controls and authored
notebook source remain unchanged.

The live session must be able to import the same marimo-export version and
implementation as the client. It must also contain every Python dependency used
by the notebook and its exporters. Restart the session after changing an
already imported custom exporter module.

Python `capture()` returns a `PreparedExport` instead of writing a destination:

```python
from marimo_export import ExportSpec, capture

spec = ExportSpec.from_file("examples/quickstart/report.export.yaml")

with capture(
    "http://127.0.0.1:2718",
    session="SESSION_ID",
    spec=spec,
) as prepared:
    prepared.write("dist/quickstart", replace=True)
```

The CLI composes the same call with `PreparedExport.write()` and closes the
preparation lease after writing.

## Configure the live connection

`SERVER` must be an absolute HTTP or HTTPS URL. Plain HTTP is accepted for
`localhost` and loopback IP addresses. Use HTTPS for a remote host. The URL can
include a base path, and marimo-export adds a trailing slash when needed. User
information, query strings, and fragments are rejected.

For a local marimo host, supply the bearer token from its
[discovery record](https://github.com/marimo-team/marimo/blob/cfc323fa2/protocols/host/spec.md#local-discovery)
in `MARIMO_EXPORT_HOST_TOKEN`. Use the site's base URL. The IDs reported by
`inspect SERVER` are host notebook IDs. Select a notebook with a running
runtime and permission to execute scratch code. Use the edit server's access
token for authenticated asset downloads.

For a borrowed edit session, use the session ID from the edit server and its
own credentials. This mode also accepts remote HTTPS servers.

| Environment variable         | Use                                         |
| ---------------------------- | ------------------------------------------- |
| `MARIMO_EXPORT_HOST_TOKEN`   | Bearer token for the local host API         |
| `MARIMO_EXPORT_ACCESS_TOKEN` | Bearer token for the edit server and assets |
| `MARIMO_EXPORT_SERVER_TOKEN` | Edit server's `Marimo-Server-Token` header  |

Python `capture()` and `connect()` accept the corresponding `host_token=`,
`access_token=`, and `server_token=` arguments. Explicit arguments take
precedence over environment values. An explicit `server_token` selects the
edit-session API. Use `host_token` for the local host API and supply
`access_token` if the edit server protects asset downloads. Keep credentials
out of the server URL.

The HTTP transport rejects redirects and sends each request once. It does not
retry a failed request. Check the server and selected session, then rerun the
operation when recovery is safe. A timed-out edit-session scratchpad operation can continue
in the remote session, and a later retry can reuse any state that committed
successfully.

`--timeout` defaults to 30 seconds and must be a positive finite number. It
bounds connection setup, host run waits, inactivity on the edit session
scratchpad stream, each bounded asset download, repository reservation acquisition, and
each repository lock wait.
For an accepted host run, progress in that run renews its inactivity
deadline. An edit-session scratchpad stream renews its deadline as data arrives. Each operation receives
its own budget, so a progressing multi-state capture can run longer than the
configured number of seconds.

Python `Session.capture(timeout=...)` uses its argument for repository,
reservation, and preparation waits. The `Client` timeout continues to control
transport inactivity. Cancellation is cooperative between phases and cannot stop
a remote scratchpad operation that has already started.

## Verify the written export

Verify the destination after either producer path:

```bash
uv run marimo-export verify dist/quickstart
```

`verify` reads the canonical index and every declared asset, then checks sizes,
SHA-256 digests, native framing, state fingerprints, and descriptor agreement.
Use [Repository storage](manage-repository) to inspect reusable storage or [Read
an export](consume-an-export) to read the result.
