---
title: "Command-line interface"
description: "Record notebook files, read a live value, capture a live notebook, inspect a host, and verify a recording."
---

# Command-line interface

```console
marimo-export record report.py --plan report.plan.yaml --output dist/report
marimo-export verify dist/report
```

Install `marimo-export` to use the CLI. File recording and inspection launch
the `marimo` executable on `PATH`. Put the notebook's dependencies in that
executable's environment. Discovery and capture communicate with a running
host over authenticated loopback HTTP. Verification reads local files.

## `record`

```text
marimo-export record NOTEBOOK --output DIR [--plan FILE] [--replace]
    [--startup-timeout SECONDS] [--timeout SECONDS] [--cache-cells | --no-cache-cells]
    [--share-cache | --no-share-cache] [--json | --events]
```

Runs a private copy of the notebook and writes a verified recording into
`DIR`. Its parent must exist. The [recording plan](recording-plan) is JSON
or YAML. Omit it to capture the current state with all authored cell outputs
and console. `--replace` replaces an existing complete destination after
the new recording verifies. The host is closed on success or failure.

The default cache policy comes from marimo's configuration. Pass
`--cache-cells` or `--no-cache-cells` to override it for this host.
See [Notebook computation cache](../concepts/caching) for the matplotlib
caveat on the tested release.

The private copy shares the notebook folder's `__marimo__/cache` by
default. When that folder refuses the cache directory, as a read-only
checkout does, the host uses a private cache for this run. Pass
`--no-share-cache` to give the host a private cache.

## `inspect`

```text
marimo-export inspect NOTEBOOK [--startup-timeout SECONDS] [--timeout SECONDS]
    [--cache-cells | --no-cache-cells] [--share-cache | --no-share-cache] [--json]
```

Runs a notebook on a private host and reports its notebook ID, cells with
IDs and names, bound variables with IDs and types, and discovered controls
with their initial values and domains. Use the cell IDs for `outputs` and
the variable names for `reads` in a recording plan. The cache options
behave as they do for `record`.

## `read`

```text
marimo-export read NOTEBOOK VARIABLE [--pointer P] [--transform FILE:FN | --transform EXPR]
    [--rules FILE ...] [--accept TYPE ...] [-o FILE]
    [--startup-timeout SECONDS] [--timeout SECONDS] [--cache-cells | --no-cache-cells]
    [--share-cache | --no-share-cache] [--json]
marimo-export read VARIABLE --host HOST_ID --notebook-id ID [--pointer P]
    [--transform FILE:FN | --transform EXPR] [--rules FILE ...] [--accept TYPE ...]
    [-o FILE] [--timeout SECONDS] [--json]
```

Runs a private copy of the notebook and reads one value, as
[`read()`](python-api#read-a-live-value) does. `--pointer` selects a
[JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) inside the variable.
`--transform` names a function in a Python file as `views.py:latest`, or
takes a Python expression that evaluates to a callable. `--rules` takes
[rules](python/values#rules) files, and a later file wins for the same type.
Files resolve from the current directory. `--accept` lists media types in
preference order and defaults to `application/json`.

```console
$ marimo-export read report.py summary --pointer /rows --transform 'lambda rows: rows[:2]'
Variable  summary
Pointer   /rows
Revision  db1e2698-4019-4638-a503-54af4109ced3 update 0
Media     application/json, 41 B

[{"day":0,"total":0},{"day":1,"total":3}]
```

The view shows the first 20 lines of text media. `-o FILE` writes the bytes
and names the file in place of the preview. With `--host` and
`--notebook-id` from `hosts` in place of `NOTEBOOK`, the read uses that
running notebook, and its discovery record supplies the credential, as for
`capture`. Passing both `NOTEBOOK` and `--host`, or neither, exits with
status 2 and code `invalid_arguments`. So does a `--rules` or `--transform`
file that cannot be read, with a message such as
`Cannot read views.py: No such file or directory.`

A value that has no accepted representation exits with status 3 and prints
the failing path and the rule that converts it:

```console
$ marimo-export read report.py account
error: builtins:dict has no representation as application/json. The item at /owner is a __main__:Owner with no data rule. Fix: rules.data("__main__:Owner", lambda value: {"name": value.name}).
  Path       /owner
  Type       __main__:Owner
  Fix        rules.data("__main__:Owner", lambda value: {"name": value.name})
  Available  */*
```

The `--json` error carries the same `problem`, with status 406 and code
`not_acceptable`. Source that does not compile (`invalid_request`, 400), a
transform or rule that raises (`read_failed`, 500), and a transform or rule
that gives different bytes on a second run (`nondeterministic`, 409) also
exit with status 3.

## `hosts`

```text
marimo-export hosts [--timeout SECONDS] [--json]
```

Lists locally discovered host records and the notebook IDs in each host
catalog. Each result includes the host's ID, name, and URL. If a host becomes
unavailable while listing, its row can report an error.

## `capture`

```text
marimo-export capture HOST_ID NOTEBOOK_ID --output DIR [--plan FILE] [--replace]
    [--timeout SECONDS] [--json | --events]
```

Takes IDs from `hosts` and records the selected initialized notebook.
The host's discovery record supplies its bearer credential. For marimo
editor-backed widget reads and writes, set `MARIMO_EXPORT_ACCESS_TOKEN`
to that site's editor access token in the caller's environment.

Capture shares the selected runtime with its owner. A plan with widget
states can move controls and rerun dependent cells. The recorder attempts
to restore the original input values and reports conflicts with concurrent
changes. Ordinary Python overrides require a private notebook started by
the recorder. Use `record` for those plans.

## `verify`

```text
marimo-export verify DIR [--manifest-bytes N] [--member-bytes N] [--total-bytes N] [--json]
```

Opens `DIR/recording.json` and verifies each referenced state and media
file, including extension media. The default budgets are 16 MiB for the
manifest, 64 MiB for one member, and 512 MiB across unique state and media
files. The overrides take byte counts. See [Recording limits](recording#read-larger-recordings).

## Output and errors

Use `--json` to emit one object on standard output. Success returns
`{"ok":true,"result":{...}}`. For `record`, `capture`, and `verify`, the
result contains the destination `path`, number of distinct `states`, and
the `default` alias. A failure returns `{"ok":false,"error":{...}}` with
a machine-readable `code`, a `message`, and a `problem`, and exits nonzero.
Codes are lowercase words joined by underscores, such as
`invalid_arguments`, `not_found`, and `unsupported_operation`.

```json
{
  "ok": false,
  "error": {
    "code": "not_found",
    "message": "No live local host has ID 'h1'.",
    "problem": {
      "type": "urn:marimo-export:problem:not_found",
      "title": "Not found",
      "status": 404,
      "detail": "No live local host has ID 'h1'."
    }
  }
}
```

`problem` has the [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) fields
`type`, `title`, `status`, and `detail`. `detail` repeats `message`. A host
problem keeps the host's `type`, `title`, and `status`. A failed `read`
conversion adds `path`, `value_type`, `accept`, `available`, and `fix`.

A `read` result has these fields:

| Field         | Value                                                            |
| ------------- | ---------------------------------------------------------------- |
| `variable`    | The variable name                                                |
| `variable_id` | The host's variable ID                                           |
| `pointer`     | The JSON Pointer, or `""`                                        |
| `transform`   | `{"language": ..., "sha256": ...}` of the transform, or `null`   |
| `accept`      | The accepted media types                                         |
| `accepted`    | The `accept` entry that answered: a media type, or `*/*`         |
| `revision`    | `{"execution_id": ..., "update": ...}` of the value read         |
| `media`       | `mimetype`, `size`, `sha256`, and `width` and `height` or `null` |
| `output`      | The `-o` file, or `null`                                         |
| `text`        | The UTF-8 text of text media without `-o`, or `null`             |
| `base64`      | The base64 bytes of binary media without `-o`, or `null`         |

In human mode, success goes to standard output and failures go to standard
error. When
standard error is a terminal, `record` and `capture` also show the current
phase and state count there.

`--timeout` is a positive finite number of seconds for host communication.
`--startup-timeout` gives an owned host a separate deadline to start and publish its catalog. Both CLI options default to 60 seconds.
Use `marimo-export --version` to print the installed client version.

## Progress events

`record` and `capture` accept `--events` in place of `--json`. Standard
output then carries one JSON object per line, each a complete snapshot of
the export:

```console
$ marimo-export record report.py --output dist/report --events
{"version": 1, "export_id": "949c…", "sequence": 0, "kind": "created", "phase": "idle", "outcome": "pending", "publication": "pending", "restoration": "pending", "completed": 0, "total": null, "code": null, "state": null, "host": {"notebook_id": null, "runtime_id": null, "run_id": null}, "read_failures": [], "read_failure_count": 0, "cancel_requested": false}
{"version": 1, "export_id": "949c…", "sequence": 1, "kind": "started", "phase": "start", "outcome": "running", ...}
...
{"version": 1, "export_id": "949c…", "sequence": 17, "kind": "finished", "phase": "cleanup", "outcome": "succeeded", "publication": "committed", "restoration": "not_needed", "completed": 1, "total": 1, "code": null, "state": null, "host": {"notebook_id": "nb-nacm…", "runtime_id": "rt-72jy…", "run_id": "run-ez2d…"}, "read_failures": [], "read_failure_count": 0, "cancel_requested": false, "result": {"path": "/work/dist/report", "states": 1, "default": "default"}}
```

| Field                | Values                                                                                                                                |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `version`            | `1`                                                                                                                                   |
| `export_id`          | Identifier shared by every line of one command                                                                                        |
| `sequence`           | Starts at `0` and increases with each transition                                                                                      |
| `kind`               | `created`, `started`, `phase`, `state`, `host`, `read`, `progress`, `restoration`, `publication`, `cancel`, or `finished`             |
| `phase`              | `idle`, `start`, `launch`, `run`, `baseline`, `capture`, `restore`, `verify`, `publish`, or `cleanup`                                 |
| `outcome`            | `pending`, `running`, `succeeded`, `failed`, or `cancelled`                                                                           |
| `publication`        | `pending`, `committed`, `committed_with_warnings`, or `unchanged`                                                                     |
| `restoration`        | `pending`, `not_needed`, `restored`, `skipped`, `conflict`, or `failed`                                                               |
| `completed`          | States staged so far                                                                                                                  |
| `total`              | States in the plan, or `null` before the recorder resolves them                                                                       |
| `code`               | `null` on success, otherwise the export's failure code                                                                                |
| `state`              | First alias of the state being applied or captured. It returns to `null` once that state is staged, so a failed state keeps its alias |
| `host`               | `notebook_id`, `runtime_id`, and `run_id` from the host's answers to this export, each `null` until known                             |
| `read_failures`      | The first 32 failed named reads as `{"state", "read", "code", "consequence"}`. `consequence` is `recorded`, `omitted`, or `fatal`     |
| `read_failure_count` | Every failed named read, including ones past the first 32                                                                             |
| `cancel_requested`   | `true` from the `cancel` line acknowledging a cancellation request, including SIGINT and SIGTERM during export                        |

`run_id` names the run this export most recently submitted to apply a
state or, for an owned host, to run the notebook first. Restoration runs
leave it unchanged. A `recorded` read failure keeps the host's problem in
the state, `omitted` leaves out a read whose variable has no binding, and
`fatal` stopped the export. Codes outside the client's known set read
`host_error`.

The first line has `sequence` 0 and outcome `pending`. The last line is the
only one with outcome `succeeded`, `failed`, or `cancelled`, and it is
written after restoration and host cleanup finish. A successful last line
adds the `result` object that `--json` returns. A failed or cancelled last
line carries a machine-readable `error.code`. Use human output or `--json`
when a caller needs the diagnostic message, which can include notebook or
host text. Invalid arguments also produce a stream that ends with a
`failed` line with error code `invalid_arguments`, and the usage text goes
to standard error.

The [operation v1 schema](https://github.com/marimo-team/marimo-export/blob/main/protocols/operation/operation.v1.json)
validates each line with `#/$defs/event`.

A reader that falls behind skips to newer snapshots, so `sequence` can jump.
Each line holds the complete state, so the latest line is enough. Version 1
adds fields without changing `version`, so ignore fields you do not
recognize. The command writes from a separate thread. A stalled reader delays process exit
after cleanup and leaves restoration and cleanup on schedule. When the
reader closes the pipe, the export runs to completion and the command exits
with status 141.

`--json` and `--events` are mutually exclusive. Passing both reports one
`--json` error object with code `invalid_arguments`.

## Stopping a command

SIGINT (Ctrl+C) and SIGTERM cancel the host request `record` or `capture`
is waiting on. A control write the host may already have applied finishes its
confirmation first, so restoration can tell the recorder's value from
another client's. Restoration and host cleanup then run to completion, and
further signals leave them running.

| Signal  | Exit status | `error.code`  |
| ------- | ----------- | ------------- |
| SIGINT  | 130         | `interrupted` |
| SIGTERM | 143         | `terminated`  |

Every output mode reports the same code. With `--events`, the last line has
outcome `cancelled` and the same value in `code` and `error.code`, and its
`restoration` field reports whether the inputs returned to the baseline.
Human output and `--json` append any input restoration left to the
message, as in
`Operation interrupted. restore notebook input state: Restoration left 'n' (another client changed it) away from the baseline. also failed: HostError`.

SIGKILL ends the process before restoration runs. On a borrowed host the
controls keep the last state's values until an author or a later capture
changes them.

## Exit status

| Exit status | Meaning                                                       |
| ----------- | ------------------------------------------------------------- |
| 0           | Command completed                                             |
| 1           | Unexpected failure                                            |
| 2           | Invalid command arguments                                     |
| 3           | Host connection, permission, environment, or other host error |
| 4           | Invalid recording plan                                        |
| 5           | Notebook run failed or an input value was rejected            |
| 6           | Invalid recording                                             |
| 7           | Destination publication failed                                |
| 130         | Interrupted by SIGINT after restoration and cleanup           |
| 141         | The reader closed standard output                             |
| 143         | Terminated by SIGTERM after restoration and cleanup           |
