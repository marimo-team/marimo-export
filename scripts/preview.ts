#!/usr/bin/env node

import { runMain } from "@effect/platform-node/NodeRuntime";
import { layer as nodeServices } from "@effect/platform-node/NodeServices";
import { Config, Console, Effect, FileSystem, Option, Path, Schema } from "effect";
import { Argument, Command, Flag } from "effect/cli";

import { artifactNames, sha256 } from "./lib/artifacts.ts";
import { capture, run } from "./lib/process.ts";

const TAG = "preview";
const RETAINED = 30;
const PREVIEW_VERSION = String.raw`\d+\.\d+\.\d+(?:a[1-9]\d*)?\.dev\d+`;
const MARKER = "<!-- marimo-export-preview -->";

export class PreviewError extends Schema.TaggedError<PreviewError>()("PreviewError", {
  message: Schema.String,
}) {}

const Release = Schema.Struct({
  assets: Schema.Array(
    Schema.Struct({ name: Schema.String, size: Schema.Number, state: Schema.String }),
  ),
});

const PullRequest = Schema.Struct({
  state: Schema.String,
  head: Schema.Struct({ sha: Schema.String }),
  merged: Schema.Boolean,
  base: Schema.Struct({ ref: Schema.String }),
});

const PullRequests = Schema.Array(
  Schema.Struct({
    number: Schema.Number,
    merge_commit_sha: Schema.NullOr(Schema.String),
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
  const npm = /^marimo-team-marimo-export-(\d+\.\d+\.\d+)-(?:pr\.([1-9]\d*)|dev)\.(\d+)\.tgz$/.exec(
    name,
  );
  if (!npm) {
    return python ?? checksums;
  }
  const [, base, pull, build] = npm;
  return `${base}${pull ? `a${pull}` : ""}.dev${build}`;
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

const releaseAssets = (repository: string) =>
  capture("gh", ["release", "view", TAG, "--repo", repository, "--json", "assets"])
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

const prBuild = (version: string) => {
  const match = /a(\d+)\.dev(\d+)$/.exec(version);
  return match && { pull: Number(match[1]), run: Number(match[2]) };
};

const prune = Effect.fn(function* (
  repository: string,
  listing: ReadonlySet<string>,
  stale: (version: string) => boolean,
) {
  for (const name of listing) {
    const version = assetVersion(name);
    if (version !== undefined && stale(version)) {
      yield* gh("release", "delete-asset", TAG, name, "--repo", repository, "--yes");
    }
  }
});

const updateComment = Effect.fn(function* (repository: string, pull: number, body: string | null) {
  const id = yield* capture("gh", [
    "api",
    "--paginate",
    `repos/${repository}/issues/${pull}/comments`,
    "--jq",
    `.[] | select(.user.login == "github-actions[bot]" and (.body | startswith("${MARKER}"))) | .id`,
  ]);
  if (!id && body === null) {
    return;
  }
  const fs = yield* FileSystem.FileSystem;
  const comment = yield* fs.makeTempFileScoped();
  yield* fs.writeFileString(
    comment,
    `${MARKER}\n\n${body ?? "The preview for this pull request has expired."}\n`,
  );
  if (id) {
    yield* gh(
      "api",
      "--method",
      "PATCH",
      `repos/${repository}/issues/comments/${id}`,
      "--field",
      `body=@${comment}`,
      "--silent",
    );
  } else {
    yield* gh("pr", "comment", String(pull), "--repo", repository, "--body-file", comment);
  }
});

interface Preview {
  readonly pullRequest: number | undefined;
  readonly closed: boolean;
  readonly dist: string;
  readonly commit: string;
  readonly repository: string;
  readonly server: string;
}

const publishPreview = Effect.fn("publishPreview")(function* ({
  pullRequest,
  closed,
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

  if (closed && pullRequest === undefined) {
    return yield* new PreviewError({ message: "--closed requires --pull-request" });
  }
  if (pullRequest !== undefined) {
    // Events can wait for the release lock while the PR changes head or reopens.
    const pull = yield* capture("gh", ["api", `repos/${repository}/pulls/${pullRequest}`]).pipe(
      Effect.flatMap(Schema.decodeUnknownEffect(Schema.fromJsonString(PullRequest))),
    );
    if (closed) {
      if (pull.state === "closed" && !(pull.merged && pull.base.ref === "main")) {
        yield* updateComment(repository, pullRequest, null);
        const { listing } = yield* releaseAssets(repository);
        yield* prune(repository, listing, (version) => prBuild(version)?.pull === pullRequest);
      }
      return;
    }
    if (pull.state !== "open" || pull.head.sha !== commit) {
      return;
    }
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
  const pr = prBuild(version);
  if (pr?.pull !== pullRequest) {
    return yield* new PreviewError({
      message: `Preview ${version} belongs to a different publication`,
    });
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

  // The tag stays on the first preview commit. Versioned asset URLs identify builds.
  const release = releaseAssets(repository);
  const before = yield* pullRequest !== undefined
    ? release
    : release.pipe(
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

  if (pr) {
    // Reopening at the same head can queue a newer run for the same commit.
    for (const asset of before.listing) {
      const other = prBuild(assetVersion(asset) ?? "");
      if (other?.pull === pr.pull && other.run > pr.run) {
        return;
      }
    }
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
  const versions = [...new Set([...listing].flatMap((name) => assetVersion(name) ?? []))]
    .filter((candidate) => !prBuild(candidate))
    .sort(newestFirst);
  const builds = versions.filter((candidate) =>
    packageNames(candidate).every((name) => published.has(name)),
  );
  const downloads = `${server}/${repository}/releases/download/${TAG}`;
  const wheelUrl = `${downloads}/${names.wheel}`;
  const npmUrl = `${downloads}/${names.tarball}`;

  // A build whose announcement failed still serves its packages, so it competes
  // for the newest links and counts toward the retention window.
  if (pullRequest === undefined && builds[0] === version) {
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

This release keeps the newest ${RETAINED} main builds. Install from PyPI and npm for released versions. The preview tag stays on its original commit. The versioned assets and their provenance identify each build.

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
  const stale = new Set(cutoff === undefined ? [] : versions.slice(versions.indexOf(cutoff) + 1));
  let pull = pullRequest;
  if (pull === undefined) {
    const pulls = yield* capture("gh", ["api", `repos/${repository}/commits/${commit}/pulls`]).pipe(
      Effect.flatMap(Schema.decodeUnknownEffect(Schema.fromJsonString(PullRequests))),
    );
    pull = pulls.find(
      (candidate) =>
        candidate.merged_at !== null &&
        candidate.base.ref === "main" &&
        candidate.merge_commit_sha === commit,
    )?.number;
  }
  if (pull !== undefined) {
    const body = `marimo-export \`${version}\` at [\`${commit.slice(0, 7)}\`](${server}/${repository}/commit/${commit}).

\`\`\`console
uv pip install "marimo-export @ ${wheelUrl}"
pnpm add "${npmUrl}"
\`\`\`${pullRequest === undefined ? "" : "\n\nThis preview tracks the pull request head and expires when the pull request closes."}`;
    yield* updateComment(repository, pull, stale.has(version) ? null : body);
  }

  // Keep the advertised URLs available until their replacement comment succeeds.
  yield* prune(
    repository,
    listing,
    (candidate) =>
      (pullRequest === undefined && stale.has(candidate)) ||
      (pull !== undefined && prBuild(candidate)?.pull === pull && candidate !== version),
  );

  if (stale.has(version)) {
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
      Argument.withDescription("Full SHA of the packaged commit."),
    ),
    pullRequest: Flag.Int("pull-request").pipe(
      Flag.withDescription("Number of the pull request that owns the build."),
      Flag.optional,
    ),
    closed: Flag.Boolean("closed").pipe(
      Flag.withDescription("Expire a closed pull request preview."),
      Flag.withDefault(false),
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
  Effect.fn(function* ({ commit, dist, repository, pullRequest, closed }) {
    const server = yield* Config.String("GITHUB_SERVER_URL").pipe(
      Config.withDefault("https://github.com"),
    );
    yield* publishPreview({
      dist,
      commit,
      repository,
      server,
      pullRequest: Option.getOrUndefined(pullRequest),
      closed,
    });
  }),
).pipe(
  Command.withDescription(
    "Publish the preview artifacts in dist/ to the rolling preview GitHub release.",
  ),
);

if (import.meta.main) {
  Command.run(previewCommand, { version: "0.0.0" }).pipe(Effect.provide(nodeServices), runMain);
}
