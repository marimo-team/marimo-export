import { createHash } from "node:crypto";

import { layer as nodeServices } from "@effect/platform-node/NodeServices";
import { expect, layer } from "@effect/vitest";
import { Effect, Fiber, FileSystem, Layer, Path } from "effect";
import { Command } from "effect/cli";
import { HttpClient, HttpClientResponse } from "effect/http";
import { TestClock } from "effect/testing";
import { createTarGzip } from "nanotar";

import { commands } from "./lib/testing.ts";
import type { Invocation } from "./lib/testing.ts";
import { registryCommand } from "./registry.ts";

const WHEEL = new TextEncoder().encode("wheel 1.2.3");
const SDIST = new TextEncoder().encode("source 1.2.3");

const digest = (algorithm: string, bytes: Uint8Array, encoding: "hex" | "base64") =>
  createHash(algorithm).update(bytes).digest(encoding);

/** What the registries answer on each attempt. The last entry repeats. */
interface Registries {
  /** `dist.integrity` from `pnpm view`, or `null` while npm has no such version. */
  readonly npm: ReadonlyArray<string | null>;
  /** Wheel and sdist SHA-256 digests from PyPI, or `null` while PyPI has no such release. */
  readonly pypi?: ReadonlyArray<readonly [wheel: string, sdist: string] | null>;
}

/** Writes release 1.2.3 into a `dist/` directory and runs a `registry` command against fakes. */
const registry = Effect.fn(function* (
  args: (paths: { readonly dist: string; readonly tarball: string }) => ReadonlyArray<string>,
  answers: (local: {
    readonly integrity: string;
    readonly wheel: string;
    readonly sdist: string;
  }) => Registries,
) {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const dist = yield* fs.makeTempDirectoryScoped({ prefix: "marimo-export-registry-" });
  const tarball = path.join(dist, "npm/marimo-team-marimo-export-1.2.3.tgz");
  const packed = yield* Effect.promise(() =>
    createTarGzip([
      {
        name: "package/package.json",
        data: JSON.stringify({ name: "@marimo-team/marimo-export", version: "1.2.3" }),
      },
    ]),
  );
  yield* fs.makeDirectory(path.join(dist, "npm"));
  yield* fs.makeDirectory(path.join(dist, "python"));
  yield* fs.writeFile(tarball, packed);
  yield* fs.writeFile(path.join(dist, "python/marimo_export-1.2.3-py3-none-any.whl"), WHEEL);
  yield* fs.writeFile(path.join(dist, "python/marimo_export-1.2.3.tar.gz"), SDIST);

  const { npm, pypi = [null] } = answers({
    integrity: `sha512-${digest("sha512", packed, "base64")}`,
    wheel: digest("sha256", WHEEL, "hex"),
    sdist: digest("sha256", SDIST, "hex"),
  });
  const calls: Array<Invocation> = [];
  let views = 0;
  let requests = 0;
  const spawner = commands((invocation) => {
    calls.push(invocation);
    if (invocation.command === "pnpm" && invocation.args[0] === "view") {
      const integrity = npm[Math.min(views++, npm.length - 1)] ?? null;
      return integrity === null ? { exitCode: 1 } : { stdout: `${integrity}\n` };
    }
    return {};
  });
  const client = Layer.succeed(
    HttpClient.HttpClient,
    HttpClient.make((request) => {
      const files = pypi[Math.min(requests++, pypi.length - 1)] ?? null;
      const response =
        files === null
          ? new Response("Not Found", { status: 404 })
          : Response.json({
              info: { version: "1.2.3" },
              urls: [
                { filename: "marimo_export-1.2.3-py3-none-any.whl", digests: { sha256: files[0] } },
                { filename: "marimo_export-1.2.3.tar.gz", digests: { sha256: files[1] } },
              ],
            });
      return Effect.succeed(HttpClientResponse.fromWeb(request, response));
    }),
  );
  const fiber = yield* Command.runWith(registryCommand, { version: "0.0.0" })(
    args({ dist, tarball }),
  ).pipe(Effect.provide(Layer.merge(spawner, client)), Effect.result, Effect.forkChild);
  // File and process work between attempts runs in real time, so the retry
  // delays elapse one at a time until the command settles.
  while (fiber.pollUnsafe() === undefined) {
    yield* TestClock.adjust("10 seconds");
    yield* TestClock.withLive(Effect.sleep("1 millis"));
  }
  const result = yield* Fiber.join(fiber);
  const ran = (command: string, ...prefix: ReadonlyArray<string>) =>
    calls.filter(
      (call) => call.command === command && prefix.every((arg, index) => call.args[index] === arg),
    );
  return {
    tarball,
    failure: result._tag === "Failure" ? String(result.failure) : null,
    ran,
    requests: () => requests,
  };
});

const publish = (npm: (integrity: string) => string | null) =>
  registry(
    ({ tarball }) => ["publish-npm", tarball],
    ({ integrity }) => ({ npm: [npm(integrity)] }),
  );

const verify = (answers: Parameters<typeof registry>[1], version = "1.2.3") =>
  registry(({ dist }) => ["verify", version, "--dist", dist], answers);

layer(nodeServices)("registry publish-npm", (it) => {
  it.effect("publishes a version that npm does not serve", () =>
    Effect.gen(function* () {
      const { failure, ran, tarball } = yield* publish(() => null);

      expect(failure).toBeNull();
      expect(ran("npm").map((call) => call.args)).toEqual([
        ["publish", tarball, "--access", "public"],
      ]);
    }),
  );

  it.effect("leaves a version that npm already serves with the same bytes", () =>
    Effect.gen(function* () {
      const { failure, ran } = yield* publish((integrity) => integrity);

      expect(failure).toBeNull();
      expect(ran("npm")).toEqual([]);
    }),
  );

  it.effect("rejects a version that npm serves with different bytes", () =>
    Effect.gen(function* () {
      const { failure, ran } = yield* publish(() => "sha512-b3RoZXI=");

      expect(failure).toContain(
        "npm already contains different bytes for @marimo-team/marimo-export@1.2.3",
      );
      expect(ran("npm")).toEqual([]);
    }),
  );
});

layer(nodeServices)("registry verify", (it) => {
  it.effect("installs the release from both registries once they serve the local bytes", () =>
    Effect.gen(function* () {
      const { failure, ran, requests } = yield* verify(({ integrity, wheel, sdist }) => ({
        npm: [null, null, integrity],
        pypi: [null, [wheel, sdist]],
      }));

      expect(failure).toBeNull();
      expect(ran("pnpm", "view")).toHaveLength(3);
      expect(requests()).toBe(2);
      expect(ran("pnpm", "install")).toHaveLength(1);
      expect(ran("uv", "run").map((call) => call.args)).toEqual([
        expect.arrayContaining(["--with", "marimo-export==1.2.3", "--expected-version", "1.2.3"]),
      ]);
    }),
  );

  it.effect("gives up on a registry after 18 attempts", () =>
    Effect.gen(function* () {
      const { failure, ran } = yield* verify(({ wheel, sdist }) => ({
        npm: [null],
        pypi: [[wheel, sdist]],
      }));

      expect(failure).toContain("npm did not verify marimo-export 1.2.3 after 18 attempts");
      expect(ran("pnpm", "view")).toHaveLength(18);
      expect(ran("pnpm", "install")).toEqual([]);
    }),
  );

  it.effect("rejects PyPI files whose bytes differ from the local artifacts", () =>
    Effect.gen(function* () {
      const { failure, ran } = yield* verify(({ integrity, sdist }) => ({
        npm: [integrity],
        pypi: [["0".repeat(64), sdist]],
      }));

      expect(failure).toContain("PyPI did not verify marimo-export 1.2.3 after 18 attempts");
      expect(ran("uv", "run")).toEqual([]);
    }),
  );

  it.effect("rejects npm bytes that differ from the local tarball", () =>
    Effect.gen(function* () {
      const { failure, ran } = yield* verify(({ wheel, sdist }) => ({
        npm: ["sha512-b3RoZXI="],
        pypi: [[wheel, sdist]],
      }));

      expect(failure).toContain("npm did not verify marimo-export 1.2.3 after 18 attempts");
      expect(ran("pnpm", "install")).toEqual([]);
    }),
  );

  it.effect("accepts final release versions alone", () =>
    Effect.gen(function* () {
      const { failure, ran, requests } = yield* verify(
        ({ integrity, wheel, sdist }) => ({ npm: [integrity], pypi: [[wheel, sdist]] }),
        "1.2.3.dev4",
      );

      expect(failure).toContain("final-version form X.Y.Z");
      expect(ran("pnpm")).toEqual([]);
      expect(requests()).toBe(0);
    }),
  );
});
