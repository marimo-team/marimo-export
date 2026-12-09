# Development

Install the workspace with [uv](https://docs.astral.sh/uv/), the Python
environment and package manager, and [pnpm](https://pnpm.io/), the
JavaScript workspace manager.

```sh
make bootstrap
```

Use the Python in `.python-version`. The root `package.json` declares the
pnpm and Node.js versions. [Vite+](https://viteplus.dev/guide) runs the
workspace formatter, linter, TypeScript checks, tests, and builds. Dependency
resolution is recorded in `uv.lock` and `pnpm-lock.yaml`.

`make lint` runs [Oxlint](https://oxc.rs/docs/guide/usage/linter) through
Vite+ with the [`@cloudflare/oxlint-config`](https://github.com/cloudflare/oxlint-config)
rule set, including its type-aware rules. Project rules and exceptions live in
the root `vite.config.ts`. Scope an exception to the files or line that need
it and record the reason beside it.

## Work on a package

| Task                                                                                         | Command                                                                        |
| -------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| Check Python types with [ty](https://docs.astral.sh/ty/) and [Pyrefly](https://pyrefly.org/) | `make typecheck`                                                               |
| Run recording reader tests                                                                   | `uv run --group test pytest -q packages/python/tests/test_recording_reader.py` |
| Run JavaScript reader and portable JSON tests                                                | `pnpm --filter @marimo-team/marimo-export test`                                |
| Check workspace dependencies and exports with [Knip](https://knip.dev/)                      | `make knip`                                                                    |
| Format authored files                                                                        | `make format`                                                                  |
| Run the complete local gate                                                                  | `make check`                                                                   |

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
make check
```

When updating pnpm itself, keep the package-manager version in
`package.json` aligned with the lockfile.

## Change a format or host operation

Use the [architecture map](architecture.md) to find the Python and
TypeScript owners. For wire changes, edit the
[specification](../protocols/recording/README.md), shared validity cases,
reader models and tests together. Package consumers resolve the published
entry points, so run `make package` when changing package exports.

For a host capability, test the combination of host-wide support, notebook
permission, and current runtime state. Confirm the operation against a live
host and exercise the failure path if a grant or runtime changes. The
[validation guide](validation.md) lists the relevant suites.

## Change documentation

Add public pages to `apps/docs/navigation.ts` and verify the rendered site.
See [Documentation system](documentation.md) for route, example, and
delivery checks.
