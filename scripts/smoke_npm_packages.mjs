import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { access, cp, copyFile, mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { isAbsolute, resolve } from "node:path";
import { fileURLToPath } from "node:url";

async function smokePackages(browserDependency, expectedVersion) {
  const browserSpec = await packageSpec(browserDependency);
  const temporaryRoot = await mkdtemp(resolve(tmpdir(), "marimo-export-npm-smoke-"));
  const pnpm = process.platform === "win32" ? "pnpm.cmd" : "pnpm";
  try {
    const root = resolve(temporaryRoot, "pnpm");
    await createConsumer(root, browserSpec);
    await run(pnpm, ["install", "--ignore-scripts"], root);
    await run(process.execPath, ["smoke.mjs", expectedVersion], root);
    process.stdout.write(
      `Verified marimo-export ${expectedVersion} through an isolated pnpm install.\n`,
    );
  } finally {
    await rm(temporaryRoot, { recursive: true, force: true });
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [browserDependency, expectedVersion] = process.argv.slice(2);
  if (browserDependency === undefined || expectedVersion === undefined) {
    throw new Error("Usage: node scripts/smoke_npm_packages.mjs BROWSER_DEPENDENCY VERSION");
  }
  await smokePackages(browserDependency, expectedVersion);
}

async function packageSpec(value) {
  const candidate = isAbsolute(value) ? value : resolve(value);
  try {
    await access(candidate);
  } catch (error) {
    if (error instanceof Object && "code" in error && error.code === "ENOENT") return value;
    throw error;
  }
  return `file:${candidate}`;
}

export async function createConsumer(root, browserSpec) {
  const { packageManager } = JSON.parse(
    await readFile(new URL("../package.json", import.meta.url), "utf8"),
  );
  assert.match(
    packageManager,
    /^pnpm@\d+\.\d+\.\d+(?:\+sha512\.[a-f0-9]+)?$/,
    "The release consumer requires the repository pnpm version pin",
  );
  await mkdir(root);
  await Promise.all([
    writeFile(
      resolve(root, "package.json"),
      `${JSON.stringify(
        {
          name: "marimo-export-release-smoke",
          version: "0.0.0",
          private: true,
          type: "module",
          packageManager,
          dependencies: {
            "@marimo-team/marimo-export": browserSpec,
          },
        },
        null,
        2,
      )}\n`,
    ),
    copyFile(
      new URL("./fixtures/npm-consumer/pnpm-workspace.yaml", import.meta.url),
      resolve(root, "pnpm-workspace.yaml"),
    ),
    cp(
      new URL("../protocols/recording/fixtures/report/", import.meta.url),
      resolve(root, "report"),
      {
        recursive: true,
      },
    ),
    writeFile(
      resolve(root, "smoke.mjs"),
      `import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { isTextMediaType, negotiate, openRecording } from "@marimo-team/marimo-export";
import { parsePortableJson } from "@marimo-team/marimo-export/portable-json";

const require = createRequire(import.meta.url);
assert.equal(require("@marimo-team/marimo-export/package.json").version, process.argv[2]);
const recording = await openRecording("https://example.test/report/", {
  fetch: async url => new Response(await readFile(new URL("." + new URL(url).pathname, import.meta.url))),
});
await recording.verify();
const state = await recording.state("weekly");
const total = await state.read("total", { accept: ["application/json"] });
assert.equal(total.text(), "42");
assert.equal(state.readMeta("total").accepted, "application/json");
assert.equal(negotiate(["*/*"], ["application/json", "*/*"]), 1);
assert.equal(isTextMediaType(total.mimetype), true);
assert.equal(parsePortableJson(total.text()), 42);
`,
    ),
  ]);
}

function run(command, arguments_, cwd) {
  return new Promise((resolvePromise, reject) => {
    const child = spawn(command, arguments_, {
      cwd,
      env: { ...process.env, npm_config_ignore_scripts: "true" },
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stdout = "";
    let stderr = "";
    child.stdout.setEncoding("utf8");
    child.stderr.setEncoding("utf8");
    child.stdout.on("data", (chunk) => {
      stdout += chunk;
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk;
    });
    child.once("error", reject);
    child.once("close", (code, signal) => {
      if (code === 0) {
        resolvePromise(stdout);
        return;
      }
      reject(
        new Error(
          `${command} exited with ${code === null ? `signal ${signal}` : `status ${code}`}.\n${stdout}${stderr}`,
        ),
      );
    });
  });
}
