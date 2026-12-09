---
title: "Reference"
description: "Contracts for the CLI, recording plans, Python APIs, browser API, and recording v1 formats."
---

# Reference

Look up exact signatures, defaults, error codes, and file formats by subsystem.

## CLI and plans

- [Command-line interface](cli): Contracts for `record`, `inspect`, `read`, `hosts`, `capture`, `verify`, `--json`, `--events`, signals, and exit codes.
- [Recording plan](recording-plan): JSON and YAML schema for states, matrices, ordinary inputs, cell output selection, named reads, rules, and byte budgets.

## Python API

- [Python API](python-api): Top-level `marimo_export` entry points (`record_notebook`, `RecordingPlan`, `read`, `ExportOperation`, `open_recording`, `Recording`, `State`, `MediaValue`, `RecordingError`).
- [Recorder](recorder): Programmatic state capture (`record`, `discover_states`, `ExtensionContext`, input restoration, read problems, and extensions).
- [Host client and adapters](python/host-client): `marimo_export.host` and `marimo_export.host.marimo` (`open_host`, `connect_host`, `HostClient`, launchers, adapters, drivers, and `HostError`).
- [Values, transforms, and rules](python/values): `marimo_export.values` (`ReadSpec`, `ValueSelector`, `represent`, `Size`, `Transform`, `Rules`, `RuleSet`, `DEFAULT_RULES`, `negotiate`, `is_text`).

## Browser and formats

- [Browser API](browser-api): `@marimo-team/marimo-export` reader (`openRecording`, `Recording`, `State`, `MediaValue`, `RecordingLoader`, `negotiate`, `isTextMediaType`, `valueKey`, `RecordingError`).
- [Recording format](recording): Recording v1 directory layout, byte budgets, replay semantics, and extensions.
- [Portable JSON](portable-json): Shared Python (`marimo_export.wire`) and JavaScript (`@marimo-team/marimo-export/portable-json`) value domain, limits, and canonical encoding.
- [Runtime value read program](read-program): `buildReadCode`, `build_read_code`, and `readProgramSource` for browser or Pyodide hosts.
- [Compatibility](compatibility): Supported Python, marimo, browser, and protocol versions, plus preview builds.
