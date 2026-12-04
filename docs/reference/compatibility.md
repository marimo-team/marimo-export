---
title: "Compatibility"
description: "Install the client and notebook runtime and select mutually readable recording and host protocols."
---

# Compatibility

## Python and marimo

Install `marimo-export` on Python 3.10–3.14 for the CLI, host client, recorder,
and local reader. The notebook environment supplies the `marimo` executable
and its own data and rendering packages. You can install both in the same
environment for local recording.

```bash
uv add marimo-export "marimo==0.26.0"
```

The workspace tests the official [marimo 0.26.0 release](https://pypi.org/project/marimo/0.26.0/)
as the notebook host. Follow that release's Python requirements in the
notebook environment. The client discovers the host's protocol version and
checks which operations the notebook permits. Any Host Protocol v1 server can
serve compatible operations. Use `open_host(launcher=MarimoLauncher(command=...))`
to select a different marimo executable, or `SubprocessLauncher` for another
Host Protocol v1 server. See [Host client](python/host-client).

## Recording and browser compatibility

marimo-export reads [notebook recording v1](recording). The format version
in `recording.json` determines the required structure of state documents
and referenced media. Both the Python and browser readers validate the
format before exposing its records. An application interprets data under
the extension namespaces it recognizes.

Install `@marimo-team/marimo-export` for the browser client. Its API
requires a browser with Fetch and Web Crypto on HTTPS or localhost. Use
the matching Python and browser release when producing and reading a
recording in one project.

### Try a preview build

The rolling [preview release](https://github.com/marimo-team/marimo-export/releases/tag/preview)
lists the wheel and npm tarball associated with each available build.
Use the URLs from the same build when testing Python and browser changes
together. Install the notebook runtime separately in the notebook
environment.
