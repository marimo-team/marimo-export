#!/usr/bin/env node

import { runMain } from "@effect/platform-node/NodeRuntime";
import { layer as nodeServices } from "@effect/platform-node/NodeServices";
import { Config, Console, Effect, FileSystem, Path, Schema } from "effect";
import { Argument, Command, Flag } from "effect/cli";

import { artifactNames, sha256 } from "./lib/artifacts.ts";
import { capture, run } from "./lib/process.ts";

const TAG = "preview";
const RETAINED = 30;
const PREVIEW_VERSION = String.raw`\d+\.\d+\.\d+\.dev\d+`;

export class PreviewError extends Schema.TaggedError<PreviewError>()("PreviewError", {
  message: Schema.String,
}) {}

const Release = Schema.Struct({
  assets: Schema.Array(
    Schema.Struct({ name: Schema.String, size: Schema.Number, state: Schema.String }),
  ),
});

const PullRequests = Schema.Array(
  Schema.Struct({
    number: Schema.Number,
    merged_at: Schema.NullOr(Schema.String),
    base: Schema.Struct({ ref: Schema.String }),
  }),
);

/** The preview version that a release asset name belongs to. */
const assetVersion = (name: string): string | undefined => {
  const [, python] =
    new RegExp(`^marimo_export-(${PREVIEW_VERSION})(?:-py3-none-any\\.whl|\\.tar\\.gz)$`).exec(
      name,
    ) ?? [];
  const [, checksums] =
    new RegExp(`^marimo-export-(${PREVIEW_VERSION})-SHA256SUMS$`).exec(name) ?? [];
  const [, base, build] =
    /^marimo-team-marimo-export-(\d+\.\d+\.\d+)-dev\.(\d+)\.tgz$/.exec(name) ?? [];
  return python ?? checksums ?? (base === undefined ? undefined : `${base}.dev${build}`);
};

const parts = (version: string) => version.replace(".dev", ".").split(".").map(Number);

const newestFirst = (left: string, right: string): number => {
  const [a, b] = [parts(left), parts(right)];
  return b.map((part, index) => part - (a[index] ?? 0)).find((difference) => difference !== 0) ?? 0;
};

const packageNames = (version: string): ReadonlyArray<string> => {
  const names = artifactNames(version);
  return [names.wheel, names.sdist, names.tarball];
};

const gh = (...args: ReadonlyArray<string>) => run("gh", args);

interface Preview {
  readonly dist: string;
  readonly commit: string;
  readonly repository: string;
  readonly server: string;
}

/**
 * Adds one build to the rolling `preview` GitHub release, points the release
 * notes at the newest build, announces the build on its pull request, and
 * removes builds older than the newest thirty.
 */
export const publishPreview = Effect.fn("publishPreview")(function* ({
  dist,
  commit,
  repository,
  server,
}: Preview) {
  const fs = yield* FileSystem.FileSystem;
  const path = yield* Path.Path;
  if (!/^[0-9a-f]{40}$/.test(commit)) {
    return yield* new PreviewError({ message: `Expected a 40-character commit SHA: ${commit}` });
  }

  const wheels = (yield* fs
    .readDirectory(path.join(dist, "python"))
    .pipe(Effect.orElseSucceed((): Array<string> => []))).filter(
    (name) => name.startsWith("marimo_export-") && name.endsWith(".whl"),
  );
  const [, version] =
    new RegExp(`^marimo_export-(${PREVIEW_VERSION})-py3-none-any\\.whl$`).exec(wheels[0] ?? "") ??
    [];
  if (wheels.length !== 1 || version === undefined) {
    return yield* new PreviewError({ message: "Expected one marimo-export preview wheel" });
  }
  const names = artifactNames(version);
  const local = new Map([
    [names.wheel, path.join(dist, "python", names.wheel)],
    [names.sdist, path.join(dist, "python", names.sdist)],
    [names.tarball, path.join(dist, "npm", names.tarball)],
    [names.checksums, path.join(dist, names.checksums)],
  ]);
  const bytes = new Map<string, Uint8Array>();
  for (const [name, file] of local) {
    bytes.set(
      name,
      yield* fs
        .readFile(file)
        .pipe(
          Effect.mapError(() => new PreviewError({ message: `Missing preview artifact: ${file}` })),
        ),
    );
  }
  // Artifacts cross a workflow artifact transfer before they reach this job.
  const manifest = new Map(
    new TextDecoder()
      .decode(bytes.get(names.checksums))
      .split("\n")
      .filter((line) => line !== "")
      .map((line): [string, string] => [line.slice(66), line.slice(0, 64)]),
  );
  for (const name of packageNames(version)) {
    if (manifest.get(name) !== sha256(bytes.get(name) ?? new Uint8Array())) {
      return yield* new PreviewError({
        message: `Preview artifact does not match ${names.checksums}: ${name}`,
      });
    }
  }

  const release = capture("gh", ["release", "view", TAG, "--repo", repository, "--json", "assets"])
    .pipe(Effect.flatMap(Schema.decodeUnknownEffect(Schema.fromJsonString(Release))))
    .pipe(
      Effect.map(({ assets }) => ({
        listing: new Set(assets.map((asset) => asset.name)),
        published: new Set(
          assets
            .filter((asset) => asset.state === "uploaded" && asset.size > 0)
            .map((asset) => asset.name),
        ),
        starters: new Set(
          assets.filter((asset) => asset.state === "starter").map((asset) => asset.name),
        ),
      })),
    );
  // The tag stays on the first preview commit. Versioned asset URLs identify builds.
  const before = yield* release.pipe(
    Effect.catchTag("CommandError", () =>
      gh(
        "release",
        "create",
        TAG,
        "--repo",
        repository,
        "--prerelease",
        "--latest=false",
        "--target",
        commit,
        "--title",
        "Preview builds",
        "--notes",
        "Packages built from main.",
      ).pipe(Effect.andThen(release)),
    ),
  );
  // The checksum manifest is uploaded last, so its presence marks a finished build.
  if (before.published.has(names.checksums)) {
    yield* Console.log(`Preview ${version} is already published.`);
    return;
  }

  const temporary = yield* fs.makeTempDirectoryScoped({ prefix: "marimo-export-preview-" });
  const upload = Effect.fn(function* (name: string, published: ReadonlySet<string>) {
    // GitHub can leave an empty starter asset after a failed upload. It holds
    // the name, so it goes before the retry.
    if (before.starters.has(name)) {
      yield* gh("release", "delete-asset", TAG, name, "--repo", repository, "--yes");
    }
    if (!published.has(name)) {
      return yield* gh("release", "upload", TAG, local.get(name) ?? name, "--repo", repository);
    }
    yield* gh(
      "release",
      "download",
      TAG,
      "--repo",
      repository,
      "--pattern",
      name,
      "--dir",
      temporary,
    );
    const remote = yield* fs.readFile(path.join(temporary, name));
    if (sha256(remote) !== sha256(bytes.get(name) ?? new Uint8Array())) {
      return yield* new PreviewError({ message: `Published preview bytes differ: ${name}` });
    }
  });
  for (const name of packageNames(version)) {
    yield* upload(name, before.published);
  }

  const { listing, published } = yield* release;
  // Interrupted builds count as versions, so their orphan assets age out too.
  const versions = [...new Set([...listing].flatMap((name) => assetVersion(name) ?? []))].sort(
    newestFirst,
  );
  const builds = versions.filter((candidate) =>
    packageNames(candidate).every((name) => published.has(name)),
  );
  const downloads = `${server}/${repository}/releases/download/${TAG}`;
  const wheelUrl = `${downloads}/${names.wheel}`;
  const npmUrl = `${downloads}/${names.tarball}`;

  // A build whose announcement failed still serves its packages, so it competes
  // for the newest links and counts toward the retention window.
  if (builds[0] === version) {
    const notes = path.join(temporary, "notes.md");
    yield* fs.writeFileString(
      notes,
      `Packages built from \`main\` after CI passes for the same commit. The newest is marimo-export \`${version}\` from [\`${commit.slice(0, 7)}\`](${server}/${repository}/commit/${commit}).

Install the notebook producer:

\`\`\`console
uv pip install marimo "marimo-export @ ${wheelUrl}"
\`\`\`

Install the CLI as a tool:

\`\`\`console
uv tool install --force --with marimo "marimo-export @ ${wheelUrl}"
\`\`\`

Install the matching browser package:

\`\`\`console
pnpm add "${npmUrl}"
\`\`\`

For a notebook with inline script metadata, declare \`marimo-export @ ${wheelUrl}\` alongside marimo. Downstream CI can pin these URLs to test this exact build.

This release keeps the newest ${RETAINED} matching package builds. Install from PyPI and npm for released versions. The preview tag stays on its original commit. The versioned assets and their provenance identify each build.

Check that the CI workflow built a downloaded wheel from this commit:

\`\`\`console
gh attestation verify ${names.wheel} -R ${repository} \\
  --signer-workflow ${repository}/.github/workflows/ci.yml \\
  --source-digest ${commit}
\`\`\`
`,
    );
    yield* gh("release", "edit", TAG, "--repo", repository, "--notes-file", notes);
  }

  const cutoff = builds.length >= RETAINED ? builds[RETAINED - 1] : undefined;
  const stale = cutoff === undefined ? [] : versions.slice(versions.indexOf(cutoff) + 1);

  // A run can finish after thirty newer builds. Its URLs are about to go, so it stays quiet.
  if (!stale.includes(version)) {
    const pulls = yield* capture("gh", ["api", `repos/${repository}/commits/${commit}/pulls`]).pipe(
      Effect.flatMap(Schema.decodeUnknownEffect(Schema.fromJsonString(PullRequests))),
    );
    const pull = pulls.find(
      (candidate) => candidate.merged_at !== null && candidate.base.ref === "main",
    );
    if (pull !== undefined) {
      const comments = yield* capture("gh", [
        "api",
        "--paginate",
        `repos/${repository}/issues/${pull.number}/comments`,
        "--jq",
        ".[].body",
      ]);
      if (!comments.includes(wheelUrl)) {
        const comment = path.join(temporary, "comment.md");
        yield* fs.writeFileString(
          comment,
          `marimo-export \`${version}\` from this pull request is available as a [preview build](${server}/${repository}/releases/tag/${TAG}):

\`\`\`console
uv pip install marimo "marimo-export @ ${wheelUrl}"
pnpm add "${npmUrl}"
\`\`\`
`,
        );
        yield* gh("pr", "comment", `${pull.number}`, "--repo", repository, "--body-file", comment);
      }
    }
  }

  // Pruning follows the announcement, so a failed announcement keeps older builds.
  for (const old of stale) {
    for (const name of [...packageNames(old), artifactNames(old).checksums]) {
      if (listing.has(name)) {
        yield* gh("release", "delete-asset", TAG, name, "--repo", repository, "--yes");
      }
    }
  }

  if (stale.includes(version)) {
    yield* Console.log(
      `Preview ${version} is outside the newest ${RETAINED} builds, so its assets were removed.`,
    );
    return;
  }
  yield* upload(names.checksums, published);
  yield* Console.log(`Published ${wheelUrl} and ${npmUrl}`);
}, Effect.scoped);

export const previewCommand = Command.make(
  "preview",
  {
    commit: Argument.String("commit").pipe(
      Argument.withDescription("Full SHA of the main commit that the artifacts were built from."),
    ),
    dist: Flag.String("dist").pipe(
      Flag.withDescription("Directory that holds the preview artifacts."),
      Flag.withDefault("dist"),
    ),
    repository: Flag.String("repo").pipe(
      Flag.withDescription("GitHub repository in owner/name form."),
      Flag.withFallbackConfig(Config.String("GITHUB_REPOSITORY")),
    ),
  },
  Effect.fn(function* ({ commit, dist, repository }) {
    const server = yield* Config.String("GITHUB_SERVER_URL").pipe(
      Config.withDefault("https://github.com"),
    );
    yield* publishPreview({ dist, commit, repository, server });
  }),
).pipe(
  Command.withDescription(
    "Publish the preview artifacts in dist/ to the rolling preview GitHub release.",
  ),
);

if (import.meta.main) {
  Command.run(previewCommand, { version: "0.0.0" }).pipe(Effect.provide(nodeServices), runMain);
}
