import { fileURLToPath } from "node:url";

import { Console, Effect, FileSystem, Path, Schema } from "effect";

import { ArtifactError, NPM_PACKAGE } from "./artifacts.ts";
import { run } from "./process.ts";

export const repositoryRoot = fileURLToPath(new URL("../..", import.meta.url));

const INSTALLED_PACKAGE_CHECK = "packages/python/tests/smoke_installed.py";

// pnpm records installation metadata in this file, and it can only update block-style YAML.
const CONSUMER_WORKSPACE = `packages:
  - "."
minimumReleaseAgeExclude:
  - "@marimo-team/*"
`;

// A browser application that type-checks against every public entry point.
const CONSUMER_APP = `import {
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

const CONSUMER_PAGE =
  '<!doctype html><main id="app"></main><script type="module" src="./src.ts"></script>';

const CONSUMER_TSCONFIG = {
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
};

const CONSUMER_TOOLS = { typescript: "6.0.3", vite: "8.1.3" };

// A Node.js reader of the shared report recording.
const CONSUMER_CHECK = `import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { isTextMediaType, negotiate, openRecording } from "@marimo-team/marimo-export";
import { readProgramSource } from "@marimo-team/marimo-export/internal/read-program";
import { parsePortableJson } from "@marimo-team/marimo-export/portable-json";

const require = createRequire(import.meta.url);
assert.equal(require("@marimo-team/marimo-export/package.json").version, process.argv[2]);
const recording = await openRecording("https://example.test/report/", {
  fetch: async (url) =>
    new Response(await readFile(new URL("." + new URL(url).pathname, import.meta.url))),
});
await recording.verify();
const state = await recording.state("weekly");
const total = await state.read("total", { accept: ["application/json"] });
assert.equal(total.text(), "42");
assert.equal(state.readMeta("total").accepted, "application/json");
assert.equal(negotiate(["*/*"], ["application/json", "*/*"]), 1);
assert.equal(isTextMediaType(total.mimetype), true);
assert.equal(parsePortableJson(total.text()), 42);
const program = new URL(import.meta.resolve("@marimo-team/marimo-export/internal/read-program.py"));
assert.equal(await readFile(program, "utf8"), readProgramSource);
`;

/**
 * Runs the installed-package check in an isolated uv environment. `requirement`
 * is a wheel path or a `marimo-export==X.Y.Z` specifier.
 */
export const smokePython = Effect.fn("smokePython")(function* (
  requirement: string,
  uvArgs: ReadonlyArray<string>,
  checkArgs: ReadonlyArray<string>,
) {
  yield* run(
    "uv",
    [
      "run",
      "--no-project",
      "--isolated",
      "--no-cache",
      ...uvArgs,
      "--with",
      requirement,
      "python",
      INSTALLED_PACKAGE_CHECK,
      ...checkArgs,
    ],
    { cwd: repositoryRoot, env: { UV_NO_CONFIG: "1" } },
  );
});

/**
 * Installs the npm package into a fresh pnpm project, type-checks and bundles a
 * browser application against it, and reads the shared report recording through
 * it in Node.js. `dependency` is a tarball path or a published version.
 */
export const smokeNpm = Effect.fn("smokeNpm")(function* (dependency: string, version: string) {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const { packageManager } = yield* fs
    .readFileString(path.join(repositoryRoot, "package.json"))
    .pipe(
      Effect.flatMap(
        Schema.decodeUnknownEffect(
          Schema.fromJsonString(Schema.Struct({ packageManager: Schema.String })),
        ),
      ),
    );
  if (!/^pnpm@\d+\.\d+\.\d+(?:\+sha512\.[a-f0-9]+)?$/.test(packageManager)) {
    return yield* new ArtifactError({
      message: "The npm consumer requires the repository pnpm version pin",
    });
  }
  const local = yield* fs.exists(dependency);
  const consumer = yield* fs.makeTempDirectoryScoped({ prefix: "marimo-export-npm-smoke-" });
  yield* fs.writeFileString(
    path.join(consumer, "package.json"),
    `${JSON.stringify(
      {
        name: "marimo-export-release-smoke",
        version: "0.0.0",
        private: true,
        type: "module",
        packageManager,
        dependencies: {
          [NPM_PACKAGE]: local ? `file:${path.resolve(dependency)}` : dependency,
        },
        devDependencies: CONSUMER_TOOLS,
      },
      null,
      2,
    )}\n`,
  );
  yield* fs.writeFileString(path.join(consumer, "pnpm-workspace.yaml"), CONSUMER_WORKSPACE);
  yield* fs.writeFileString(
    path.join(consumer, "tsconfig.json"),
    JSON.stringify(CONSUMER_TSCONFIG),
  );
  yield* fs.writeFileString(path.join(consumer, "index.html"), CONSUMER_PAGE);
  yield* fs.writeFileString(path.join(consumer, "src.ts"), CONSUMER_APP);
  yield* fs.writeFileString(path.join(consumer, "smoke.js"), CONSUMER_CHECK);
  yield* fs.copy(
    path.join(repositoryRoot, "protocols/recording/fixtures/report"),
    path.join(consumer, "report"),
  );
  const options = { cwd: consumer, env: { npm_config_ignore_scripts: "true" } };
  yield* run("pnpm", ["install", "--ignore-scripts"], options);
  yield* run("pnpm", ["exec", "tsc"], options);
  yield* run(
    "pnpm",
    ["exec", "tsc", "--module", "NodeNext", "--moduleResolution", "NodeNext"],
    options,
  );
  yield* run("pnpm", ["exec", "vite", "build"], options);
  yield* run(process.execPath, ["smoke.js", version], options);
  yield* Console.log(`Verified ${NPM_PACKAGE} ${version} through an isolated pnpm install.`);
}, Effect.scoped);
