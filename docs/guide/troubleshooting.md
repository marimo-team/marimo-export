---
title: "Troubleshooting"
description: "Diagnose and fix common CLI, host, read, cache, and browser errors."
---

# Troubleshooting

Match an error or symptom below to its direct fix.

## Host and launch errors

| Symptom                                                         | Fix                                                                                                                                                                                           |
| --------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Recorder cannot start `marimo`                                  | Activate the notebook environment and check `marimo --help`, or pass `launcher=MarimoLauncher(command=...)` to [`open_host()`](../reference/python/host-client#launchers-and-launch-options). |
| Host lacks a required operation                                 | Check the operation name in the error, notebook grants, [tested host release](../reference/compatibility), and plan options.                                                                  |
| `capture` says `input controls without editor access`           | Export the marimo editor token in `MARIMO_EXPORT_ACCESS_TOKEN`. See [Capture states from a running session](live-notebooks#capture-states-from-a-running-session).                            |
| `capture` from a host URL fails with `unavailable` or `timeout` | The host is still starting the notebook's runtime. Raise `--timeout` above its start time.                                                                                                    |
| `read --host` or `capture` finds no variable or active runtime  | Run the notebook's cells first (open it in marimo, or call `host.start()` and `host.run_cells()`).                                                                                            |
| `capture` rejects ordinary inputs (`forbidden`)                 | Ordinary inputs need an owned private copy. Use `marimo-export record`.                                                                                                                       |
| Control value is rejected                                       | Run `marimo-export inspect NOTEBOOK --json` and pass the frontend value. If another client edited the control concurrently, retry after it settles.                                           |

## Read, transform, rule, and cache errors

| Symptom                         | Fix                                                                                                                                                                            |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Named read cannot find a value  | Run `marimo-export inspect NOTEBOOK --json` and check that the variable and JSON Pointer exist in that state.                                                                  |
| `not-acceptable` (406)          | Follow `Path`, `Type`, `Fix`, and `Available` in the error: add an accepted media type, a `rules.data()`/`rules.media()` rule, or a transform. See [Read values](read-values). |
| Chart has no accepted format    | Install the renderer in the notebook environment (such as `vl-convert-python` for Vega-Lite images) and retest with `marimo-export read`.                                      |
| `too-large` (413)               | Follow `Fix`: add a compact fallback like `application/vnd.apache.arrow.stream`, narrow with a pointer, aggregate in a transform, or raise `member_bytes`.                     |
| `nondeterministic` (409)        | Return identical output for identical input, return a new object without mutating inputs, and avoid fresh state (like UUIDs) inside `register()`.                              |
| `read-failed`                   | Fix the exception at the file and line named in the error (missing imports inside a rule raise the same code).                                                                 |
| Warm run fails after matplotlib | On marimo 0.26.0, pass `--no-cache-cells` and record again. See [Cell caching](../concepts/hosts-and-adapters#cell-caching).                                                   |

## Recording and browser errors

| Symptom                                         | Fix                                                                                                    |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Destination directory already exists            | Pick a new path or pass `--replace` to swap after verification succeeds.                               |
| Reader cannot find a state                      | Check `recording.states` for valid aliases, or pass every input declared in the manifest.              |
| Verification reports digest mismatch or missing | Confirm `states/` and `media/` match `recording.json` and that the host serves files byte-for-byte.    |
| File exceeds byte budget                        | Keep fewer cell outputs or raise [reader byte budgets](../reference/recording#read-larger-recordings). |
| Browser fails to open static files              | Serve over `localhost` or HTTPS for Web Crypto, and check the relative recording URL and CORS headers. |

Next: learn how states, reads, and hosts work under the hood in
[States and inputs](../concepts/states-and-inputs).
