---
title: "Troubleshooting"
description: "Diagnose and fix common CLI, host, read, cache, and browser errors."
---

# Troubleshooting

Match the error message or symptom below to find the cause and fix.

## Host and launch

| Symptom                                                           | Fix                                                                                                                                                                                                                                |
| ----------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| The recorder cannot start `marimo`                                | Activate the notebook environment and run `marimo --help`. To launch a different Python environment, pass `launcher=MarimoLauncher(command=...)` to [`open_host()`](../reference/python/host-client#launchers-and-launch-options). |
| The host lacks a required operation                               | Check the operation name in the error, the notebook's host grants, the [tested host release](../reference/compatibility), and the operations required by the recording plan.                                                       |
| `capture` reports `No host adapter can set input controls`        | A recording plan with control states writes controls through the marimo editor. Set `MARIMO_EXPORT_ACCESS_TOKEN` to the editor access token. See [Use a running notebook](live-notebooks#capture-states-from-a-running-host).      |
| `read --host` or `capture` finds no variable or no active runtime | The running notebook has not run its cells. Open it in the marimo editor, or start it with `host.start()` and `host.run_cells()`, then retry.                                                                                      |
| `capture` rejects ordinary inputs (`forbidden`)                   | Ordinary inputs edit defining cells on an owned private copy. Use `marimo-export record` instead of `capture`.                                                                                                                     |
| A control value is rejected                                       | Run `marimo-export inspect NOTEBOOK --json` and supply the control's frontend value. If another client edits the control concurrently, resolve the conflict and start a new capture.                                               |

## Reads, transforms, and cache

| Symptom                                  | Fix                                                                                                                                                                                                                      |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| A named read cannot find a value         | Run `marimo-export inspect NOTEBOOK --json`. Confirm the variable is bound in the requested state and its JSON Pointer selects an existing item.                                                                         |
| A read reports `not-acceptable` (406)    | Follow `Path`, `Type`, `Fix`, and `Available` in the error. Add an accepted media type, register a `rules.data()` or `rules.media()` rule, or add a transform. See [Read values with transforms and rules](read-values). |
| A chart has no accepted representation   | Install the required renderer in the notebook environment (such as `vl-convert-python` for Vega-Lite images), then test the read live with `marimo-export read`.                                                         |
| A read reports `too-large` (413)         | Follow `Fix` in the error: add a compact fallback type such as `application/vnd.apache.arrow.stream`, narrow the selection with a pointer, aggregate in a transform, or raise the byte budget.                           |
| A read reports `nondeterministic` (409)  | Make the transform or `Rules` file return identical output for identical input, return a new object instead of mutating its input, and avoid capturing fresh state such as a UUID inside `register()`.                   |
| A read reports `read-failed`             | Fix the exception in the transform or `Rules` file at the file and line named in the error. Missing imports inside a rule fail with the same code.                                                                       |
| A warm run fails after a matplotlib cell | Review the [computation cache policy](../concepts/caching). On marimo 0.26.0, pass `--no-cache-cells` and record again.                                                                                                  |

## Recording and browser

| Symptom                                                | Fix                                                                                                                                                             |
| ------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A recording destination already exists                 | Choose a new directory or pass `--replace` to replace the destination after verification succeeds.                                                              |
| A reader cannot find the requested state               | Check `recording.states` for valid aliases or pass a complete input vector using every input name declared in the manifest.                                     |
| Verification reports a digest mismatch or missing file | Confirm every file in `states/` and `media/` matches the published `recording.json` and that the host serves files byte-for-byte.                               |
| A state document or media file exceeds a byte budget   | Select fewer cell outputs or raise the [reader byte budgets](../reference/recording#read-larger-recordings) to match the recording size.                        |
| Opening static files fails in the browser              | Serve the app over localhost in development or HTTPS in production so Web Crypto is available. Check the relative recording path and cross-origin CORS headers. |
