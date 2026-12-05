import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";

import { Effect, Schema } from "effect";
import { unzipSync } from "fflate";
import { parseTar } from "nanotar";

import { npmVersion } from "../version.ts";
import { capture } from "./process.ts";

export const NPM_PACKAGE = "@marimo-team/marimo-export";

export class ArtifactError extends Schema.TaggedError<ArtifactError>()("ArtifactError", {
  message: Schema.String,
}) {}

/** File names of the artifacts one release publishes. */
export const artifactNames = (version: string) => ({
  wheel: `marimo_export-${version}-py3-none-any.whl`,
  sdist: `marimo_export-${version}.tar.gz`,
  tarball: `marimo-team-marimo-export-${npmVersion(version)}.tgz`,
  // Preview builds share one GitHub release, so each build names its own manifest.
  checksums: version.includes(".dev") ? `marimo-export-${version}-SHA256SUMS` : "SHA256SUMS",
});

export const sha256 = (bytes: Uint8Array): string =>
  createHash("sha256").update(bytes).digest("hex");

/** The Subresource Integrity string that npm records for a tarball. */
export const integrity = (bytes: Uint8Array): string =>
  `sha512-${createHash("sha512").update(bytes).digest("base64")}`;

export const decodeText = (bytes: Uint8Array): string => new TextDecoder().decode(bytes);

/** Regular files of a gzipped tar archive, by archive path. */
export const readTarGzip = (bytes: Uint8Array): Map<string, Uint8Array> =>
  new Map(
    // The parser reads from offset zero of the backing buffer, so it needs an unpooled copy.
    parseTar(new Uint8Array(gunzipSync(bytes)))
      .filter((item) => item.type === "file")
      .map((item) => [item.name, item.data ?? new Uint8Array()]),
  );

/** Files of a zip archive such as a wheel, by archive path. */
export const readZip = (bytes: Uint8Array): Map<string, Uint8Array> =>
  new Map(Object.entries(unzipSync(bytes)).filter(([name]) => !name.endsWith("/")));

/** Reads `name` and `version` from the manifest inside an npm tarball. */
export const tarballIdentity = Effect.fn("tarballIdentity")(function* (
  path: string,
  bytes: Uint8Array,
) {
  const manifest = readTarGzip(bytes).get("package/package.json");
  if (manifest === undefined) {
    return yield* new ArtifactError({ message: `${path} has no package.json` });
  }
  return yield* Schema.decodeUnknownEffect(
    Schema.fromJsonString(Schema.Struct({ name: Schema.String, version: Schema.String })),
  )(decodeText(manifest)).pipe(
    Effect.mapError(
      () => new ArtifactError({ message: `Could not read npm package identity from ${path}` }),
    ),
  );
});

/** Reads the coordinated release version, which `version.ts` validates across manifests. */
export const releaseVersion = Effect.fn("releaseVersion")(function* (root: string) {
  const output = yield* capture(
    process.execPath,
    [fileURLToPath(new URL("../version.ts", import.meta.url))],
    { cwd: root },
  );
  const { version } = yield* Schema.decodeUnknownEffect(
    Schema.fromJsonString(Schema.Struct({ version: Schema.String })),
  )(output);
  return version;
});
