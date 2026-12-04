# Development

Install the workspace with [uv](https://docs.astral.sh/uv/), the Python
environment and package manager, and [pnpm](https://pnpm.io/), the
JavaScript workspace manager.

```sh
pnpm install
uv sync
```

Use the Python in `.python-version`. The root `package.json` declares the
pnpm and Node.js versions. [Vite+](https://viteplus.dev/guide) runs the
workspace formatter, linter, TypeScript checks, tests, and builds. Dependency
resolution is recorded in `uv.lock` and `pnpm-lock.yaml`.

## Run a task

The root `vite.config.ts` defines the workspace tasks, and `vp run <task>`
runs one after the tasks it depends on. `pnpm install` puts `vp` in
`node_modules/.bin`, so `pnpm exec vp run <task>` works without a global
[Vite+ installation](https://viteplus.dev/guide).

| Task            | What it runs                                                                    |
| --------------- | ------------------------------------------------------------------------------- |
| `format`        | Formats authored files with Vite+ and Ruff                                      |
| `format:check`  | Checks the same formatting without writing                                      |
| `lint`          | Oxlint, `lint:python` (Ruff), and `lint:unused` (Knip)                          |
| `typecheck`     | TypeScript in every package, `typecheck:ty`, and `typecheck:pyrefly`            |
| `test`          | Package tests, `test:python`, `test:application`, and `test:workspace`          |
| `build`         | The reader bundle, the example applications, and `docs:build`                   |
| `docs:examples` | Records and builds the application examples for the site                        |
| `docs:build`    | Builds and checks the static site                                               |
| `docs:smoke`    | Opens every built example application in headless Chromium                      |
| `docs:dev`      | Serves the site for local editing                                               |
| `package`       | Builds the release artifacts into `dist/` and installs each in a fresh consumer |
| `ready`         | Every check above except `format` and `docs:dev`                                |

Vite+ caches each task by the files it reads and replays the stored output
while they stay the same. `vp run --dry-run ready` lists the tasks and whether
each would run. A cached task starts with a clean environment, so name a
variable under `cache.env` or `cache.untrackedEnv` in `vite.config.ts` when a
task depends on it. `BASE_PATH` for `docs:build` and the `UV_*` variables for
the Python tasks are declared this way.

The commands behind `package`, `test:workspace`, and the release workflows
live in `scripts/`, a workspace member written in TypeScript with
[Effect](https://effect.website/), a library for typed errors, resources, and
child processes. Node.js runs each file directly, for example
`node scripts/package.ts --help`. Run their tests with
`pnpm --filter @marimo-team/marimo-export-scripts test`.

`vp run lint` runs [Oxlint](https://oxc.rs/docs/guide/usage/linter) through
Vite+ with the [`@cloudflare/oxlint-config`](https://github.com/cloudflare/oxlint-config)
rule set, including its type-aware rules. Project rules and exceptions live in
the root `vite.config.ts`. Scope an exception to the files or line that need
it and record the reason beside it.

## Work on a package

| Task                                                                                         | Command                                                           |
| -------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| Check Python types with [ty](https://docs.astral.sh/ty/) and [Pyrefly](https://pyrefly.org/) | `vp run typecheck:ty`, `vp run typecheck:pyrefly`                 |
| Run recording reader tests                                                                   | `uv run pytest -q packages/python/tests/test_recording_reader.py` |
| Run JavaScript reader and portable JSON tests                                                | `pnpm --filter @marimo-team/marimo-export test`                   |
| Check workspace dependencies and exports with [Knip](https://knip.dev/)                      | `vp run lint:unused`                                              |
| Format authored files                                                                        | `vp run format`                                                   |
| Run the complete local gate                                                                  | `vp run ready`                                                    |

The `marimo` constraint in the root `pyproject.toml` selects the tested host
executable for workspace tests and docs. The installed client can use a
separate notebook environment. Update the constraint and lockfile together
when testing a new host release. Check the advertised operations, event
streams, and error behavior through a live connection.

## Review dependency updates

Renovate and pnpm enforce a release cooldown. Review the versions resolved
in the lockfiles and any workspace overrides. Exact versions under
`minimumReleaseAgeExclude` and `trustPolicyExclude` in `pnpm-workspace.yaml`
skip the cooldown or the trust check. Drop an entry when that version matures
or its package moves to a newer release. Keep dependencies in the
workspace member that imports them. After accepting JavaScript manifest
changes, verify a frozen install before running the complete gate.

```sh
pnpm install --no-frozen-lockfile
pnpm install --frozen-lockfile
vp run ready
```

When updating pnpm itself, keep the package-manager version in
`package.json` aligned with the lockfile.

## Change a format or host operation

Use the [architecture map](architecture.md) to find the Python and
TypeScript owners. For wire changes, edit the
[specification](../protocols/recording/README.md), shared validity cases,
reader models and tests together. Package consumers resolve the published
entry points, so run `vp run package` when changing package exports.

For a host capability, test the combination of host-wide support, notebook
permission, and current runtime state. Confirm the operation against a live
host and exercise the failure path if a grant or runtime changes. The
[validation guide](validation.md) lists the relevant suites.

## Change documentation

Add public pages to `apps/docs/navigation.ts` and verify the rendered site.
See [Documentation system](documentation.md) for route, example, and
delivery checks.
