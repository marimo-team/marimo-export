# Contributing

marimo-export records finite notebook states through the marimo host protocol.
The Python and browser packages read the same recording format.

## Before you start

- Read [README.md](README.md) for the product model.
- Read the [contributor guide](development_docs/README.md) and
  [architecture map](development_docs/architecture.md) before changing lifecycle
  or ownership.
- Report suspected vulnerabilities through [SECURITY.md](SECURITY.md).

## Set up the workspace

The repository uses Python, uv, Node.js, pnpm, Vite+, VitePress, and Chromium.
Supported versions are declared in `pyproject.toml`, `package.json`, package
manifests, and lockfiles.

```console
pnpm install
uv sync
```

[Vite+](https://viteplus.dev/guide) runs the workspace tasks through its `vp`
command. With no global `vp`, run a task as `pnpm exec vp run <task>`.

Use focused package checks while working. Run the complete local gate before
asking for review:

```console
vp run ready
```

`vp run ready` verifies formatting, lint, unused JavaScript and TypeScript code and
dependencies, Python and TypeScript types, unit and integration tests, package
builds, documentation, and isolated release
artifacts. [Validation](development_docs/validation.md) maps each product
boundary to a smaller command.

For public documentation changes, also inspect the rendered site:

```console
vp run docs:build
vp run docs:dev
```

The development command prints the local Portless URL. Check desktop and narrow
layouts, light and dark themes, search, links, code blocks, and browser errors.

## Keep changes inside the owning boundary

- marimo owns the notebook runtime and its cell cache. marimo-export reaches
  the runtime through the host protocol and the operations the notebook permits.
- The recorder owns input transitions, selected cell results, named reads,
  extension data, and publication. Keep rendering and application grants in
  the consuming application.
- Update both readers, the [format specification](protocols/recording/README.md),
  and shared validity cases when changing a wire contract.
- `docs/` owns public workflows and reference. `development_docs/` owns
  contributor architecture, validation, and release mechanics.
- Add dependencies to the smallest workspace member that imports them.

Read [Development](development_docs/development.md) for package workflows and
[Architecture](development_docs/architecture.md) for the complete dependency
map.

## Pull requests

- Keep the diff tied to one product or ownership goal.
- Include tests for supported behavior and distinct failure boundaries.
- Update public docs when commands, APIs, formats, or user workflows change.
- Tell reviewers which user-visible behavior changed and why.
- Keep generated build directories out of the commit.

First-time contributors may be asked to sign the
[marimo contributor license agreement](https://marimo.io/cla).

## Releases

See [Releases](RELEASING.md) for the release PR workflow.
