#!/usr/bin/env node

import { runMain } from "@effect/platform-node/NodeRuntime";
import { layer as nodeServices } from "@effect/platform-node/NodeServices";
import { Console, Effect, FileSystem, Path, Schema } from "effect";
import { Command, Flag } from "effect/cli";

import {
  ArtifactError,
  NPM_PACKAGE,
  artifactNames,
  decodeText,
  readTarGzip,
  readZip,
  releaseVersion,
  sha256,
} from "./lib/artifacts.ts";
import { run } from "./lib/process.ts";
import { repositoryRoot, smokeNpm, smokePython } from "./lib/smoke.ts";
import { npmVersion } from "./version.ts";

const REPOSITORY_URL = "git+https://github.com/marimo-team/marimo-export.git";
const UNPUBLISHED_SOURCES = ["catalog:", "file:", "link:", "workspace:"];

type Files = ReadonlyMap<string, Uint8Array>;

const fail = (message: string) => new ArtifactError({ message });

const sameBytes = (left: Uint8Array | undefined, right: Uint8Array): boolean =>
  left !== undefined && sha256(left) === sha256(right);

const Sources = Schema.optional(Schema.Record(Schema.String, Schema.String));

const TarballManifest = Schema.Struct({
  name: Schema.Literal(NPM_PACKAGE),
  version: Schema.String,
  publishConfig: Schema.Unknown,
  repository: Schema.Unknown,
  exports: Schema.Unknown,
  dependencies: Sources,
  optionalDependencies: Sources,
  peerDependencies: Sources,
});

const PUBLISH_CONFIG = Schema.Struct({ access: Schema.Literal("public") });

const REPOSITORY = Schema.Struct({
  type: Schema.Literal("git"),
  url: Schema.Literal(REPOSITORY_URL),
  directory: Schema.Literal("packages/js"),
});

/** Whether `value` is an object with exactly the fields of `schema`. */
const matches = (schema: Schema.Struct<Schema.Struct.Fields>, value: unknown): boolean =>
  Schema.is(schema)(value) &&
  typeof value === "object" &&
  value !== null &&
  Object.keys(value).length === Object.keys(schema.fields).length;

const single = Effect.fn(function* (names: ReadonlyArray<string>, label: string) {
  const [name, ...others] = names;
  if (name === undefined || others.length > 0) {
    return yield* fail(`Expected one ${label}, found ${names.length}`);
  }
  return name;
});

/** Splits Python core metadata into its first header values and its description. */
const parseMetadata = (bytes: Uint8Array) => {
  const source = decodeText(bytes).replaceAll("\r\n", "\n");
  const boundary = source.indexOf("\n\n");
  const headers = new Map<string, string>();
  for (const line of (boundary === -1 ? source : source.slice(0, boundary)).split("\n")) {
    const [, name, value] = /^([A-Za-z-]+):\s*(.*)$/.exec(line) ?? [];
    if (name !== undefined && value !== undefined && !headers.has(name)) {
      headers.set(name, value);
    }
  }
  return { headers, description: boundary === -1 ? "" : source.slice(boundary + 2) };
};

/** Reads `entry_points.txt` into its sections. */
const parseEntryPoints = (bytes: Uint8Array) => {
  const sections = new Map<string, Map<string, string>>();
  let entries: Map<string, string> | undefined;
  for (const line of decodeText(bytes).split(/\r?\n/)) {
    const [, section] = /^\[(.+)\]$/.exec(line.trim()) ?? [];
    const [, name, target] = /^([^=#;]+?)\s*=\s*(.+)$/.exec(line.trim()) ?? [];
    if (section !== undefined) {
      entries = new Map();
      sections.set(section, entries);
    } else if (name !== undefined && target !== undefined) {
      entries?.set(name, target);
    }
  }
  return sections;
};

const verifyDistributionFiles = Effect.fn(function* (name: string, files: Files) {
  const tests = [...files.keys()].filter((path) => path.split("/").includes("tests"));
  if (tests.length > 0) {
    return yield* fail(`${name} contains test files: ${tests.join(", ")}`);
  }
});

const verifyWheel = Effect.fn(function* (
  name: string,
  files: Files,
  version: string,
  readme: Uint8Array,
) {
  const paths = [...files.keys()];
  const generated = paths.filter(
    (path) =>
      path.includes(".agent-plugin/") && (path.includes("/__pycache__/") || /\.py[co]$/.test(path)),
  );
  if (generated.length > 0) {
    return yield* fail(`${name} contains generated Agent Plugin files: ${generated.join(", ")}`);
  }
  yield* verifyDistributionFiles(name, files);
  const metadataPath = yield* single(
    paths.filter((path) => path.endsWith(".dist-info/METADATA")),
    `METADATA record in ${name}`,
  );
  const { headers, description } = parseMetadata(files.get(metadataPath) ?? new Uint8Array());
  if (headers.get("Name") !== "marimo-export" || headers.get("Version") !== version) {
    return yield* fail(`${name} contains unexpected Python package metadata`);
  }
  if (headers.get("Description-Content-Type") !== "text/markdown") {
    return yield* fail(`${name} must publish its README as Markdown`);
  }
  if (description.trim() !== decodeText(readme).replaceAll("\r\n", "\n").trim()) {
    return yield* fail(`${name} contains an unexpected package README`);
  }
  const entryPointsPath = yield* single(
    paths.filter((path) => path.endsWith(".dist-info/entry_points.txt")),
    `entry_points.txt in ${name}`,
  );
  const entryPoints = parseEntryPoints(files.get(entryPointsPath) ?? new Uint8Array());
  if (entryPoints.get("console_scripts")?.get("marimo-export") !== "marimo_export.cli:main") {
    return yield* fail(`${name} has no marimo-export console entry point`);
  }
  if ([...entryPoints.keys()].some((group) => group.startsWith("marimo."))) {
    return yield* fail(`${name} registers an entry point in the external marimo host`);
  }
});

const verifySdist = Effect.fn(function* (
  name: string,
  files: Files,
  version: string,
  readme: Uint8Array,
) {
  const paths = [...files.keys()];
  yield* verifyDistributionFiles(name, files);
  yield* single(
    paths.filter((path) => path.endsWith("/pyproject.toml")),
    `pyproject.toml in ${name}`,
  );
  const metadataPath = yield* single(
    paths.filter((path) => path.endsWith("/PKG-INFO")),
    `PKG-INFO in ${name}`,
  );
  const { headers } = parseMetadata(files.get(metadataPath) ?? new Uint8Array());
  if (headers.get("Version") !== version) {
    return yield* fail(`${name} contains the wrong Python package version`);
  }
  const readmePath = yield* single(
    paths.filter((path) => path.endsWith("/README.md")),
    `README.md in ${name}`,
  );
  if (!sameBytes(files.get(readmePath), readme)) {
    return yield* fail(`${name} contains an unexpected package README`);
  }
});

const exportTargets = (value: unknown): Effect.Effect<ReadonlyArray<string>, ArtifactError> => {
  if (typeof value === "string") {
    return Effect.succeed([value]);
  }
  if (typeof value === "object" && value !== null && !Array.isArray(value)) {
    return Effect.forEach(Object.values(value), exportTargets).pipe(
      Effect.map((targets) => targets.flat()),
    );
  }
  return Effect.fail(fail("npm package exports must contain strings or condition objects"));
};

const verifyTarball = Effect.fn(function* (
  name: string,
  files: Files,
  version: string,
  readme: Uint8Array,
) {
  const manifestBytes = files.get("package/package.json");
  if (manifestBytes === undefined) {
    return yield* fail(`${name} has no package.json`);
  }
  const manifest = yield* Schema.decodeUnknownEffect(Schema.fromJsonString(TarballManifest))(
    decodeText(manifestBytes),
  ).pipe(Effect.mapError(() => fail(`${name} contains unexpected npm package metadata`)));
  if (manifest.version !== version) {
    return yield* fail(`${name} contains unexpected npm package metadata`);
  }
  if (!matches(PUBLISH_CONFIG, manifest.publishConfig)) {
    return yield* fail(`${name} must publish as a public package`);
  }
  if (!matches(REPOSITORY, manifest.repository)) {
    return yield* fail(`${name} has unexpected repository metadata`);
  }
  const dependencies = [
    manifest.dependencies,
    manifest.optionalDependencies,
    manifest.peerDependencies,
  ].flatMap((sources) => Object.entries(sources ?? {}));
  if (dependencies.some(([dependency]) => dependency === "@marimo-team/portable-json")) {
    return yield* fail(`${name} must bundle its portable JSON implementation`);
  }
  const unresolved = [...files].flatMap(([path, bytes]) =>
    /\.(?:mjs|d\.mts)$/.test(path) && decodeText(bytes).includes("@marimo-team/portable-json")
      ? [path]
      : [],
  );
  if (unresolved.length > 0) {
    return yield* fail(
      `${name} contains unresolved portable JSON imports: ${unresolved.join(", ")}`,
    );
  }
  const unpublished = dependencies.flatMap(([, source]) =>
    UNPUBLISHED_SOURCES.some((prefix) => source.startsWith(prefix)) ? [source] : [],
  );
  if (unpublished.length > 0) {
    return yield* fail(
      `${name} contains unpublished dependency sources: ${unpublished.join(", ")}`,
    );
  }
  for (const target of yield* exportTargets(manifest.exports)) {
    if (!files.has(`package/${target.replace(/^\.\//, "")}`)) {
      return yield* fail(`${name} does not contain export target ${target}`);
    }
  }
  if (!sameBytes(files.get("package/README.md"), readme)) {
    return yield* fail(`${name} contains an unexpected package README`);
  }
});

/** The file contents of a wheel apart from RECORD, which lists archive hashes per build. */
const payload = (files: Files): string =>
  [...files]
    .flatMap(([file, bytes]) => (file.endsWith("/RECORD") ? [] : [`${sha256(bytes)}  ${file}`]))
    .sort()
    .join("\n");

/**
 * Verifies the artifacts under `<root>/dist` against the package sources and
 * writes their SHA-256 manifest.
 */
export const verifyArtifacts = Effect.fn("verifyArtifacts")(function* (root: string) {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const version = yield* releaseVersion(root);
  const names = artifactNames(version);
  const dist = path.join(root, "dist");
  const read = (...segments: ReadonlyArray<string>) =>
    fs
      .readFile(path.join(dist, ...segments))
      .pipe(
        Effect.mapError(() =>
          fail(`Release artifact is missing: ${path.join("dist", ...segments)}`),
        ),
      );
  const [wheel, rebuiltWheel, sdist, tarball] = yield* Effect.all([
    read("python", names.wheel),
    read("python", "from-sdist", names.wheel),
    read("python", names.sdist),
    read("npm", names.tarball),
  ]);
  const pythonReadme = yield* fs.readFile(path.join(root, "packages/python/README.md"));
  const npmReadme = yield* fs.readFile(path.join(root, "packages/js/README.md"));

  const wheelFiles = readZip(wheel);
  const rebuiltFiles = readZip(rebuiltWheel);
  yield* verifyWheel(names.wheel, wheelFiles, version, pythonReadme);
  yield* verifyWheel(`from-sdist/${names.wheel}`, rebuiltFiles, version, pythonReadme);
  yield* verifySdist(names.sdist, readTarGzip(sdist), version, pythonReadme);
  if (payload(wheelFiles) !== payload(rebuiltFiles)) {
    return yield* fail("The direct and source-rebuilt wheels contain different payloads");
  }
  yield* verifyTarball(names.tarball, readTarGzip(tarball), npmVersion(version), npmReadme);
  yield* Console.log(`Verified coordinated marimo-export ${version} release artifacts.`);

  const checksums = [
    [names.tarball, tarball],
    [names.wheel, wheel],
    [names.sdist, sdist],
  ] as const;
  yield* fs.writeFileString(
    path.join(dist, names.checksums),
    checksums.map(([name, bytes]) => `${sha256(bytes)}  ${name}\n`).join(""),
  );
  yield* Console.log(`Wrote ${path.join("dist", names.checksums)}.`);
  return { version, names };
});

/** Builds, verifies, and installs the Python and npm release artifacts. */
const buildArtifacts = Effect.fn("buildArtifacts")(function* () {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const root = repositoryRoot;
  const names = artifactNames(yield* releaseVersion(root));
  const dist = path.join(root, "dist");
  const python = path.join(dist, "python");
  const rebuilt = path.join(python, "from-sdist");
  const tarball = path.join(dist, "npm", names.tarball);

  yield* fs.remove(dist, { recursive: true, force: true });
  yield* fs.makeDirectory(rebuilt, { recursive: true });
  yield* fs.makeDirectory(path.dirname(tarball), { recursive: true });

  // The package task builds the bundle first. This pack archives it and skips lifecycle scripts.
  yield* run("pnpm", ["--config.ignore-scripts=true", "pack", "--out", tarball], {
    cwd: path.join(root, "packages/js"),
  });
  yield* run("uv", ["build", "--package", "marimo-export", "--out-dir", python, "--no-sources"], {
    cwd: root,
  });
  const wheel = path.join(python, names.wheel);
  const sdist = path.join(python, names.sdist);
  yield* run("uvx", ["twine", "check", wheel, sdist], { cwd: root });
  yield* run("uv", ["build", "--wheel", sdist, "--out-dir", rebuilt], { cwd: root });

  const { version } = yield* verifyArtifacts(root);
  for (const candidate of [wheel, path.join(rebuilt, names.wheel)]) {
    yield* smokePython(
      candidate,
      [],
      ["--expected-version", version, "--browser-package", tarball],
    );
  }
  yield* smokeNpm(tarball, npmVersion(version));
});

const verifyCommand = Command.make(
  "verify",
  {
    root: Flag.String("root").pipe(
      Flag.withDescription("Repository root that holds dist/ and the package sources."),
      Flag.withDefault(repositoryRoot),
    ),
  },
  ({ root }) => verifyArtifacts(root),
).pipe(Command.withDescription("Verify the artifacts in dist/ and write their SHA-256 manifest."));

export const packageCommand = Command.make("package", {}, () => buildArtifacts()).pipe(
  Command.withDescription(
    "Build the Python and npm release artifacts into dist/, verify them, and install each one in a fresh consumer.",
  ),
  Command.withSubcommands([verifyCommand]),
);

if (import.meta.main) {
  Command.run(packageCommand, { version: "0.0.0" }).pipe(Effect.provide(nodeServices), runMain);
}
