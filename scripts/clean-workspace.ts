#!/usr/bin/env node

import { runMain } from "@effect/platform-node/NodeRuntime";
import { layer as nodeServices } from "@effect/platform-node/NodeServices";
import { Console, Effect, FileSystem, Path, Schema } from "effect";
import { Command } from "effect/cli";
import { createServer } from "vite-plus";

import { NPM_PACKAGE } from "./lib/artifacts.ts";
import { capture, run } from "./lib/process.ts";
import { repositoryRoot } from "./lib/smoke.ts";

class WorkspaceError extends Schema.TaggedError<WorkspaceError>()("WorkspaceError", {
  message: Schema.String,
}) {}

/** Starts an example's development server and transforms the reader and the app entry. */
const transformExample = (root: string, entry: string) =>
  Effect.acquireUseRelease(
    Effect.tryPromise(() =>
      createServer({ root, logLevel: "silent", optimizeDeps: { noDiscovery: true, include: [] } }),
    ),
    (server) =>
      Effect.tryPromise(async () => {
        const reader = await server.pluginContainer.resolveId(NPM_PACKAGE, entry);
        return (
          reader !== null &&
          (await server.transformRequest(`/@fs/${reader.id}`)) !== null &&
          (await server.transformRequest("/src/main.ts")) !== null
        );
      }),
    (server) => Effect.promise(() => server.close()),
  ).pipe(
    Effect.mapError((cause) => new WorkspaceError({ message: `${root}: ${String(cause.cause)}` })),
    Effect.filterOrFail(
      (transformed) => transformed,
      () => new WorkspaceError({ message: `${root} did not transform ${NPM_PACKAGE} from source` }),
    ),
  );

/**
 * Copies the checkout's source files to a new directory, installs dependencies
 * there, and serves each example application from the workspace sources. The
 * copy has no build output, so it shows what a new clone gets from
 * `pnpm install` alone.
 */
const checkCleanWorkspace = Effect.fn("checkCleanWorkspace")(function* () {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const copy = yield* fs.makeTempDirectoryScoped({ prefix: "marimo-export-clean-workspace-" });
  const listed = yield* capture(
    "git",
    ["ls-files", "--cached", "--others", "--exclude-standard", "-z"],
    { cwd: repositoryRoot },
  );
  yield* Effect.forEach(
    listed.split("\0").filter((file) => file !== ""),
    Effect.fn(function* (file) {
      const source = path.join(repositoryRoot, file);
      // The index still lists files that the working tree has deleted.
      if (yield* fs.exists(source)) {
        yield* fs.makeDirectory(path.dirname(path.join(copy, file)), { recursive: true });
        yield* fs.copyFile(source, path.join(copy, file));
      }
    }),
    { concurrency: 32, discard: true },
  );
  yield* run("pnpm", ["install", "--offline", "--frozen-lockfile", "--ignore-scripts"], {
    cwd: copy,
  });
  const examples = (yield* fs.readDirectory(path.join(copy, "examples"))).sort();
  for (const example of examples) {
    const root = path.join(copy, "examples", example);
    const entry = path.join(root, "src/main.ts");
    // examples/ also holds plain files, where the lookup fails instead of answering false.
    if (yield* fs.exists(entry).pipe(Effect.orElseSucceed(() => false))) {
      yield* transformExample(root, entry);
      yield* Console.log(`examples/${example} serves ${NPM_PACKAGE} from workspace sources.`);
    }
  }
}, Effect.scoped);

const cleanWorkspaceCommand = Command.make("clean-workspace", {}, () => checkCleanWorkspace()).pipe(
  Command.withDescription(
    "Check that a clean copy of the checkout serves each example application after pnpm install alone.",
  ),
);

if (import.meta.main) {
  Command.run(cleanWorkspaceCommand, { version: "0.0.0" }).pipe(
    Effect.provide(nodeServices),
    runMain,
  );
}
