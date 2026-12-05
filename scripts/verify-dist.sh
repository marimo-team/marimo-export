#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

version="$(uv version --package marimo-export --short)"
npm_version="$(node -p 'JSON.parse(require("fs").readFileSync("packages/browser/package.json", "utf8")).version')"
python_dist="$root/dist/python"
npm_dist="$root/dist/npm"

shopt -s nullglob
wheels=(
	"$python_dist"/marimo_export-"$version"-*.whl
	"$python_dist"/from-sdist/marimo_export-"$version"-*.whl
)
if [[ "${#wheels[@]}" -ne 2 ]]; then
	printf 'ERROR: Expected direct and source-rebuilt marimo-export wheels\n' >&2
	exit 1
fi

uv run python scripts/verify_release_artifacts.py --write-checksums

export UV_NO_CONFIG=1
for wheel in "${wheels[@]}"; do
	uv run --no-project --isolated --no-cache --with "$wheel" \
		python scripts/smoke_python_package.py --expected-version "$version" \
		--browser-package "$npm_dist/marimo-team-marimo-export-$npm_version.tgz"
done

node scripts/smoke_npm_packages.mjs \
	"$npm_dist/marimo-team-marimo-export-$npm_version.tgz" \
	"$npm_version"
