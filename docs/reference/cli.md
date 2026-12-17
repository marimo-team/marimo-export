---
title: "Command-line interface"
description: "Contracts for record, inspect, read, hosts, capture, verify, output modes, signals, and exit status."
---

# Command-line interface

Reference for every `marimo-export` subcommand, flag, JSON output envelope,
signal behavior, and exit code.

```console
$ marimo-export record report.py --plan report.plan.yaml --output dist/report
Recorded 2 states at /work/dist/report (default weekly).
$ marimo-export verify dist/report
Verified 2 states at /work/dist/report (default weekly).
```

File-backed commands (`record`, `inspect`, and file-backed `read`) launch
`marimo` from `PATH` inside the notebook's Python environment. `hosts`,
`capture`, and host-backed `read` talk to a
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md)
server over authenticated HTTP, either a local host found by `hosts` or a host
API URL. `verify` reads local files only. Run
`marimo-export --version` to print the installed version.

## `record`

```text
marimo-export record NOTEBOOK --output DIR [--plan FILE] [--replace]
    [--startup-timeout SECONDS] [--timeout SECONDS]
    [--cache-cells | --no-cache-cells] [--share-cache | --no-share-cache]
    [--json | --events]
```

Launches an owned host on a private copy of `NOTEBOOK`, runs its cells, applies
the [recording plan](recording-plan), verifies staged files, publishes `DIR`,
and closes the host on success or failure.

- `NOTEBOOK`: notebook file to execute.
- `--output DIR` (required): destination directory (its parent must exist).
- `--plan FILE` (default: none): JSON or YAML recording plan. Omit to record the
  current state once as `default` with `outputs: all`.
- `--replace` (default: off): replace an existing complete recording at `DIR`
  after verification passes.
- `--startup-timeout SECONDS` (default: `60`): positive finite seconds to wait
  for the owned host to publish its record and catalog.
- `--timeout SECONDS` (default: `60`): positive finite seconds per host request,
  including retries while the host answers `503`.
- `--cache-cells`, `--no-cache-cells` (default: marimo config): override
  automatic cell caching for this host. See
  [Cell caching](../concepts/hosts-and-adapters#cell-caching) for the marimo
  0.26.0 matplotlib caveat.
- `--share-cache`, `--no-share-cache` (default: `--share-cache`): link the
  private copy's `__marimo__/cache` to the notebook folder's cache, falling back
  to a private cache on read-only folders.
- `--json`, `--events`: emit one JSON result or a JSON Lines progress stream
  (mutually exclusive).

Returns `Recorded N states at PATH (default ALIAS).` in human mode, or
`{"ok": true, "result": {"path", "states", "default"}}` with `--json`.

## `inspect`

```text
marimo-export inspect NOTEBOOK [--startup-timeout SECONDS] [--timeout SECONDS]
    [--cache-cells | --no-cache-cells] [--share-cache | --no-share-cache]
    [--json]
```

Runs `NOTEBOOK` on an owned host and lists its notebook ID, cells, bound
variables, and discovered controls. Use cell IDs in `outputs` and variable names
in `reads`.

- `NOTEBOOK`: notebook file to inspect.
- `--startup-timeout SECONDS`, `--timeout SECONDS` (default: `60`),
  `--cache-cells | --no-cache-cells`, `--share-cache | --no-share-cache`: same
  as [`record`](#record).
- `--json`: emit `{"notebook_id", "cells", "variables", "controls"}`. Each
  control includes `name`, `object_id`, `domain`, and `initial`. Human mode
  prints `object_id`, `name`, and `domain`.

```console
$ marimo-export inspect report.py
Notebook nb-szwwkrhhrkvtw886
Cells
  Hbol  _
  MJUe  _
  vblA  _
  bkHC  _
Variables
  d4f786a7-f703-4db0-bc9b-a8bd26172926-variable-mo  mo  module
  3cb60ad6-2e9c-4f65-a546-cbe5ac998d2e-variable-days  days  slider
  ce738c0b-c601-4b05-88e9-98c5000495bd-variable-summary  summary  dict
  903ea75a-0f4c-4102-9a63-2d1f7f2c1781-variable-report  report  _md
Controls
  MJUe-0  days  {"kind": "range", "start": 1, "stop": 30, "step": 1}
```

## `read`

```text
marimo-export read NOTEBOOK VARIABLE [--pointer P] [--transform FILE:FN | --transform EXPR]
    [--rules FILE ...] [--accept TYPE ...] [-o FILE]
    [--startup-timeout SECONDS] [--timeout SECONDS]
    [--cache-cells | --no-cache-cells] [--share-cache | --no-share-cache]
    [--json]

marimo-export read VARIABLE --host HOST --notebook-id ID [--pointer P]
    [--transform FILE:FN | --transform EXPR] [--rules FILE ...]
    [--accept TYPE ...] [-o FILE] [--timeout SECONDS] [--json]
```

Reads one value from a notebook file (owned host) or a borrowed host, matching
[`marimo_export.read()`](python-api#read-a-live-value).

- `NOTEBOOK`: notebook file to run. Omit when passing `--host` and
  `--notebook-id`. Passing both or neither exits with status `2`
  (`invalid_arguments`).
- `VARIABLE`: bound notebook variable name to read.
- `--host HOST`, `--notebook-id ID`: read from a running notebook. `HOST` is a
  host ID listed by [`hosts`](#hosts), whose discovery record supplies the
  bearer token, or a host API URL as [`capture`](#capture) describes. Export
  `MARIMO_EXPORT_ACCESS_TOKEN` when the host requires editor access.
- `--pointer P` (default: `""`):
  [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) into a nested value.
- `--transform FILE:FN | EXPR` (default: none): `file.py:function` (resolved
  from the current directory) or Python expression evaluating to a callable.
- `--rules FILE ...` (default: none): Python [`Rules`](python/values#rules)
  files resolved from the current directory (later files win for the same type).
- `--accept TYPE ...` (default: `application/json`): media types in preference
  order. Pass `*/*` for display form.
- `-o, --output FILE` (default: none): write raw media bytes to `FILE` instead
  of printing a preview.
- `--startup-timeout SECONDS`, `--timeout SECONDS` (default: `60`),
  `--cache-cells | --no-cache-cells`, `--share-cache | --no-share-cache`,
  `--json`: same as [`record`](#record).

```console
$ marimo-export read report.py summary --pointer /rows --transform 'lambda rows: rows[:2]'
Variable  summary
Pointer   /rows
Revision  db1e2698-4019-4638-a503-54af4109ced3 update 0
Media     application/json, 41 B

[{"day":0,"total":0},{"day":1,"total":3}]
```

Human mode previews up to 20 lines (2,000 characters) of text media, or prints
`Binary media. Use -o FILE to save it.` when `-o` is omitted. An unreadable
`--rules` or `--transform` file exits with status `2` (`invalid_arguments`).

When no accepted media type represents the value, `read` exits with status `3`
and prints the failing path, type, fix, and available types:

```console
$ marimo-export read report.py account
error: builtins:dict has no representation as application/json. The item at /owner is a __main__:Owner with no data rule. Fix: rules.data("__main__:Owner", lambda value: {"name": value.name}).
  Path       /owner
  Type       __main__:Owner
  Fix        rules.data("__main__:Owner", lambda value: {"name": value.name})
  Available  */*
```

With `--json`, that failure carries `code: "not_acceptable"` and HTTP status
`406` in `error.problem`. Invalid source (`invalid_request`, 400), a raising
transform or rule (`read_failed`, 500), and nondeterministic output
(`nondeterministic`, 409) also exit with status `3`.

## `hosts`

```text
marimo-export hosts [--timeout SECONDS] [--json]
```

Lists live local hosts discovered in `hosts-v1` and the notebook IDs in each
host catalog.

- `--timeout SECONDS` (default: `60`): positive finite seconds per host request.
- `--json`: emit
  `{"hosts": [{"id", "name", "url", "notebooks": [{"id", "name", "path"}]}]}`.
  An unreachable host carries `"error": {"code", "message"}` in place of
  `"notebooks"`.

## `capture`

```text
marimo-export capture HOST NOTEBOOK_ID --output DIR [--plan FILE] [--replace]
    [--timeout SECONDS] [--json | --events]
```

Records an already initialized notebook on a borrowed host.

```bash
export MARIMO_EXPORT_HOST_TOKEN="your-host-token"
marimo-export capture https://hub.example.com/api/host/v1 project:analysis \
  --output dist/analysis --timeout 300
```

- `HOST`: a host ID from `marimo-export hosts`, or a host API URL. A URL uses
  `https`, or `http` on a loopback address. `capture` reads the URL's bearer
  token from `MARIMO_EXPORT_HOST_TOKEN` and exits with status `2`
  (`invalid_arguments`) when it is unset or the URL uses `http` on another
  address. A host that starts runtimes on demand needs a `--timeout` above its
  start time.
- `NOTEBOOK_ID`: a notebook ID from the host catalog. On a marimo host, plans
  with control states also require `MARIMO_EXPORT_ACCESS_TOKEN` (missing token
  exits with status `3`, `unsupported_operation`).
- `--output DIR` (required), `--plan FILE`, `--replace`, `--timeout SECONDS`
  (default: `60`), `--json | --events`: same as [`record`](#record).

`capture` shares the live runtime, restores changed controls to the baseline on
exit, and reports conflicts with concurrent edits. Plans with `ordinary` inputs
fail with `forbidden`. Use [`record`](#record) instead.

## `verify`

```text
marimo-export verify DIR [--manifest-bytes N] [--member-bytes N] [--total-bytes N] [--json]
```

Opens `DIR/recording.json` and verifies every referenced state document and
media file, including extension media.

- `DIR`: directory containing `recording.json`.
- `--manifest-bytes N` (default: `16777216`, 16 MiB): max bytes for
  `recording.json`.
- `--member-bytes N` (default: `67108864`, 64 MiB): max bytes per state document
  or media file.
- `--total-bytes N` (default: `536870912`, 512 MiB): max combined bytes across
  distinct verified files.
- `--json`: emit `{"ok": true, "result": {"path", "states", "default"}}`.

See [Recording format](recording#read-larger-recordings) for budget details.

## Output and errors

With `--json`, every command prints one JSON object to standard output:

- Success: `{"ok": true, "result": {...}}`.
- Failure: `{"ok": false, "error": {"code", "message", "problem"}}` with nonzero
  exit status. Error codes use lowercase snake case (`invalid_arguments`,
  `not_found`, `unsupported_operation`).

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

`error.problem` follows
[RFC 9457 Problem Details](https://www.rfc-editor.org/rfc/rfc9457) (a standard
JSON error envelope) with `type`, `title`, `status`, and `detail` (matching
`message`). Host errors preserve host `type`, `title`, and `status`. Failed
`read` conversions also include `path`, `value_type`, `accept`, `available`, and
`fix`.

With `--json`, `read` returns these `result` fields:

| Field         | Value                                                                                              |
| ------------- | -------------------------------------------------------------------------------------------------- |
| `variable`    | Variable name                                                                                      |
| `variable_id` | Host variable ID                                                                                   |
| `pointer`     | JSON Pointer, or `""`                                                                              |
| `transform`   | `{"language", "sha256"}` of the transform, or `null`                                               |
| `accept`      | Requested media types                                                                              |
| `accepted`    | Entry of `accept` that answered: a concrete media type or `*/*`                                    |
| `revision`    | `{"execution_id", "update"}` of the read value                                                     |
| `media`       | `{"mimetype", "size", "sha256", "width", "height"}` (`width` and `height` are `null` when unknown) |
| `output`      | `-o` path, or `null`                                                                               |
| `text`        | UTF-8 text of text media when `-o` is omitted, or `null`                                           |
| `base64`      | Base64 bytes of binary media when `-o` is omitted, or `null`                                       |

In human mode, results go to stdout and errors to stderr. When stderr is a
terminal, `record` and `capture` show live phase and state progress there.

## Progress events

Pass `--events` instead of `--json` on `record` or `capture` to stream one
complete JSON snapshot per line on stdout:

```console
$ marimo-export record report.py --output dist/report --events
{"version": 1, "export_id": "949c…", "sequence": 0, "kind": "created", "phase": "idle", "outcome": "pending", "publication": "pending", "restoration": "pending", "completed": 0, "total": null, "code": null, "state": null, "host": {"notebook_id": null, "runtime_id": null, "run_id": null}, "read_failures": [], "read_failure_count": 0, "cancel_requested": false}
{"version": 1, "export_id": "949c…", "sequence": 1, "kind": "started", "phase": "start", "outcome": "running", ...}
...
{"version": 1, "export_id": "949c…", "sequence": 17, "kind": "finished", "phase": "cleanup", "outcome": "succeeded", "publication": "committed", "restoration": "not_needed", "completed": 1, "total": 1, "code": null, "state": null, "host": {"notebook_id": "nb-nacm…", "runtime_id": "rt-72jy…", "run_id": "run-ez2d…"}, "read_failures": [], "read_failure_count": 0, "cancel_requested": false, "result": {"path": "/work/dist/report", "states": 1, "default": "default"}}
```

| Field                | Values                                                                                                                                                    |
| -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `version`            | `1`                                                                                                                                                       |
| `export_id`          | Identifier shared by every line of one command                                                                                                            |
| `sequence`           | Starts at `0` and increases on each transition                                                                                                            |
| `kind`               | `created`, `started`, `phase`, `state`, `host`, `read`, `progress`, `restoration`, `publication`, `cancel`, or `finished`                                 |
| `phase`              | `idle`, `start`, `launch`, `run`, `baseline`, `capture`, `restore`, `verify`, `publish`, or `cleanup`                                                     |
| `outcome`            | `pending`, `running`, `succeeded`, `failed`, or `cancelled`                                                                                               |
| `publication`        | `pending`, `committed`, `committed_with_warnings`, or `unchanged`                                                                                         |
| `restoration`        | `pending`, `not_needed`, `restored`, `skipped`, `conflict`, or `failed`                                                                                   |
| `completed`          | States staged so far                                                                                                                                      |
| `total`              | States in the plan, or `null` before resolution                                                                                                           |
| `code`               | `null` on success, otherwise the failure code                                                                                                             |
| `state`              | First alias of the state being applied or captured. Returns to `null` once staged, so a failed state retains its alias                                    |
| `host`               | `{"notebook_id", "runtime_id", "run_id"}` from host responses, each `null` until known. `run_id` tracks state and initial runs, ignoring restoration runs |
| `read_failures`      | First 32 failed named reads as `{"state", "read", "code", "consequence"}` (`recorded`, `omitted`, or `fatal`)                                             |
| `read_failure_count` | Total count of failed named reads, including entries beyond the first 32                                                                                  |
| `cancel_requested`   | `true` starting at the `cancel` line after cancellation, SIGINT, or SIGTERM                                                                               |

Line 0 always has `sequence: 0` and `outcome: "pending"`. Only the final line
carries a terminal `outcome` (`succeeded`, `failed`, or `cancelled`), emitted
after restoration and cleanup finish. A succeeded final line adds `result`. A
failed or cancelled final line adds `error.code`. Unknown host error codes map
to `host_error`. Invalid arguments emit a stream ending in `failed`
(`invalid_arguments`) and print usage to stderr. Passing both `--json` and
`--events` emits one `--json` error with `invalid_arguments`.

Validate each line against `#/$defs/event` in the
[operation v1 schema](https://github.com/marimo-team/marimo-export/blob/main/protocols/operation/operation.v1.json)
and ignore unknown fields in version 1. Slow readers may see `sequence` gaps,
and every line stays self-contained. Output runs on a dedicated thread so a
stalled reader never blocks restoration or cleanup. If stdout closes early, the
export still finishes and exits with status `141`.

## Stopping a command

SIGINT (Ctrl+C) and SIGTERM cancel the active host request in `record` or
`capture`. Any in-flight control write finishes confirmation first so
restoration can tell recorder writes from concurrent edits. Restoration and
cleanup then run to completion while ignoring further signals.

| Signal  | Exit status | `error.code`  |
| ------- | ----------- | ------------- |
| SIGINT  | `130`       | `interrupted` |
| SIGTERM | `143`       | `terminated`  |

All output modes report the same code. Under `--events`, the final line sets
`outcome: "cancelled"`, `code`, `error.code`, and `restoration`. Human mode and
`--json` append any restoration failure details to `message`. SIGKILL exits
immediately without restoring a borrowed host.

## Exit status

| Exit status | Meaning                                                 |
| ----------- | ------------------------------------------------------- |
| `0`         | Command succeeded                                       |
| `1`         | Unexpected internal failure                             |
| `2`         | Invalid command arguments                               |
| `3`         | Host connection, permission, read, or environment error |
| `4`         | Invalid recording plan                                  |
| `5`         | Notebook run failed or control rejected a value         |
| `6`         | Invalid recording                                       |
| `7`         | Destination publication failed                          |
| `130`       | Interrupted by SIGINT after restoration and cleanup     |
| `141`       | Reader closed standard output                           |
| `143`       | Terminated by SIGTERM after restoration and cleanup     |
