# AGENTS.md

marimo-export records selected notebook states through marimo's Host Protocol v1.
Python and browser clients open the same recording after the host exits.

## Commands

Use the Python version in `.python-version` and the Node.js and pnpm versions
declared in `package.json`. Install the locked workspaces with `pnpm install`
and `uv sync`. [Vite+](https://viteplus.dev/guide) runs the tasks in the root
`vite.config.ts` through `vp run <task>` and replays a task from its cache
while the files it reads stay the same. Run focused checks while developing
and finish with `vp run ready`.

| Task                                  | Command                                |
| ------------------------------------- | -------------------------------------- |
| Format authored files                 | `vp run format`                        |
| Lint and check unused TypeScript code | `vp run lint`                          |
| Type-check Python and TypeScript      | `vp run typecheck`                     |
| Run tests                             | `vp run test`                          |
| Build packages and docs               | `vp run build`                         |
| Build or serve documentation          | `vp run docs:build`, `vp run docs:dev` |
| Verify installed release artifacts    | `vp run package`                       |

## Ownership

- marimo owns notebook parsing, execution, reactivity, formatting, and its
  computation cache. The host client uses authenticated HTTP and
  server-sent events, on loopback or at a configured https URL. Keep marimo imports and kernel registrations out of
  the installed package. Workspace tooling selects the tested host release
  in the root `pyproject.toml`.
- `packages/python/src/marimo_export/host/` owns discovery, connections,
  the core Host Protocol v1 client (`HostClient`), launcher protocols
  (`HostLauncher`, `SubprocessLauncher`), driver resolution
  (`HostAdapter`, `HostDrivers`: `inputs`, `overrides`, `values`, `resources`),
  private notebook copies, and the built-in `MarimoAdapter`, which binds
  only on a marimo host. `marimo_export.host` is the stable client surface.
  The adapter interface and built-in drivers are public in
  `marimo_export.host.experimental` and can change in a minor release. Check
  the host's identity, operations, and notebook grants before binding
  drivers. A slot the notebook denies binds a `DeniedDriver`, and a slot the
  host cannot serve binds an `UnsupportedDriver`. Either stays closed. The
  bound `ResourceReader` owns the host's file reference conventions.
- `recorder/` resolves state rows and matrices against a baseline, applies
  inputs, captures settled results, restores inputs, and stages publication.
  Ordinary input edits require a private notebook copy owned by the client.
- `recording/` owns the Python records and reader. `packages/js`
  (`@marimo-team/marimo-export`) owns the JavaScript/browser reader and the
  `./portable-json` value contract shared with Python. The
  [recording specification](protocols/recording/README.md) owns the wire shape
  and its shared fixtures.
- Applications own their displays, host grants, view configuration, and
  render services. Extension data belongs in a dotted namespace on a manifest
  or state. Referenced extension media join the verified recording.
- `docs/` owns public workflows and reference. `development_docs/` owns
  contributor guidance. Add dependencies to the workspace member that uses
  them.
- `scripts/` owns the version, packaging, registry, and preview commands that
  the tasks and workflows run. Each top-level TypeScript file is one command
  with its tests beside it, and `scripts/lib/` holds what they share.

## Recording contracts

1. Record complete input vectors. State rows and Cartesian matrix rows that
   resolve to the same input vector share a state and preserve their aliases.
2. Bind reads to a variable revision. Validate the selected notebook results
   again after fetching media and running extensions.
3. Preserve the structural notebook snapshot. `outputs` selects cell output
   and console items by the authored cell that owns their execution. Named
   reads select variable representations independently, in concrete media types
   or display form.
4. Write one `recording.json` manifest. Address state documents and media by
   the SHA-256 of their exact bytes. Verify the referenced closure before
   installing the destination directory. Preserve the prior recording on a
   failed capture.
5. Keep the host lifetime with its owner. A borrowed host can change
   permitted controls. Guard restoration against concurrent author edits.
   An owned host uses a private notebook-folder copy and cleans up its
   processes and temporary files when the context exits.
6. Give an owner whose phase crosses an await, a timer, or a retry one
   state field with its transitions in one place instead of extra flags. Check
   it with a state-machine test, as
   [validation](development_docs/validation.md#property-and-state-machine-tests)
   describes.

## Routing changes

| Change                                                      | Validate at the consumer boundary                                                                                              |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Host transport, capabilities, widgets, or process ownership | Exercise a live owned or borrowed host. Check permission denial, cancelled work, changed revisions, and cleanup as applicable. |
| State discovery, ordinary overrides, or state transitions   | Record several input vectors, verify the resulting reads, and check restoration after failure.                                 |
| Recording layout, validation, or limits                     | Update the specification, shared fixtures and validity cases, both readers, and packed consumers.                              |
| CLI, Python API, or scaffold                                | Run the documented command or import from an installed wheel.                                                                  |
| Example or documentation                                    | Build the owning example, check routes and links, and inspect browser behavior for visual or interactive changes.              |

Read the [architecture map](development_docs/architecture.md) before changing
an ownership or lifecycle boundary. See [development](development_docs/development.md),
[validation](development_docs/validation.md), and the
[release runbook](development_docs/releasing.md) for the applicable checks.
