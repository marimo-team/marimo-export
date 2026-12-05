---
title: "Compatibility"
description: "Supported Python, marimo, browser, and recording format versions, plus preview build instructions."
---

# Compatibility

Match your Python, marimo, and browser package versions before recording or deploying.

## Python and marimo

| Component                                                   | Supported Python versions | Notes                                                                    |
| ----------------------------------------------------------- | ------------------------- | ------------------------------------------------------------------------ |
| `marimo-export` (CLI, host client, recorder, Python reader) | Python 3.10 to 3.14       | Opens and verifies recordings in an environment with no `marimo` install |
| Tested host (`marimo==0.26.0`) and app scaffold             | Python 3.11 to 3.14       | Supplies the `marimo` executable and notebook rendering packages         |

Install both in one Python 3.11 to 3.14 environment for local recording:

```bash
uv add marimo-export "marimo==0.26.0"
```

The workspace tests against [marimo 0.26.0](https://pypi.org/project/marimo/0.26.0/). Any [Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md) server can serve compatible operations. Select a different `marimo` executable with `open_host(launcher=MarimoLauncher(command=...))`, or launch another Host Protocol v1 server with `SubprocessLauncher`. See [Host client and adapters](python/host-client#launchers-and-launch-options).

## Recording and browser compatibility

Both `marimo-export` and `@marimo-team/marimo-export` read and verify [Recording v1](recording). Install matching Python and JavaScript release versions when producing and consuming recordings in the same project.

`@marimo-team/marimo-export` has zero runtime dependencies and requires:

- `fetch` (or a custom `RecordingLoader`)
- [Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto) (`crypto.subtle.digest("SHA-256", ...)`) for digest verification, which browsers expose only on HTTPS or `localhost`

### Try a preview build

The rolling [preview release](https://github.com/marimo-team/marimo-export/releases/tag/preview) publishes paired Python wheels and npm tarballs for each build. Install the wheel and tarball from the same build when testing Python and browser changes together, and install `marimo` separately in the notebook environment.
