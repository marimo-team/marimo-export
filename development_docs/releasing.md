# Releasing marimo-export

One annotated `vX.Y.Z` tag publishes
[`marimo-export`](https://pypi.org/project/marimo-export/) to PyPI and
[`@marimo-team/marimo-export`](https://www.npmjs.com/package/@marimo-team/marimo-export)
to npm from the same source commit. Each `main` commit that passes CI also
publishes both packages to the rolling
[`preview` GitHub prerelease](https://github.com/marimo-team/marimo-export/releases/tag/preview).

Request a stable release with the [release command](../RELEASING.md):

```console
gh release-control request patch
```

## Coordinated version

These manifests carry the same version:

| Package                      | Version source                   |
| ---------------------------- | -------------------------------- |
| `marimo-export`              | `packages/python/pyproject.toml` |
| `@marimo-team/marimo-export` | `packages/js/package.json`       |

`scripts/version.ts` reads and writes them together:

```console
$ node scripts/version.ts
{"version":"0.2.2"}
$ node scripts/version.ts set 0.2.3
```

The first form fails when the two manifests disagree. `set` writes both
manifests and relocks `uv.lock`. The release pull request runs `set` with the
requested version, as `.release.json` declares.

## Package checks

`vp run package` builds the release artifacts and checks them the way a
consumer receives them:

```text
dist/SHA256SUMS
dist/npm/marimo-team-marimo-export-X.Y.Z.tgz
dist/python/marimo_export-X.Y.Z-py3-none-any.whl
dist/python/marimo_export-X.Y.Z.tar.gz
```

The task builds the wheel and the source distribution, rebuilds a wheel from
the source distribution, and compares the two wheel payloads. It checks the
metadata and file list of each archive, and rejects workspace, link, file, and
catalog dependency sources in the npm manifest. It then installs both wheels
in isolated Python environments and installs the npm tarball in a fresh pnpm
project that type-checks, bundles, and runs every entry point.

`node scripts/package.ts verify` repeats the archive checks on the `dist/`
directory that is already built.

## Stable releases

A release tag runs `release.yml`:

```mermaid
flowchart LR
  validate[validate] --> build[build]
  build --> attest[attest]
  attest --> npm[publish-npm]
  attest --> pypi[publish-pypi]
  npm --> verify[verify]
  pypi --> verify
  verify --> release[github-release]
```

| Job              | Result                                                                                                                                         |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `validate`       | The tag matches the coordinated version and its commit is on `main`                                                                            |
| `build`          | `vp run package` passes and uploads the `release-artifacts` workflow artifact                                                                  |
| `attest`         | GitHub records a [build provenance attestation](https://docs.github.com/en/actions/concepts/security/artifact-attestations) for every artifact |
| `publish-npm`    | npm serves the tarball                                                                                                                         |
| `publish-pypi`   | PyPI serves the wheel and the source distribution                                                                                              |
| `verify`         | Both registries serve the built bytes, and each package installs in a fresh consumer                                                           |
| `github-release` | A GitHub release holds generated notes, the three archives, and `SHA256SUMS`                                                                   |

Every job after `build` uses the artifacts that `build` uploaded. `verify`
makes up to 18 attempts per registry, 10 seconds apart, which covers the delay
between publication and index visibility.

### Finish a partial release

Registry versions are immutable, and each publishing job accepts a version
that its registry already serves with the same bytes. `publish-npm` compares
the npm integrity value with the tarball before it publishes. `publish-pypi`
passes `--check-url` to `uv publish`, which skips files whose hashes match.
Re-run the failed jobs to finish the release:

```console
gh run rerun RUN_ID --failed
```

A job fails when a registry serves different bytes for the version. Request
the next patch release in that case.

## Preview builds

The [`preview` release](https://github.com/marimo-team/marimo-export/releases/tag/preview)
serves public package archives. Open, update, or reopen a pull request in this
repository to build it against any base branch. The build uses the pull
request's merge ref, which holds the head merged into its base, so its packaging
scripts match the workflow that runs them. Fork pull requests run the usual
checks and skip preview publication.

After `Package` and `Required` pass, the bot adds the head commit, package
versions, and install commands to a comment on the pull request. Run those
commands in the dependent project.

```console
uv pip install "marimo-export @ WHEEL_URL"
pnpm add "TARBALL_URL"
```

The version base is the next patch after the latest final release tag in the
commit's parent history. For PR `P` and CI run number `R`, Python uses
`X.Y.ZaP.devR` and npm uses `X.Y.Z-pr.P.R`. For example, PR 141 targets
the next patch `0.2.3` in CI run 87.

```console
$ node scripts/version.ts preview "$(git rev-parse HEAD)" 141 87
0.2.3a141.dev87
```

The wheel carries `0.2.3a141.dev87` and the npm tarball carries
`0.2.3-pr.141.87`. Each new CI run gets its own number, including after a
force-push. The bot updates the same comment before pruning the previous
wheel, source archive, tarball, and checksum manifest for that PR. Closing
the PR expires its comment and prunes its archives with the publisher from
`main`. A merge to `main` keeps
the PR build available until the main build takes over the comment.

Main builds use the commit count since the release tag, such as Python
`0.2.3.dev70` and npm `0.2.3-dev.70`. The release notes link to the newest
main build, and the release keeps the newest 30 main builds independently of
open pull requests. The `preview` tag stays on its original commit. Pin a
tagged release for longer-lived dependencies.

An installed preview's application scaffold uses the matching wheel and
tarball URLs for generated projects.

### Verify a preview

The main publish job attests each archive. The release notes include the
[`gh attestation verify` command](https://cli.github.com/manual/gh_attestation_verify)
with the newest main wheel's name and source commit.

```console
gh attestation verify marimo_export-X.Y.Z.devN-py3-none-any.whl \
  -R marimo-team/marimo-export \
  --signer-workflow marimo-team/marimo-export/.github/workflows/ci.yml \
  --source-digest COMMIT_SHA
```

### Retry a preview

The checksum manifest is uploaded last and marks a finished build. A re-run
compares the assets that are already uploaded with its own bytes, uploads the
missing ones, and updates the pull request comment.

```console
gh run rerun RUN_ID --failed
```

## Environments and registry trust

The workflows use four GitHub
[deployment environments](https://docs.github.com/en/actions/concepts/workflows-and-actions/deployment-environments):

| Environment | Used by                         | Setup                                                      |
| ----------- | ------------------------------- | ---------------------------------------------------------- |
| `release`   | `release-tag.yml`               | Release-team approval, as the maintainer runbook describes |
| `npm`       | `publish-npm` in `release.yml`  | Allow `v*` tags                                            |
| `pypi`      | `publish-pypi` in `release.yml` | Allow `v*` tags                                            |
| `preview`   | `preview` in `ci.yml`           | Allow the `main` branch. It needs no registry credentials. |

Pull request preview jobs use the workflow token directly and run outside the
main branch's `preview` environment.

Both registries accept the packages through trusted publishing, which
exchanges the workflow's [OpenID Connect](https://openid.net/developers/how-connect-works/)
identity for a short-lived publishing token. Configure the
[PyPI project](https://docs.pypi.org/trusted-publishers/) to trust:

- owner `marimo-team`
- repository `marimo-export`
- workflow `release.yml`
- environment `pypi`

Configure the [npm package](https://docs.npmjs.com/trusted-publishers) with
the same owner, repository, and workflow plus environment `npm`, and allow
`npm publish`. npm records provenance for the package, which requires a public
source repository. `publish-npm` runs the npm CLI for this one step because
the identity exchange happens inside `npm publish`.

npm accepts a trusted publisher for a package that already exists. Reserve
the package name through an authenticated maintainer publication before the
first coordinated release.
