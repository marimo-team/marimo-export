import assert from "node:assert/strict";
import { execFile as execFileCallback } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execFile = promisify(execFileCallback);
const packageRoot = fileURLToPath(new URL("..", import.meta.url));
const root = await mkdtemp(join(tmpdir(), "marimo-export-js-package-"));
const pnpm = process.platform === "win32" ? "pnpm.cmd" : "pnpm";
const tarball = join(root, "marimo-export.tgz");

const app = `import {
  isTextMediaType,
  negotiate,
  openRecording,
  RecordingError,
  valueKey,
} from "@marimo-team/marimo-export";
import type { Recording, RecordingLoader, State } from "@marimo-team/marimo-export";
import { parsePortableJson, portableJsonObject } from "@marimo-team/marimo-export/portable-json";
import {
  buildReadCode,
  type ReadProgramRequest,
} from "@marimo-team/marimo-export/internal/read-program";

export const scratchCode = (request: ReadProgramRequest) =>
  buildReadCode(request, { transform: { source: "lambda rows: rows[:10]" }, rules: [] });
export const parseCheck = (text: string) => portableJsonObject(parsePortableJson(text));
export const loaderTypeCheck = (loader: RecordingLoader) => openRecording(loader);
export const keyCheck = valueKey({ days: 7 });
export const errorCheck = new RecordingError("not-found", "missing");

const recording: Recording = await openRecording("./recording/");
const state: State = await recording.state("weekly");
const total = await state.read("total", { accept: ["application/json"] });
const chosen: number | undefined = negotiate(["application/json"], [state.readMeta("total")!.accepted]);
document.getElementById("app")!.textContent = isTextMediaType(total.mimetype) ? total.text() : String(chosen);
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
  await execFile(pnpm, ["exec", "tsc", "--module", "NodeNext", "--moduleResolution", "NodeNext"], {
    cwd: root,
  });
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
      import assert from "node:assert/strict";
      import { readFile } from "node:fs/promises";
      import { join } from "node:path";
      import { openRecording } from "@marimo-team/marimo-export";
      import { parsePortableJson } from "@marimo-team/marimo-export/portable-json";
      const root = process.argv[1];
      const recording = await openRecording("https://example.test/", {
        fetch: async (url) => new Response(await readFile(join(root, url.pathname))),
      });
      await recording.verify();
      const state = await recording.state();
      const total = await state.read("total", { accept: ["application/json"] });
      assert.equal(parsePortableJson(total.text()), 42);
      assert.equal(state.readMeta("total").accepted, "application/json");
      console.log(total.text());
    `,
      fixture,
    ],
    { cwd: root },
  );
  assert.equal(stdout.trim(), "42");
  const token = `market's "quoted"\n東京\\value`;
  const request = {
    nonce: "read-1",
    name: "report",
    tokens: [token],
    accept: ["application/json"],
    size: null,
    limit: 1024,
    start: 0,
    slice: 1024,
  };
  await writeFile(join(root, "request.json"), JSON.stringify(request));
  await execFile(
    process.execPath,
    [
      "--input-type=module",
      "-e",
      `
      import assert from "node:assert/strict";
      import { readFile, writeFile } from "node:fs/promises";
      import {
        buildReadCode,
        readProgramSource,
      } from "@marimo-team/marimo-export/internal/read-program";
      const source = new URL(
        import.meta.resolve("@marimo-team/marimo-export/internal/read-program.py"),
      );
      assert.equal(await readFile(source, "utf8"), readProgramSource);
      const request = JSON.parse(await readFile("request.json", "utf8"));
      await writeFile("scratch.py", buildReadCode(request));
      await writeFile("program.py", readProgramSource);
      `,
    ],
    { cwd: root },
  );
  const python = `
import ast
import base64
import json
import sys
from pathlib import Path

from marimo_export.host import read_program_source

root = Path(sys.argv[1])
assert (root / "program.py").read_bytes() == read_program_source().encode("utf-8")
request = json.loads((root / "request.json").read_text(encoding="utf-8"))
namespace = {"report": {request["tokens"][0]: 9223372036854775809}}
tree = ast.parse((root / "scratch.py").read_text(encoding="utf-8"))
last = tree.body.pop()
assert isinstance(last, ast.Expr)
exec(compile(tree, "<scratch>", "exec"), namespace)
result = eval(compile(ast.Expression(last.value), "<scratch>", "eval"), namespace)
mime, data = result._mime_()
assert mime == "application/json"
envelope = json.loads(data)
assert envelope["read"] == "read-1"
assert envelope["kind"] == "bytes"
assert base64.b64decode(envelope["data"]) == b"9223372036854775809"
`;
  await execFile(
    "uv",
    ["run", "--locked", "--package", "marimo-export", "python", "-c", python, root],
    {
      cwd: fileURLToPath(new URL("../../..", import.meta.url)),
    },
  );
  const installed = JSON.parse(
    await readFile(join(root, "node_modules/@marimo-team/marimo-export/package.json"), "utf8"),
  );
  const source = JSON.parse(await readFile(join(packageRoot, "package.json"), "utf8"));
  assert.equal(installed.version, source.version);
  assert.equal("./recording" in installed.exports, false);
  assert.equal("./read-program" in installed.exports, false);
  process.stdout.write("Packed recording reader verified.\n");
} finally {
  await rm(root, { recursive: true, force: true });
}
