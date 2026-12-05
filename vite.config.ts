import cloudflare from "@cloudflare/oxlint-config/vite-plus";
import { defineConfig } from "vite-plus";

const generated = [
  "**/dist/**",
  "**/node_modules/**",
  "packages/python/.pytest_cache/**",
  "protocols/recording/fixtures/**",
];

const docs = "pnpm --filter @marimo-team/marimo-export-docs";
// `vp run -r` also selects the workspace root, whose tasks start these runs.
const members = "vp run --filter '!@marimo-team/marimo-export-workspace'";
const pythonSources = "packages/python skills";

// Tasks run with a clean environment. uv reads its cache directory and Python
// selection from UV_* variables, and the caches below are files that the tools
// rewrite while they read them.
const python = {
  untrackedEnv: ["UV_*"],
  input: [
    { auto: true },
    "!**/__pycache__/**",
    "!**/.hypothesis/**",
    "!**/.pytest_cache/**",
    "!**/.ruff_cache/**",
    "!**/__marimo__/**",
    "!.venv/**",
  ],
  output: [],
};

// The linters list the built site while the docs tasks rewrite it.
const sources = {
  input: [
    { auto: true },
    "!apps/docs/.vitepress/cache/**",
    "!apps/docs/.vitepress/dist/**",
    "!apps/docs/public/examples/**",
    "!examples/*/dist/**",
  ],
};

// pnpm records every script run in this directory.
const pnpmRuns = "!node_modules/.pnpm-task-run-state-v1/**";

export default defineConfig({
  staged: {
    "*": "vp check --fix",
  },
  fmt: {
    ignorePatterns: generated,
    printWidth: 100,
  },
  lint: {
    extends: [cloudflare],
    env: cloudflare.env,
    ignorePatterns: [...cloudflare.ignorePatterns, ...generated],
    jsPlugins: [{ name: "vite-plus", specifier: "vite-plus/oxlint-plugin" }],
    options: {
      denyWarnings: true,
      typeCheck: true,
    },
    rules: {
      "typescript/consistent-type-imports": [
        "error",
        { fixStyle: "separate-type-imports", prefer: "type-imports" },
      ],
      "import/no-cycle": "error",
      "import/no-duplicates": "error",
      "vite-plus/prefer-vite-plus-imports": "error",
    },
    overrides: [
      {
        files: [
          "packages/*/{src,tests}/**/*.{ts,tsx}",
          "examples/*/src/**/*.{ts,tsx}",
          "apps/docs/.vitepress/**/*.{ts,vue}",
        ],
        rules: {
          "no-restricted-imports": [
            "error",
            {
              patterns: [
                {
                  regex: String.raw`^\.{1,2}/.*\.[jt]sx?$`,
                  message: "Use an extensionless relative import for bundled modules.",
                },
              ],
            },
          ],
        },
      },
      {
        files: ["packages/js/src/**/*.ts"],
        rules: { "import/no-nodejs-modules": "error" },
      },
      {
        // DOM nodes, events, and decoded Arrow dates narrow through instanceof.
        files: ["apps/docs/.vitepress/theme/**/*.ts", "examples/*/src/**/*.ts"],
        rules: { "@nkzw/no-instanceof": "off" },
      },
      {
        // Build scripts report progress, and example applications log load failures.
        files: ["apps/docs/scripts/**/*.ts", "examples/*/src/main.ts"],
        rules: { "no-console": "off" },
      },
      {
        // Vue compiles these macros out of <script setup>.
        files: ["**/*.vue"],
        globals: { defineProps: "readonly", withDefaults: "readonly" },
      },
    ],
  },
  run: {
    cache: true,
    tasks: {
      format: {
        command: ["vp fmt", `uv run ruff format ${pythonSources}`],
        cache: false,
      },
      "format:check": {
        command: "vp fmt --check",
        dependsOn: ["format:check:python"],
      },
      "format:check:python": {
        command: `uv run ruff format --check ${pythonSources}`,
        cache: python,
      },
      lint: {
        command:
          "vp lint --deny-warnings apps examples packages scripts tests/model-check vite.config.ts",
        dependsOn: ["lint:python", "lint:unused"],
        cache: sources,
      },
      "lint:python": {
        command: `uv run ruff check ${pythonSources}`,
        cache: python,
      },
      "lint:unused": {
        command: "knip --treat-config-hints-as-errors",
        // Knip resolves the reader's published entry points from its bundle.
        dependsOn: ["@marimo-team/marimo-export#build"],
        cache: sources,
      },
      typecheck: {
        command: `${members} typecheck`,
        dependsOn: ["typecheck:ty", "typecheck:pyrefly"],
      },
      "typecheck:ty": {
        command: [
          "uv run ty check --python-version 3.10 packages/python/src",
          "uv run ty check --python-version 3.11 packages/python/tests",
        ],
        cache: python,
      },
      "typecheck:pyrefly": {
        command: [
          "uv run pyrefly check --python-version 3.10 packages/python/src",
          "uv run pyrefly check --python-version 3.11 --search-path packages/python/tests packages/python/tests",
        ],
        cache: python,
      },
      test: {
        command: `${members} test`,
        dependsOn: ["test:python", "test:application", "test:workspace"],
      },
      // Vite Task sets FORCE_COLOR for its tasks, and the CLI tests compare plain text.
      "test:python": {
        command:
          'NO_COLOR=1 uv run pytest -q -n 4 --dist worksteal --max-worker-restart=0 -m "not application" packages/python/tests',
        cache: python,
      },
      "test:application": {
        command: "NO_COLOR=1 uv run pytest -q -m application packages/python/tests",
        cache: python,
      },
      "test:workspace": {
        command: "node scripts/clean-workspace.ts",
        // The offline install reads the pnpm store that these variables locate.
        cache: { untrackedEnv: ["PNPM_*", "NPM_CONFIG_*", "npm_config_*", "XDG_*"] },
      },
      build: {
        command: `${members} --filter '!@marimo-team/marimo-export-docs' build`,
        dependsOn: ["docs:build"],
      },
      "docs:examples": {
        command: `${docs} examples:build`,
        cache: { untrackedEnv: ["UV_*"], input: [{ auto: true }, pnpmRuns] },
      },
      "docs:build": {
        command: `${docs} build`,
        dependsOn: ["docs:examples"],
        cache: { env: ["BASE_PATH"], input: [{ auto: true }, pnpmRuns] },
      },
      "docs:smoke": {
        command: [`${docs} exec playwright install --only-shell chromium`, `${docs} examples:test`],
        dependsOn: ["docs:examples"],
        cache: { input: [{ auto: true }, pnpmRuns] },
      },
      "docs:dev": {
        command: `${docs} dev`,
        cache: false,
      },
      package: {
        command: "node scripts/package.ts",
        dependsOn: ["@marimo-team/marimo-export#build"],
        cache: { untrackedEnv: ["UV_*"] },
      },
      ready: {
        command: "node --eval \"console.log('marimo-export is ready.')\"",
        dependsOn: ["format:check", "lint", "typecheck", "test", "build", "docs:smoke", "package"],
        cache: false,
      },
    },
  },
});
