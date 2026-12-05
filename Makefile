SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

.PHONY: help bootstrap format lint knip typecheck test test-application build docs-examples docs-examples-test docs-build docs-serve check package

FORMAT_PATHS := \
	.github \
	apps \
	development_docs \
	docs \
	examples \
	packages \
	protocols \
	scripts \
	skills \
	tests/model-check \
	AGENTS.md \
	CLAUDE.md \
	CONTRIBUTING.md \
	README.md \
	SECURITY.md \
	knip.jsonc \
	package.json \
	plugin.json \
	pnpm-workspace.yaml \
	pyproject.toml \
	tsconfig.base.json \
	vite.config.ts
LINT_PATHS := apps examples packages tests/model-check vite.config.ts
PYTHON_PATHS := packages/python scripts skills
PYTEST_WORKERS ?= 4
APPLICATION_UV_FLAGS ?=
DIST_DIR := $(CURDIR)/dist
PYTHON_DIST_DIR := $(DIST_DIR)/python
NPM_DIST_DIR := $(DIST_DIR)/npm
PNPM_BIN := $(CURDIR)/node_modules/.bin
export PATH := $(PNPM_BIN):$(PATH)
# The local wrapper selects pnpm's managed Node runtime. A nested `pnpm exec`
# exposes a relative Node shim that child tools cannot use.
VP := $(PNPM_BIN)/vp

help: ## List development targets.
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  %-12s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

format: ## Format Python, TypeScript, and documentation source.
	$(VP) fmt $(FORMAT_PATHS)
	uv run ruff format $(PYTHON_PATHS)

bootstrap: ## Install the locked Python and TypeScript workspaces.
	uv sync --all-packages --all-groups --locked
	pnpm install --frozen-lockfile
	pnpm --filter @marimo-team/marimo-export-docs exec playwright install --only-shell chromium

lint: ## Check Python and TypeScript source.
	$(VP) lint --deny-warnings $(LINT_PATHS)
	uv run ruff check $(PYTHON_PATHS)
	@$(MAKE) --no-print-directory knip

knip: ## Check unused JavaScript and TypeScript files, exports, and dependencies.
	pnpm knip

typecheck: ## Type-check every Python and TypeScript package.
	$(VP) run -r typecheck
	@# The distribution supports Python 3.10. The locked workspace that runs the tests starts at 3.11.
	uv run --group test ty check --python-version 3.10 packages/python/src
	uv run --group test ty check --python-version 3.11 packages/python/tests
	uv run --group test pyrefly check --python-version 3.10 packages/python/src
	uv run --group test pyrefly check --python-version 3.11 --search-path packages/python/tests packages/python/tests

test: ## Run Python, browser reader, skill, and example tests.
	$(VP) run -r test
	uv run --group test pytest -q -n $(PYTEST_WORKERS) --dist worksteal \
		--max-worker-restart=0 \
		-m "not application" \
		packages/python/tests
	@$(MAKE) --no-print-directory test-application

test-application: ## Run live notebook recording and host contracts.
	uv run $(APPLICATION_UV_FLAGS) --group test \
		pytest -q -m application packages/python/tests

build: ## Build Python, npm, docs, and example packages.
	@$(MAKE) --no-print-directory docs-examples
	$(VP) run -r build
	test -s apps/docs/.vitepress/dist/llms.txt
	test -s apps/docs/.vitepress/dist/llms-full.txt
	test -s apps/docs/.vitepress/dist/sitemap.xml
	uv build --package marimo-export --clear --no-sources

package: ## Build and verify Python and npm release artifacts.
	rm -rf "$(DIST_DIR)"
	mkdir -p "$(PYTHON_DIST_DIR)/from-sdist" "$(NPM_DIST_DIR)"
	pnpm --filter @marimo-team/marimo-export test:package
	@set -eu; \
		version=$$(node -p 'JSON.parse(require("fs").readFileSync("packages/js/package.json", "utf8")).version'); \
		(cd packages/js && pnpm --config.ignore-scripts=true pack \
			--out "$(NPM_DIST_DIR)/marimo-team-marimo-export-$$version.tgz")
	uv build --package marimo-export --out-dir "$(PYTHON_DIST_DIR)" --no-sources
	uvx twine check "$(PYTHON_DIST_DIR)"/*.whl "$(PYTHON_DIST_DIR)"/*.tar.gz
	uv build --wheel "$(PYTHON_DIST_DIR)"/*.tar.gz \
		--out-dir "$(PYTHON_DIST_DIR)/from-sdist"
	./scripts/verify-dist.sh

docs-build: docs-examples ## Build the public documentation site.
	pnpm --filter @marimo-team/marimo-export-docs build
	test -s apps/docs/.vitepress/dist/llms.txt
	test -s apps/docs/.vitepress/dist/llms-full.txt
	test -s apps/docs/.vitepress/dist/sitemap.xml

docs-examples: ## Build static applications for the documentation site.
	pnpm --filter @marimo-team/marimo-export-docs examples:build

docs-examples-test: ## Load the built documentation example applications in a headless browser.
	pnpm --filter @marimo-team/marimo-export-docs examples:test

docs-serve: ## Serve public documentation through Portless.
	BASE_PATH= $(VP) run --filter @marimo-team/marimo-export-docs dev

check: ## Run the complete local quality gate.
	$(VP) fmt --check $(FORMAT_PATHS)
	uv run ruff format --check $(PYTHON_PATHS)
	@$(MAKE) --no-print-directory lint
	@$(MAKE) --no-print-directory typecheck
	@$(MAKE) --no-print-directory test
	@$(MAKE) --no-print-directory docs-examples
	@$(MAKE) --no-print-directory docs-examples-test
	$(VP) run --filter './apps/**' --filter './examples/**' --fail-if-no-match build
	@$(MAKE) --no-print-directory package
