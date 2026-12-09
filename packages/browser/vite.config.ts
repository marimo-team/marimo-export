import { readFile } from "node:fs/promises";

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
    entry: { index: "src/recording/index.ts", "read-program": "src/read-program.ts" },
    plugins: [
      {
        name: "python-read-program",
        async load(id) {
          if (id.endsWith(".py?raw")) {
            const path = id.slice(0, -4);
            this.addWatchFile(path);
            return `export default ${JSON.stringify(await readFile(path, "utf8"))};`;
          }
        },
        async generateBundle() {
          const sourceRoot = new URL("../python/src/marimo_export/", import.meta.url);
          const sources = await Promise.all(
            ["values.py", "host/_read_program.py"].map((name) =>
              readFile(new URL(name, sourceRoot), "utf8"),
            ),
          );
          this.emitFile({
            type: "asset",
            fileName: "read-program.py",
            source: sources.join("\n").replace(/\r\n?/g, "\n"),
          });
        },
      },
    ],
    dts: {
      eager: true,
    },
    fixedExtension: true,
    format: ["esm"],
    platform: "browser",
    target: "es2022",
  },
});
