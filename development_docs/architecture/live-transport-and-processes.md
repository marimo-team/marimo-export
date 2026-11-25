# Live transport and managed processes

The asynchronous [host client](../../docs/reference/python/host-client.md)
connects to a local host over marimo's
[HTTP and event-stream protocol](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md).
`marimo_export.host.open_host()` launches an external process on a private
copy of the notebook folder. Its cell cache is shared with the source notebook.
The client selects served operations or reads values and writes controls using
scratch execution and an authenticated editor session.

The prepared-export APIs use the kernel bridge. A file producer starts a
local marimo host. Live capture selects a running notebook on a local host
or attaches to an application-owned edit session. Both paths submit export
operations in the kernel and download the verified assets described by the
response.

```mermaid
flowchart LR
    file["File source"] --> notebook[OwnedNotebook]
    notebook --> server[ManagedServer]
    server --> client[Client]
    live["Live server"] --> client
    client --> session[Session]
    session --> bridge[Bridge]
```

## Terms and ownership

| Term             | Contract                                                                                                    | Owner                                       |
| ---------------- | ----------------------------------------------------------------------------------------------------------- | ------------------------------------------- |
| Owned notebook   | Single-use context over a stable source revision, sibling working copy, managed server, client, and session | `OwnedNotebook`                             |
| Managed server   | Authenticated loopback Marimo edit process and its descendant process tree                                  | `ManagedServer`                             |
| Client           | Local authenticated HTTP transport configuration                                                            | Caller                                      |
| Borrowed session | Handle for one session ID on an application-owned Marimo server                                             | Application                                 |
| Bridge request   | Correlated JSON request executed in the selected kernel                                                     | `_remote/client.py` and `_marimo/bridge.py` |
| Transfer ticket  | Bounded lease over temporary Marimo virtual files                                                           | Kernel transfer registry                    |

`Client.close()` invalidates the local client and every `Session` bound to it. It
sends no shutdown request and releases no application-owned server or session.

## Owned notebook lifecycle

`prepare()` starts an owned notebook only after exact prepared-export reuse has
missed and the preparation reservation is held. The owned path then follows this
order:

1. Read one revision-stable source byte snapshot.
2. Validate the Python notebook's
   [PEP 723](https://peps.python.org/pep-0723/) inline script metadata when
   present. Invalid TOML, a non-table `tool.marimo.runtime`, or a second
   script block fails with `notebook_invalid`. Write the snapshot bytes to a
   private sibling file with the same suffix.
3. Recheck the authored source revision and SHA-256.
4. Start `ManagedServer` with the sibling copy as its executable notebook and the
   authored path as its runtime filename.
5. Send the generated access token once through the child stdin pipe and close
   that pipe.
6. Discover the managed host and select the working copy in its catalog. The host issues its own bearer token
   separately from the edit-server access token sent over stdin.
7. Start the notebook runtime and wait until it reports ready.
8. Submit `pass` as scratch code to enter the kernel lifespan. Confirm the
   cache activation token before evaluating authored code.
9. Run the authored cells by ID and etag. Marimo applies its disabled-cell
   rules. Read the terminal run and cell outcomes from the host.
10. Plan and capture missing states through the bridge.
11. Commit each prepared state and the exact export generation while the
    managed server remains active.
12. Close the client, stop the managed server and descendants, then remove the
    sibling notebook copy.

The process working directory is the notebook directory. The child inherits the
caller's environment, including normal `sitecustomize` behavior. Managed
activation values are removed inside the kernel before notebook execution.

`OwnedNotebook` is single use. It checks the authored source before and after
inspection, planning, and capture. A changed hash or filesystem revision fails
with `notebook_changed`. The managed copy is the file Marimo executes, while the
authored path remains the logical runtime filename and source identity.

Repository publication precedes managed teardown. A teardown failure after the
generation commit closes the newly created `PreparedExport` handle and fails
the caller, while the committed generation remains available in the
repository. Changing this order requires an explicit repository rollback
design.

## Managed startup and process ownership

`ManagedServer` launches:

```text
python -m marimo_export._marimo.managed_server edit <working-copy>
  --headless
  --config runtime.cache_cells=true
  --token-password-file -
  --no-skew-protection
  --host 127.0.0.1
  --port <allocated-port>
```

The access token is absent from command arguments. The parent writes it once to
stdin. Server output goes to a private temporary log. Marimo prints its access
URL there, so diagnostic rendering redacts the token.

`_free_port()` binds port 0 on loopback, reads the port, and closes the socket.
Marimo binds that port after its imports finish, so another process can take it
first. Uvicorn then logs the bind error and the server exits. When the exited
server's log reports an address in use (`EADDRINUSE`, errno 48, 98, or 10048, or
`address already in use`), `ManagedServer` stops the failed process tree with
`_stop_process()`, truncates the log, and starts again with a fresh port and
access token. Readiness requires the owned process’s discovery record and
confirmation that it holds the loopback listener. One startup deadline of `timeout` seconds and five
attempts bound the retries. Any other early exit or readiness timeout raises
`server_start_failed` at once.

Each `server_start_failed` error that reads the server log appends the exit code
of an exited server and the last three nonblank log lines to its message, so
human CLI output and test failures show the cause. Diagnostics read the final
8 KiB of the log and drop its first line when the window cuts it, so a partial
token cannot escape redaction. `details["log"]` keeps the last 8192 characters
of the redacted, escaped rendering.

The managed kernel lifespan must be available under the `marimo-export` entry
point. `MARIMO_KERNEL_LIFESPAN_DENYLIST` may not contain that name. When
`MARIMO_KERNEL_LIFESPAN_ALLOWLIST` is present, it must contain that name. The
parent checks this policy before starting the notebook process.

The kernel lifespan validates the exact supported Marimo cache seams, installs
the managed cache lease, and writes a private activation token. `ManagedServer.activate()` accepts the kernel only after
reading that exact token and observing a successful initial run.

On POSIX, the server starts in a new process group. The owner records the server
group and descendant groups before and after notebook execution. It also passes
its process ID through `MARIMO_ANCESTOR_PID`, which lets Marimo's parent poller
terminate the server group after abrupt owner death. Kernel pollers own their
child groups.

On Windows, the server process starts suspended. `WindowsJob.create_for_process()`
creates a kill-on-close Job Object, assigns the process, then resumes it.
Descendants inherit the job. Normal shutdown terminates the job and waits for its
active-process count to reach zero before closing the handle. Abrupt owner death
closes the inherited job handle through the operating system.

## Managed runtime

The host's catalog identifies the notebook, and its document identifies the
cells in notebook order. A cell etag identifies the exact source and settings
to run. The producer starts the runtime, submits the document's cells with
`runtime.run`, and checks the host's run and execution outcomes before capturing
any state. Disabled cells and `mo.stop` keep marimo's native execution semantics.

The host assigns each accepted run an ID. The producer follows that run until
the host reports its terminal outcome. `runtime.execute` submits export
operations as scratch code in the running notebook. The kernel owns
state-child execution and validates the export request's version and source
identity. The host protocol owns request admission and run reporting.

## Borrowed session lifecycle

`sessions.connect()` constructs a `Client`. Network I/O begins when the caller
lists sessions or invokes an operation. `Client.sessions()` reads and validates
the host catalog or edit-session registry for the selected transport. In host
mode it lists notebooks with a ready runtime and permission for
`runtime.execute`. `Client.session()` accepts an explicit ID, or selects the
single available session.

`Session.plan()` and `Session.capture()` keep the server and session active.
For a borrowed local host, pass the site's base URL and `host_token` to
`connect()`. The selected ID is the host notebook ID and `runtime.execute`
is bound to the runtime ID observed when selecting the session. If the runtime
restarts, the handle raises `runtime_changed`. A fresh `client.session(id)`
selects the replacement. The client checks the runtime both before submission
and on the accepted run. If the runtime changes between those checks, the
client requests cancellation. The host can start executing before cancellation
arrives. Closing a borrowed client leaves that runtime active. For a borrowed edit session, the selected ID is the edit session ID.
Live preparation resolves the producer and plan before reservation acquisition,
then resolves them again after acquiring the reservation. A changed producer
fails before state capture. The capture bridge records declared parent UI values
before the state loop, verifies them after the loop, and the client verifies the
parent document again after downloading assets.

| Session operation           | Result                                                                       |
| --------------------------- | ---------------------------------------------------------------------------- |
| `inspect()`                 | Immutable notebook, definition, cell, capability, and implementation records |
| `observe_inputs()`          | Portable live UI roots and typed control bindings                            |
| `observe_inputs(plan=plan)` | Complete current plan inputs and applicable control bindings                 |
| `plan(spec=...)`            | Repository-aware `ExportPlan` without state execution                        |
| `capture(spec=...)`         | Leased `PreparedExport` prepared through the borrowed session                |

`observe_inputs(plan=plan)` validates the live document and producer against the
plan before returning ordinary Python inputs and UI inputs. The bridge uses the
same baseline normalization as planning. The client rejects an incomplete input
vector. Applications choose how this observation contributes to an authored
state space.

The two capture entry points divide timeout ownership differently:

| Entry point                                                    | HTTP transport timeout | Reservation and repository timeout |
| -------------------------------------------------------------- | ---------------------- | ---------------------------------- |
| `capture(server, timeout=T)`                                   | `T`                    | `T`                                |
| `connect(server, timeout=A)` then `session.capture(timeout=B)` | `A`                    | `B`                                |

`Session.plan()` uses the parent client's timeout for HTTP and repository lock
waits and acquires no preparation reservation.

## Server address and credential policy

`parse_server_address()` accepts an absolute HTTP or HTTPS URL. Plain HTTP is
restricted to `localhost` and loopback IP addresses. A remote host therefore
requires HTTPS.

The server address rejects:

- user information in the URL authority
- query strings and fragments
- whitespace and control characters
- ports outside 1 through 65535

Credentials use dedicated arguments and headers:

| Credential     | Header                          | Role                                                   |
| -------------- | ------------------------------- | ------------------------------------------------------ |
| `host_token`   | `Authorization: Bearer <value>` | Authorize operations on the local host API             |
| `access_token` | `Authorization: Bearer <value>` | Authorize the client at the Marimo server              |
| `server_token` | `Marimo-Server-Token: <value>`  | Satisfy Marimo server-token and skew-protection checks |

HTTPS protects transport and server identity for non-loopback hosts. The access
token authorizes the client. The server token satisfies a separate Marimo server
check. Neither credential reduces the selected kernel's filesystem, package,
credential, or network authority.

`host_token` selects the local host API. An explicit `server_token` selects
the edit-session API. Supplying both raises `ValueError`. The client consults
`MARIMO_EXPORT_HOST_TOKEN` for a loopback URL when neither selector was
supplied. The applicable site credentials come from the explicit arguments
or from `MARIMO_EXPORT_ACCESS_TOKEN` and `MARIMO_EXPORT_SERVER_TOKEN`.
Credentials must be valid HTTP-header values.

The HTTP opener rejects redirects. A credentialed request therefore stays on
the configured origin instead of following a response to another host.

## HTTP and bridge protocol

Managed requests authenticate to the host's loopback API. The host catalog
and notebook event streams publish snapshots and run updates.
`runtime.start`, `runtime.run`, `runtime.execute`, and `runtime.stop` act
on the notebook ID selected from the catalog.

A borrowed edit session uses `GET api/sessions` to list live edit sessions and
`POST api/kernel/execute` to run an export operation in the selected session.
Both producers fetch transfer files through `GET @file/<member>` on the edit
server.

Each scratchpad request uses schema `marimo-export.bridge.v1` and contains:

```text
schema
client_version
client_identity
request_id
operation
params
```

The bridge accepts `inspect`, `observe_inputs`, `plan`,
`capture`, and `release`. It requires exact request fields, the installed package
version, the exact marimo-export implementation SHA-256, a nonempty request ID,
one known operation, and an object of operation-specific parameters. The client
uses a random response marker plus the request ID to reject missing, duplicated,
or mismatched responses.

A capture response carries the export index as its canonical `index.json`
text. The client parses that text with `ExportIndex.from_bytes()`, so a captured
index meets the same value and canonical-form checks as a file. The 8 MiB bridge
response limit also covers the escaped index text, so capture accepts a smaller
index than the 16 MiB file limit.

The host client opens the notebook stream before submitting an execution. It
reads the accepted run's terminal outcome and its correlated console records.
An accepted run's own updates, including output and console items for its
executions, renew its inactivity deadline. Unrelated activity and stream
pings do not extend the wait. On a timeout, disconnect, or stream reset, the
client attempts to cancel the specific accepted run. Other runs on a shared
host retain their place in the queue.

The edit-session client submits each scratchpad operation once. It performs no automatic
retry after a transport failure. A timeout or broken response stream can leave
the remote scratchpad operation running, so caller retry is a new operation with
its own possible side effects.

The selected session executes the scratchpad bridge and notebook state work with
the kernel's file, package, credential, and network authority. Authentication
protects access to that authority. It does not reduce the authority of notebook
or exporter code.

## Server-sent event and response bounds

`SSEParser` incrementally parses strict UTF-8. It accepts carriage-return and
line-feed framing, multiline `data` fields, comments, and unknown fields. It
rejects NUL bytes, invalid UTF-8, empty or oversized event names, more than 4096
data lines, and events beyond their configured byte limit.

| Value                                 |             Bound |
| ------------------------------------- | ----------------: |
| Host or edit-session scratchpad event |            40 MiB |
| Bridge response extracted from stdout |             8 MiB |
| Session registry                      |             1 MiB |
| Host operation response               |            40 MiB |
| Retained host scratch stdout          |             9 MiB |
| One session filename or path          | 32 KiB characters |
| Retained failed-scratchpad stderr     |  8 KiB characters |
| Bridge request JSON                   |             8 MiB |

The borrowed-session scratchpad reader accepts `stdout`, `stderr`, and `done`. Unknown event names
are ignored. `done` ends the read, so events after it are not inspected. An absent
`done`, invalid JSON, an invalid success flag, multiple response markers, and a
missing response marker fail the operation. Structured bridge error messages and
nested detail keys and values pass through credential redaction before becoming
`BridgeError`.

## Timeout semantics

The public timeout is positive and finite, but each owner applies it at its own
blocking boundary:

| Boundary                            | Deadline behavior                                         |
| ----------------------------------- | --------------------------------------------------------- |
| Server readiness                    | Absolute deadline for loopback readiness                  |
| Host runtime startup and requests   | Absolute per-operation deadline                           |
| Accepted host run                   | Run and execution activity renews the inactivity deadline |
| Scratchpad execution                | Deadline resets after each response chunk                 |
| Session registry or asset download  | Absolute deadline for that bounded response               |
| Reservation acquisition             | Bounded by the preparation timeout                        |
| Repository maintenance lock         | Caller timeout per wait, polling cancellation             |
| Managed process stop                | Soft wait, forced wait, and final bounded reaping         |
| Windows temporary-directory cleanup | Retries filesystem errors until the stop timeout          |

Progress on one state or operation can let a multi-state preparation exceed the
numeric timeout. Timeout remains an inactivity or per-boundary limit rather than
one wall-clock deadline for the complete preparation.

## Transfer tickets and asset verification

The bridge converts each unique non-scalar receipt into one temporary Marimo
virtual file. A transfer ticket records its ID, expiry time, and assets. Each
asset contains a codec, SHA-256, byte size, and relative `./@file/` URL.

Kernel transfer limits are:

- 64 MiB for one export asset
- 512 MiB for one ticket's unique asset bytes
- 4096 assets per ticket
- 64 active tickets per process
- 1 GiB retained across active and recovery tickets
- five minutes for the default lease and thirty minutes for the maximum lease

The caller's `CaptureLimits` may impose smaller asset and closure bounds. The
client extracts the ticket ID before validating the rest of the response, which
lets it release temporary files after malformed index, transfer, cache, or timing
data. It validates declared codecs, unique identities, exact asset membership,
the canonical index size, and total closure size before starting downloads.

Asset downloads must use the configured Marimo origin and one flat `@file`
member. User information, query strings, fragments, decoded path separators, dot
segments, and control characters are rejected. Each response is bounded while
reading. The client then checks exact length and SHA-256 before retaining bytes.

The client releases the ticket after every asset verifies. Failure and
cancellation also attempt release. The registry tries every virtual-file removal.
Files that remain registered enter a one-second recovery lease and count against
the same process limits until cleanup succeeds. Expired tickets are swept before
new admission and by a daemon timer. Releasing a ticket that has already expired
or completed returns `released: false` from the bridge and leaves no file owned by
that ticket.

## Teardown and failure precedence

`ManagedServer.stop()` attempts every cleanup phase in this order:

1. Capture the latest known descendant process groups.
2. Request shutdown of the owned runtime.
3. Terminate and reap the server process tree.
4. Close the log and remove the temporary server directory.

POSIX process shutdown sends a soft signal, waits, sends a forced signal, waits
again, then kills recorded descendant groups. It excludes the caller's process
group and treats already-exited groups as complete. Windows terminates and waits
for the Job Object before closing its handle.

A cancellation exception takes precedence over ordinary cleanup failures.
Remaining failures attach as bounded cleanup diagnostics. With ordinary failures,
the first failure is the cause of `server_shutdown_failed` after every cleanup
phase has been attempted.

`OwnedNotebook` closes its client, managed server, and working copy in that
order. An active planning, capture, or source error remains primary. Cleanup
failure diagnostics record the operation and exception type without including
the cleanup exception message. When there is no active error, the first cleanup
failure is raised after the remaining resources have been attempted.

## Validation

Run the focused protocol and lifecycle suites:

```bash
uv run pytest -q \
  packages/python/tests/test_client.py \
  packages/python/tests/test_remote_auth.py \
  packages/python/tests/test_remote_client.py \
  packages/python/tests/test_remote_sse.py \
  packages/python/tests/test_producer.py \
  packages/python/tests/test_managed_server_*.py
```

Then run `packages/python/tests/test_managed_server_integration.py` and the live
build and capture paths. Process ownership claims require the Ubuntu and Windows
CI matrix.
