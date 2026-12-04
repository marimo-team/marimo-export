import cloudflare from "@cloudflare/oxlint-config/vite-plus";
import { defineConfig } from "vite-plus";

const generated = [
  "**/dist/**",
  "**/node_modules/**",
  "packages/python/.pytest_cache/**",
  "protocols/recording/fixtures/**",
];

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
  },
});
