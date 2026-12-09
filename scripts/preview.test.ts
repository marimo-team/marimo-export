import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { basename, join } from "node:path";

import { layer as nodeServices } from "@effect/platform-node/NodeServices";
import { expect, layer } from "@effect/vitest";
import { Effect, FileSystem, Path } from "effect";
import { Command } from "effect/cli";
import { TestConsole } from "effect/testing";

import { commands } from "./lib/testing.ts";
import { previewCommand } from "./preview.ts";

const COMMIT = "a".repeat(40);
const REPOSITORY = "marimo-team/marimo-export";
const DOWNLOADS = `https://github.com/${REPOSITORY}/releases/download/preview`;

const artifacts = (version: string): Map<string, Uint8Array> => {
  const npm = version.includes("a")
    ? version.replace(/a(\d+)\.dev/, "-pr.$1.")
    : version.replace(".dev", "-dev.");
  const packages = new Map(
    [
      [`marimo-team-marimo-export-${npm}.tgz`, `browser ${npm}`],
      [`marimo_export-${version}-py3-none-any.whl`, `wheel ${version}`],
      [`marimo_export-${version}.tar.gz`, `source ${version}`],
    ].map(([name, text]) => [name ?? "", new TextEncoder().encode(text)]),
  );
  const manifest = [...packages]
    .map(([name, bytes]) => `${createHash("sha256").update(bytes).digest("hex")}  ${name}\n`)
    .join("");
  return new Map([
    ...packages,
    [`marimo-export-${version}-SHA256SUMS`, new TextEncoder().encode(manifest)],
  ]);
};

const range = (first: number, last: number) =>
  Array.from({ length: last - first + 1 }, (_, index) => `0.1.5.dev${first + index}`);

/** The `preview` GitHub release, driven through the `gh` commands the script runs. */
class GitHub {
  exists: boolean;
  target: string | undefined;
  readonly assets = new Map<string, Uint8Array>();
  readonly starters = new Set<string>();
  notes = "";
  pullState = { state: "open", head: { sha: COMMIT }, merged: false, base: { ref: "stack" } };
  readonly comments: Array<string> = [];
  readonly commentPulls: Array<string> = [];
  readonly calls: Array<ReadonlyArray<string>> = [];
  /** The next command that starts with these words exits with status 1. */
  fail = "";

  constructor(versions: ReadonlyArray<string> = []) {
    for (const version of versions) {
      for (const [name, bytes] of artifacts(version)) {
        this.assets.set(name, bytes);
      }
    }
    this.exists = versions.length > 0;
  }

  readonly layer = commands(({ command, args }) => {
    if (command !== "gh") {
      throw new Error(`Unexpected command: ${command}`);
    }
    this.calls.push(args);
    const operation = args.slice(0, 2).join(" ");
    const option = (name: string) => args[args.indexOf(name) + 1] ?? "";
    if (this.fail === operation) {
      this.fail = "";
      return { exitCode: 1 };
    }
    switch (operation) {
      case "release view":
        return this.exists
          ? {
              stdout: JSON.stringify({
                assets: [
                  ...[...this.assets].map(([name, bytes]) => ({
                    name,
                    size: bytes.length,
                    state: "uploaded",
                  })),
                  ...[...this.starters].map((name) => ({ name, size: 0, state: "starter" })),
                ],
              }),
            }
          : { exitCode: 1 };
      case "release create":
        this.exists = true;
        this.target = option("--target");
        return;
      case "release upload": {
        const name = basename(args[3] ?? "");
        if (this.assets.has(name) || this.starters.has(name)) {
          return { exitCode: 1 };
        }
        this.assets.set(name, readFileSync(args[3] ?? ""));
        return;
      }
      case "release download":
        writeFileSync(
          join(option("--dir"), option("--pattern")),
          this.assets.get(option("--pattern")) ?? "",
        );
        return;
      case "release edit":
        this.notes = readFileSync(option("--notes-file"), "utf8");
        return;
      case "release delete-asset":
        return this.starters.delete(args[3] ?? "") || this.assets.delete(args[3] ?? "")
          ? undefined
          : { exitCode: 1 };
      case "pr comment":
        this.commentPulls.push(args[2] ?? "");
        this.comments.push(readFileSync(option("--body-file"), "utf8"));
        return;
      case "api --method": {
        const id = Number(args[3]?.split("/").at(-1));
        this.comments[id - 1] = readFileSync(option("--field").slice("body=@".length), "utf8");
        return;
      }
      default:
        if (args[0] === "api" && args[1]?.match(/\/pulls\/\d+$/)) {
          return { stdout: JSON.stringify(this.pullState) };
        }
        if (args[0] === "api" && args.at(-1)?.endsWith("/pulls")) {
          return {
            stdout: JSON.stringify([
              { number: 161, merge_commit_sha: null, merged_at: null, base: { ref: "main" } },
              {
                number: 162,
                merge_commit_sha: COMMIT,
                merged_at: "2026-01-02T03:04:05Z",
                base: { ref: "main" },
              },
            ]),
          };
        }
        if (operation === "api --paginate") {
          const number = args[2]?.match(/\/issues\/(\d+)\/comments$/)?.[1];
          const index = this.commentPulls.indexOf(number ?? "");
          return { stdout: index === -1 ? "" : String(index + 1) };
        }
        throw new Error(`Unexpected gh command: ${args.join(" ")}`);
    }
  });

  ran(operation: string): ReadonlyArray<ReadonlyArray<string>> {
    return this.calls.filter((args) => args.slice(0, 2).join(" ") === operation);
  }

  has(version: string): ReadonlyArray<boolean> {
    return [...artifacts(version).keys()].map((name) => this.assets.has(name));
  }
}

/**
 * Lays one build out as the `dist/` directory of a workflow run and publishes
 * it. Returns the failure message, or `null` after a successful publication.
 */
const publish = Effect.fn(function* (
  github: GitHub,
  version: string,
  change: (files: Map<string, Uint8Array>) => void = () => {},
  flags: ReadonlyArray<string> = [],
  commit = COMMIT,
) {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  const dist = yield* fs.makeTempDirectoryScoped({ prefix: "marimo-export-preview-test-" });
  const files = artifacts(version);
  change(files);
  for (const [name, bytes] of files) {
    const directory = name.endsWith("SHA256SUMS")
      ? dist
      : path.join(dist, name.startsWith("marimo_export-") ? "python" : "npm");
    yield* fs.makeDirectory(directory, { recursive: true });
    yield* fs.writeFile(path.join(directory, name), bytes);
  }
  return yield* Command.runWith(previewCommand, { version: "0.0.0" })([
    commit,
    ...flags,
    "--dist",
    dist,
    "--repo",
    REPOSITORY,
  ]).pipe(Effect.provide(github.layer), Effect.match({ onFailure: String, onSuccess: () => null }));
});

layer(nodeServices)("preview", (it) => {
  it.effect("publishes one build with install and verification commands", () =>
    Effect.gen(function* () {
      const github = new GitHub();

      expect(yield* publish(github, "0.1.5.dev9")).toBeNull();

      expect(github.target).toBe(COMMIT);
      expect([...github.assets.keys()].sort()).toEqual([...artifacts("0.1.5.dev9").keys()].sort());
      expect(github.notes).toContain(
        `uv pip install marimo "marimo-export @ ${DOWNLOADS}/marimo_export-0.1.5.dev9-py3-none-any.whl"`,
      );
      expect(github.notes).toContain("uv tool install --force --with marimo");
      expect(github.notes).toContain(
        `pnpm add "${DOWNLOADS}/marimo-team-marimo-export-0.1.5-dev.9.tgz"`,
      );
      expect(github.notes).toContain(
        `gh attestation verify marimo_export-0.1.5.dev9-py3-none-any.whl -R ${REPOSITORY}`,
      );
      expect(github.notes).toContain(`--signer-workflow ${REPOSITORY}/.github/workflows/ci.yml`);
      expect(github.notes).toContain(`--source-digest ${COMMIT}`);
      expect(github.ran("pr comment").map((args) => args[2])).toEqual(["162"]);
      expect(github.comments[0]).toContain(
        `${DOWNLOADS}/marimo_export-0.1.5.dev9-py3-none-any.whl`,
      );
      expect(github.comments[0]).toContain("pnpm add");
    }),
  );

  it.effect("updates the advertised head and replaces that PR's archives and checksums", () =>
    Effect.gen(function* () {
      const github = new GitHub(["0.1.5.dev9", "0.1.5a161.dev5"]);
      const flags = ["--pull-request", "162"];
      github.notes = "Main build 9";

      expect(yield* publish(github, "0.1.5a162.dev42", undefined, flags)).toBeNull();
      const next = "b".repeat(40);
      github.pullState.head.sha = next;
      expect(yield* publish(github, "0.1.5a162.dev43", undefined, flags, next)).toBeNull();
      expect(github.commentPulls).toEqual(["162"]);
      expect(github.comments[0]).toContain(
        `[\`bbbbbbb\`](https://github.com/${REPOSITORY}/commit/${next})`,
      );
      expect(github.comments[0]).toContain(
        `uv pip install "marimo-export @ ${DOWNLOADS}/marimo_export-0.1.5a162.dev43-py3-none-any.whl"`,
      );
      expect(github.comments[0]).toContain(
        `pnpm add "${DOWNLOADS}/marimo-team-marimo-export-0.1.5-pr.162.43.tgz"`,
      );
      expect(github.has("0.1.5a162.dev42")).toEqual([false, false, false, false]);
      expect(github.has("0.1.5a162.dev43")).toEqual([true, true, true, true]);
      expect(github.has("0.1.5a161.dev5")).toEqual([true, true, true, true]);
      expect(github.has("0.1.5.dev9")).toEqual([true, true, true, true]);
      expect(github.notes).toBe("Main build 9");

      expect(yield* publish(github, "0.1.5a162.dev40", undefined, flags, next)).toBeNull();
      expect(github.has("0.1.5a162.dev40")).toEqual([false, false, false, false]);
      expect(github.has("0.1.5a162.dev43")).toEqual([true, true, true, true]);

      expect(yield* publish(github, "0.1.5a162.dev42", undefined, flags)).toBeNull();
      expect(github.has("0.1.5a162.dev42")).toEqual([false, false, false, false]);
    }),
  );

  it.effect("publishes the merge build in the existing comment and retires the PR build", () =>
    Effect.gen(function* () {
      const github = new GitHub(["0.1.5.dev8"]);
      expect(
        yield* publish(github, "0.1.5a162.dev42", undefined, ["--pull-request", "162"]),
      ).toBeNull();
      expect(yield* publish(github, "0.1.5.dev9")).toBeNull();
      expect(github.commentPulls).toEqual(["162"]);
      expect(github.comments[0]).toContain(
        `${DOWNLOADS}/marimo_export-0.1.5.dev9-py3-none-any.whl`,
      );
      expect(github.has("0.1.5a162.dev42")).toEqual([false, false, false, false]);
    }),
  );

  it.effect(
    "expires the comment before pruning a closed PR and ignores a delayed close after reopen",
    () =>
      Effect.gen(function* () {
        const github = new GitHub(["0.1.5.dev9", "0.1.5a161.dev5"]);
        const flags = ["--pull-request", "162"];
        const version = "0.1.5a162.dev42";
        expect(yield* publish(github, version, undefined, flags)).toBeNull();
        expect(yield* publish(github, version, undefined, [...flags, "--closed"])).toBeNull();
        expect(github.has(version)).toEqual([true, true, true, true]);
        github.pullState.state = "closed";
        expect(yield* publish(github, version, undefined, [...flags, "--closed"])).toBeNull();
        expect(github.comments).toHaveLength(1);
        expect(github.comments[0]).toContain("expired");
        expect(github.comments[0]).not.toContain(DOWNLOADS);
        expect(github.has(version)).toEqual([false, false, false, false]);
        expect(github.has("0.1.5a161.dev5")).toEqual([true, true, true, true]);
        expect(github.has("0.1.5.dev9")).toEqual([true, true, true, true]);
        expect(yield* publish(github, version, undefined, flags)).toBeNull();
        expect(github.has(version)).toEqual([false, false, false, false]);
      }),
  );

  it.effect("keeps the newest install links when an older build finishes later", () =>
    Effect.gen(function* () {
      const github = new GitHub();
      expect(yield* publish(github, "0.1.5.dev15")).toBeNull();
      const notes = github.notes;

      expect(yield* publish(github, "0.1.5.dev9")).toBeNull();

      expect(github.notes).toBe(notes);
      expect(github.assets.size).toBe(8);
    }),
  );

  it.effect("keeps the newest thirty builds and removes older ones whole", () =>
    Effect.gen(function* () {
      const github = new GitHub([...range(1, 30), "0.1.6a141.dev50"]);

      expect(yield* publish(github, "0.1.6.dev1")).toBeNull();

      expect(github.assets.size).toBe(31 * 4);
      expect(github.has("0.1.6a141.dev50")).toEqual([true, true, true, true]);
      expect(github.has("0.1.5.dev1")).toEqual([false, false, false, false]);
      expect(github.has("0.1.5.dev2")).toEqual([true, true, true, true]);
      expect(github.has("0.1.6.dev1")).toEqual([true, true, true, true]);
    }),
  );

  it.effect("removes the leftovers of old interrupted builds", () =>
    Effect.gen(function* () {
      const github = new GitHub(range(2, 31));
      github.assets.set("marimo-team-marimo-export-0.1.5-dev.1.tgz", new Uint8Array([1]));
      github.starters.add("marimo_export-0.1.5.dev1-py3-none-any.whl");

      expect(yield* publish(github, "0.1.5.dev32")).toBeNull();

      expect(github.assets.has("marimo-team-marimo-export-0.1.5-dev.1.tgz")).toBe(false);
      expect(github.starters.size).toBe(0);
      expect(github.assets.size).toBe(30 * 4);
    }),
  );

  it.effect("keeps older builds until the announcement succeeds", () =>
    Effect.gen(function* () {
      const github = new GitHub(range(1, 30));
      github.fail = "pr comment";

      expect(yield* publish(github, "0.1.5.dev31")).not.toBeNull();
      expect(github.has("0.1.5.dev1")).toEqual([true, true, true, true]);

      expect(yield* publish(github, "0.1.5.dev31")).toBeNull();
      expect(github.has("0.1.5.dev1")).toEqual([false, false, false, false]);
      expect(github.assets.size).toBe(30 * 4);
    }),
  );

  it.effect("counts a build whose announcement failed as the newest", () =>
    Effect.gen(function* () {
      const github = new GitHub();
      github.fail = "pr comment";
      expect(yield* publish(github, "0.1.5.dev15")).not.toBeNull();
      const notes = github.notes;

      expect(yield* publish(github, "0.1.5.dev9")).toBeNull();

      expect(github.notes).toBe(notes);
    }),
  );

  it.effect.each<[string]>([
    ["marimo_export-0.1.5.dev1-py3-none-any.whl"],
    ["marimo-export-0.1.5.dev1-SHA256SUMS"],
  ])("replaces the empty asset that a failed upload of %s left", ([starter]) =>
    Effect.gen(function* () {
      const github = new GitHub(["0.1.5.dev1"]);
      github.assets.delete("marimo-export-0.1.5.dev1-SHA256SUMS");
      github.assets.delete(starter);
      github.starters.add(starter);

      expect(yield* publish(github, "0.1.5.dev1")).toBeNull();

      expect(github.starters.size).toBe(0);
      expect(github.has("0.1.5.dev1")).toEqual([true, true, true, true]);
    }),
  );

  it.effect("stays quiet about a build that finishes outside the retention window", () =>
    Effect.gen(function* () {
      const github = new GitHub(range(2, 31));

      expect(yield* publish(github, "0.1.5.dev1")).toBeNull();

      expect(github.has("0.1.5.dev1")).toEqual([false, false, false, false]);
      expect(github.assets.size).toBe(30 * 4);
      expect(github.comments).toEqual([]);
      expect(yield* TestConsole.logLines).toContainEqual(
        expect.stringContaining("its assets were removed"),
      );
    }),
  );

  it.effect("rejects artifacts that differ from their checksum manifest before any request", () =>
    Effect.gen(function* () {
      const github = new GitHub();

      const failure = yield* publish(github, "0.1.5.dev1", (files) =>
        files.set("marimo_export-0.1.5.dev1-py3-none-any.whl", new Uint8Array([0])),
      );

      expect(failure).toContain("marimo_export-0.1.5.dev1-py3-none-any.whl");
      expect(github.calls).toEqual([]);
    }),
  );

  it.effect.each<[string]>([["release edit"], ["pr comment"]])(
    "finishes a publication that stopped at %s without replacing assets",
    ([step]) =>
      Effect.gen(function* () {
        const github = new GitHub();
        github.fail = step;
        expect(yield* publish(github, "0.1.5.dev1")).not.toBeNull();
        expect(github.assets.has("marimo-export-0.1.5.dev1-SHA256SUMS")).toBe(false);

        expect(yield* publish(github, "0.1.5.dev1")).toBeNull();
        expect(yield* publish(github, "0.1.5.dev1")).toBeNull();

        expect(github.has("0.1.5.dev1")).toEqual([true, true, true, true]);
        expect(github.comments).toHaveLength(1);
        expect(github.ran("release upload")).toHaveLength(4);
      }),
  );

  it.effect("rejects a retry whose bytes differ from the published packages", () =>
    Effect.gen(function* () {
      const github = new GitHub(["0.1.5.dev1"]);
      github.assets.delete("marimo-export-0.1.5.dev1-SHA256SUMS");
      github.assets.set("marimo_export-0.1.5.dev1-py3-none-any.whl", new Uint8Array([0]));

      const failure = yield* publish(github, "0.1.5.dev1");

      expect(failure).toContain(
        "Published preview bytes differ: marimo_export-0.1.5.dev1-py3-none-any.whl",
      );
      expect(github.ran("release upload")).toEqual([]);
      expect(github.assets.has("marimo-export-0.1.5.dev1-SHA256SUMS")).toBe(false);
    }),
  );

  it.effect("rejects final release artifacts before any request", () =>
    Effect.gen(function* () {
      const github = new GitHub();

      const failure = yield* publish(github, "0.1.5");

      expect(failure).toContain("Expected one marimo-export preview wheel");
      expect(github.calls).toEqual([]);
    }),
  );
});
