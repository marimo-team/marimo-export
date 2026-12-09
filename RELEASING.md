# Releases

Maintainers request a release with an authenticated [GitHub CLI](https://cli.github.com/):

```sh
gh release-control request patch
```

The command accepts `patch`, `minor`, `major`, or a stable `X.Y.Z` version. It
opens a pull request that sets the Python and npm versions together and
relocks `uv.lock`. Review and merge that pull request after CI passes. Then
another `marimo-eng` member approves tagging in the protected `release`
environment, the tagging job creates the annotated `vX.Y.Z` tag, and the tag
publishes both packages. Preparation needs no environment approval.

See the [maintainer runbook](https://github.com/marimo-team/github-maintenance/blob/main/docs/releases.md)
(internal) for approving a release.
[Releasing marimo-export](development_docs/releasing.md) covers what the tag
publishes, preview builds, and registry setup.

## Local preparation

Install Node 22+, Git, Docker with a running local daemon, and the shared
[`gh release-control` command](https://github.com/marimo-team/internal-gh-actions#release-command).
Authenticate with `gh auth login`.

The command prepares fresh `main` in a credential-free Docker container and
opens the PR using your GitHub login. Your checkout stays untouched. Use
`gh release-control request patch --dry-run` to validate without creating a PR,
and `gh release-control status` to follow the PR, final approval, and
publication.
