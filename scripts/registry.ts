#!/usr/bin/env node

import { runMain } from "@effect/platform-node/NodeRuntime";
import { layer as nodeServices } from "@effect/platform-node/NodeServices";
import { Console, Effect, FileSystem, Layer, Path, Schedule, Schema } from "effect";
import { Argument, Command, Flag } from "effect/cli";
import { FetchHttpClient, HttpClient, HttpClientResponse } from "effect/http";

import { NPM_PACKAGE, artifactNames, integrity, sha256, tarballIdentity } from "./lib/artifacts.ts";
import { capture, run } from "./lib/process.ts";
import { smokeNpm, smokePython } from "./lib/smoke.ts";

const PYPI_INDEX = "https://pypi.org/simple";
const ATTEMPTS = 18;

export class RegistryError extends Schema.TaggedError<RegistryError>()("RegistryError", {
  message: Schema.String,
}) {}

const PypiRelease = Schema.Struct({
  info: Schema.Struct({ version: Schema.String }),
  urls: Schema.Array(
    Schema.Struct({
      filename: Schema.String,
      digests: Schema.Struct({ sha256: Schema.String }),
    }),
  ),
});

/**
 * Compares the registry's integrity for the tarball's version with the local
 * bytes. Returns whether npm already serves this tarball.
 */
const npmServes = Effect.fn("npmServes")(function* (tarball: string) {
  const fs = yield* FileSystem.FileSystem;
  const bytes = yield* fs
    .readFile(tarball)
    .pipe(
      Effect.mapError(
        () => new RegistryError({ message: `npm package tarball is missing: ${tarball}` }),
      ),
    );
  const { name, version } = yield* tarballIdentity(tarball, bytes);
  // Registry commands run in an empty directory so no project configuration applies.
  const cwd = yield* fs.makeTempDirectoryScoped({ prefix: "marimo-export-npm-" });
  const published = yield* capture("pnpm", ["view", `${name}@${version}`, "dist.integrity"], {
    cwd,
  }).pipe(Effect.catchTag("CommandError", () => Effect.succeed("")));
  if (published !== "" && published !== integrity(bytes)) {
    return yield* new RegistryError({
      message: `npm already contains different bytes for ${name}@${version}`,
    });
  }
  return { name, version, cwd, published: published !== "" };
});

/** Publishes an npm tarball unless the registry already serves the same bytes. */
export const publishNpm = Effect.fn("publishNpm")(function* (tarballArgument: string) {
  const path = yield* Path.Path;
  const tarball = path.resolve(tarballArgument);
  const { name, version, cwd, published } = yield* npmServes(tarball);
  if (published) {
    yield* Console.log(`npm already contains the verified ${name}@${version} artifact.`);
    return;
  }
  // npm trusted publishing performs its OIDC exchange inside the npm publish command.
  yield* run("npm", ["publish", tarball, "--access", "public"], { cwd });
}, Effect.scoped);

const verifyNpm = Effect.fn("verifyNpm")(function* (dist: string, version: string) {
  const path = yield* Path.Path;
  const tarball = path.resolve(dist, "npm", artifactNames(version).tarball);
  const { published } = yield* npmServes(tarball);
  if (!published) {
    return yield* new RegistryError({
      message: `npm package is not published: ${NPM_PACKAGE}@${version}`,
    });
  }
  yield* smokeNpm(version, version);
}, Effect.scoped);

const verifyPypi = Effect.fn("verifyPypi")(function* (dist: string, version: string) {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const names = artifactNames(version);
  const local = new Map<string, string>();
  for (const name of [names.wheel, names.sdist]) {
    local.set(name, sha256(yield* fs.readFile(path.resolve(dist, "python", name))));
  }
  const url = `https://pypi.org/pypi/marimo-export/${version}/json`;
  const release = yield* HttpClient.get(url, {
    headers: { accept: "application/json", "cache-control": "no-cache" },
  }).pipe(
    Effect.flatMap(HttpClientResponse.filterStatusOk),
    Effect.flatMap(HttpClientResponse.schemaBodyJson(PypiRelease)),
    Effect.timeout("20 seconds"),
    Effect.mapError((cause) => new RegistryError({ message: `Could not read ${url}: ${cause}` })),
  );
  if (release.info.version !== version) {
    return yield* new RegistryError({
      message: `PyPI metadata reports ${release.info.version}, expected ${version}`,
    });
  }
  const remote = new Map(release.urls.map((file) => [file.filename, file.digests.sha256]));
  if (remote.size !== local.size || [...local.keys()].some((name) => !remote.has(name))) {
    return yield* new RegistryError({
      message: `PyPI release files ${[...remote.keys()].sort().join(", ")} do not match local artifacts ${[...local.keys()].sort().join(", ")}`,
    });
  }
  for (const [name, digest] of local) {
    if (remote.get(name) !== digest) {
      return yield* new RegistryError({
        message: `PyPI artifact ${name} has SHA-256 ${remote.get(name)}, expected ${digest}`,
      });
    }
  }
  yield* Console.log(`Verified PyPI artifacts for marimo-export ${version}.`);
  yield* smokePython(
    `marimo-export==${version}`,
    ["--refresh-package", "marimo-export", "--default-index", PYPI_INDEX],
    ["--expected-version", version],
  );
});

/** Retries a registry check while the index, the files, and the installs become visible. */
const untilVisible = <A, E, R>(
  registry: string,
  version: string,
  check: Effect.Effect<A, E, R>,
) => {
  let attempt = 0;
  return check.pipe(
    Effect.tapError((error) => {
      attempt += 1;
      return Console.log(
        `${registry} verification attempt ${attempt} of ${ATTEMPTS} did not verify marimo-export ${version}: ${String(error)}`,
      );
    }),
    Effect.retry({ schedule: Schedule.spaced("10 seconds"), times: ATTEMPTS - 1 }),
    Effect.mapError(
      () =>
        new RegistryError({
          message: `${registry} did not verify marimo-export ${version} after ${ATTEMPTS} attempts`,
        }),
    ),
  );
};

/** Verifies that npm and PyPI serve the local artifacts and install into fresh consumers. */
export const verifyRegistries = Effect.fn("verifyRegistries")(function* (
  version: string,
  dist: string,
) {
  if (!/^\d+\.\d+\.\d+$/.test(version)) {
    return yield* new RegistryError({
      message: `Release version must use final-version form X.Y.Z: ${version}`,
    });
  }
  yield* Effect.all(
    [
      untilVisible("npm", version, verifyNpm(dist, version)),
      untilVisible("PyPI", version, verifyPypi(dist, version)),
    ],
    { concurrency: "unbounded" },
  );
});

const publishNpmCommand = Command.make(
  "publish-npm",
  {
    tarball: Argument.String("tarball").pipe(
      Argument.withDescription("npm package tarball to publish."),
    ),
  },
  ({ tarball }) => publishNpm(tarball),
).pipe(
  Command.withDescription(
    "Publish an npm tarball, or confirm that npm already serves the same bytes.",
  ),
);

const verifyCommand = Command.make(
  "verify",
  {
    version: Argument.String("version").pipe(
      Argument.withDescription("Released version in X.Y.Z form."),
    ),
    dist: Flag.String("dist").pipe(
      Flag.withDescription("Directory that holds the released artifacts."),
      Flag.withDefault("dist"),
    ),
  },
  ({ version, dist }) => verifyRegistries(version, dist),
).pipe(
  Command.withDescription(
    "Check that npm and PyPI serve the local artifacts and that each installs into a fresh consumer.",
  ),
);

export const registryCommand = Command.make("registry").pipe(
  Command.withDescription("Publish to npm and verify the public registries."),
  Command.withSubcommands([publishNpmCommand, verifyCommand]),
);

if (import.meta.main) {
  Command.run(registryCommand, { version: "0.0.0" }).pipe(
    Effect.provide(Layer.merge(nodeServices, FetchHttpClient.layer)),
    runMain,
  );
}
