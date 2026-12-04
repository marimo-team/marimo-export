---
title: "Command-line interface"
description: "Record notebook files, capture a live notebook, inspect a host, and verify a recording."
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
    [--share-cache | --no-share-cache] [--json]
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
    [--timeout SECONDS] [--json]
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
a machine-readable `code` and a `message` and exits nonzero. In human mode,
success goes to standard output and failures go to standard error.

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

`--timeout` is a positive finite number of seconds for host communication.
`--startup-timeout` gives an owned host a separate deadline to start and publish its catalog. Both CLI options default to 60 seconds.
Use `marimo-export --version` to print the installed client version.
