import { createHash } from "node:crypto";

import { layer as nodeServices } from "@effect/platform-node/NodeServices";
import { expect, layer } from "@effect/vitest";
import { Effect, FileSystem, Layer, Path } from "effect";
import { Command } from "effect/cli";
import { strToU8, zipSync } from "fflate";
import { createTarGzip } from "nanotar";

import { commands } from "./lib/testing.ts";
import { packageCommand } from "./package.ts";

const PYTHON_README = "# marimo-export\n\nRecord notebook states.\n";
const NPM_README = "# @marimo-team/marimo-export\n\nRead a recording.\n";

type Files = Record<string, string>;

const wheelFiles = (version: string) => ({
  "marimo_export/__init__.py": `__version__ = "${version}"\n`,
  "marimo_export/cli.py": "def main() -> None: ...\n",
  [`marimo_export-${version}.dist-info/METADATA`]: `Metadata-Version: 2.4\nName: marimo-export\nVersion: ${version}\nDescription-Content-Type: text/markdown\n\n${PYTHON_README}`,
  [`marimo_export-${version}.dist-info/entry_points.txt`]:
    "[console_scripts]\nmarimo-export = marimo_export.cli:main\n",
  [`marimo_export-${version}.dist-info/RECORD`]: "direct build\n",
});

const sdistFiles = (version: string) => ({
  [`marimo_export-${version}/pyproject.toml`]: `[project]\nname = "marimo-export"\nversion = "${version}"\n`,
  [`marimo_export-${version}/PKG-INFO`]: `Metadata-Version: 2.4\nName: marimo-export\nVersion: ${version}\n`,
  [`marimo_export-${version}/README.md`]: PYTHON_README,
  [`marimo_export-${version}/src/marimo_export/__init__.py`]: `__version__ = "${version}"\n`,
});

const tarballManifest = (version: string) => ({
  name: "@marimo-team/marimo-export",
  version,
  publishConfig: { access: "public" },
  repository: {
    type: "git",
    url: "git+https://github.com/marimo-team/marimo-export.git",
    directory: "packages/js",
  },
  exports: {
    ".": { types: "./dist/index.d.mts", default: "./dist/index.mjs" },
    "./package.json": "./package.json",
  },
  dependencies: { "apache-arrow": "^21.0.0" },
});

interface ManifestChange {
  readonly publishConfig?: { readonly access: string };
  readonly repository?: { readonly type: string; readonly url: string };
  readonly dependencies?: Readonly<Record<string, string>>;
}

const tarballFiles = (version: string, manifest: ManifestChange = {}) => ({
  "package/package.json": JSON.stringify({ ...tarballManifest(version), ...manifest }),
  "package/README.md": NPM_README,
  "package/dist/index.mjs": "export const openRecording = () => {};\n",
  "package/dist/index.d.mts": "export declare const openRecording: () => void;\n",
});

interface Artifacts {
  wheel: Files;
  rebuiltWheel: Files;
  sdist: Files;
  tarball: Files;
}

const artifacts = (version: string, npm = version): Artifacts => ({
  wheel: wheelFiles(version),
  rebuiltWheel: {
    ...wheelFiles(version),
    [`marimo_export-${version}.dist-info/RECORD`]: "source build\n",
  },
  sdist: sdistFiles(version),
  tarball: tarballFiles(npm),
});

const zip = (files: Files) =>
  zipSync(Object.fromEntries(Object.entries(files).map(([name, text]) => [name, strToU8(text)])));

const tarGzip = (files: Files) =>
  createTarGzip(Object.entries(files).map(([name, data]) => ({ name, data })));

const sha256 = (bytes: Uint8Array) => createHash("sha256").update(bytes).digest("hex");

/**
 * Writes a repository root with `dist/` artifacts and runs `package verify`
 * against it. Each `null` artifact stays absent.
 */
const verify = Effect.fn(function* (
  version: string,
  built: { readonly [Name in keyof Artifacts]: Files | null },
) {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const root = yield* fs.makeTempDirectoryScoped({ prefix: "marimo-export-package-" });
  const npm = version.replace(".dev", "-dev.");
  const names = {
    wheel: `python/marimo_export-${version}-py3-none-any.whl`,
    rebuiltWheel: `python/from-sdist/marimo_export-${version}-py3-none-any.whl`,
    sdist: `python/marimo_export-${version}.tar.gz`,
    tarball: `npm/marimo-team-marimo-export-${npm}.tgz`,
  };
  const bytes = {
    wheel: built.wheel && zip(built.wheel),
    rebuiltWheel: built.rebuiltWheel && zip(built.rebuiltWheel),
    sdist: built.sdist && (yield* Effect.promise(() => tarGzip(built.sdist ?? {}))),
    tarball: built.tarball && (yield* Effect.promise(() => tarGzip(built.tarball ?? {}))),
  };
  for (const directory of [
    "dist/python/from-sdist",
    "dist/npm",
    "packages/python",
    "packages/js",
  ]) {
    yield* fs.makeDirectory(path.join(root, directory), { recursive: true });
  }
  yield* fs.writeFileString(path.join(root, "packages/python/README.md"), PYTHON_README);
  yield* fs.writeFileString(path.join(root, "packages/js/README.md"), NPM_README);
  for (const key of ["wheel", "rebuiltWheel", "sdist", "tarball"] as const) {
    const content = bytes[key];
    if (content !== null) {
      yield* fs.writeFile(path.join(root, "dist", names[key]), content);
    }
  }
  yield* Command.runWith(packageCommand, { version: "0.0.0" })(["verify", "--root", root]).pipe(
    Effect.provide(
      Layer.merge(
        nodeServices,
        commands(() => ({ stdout: JSON.stringify({ version }) })),
      ),
    ),
  );
  const checksums = (name: string) =>
    fs.readFileString(path.join(root, "dist", name)).pipe(Effect.orElseSucceed(() => null));
  return { bytes, checksums };
});

const rejection = (version: string, built: Parameters<typeof verify>[1]) =>
  verify(version, built).pipe(
    Effect.flip,
    Effect.map((error) => (error instanceof Error ? error.message : String(error))),
  );

layer(nodeServices)("package verify", (it) => {
  it.effect("writes the release checksum manifest for matching artifacts", () =>
    Effect.gen(function* () {
      const { bytes, checksums } = yield* verify("1.2.3", artifacts("1.2.3"));

      expect(yield* checksums("SHA256SUMS")).toBe(
        `${sha256(bytes.tarball ?? new Uint8Array())}  marimo-team-marimo-export-1.2.3.tgz\n` +
          `${sha256(bytes.wheel ?? new Uint8Array())}  marimo_export-1.2.3-py3-none-any.whl\n` +
          `${sha256(bytes.sdist ?? new Uint8Array())}  marimo_export-1.2.3.tar.gz\n`,
      );
    }),
  );

  it.effect("names a preview manifest after its build", () =>
    Effect.gen(function* () {
      const { checksums } = yield* verify("1.2.4.dev3", artifacts("1.2.4.dev3", "1.2.4-dev.3"));

      expect(yield* checksums("marimo-export-1.2.4.dev3-SHA256SUMS")).toContain(
        "  marimo-team-marimo-export-1.2.4-dev.3.tgz\n",
      );
      expect(yield* checksums("SHA256SUMS")).toBeNull();
    }),
  );

  const good = artifacts("1.2.3");
  const metadata = "marimo_export-1.2.3.dist-info/METADATA";
  const entryPoints = "marimo_export-1.2.3.dist-info/entry_points.txt";
  const bothWheels = (change: (files: Files) => Files): Artifacts => ({
    ...good,
    wheel: change(good.wheel),
    rebuiltWheel: change(good.rebuiltWheel),
  });

  it.effect.each<[string, { readonly [Name in keyof Artifacts]: Files | null }, string]>([
    ["a missing wheel", { ...good, wheel: null }, "Release artifact is missing"],
    [
      "a missing source-rebuilt wheel",
      { ...good, rebuiltWheel: null },
      "Release artifact is missing",
    ],
    ["a missing sdist", { ...good, sdist: null }, "Release artifact is missing"],
    ["a missing npm tarball", { ...good, tarball: null }, "Release artifact is missing"],
    [
      "a wheel built from another version",
      bothWheels((files) => ({
        ...files,
        [metadata]: (files[metadata] ?? "").replace("Version: 1.2.3", "Version: 1.2.2"),
      })),
      "unexpected Python package metadata",
    ],
    [
      "a wheel with another README",
      bothWheels((files) => ({
        ...files,
        [metadata]: (files[metadata] ?? "").replace("Record notebook states.", "Draft."),
      })),
      "unexpected package README",
    ],
    [
      "a wheel that ships tests",
      bothWheels((files) => ({ ...files, "marimo_export/tests/test_cli.py": "" })),
      "contains test files",
    ],
    [
      "a wheel with compiled Agent Plugin files",
      bothWheels((files) => ({
        ...files,
        "marimo_export/.agent-plugin/skills/__pycache__/run.cpython-312.pyc": "",
      })),
      "generated Agent Plugin files",
    ],
    [
      "a wheel without the console script",
      bothWheels((files) => ({ ...files, [entryPoints]: "[console_scripts]\n" })),
      "no marimo-export console entry point",
    ],
    [
      "a wheel that registers in the marimo host",
      bothWheels((files) => ({
        ...files,
        [entryPoints]: `${files[entryPoints]}\n[marimo.cell.executor]\nexport = marimo_export.host:register\n`,
      })),
      "registers an entry point in the external marimo host",
    ],
    [
      "a source-rebuilt wheel with a different payload",
      {
        ...good,
        rebuiltWheel: { ...good.rebuiltWheel, "marimo_export/cli.py": "def main() -> int: ...\n" },
      },
      "different payloads",
    ],
    [
      "an sdist built from another version",
      {
        ...good,
        sdist: {
          ...good.sdist,
          "marimo_export-1.2.3/PKG-INFO":
            "Metadata-Version: 2.4\nName: marimo-export\nVersion: 1.2.2\n",
        },
      },
      "wrong Python package version",
    ],
    [
      "an sdist that ships tests",
      { ...good, sdist: { ...good.sdist, "marimo_export-1.2.3/tests/test_cli.py": "" } },
      "contains test files",
    ],
    [
      "an sdist with another README",
      { ...good, sdist: { ...good.sdist, "marimo_export-1.2.3/README.md": "Draft.\n" } },
      "unexpected package README",
    ],
    [
      "an npm tarball built from another version",
      { ...good, tarball: tarballFiles("1.2.2") },
      "unexpected npm package metadata",
    ],
    [
      "an npm tarball with restricted access",
      {
        ...good,
        tarball: tarballFiles("1.2.3", { publishConfig: { access: "restricted" } }),
      },
      "must publish as a public package",
    ],
    [
      "an npm tarball that points at another repository",
      {
        ...good,
        tarball: tarballFiles("1.2.3", {
          repository: { type: "git", url: "git+https://example.test/fork.git" },
        }),
      },
      "unexpected repository metadata",
    ],
    [
      "an npm tarball with a workspace dependency",
      {
        ...good,
        tarball: tarballFiles("1.2.3", { dependencies: { "apache-arrow": "catalog:" } }),
      },
      "unpublished dependency sources: catalog:",
    ],
    [
      "an npm tarball that depends on the portable JSON workspace package",
      {
        ...good,
        tarball: tarballFiles("1.2.3", { dependencies: { "@marimo-team/portable-json": "1.0.0" } }),
      },
      "must bundle its portable JSON implementation",
    ],
    [
      "an npm tarball that imports the portable JSON workspace package",
      {
        ...good,
        tarball: {
          ...good.tarball,
          "package/dist/index.mjs": 'export * from "@marimo-team/portable-json";\n',
        },
      },
      "unresolved portable JSON imports: package/dist/index.mjs",
    ],
    [
      "an npm tarball without an export target",
      {
        ...good,
        tarball: Object.fromEntries(
          Object.entries(good.tarball).filter(([name]) => name !== "package/dist/index.d.mts"),
        ),
      },
      "does not contain export target ./dist/index.d.mts",
    ],
    [
      "an npm tarball with another README",
      { ...good, tarball: { ...good.tarball, "package/README.md": "Draft.\n" } },
      "unexpected package README",
    ],
  ])("rejects %s", ([, built, message]) =>
    Effect.gen(function* () {
      expect(yield* rejection("1.2.3", built)).toContain(message);
    }),
  );
});
