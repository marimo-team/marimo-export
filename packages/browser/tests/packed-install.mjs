import assert from "node:assert/strict";
import { execFile as execFileCallback } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execFile = promisify(execFileCallback);
const packageRoot = fileURLToPath(new URL("..", import.meta.url));
const root = await mkdtemp(join(tmpdir(), "marimo-export-browser-package-"));
const pnpm = process.platform === "win32" ? "pnpm.cmd" : "pnpm";
const tarball = join(root, "marimo-export.tgz");

const app = `import { openRecording } from "@marimo-team/marimo-export";
import type { Recording } from "@marimo-team/marimo-export/recording";

const recording: Recording = await openRecording("./recording/");
const state = await recording.state("weekly");
const total = await recording.media(state.reads.total!.media);
document.getElementById("app")!.textContent = new TextDecoder().decode(total);
`;

try {
  await execFile(pnpm, ["--config.ignore-scripts=true", "pack", "--out", tarball], {
    cwd: packageRoot,
  });
  await Promise.all([
    writeFile(
      join(root, "package.json"),
      JSON.stringify({
        name: "recording-reader-consumer",
        private: true,
        type: "module",
        dependencies: { "@marimo-team/marimo-export": "file:marimo-export.tgz" },
        devDependencies: { typescript: "6.0.3", vite: "8.1.3" },
      }),
    ),
    writeFile(
      join(root, "tsconfig.json"),
      JSON.stringify({
        compilerOptions: {
          target: "ES2022",
          module: "ESNext",
          moduleResolution: "Bundler",
          lib: ["ES2022", "DOM", "DOM.Iterable"],
          strict: true,
          noEmit: true,
          exactOptionalPropertyTypes: true,
          noUncheckedIndexedAccess: true,
          verbatimModuleSyntax: true,
        },
        include: ["src.ts"],
      }),
    ),
    writeFile(
      join(root, "index.html"),
      '<!doctype html><main id="app"></main><script type="module" src="./src.ts"></script>',
    ),
    writeFile(join(root, "src.ts"), app),
  ]);
  await execFile(pnpm, ["install", "--ignore-scripts"], { cwd: root });
  await execFile(pnpm, ["exec", "tsc", "--noEmit"], { cwd: root });
  await execFile(pnpm, ["exec", "vite", "build"], { cwd: root });
  const fixture = fileURLToPath(
    new URL("../../../protocols/recording/fixtures/report/", import.meta.url),
  );
  const { stdout } = await execFile(
    process.execPath,
    [
      "--input-type=module",
      "-e",
      `
      import { readFile } from "node:fs/promises";
      import { join } from "node:path";
      import { openRecording } from "@marimo-team/marimo-export/recording";
      const root = process.argv[1];
      const recording = await openRecording("https://example.test/", {
        fetch: async (url) => new Response(await readFile(join(root, url.pathname))),
      });
      await recording.verify();
      console.log(new TextDecoder().decode(await recording.media((await recording.state()).reads.total.media)));
    `,
      fixture,
    ],
    { cwd: root },
  );
  assert.equal(stdout.trim(), "42");
  const installed = JSON.parse(
    await readFile(join(root, "node_modules/@marimo-team/marimo-export/package.json"), "utf8"),
  );
  const source = JSON.parse(await readFile(join(packageRoot, "package.json"), "utf8"));
  assert.equal(installed.version, source.version);
  process.stdout.write("Packed recording reader verified.\n");
} finally {
  await rm(root, { recursive: true, force: true });
}
