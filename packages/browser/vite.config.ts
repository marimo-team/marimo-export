import { defineConfig } from "vite-plus";

export default defineConfig({
  fmt: {
    printWidth: 100,
  },
  pack: {
    deps: {
      alwaysBundle: ["@marimo-team/portable-json"],
      dts: {
        alwaysBundle: ["@marimo-team/portable-json"],
      },
    },
    entry: ["src/recording/index.ts"],
    dts: {
      eager: true,
    },
    fixedExtension: true,
    format: ["esm"],
    platform: "browser",
    target: "es2022",
  },
});
