#!/usr/bin/env node

// This file imports Node.js builtins alone. The org release tooling runs it in a
// disposable checkout that has no node_modules.
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";

const PYTHON_MANIFEST = "packages/python/pyproject.toml";
const NPM_MANIFEST = "packages/js/package.json";
const USAGE = `Usage: node scripts/version.ts
       node scripts/version.ts set <version>
       node scripts/version.ts preview <40-character-commit-sha> [<pull-request> <run-number>]`;

class UsageError extends Error {}

/** Maps a coordinated Python package version to its npm version. */
export function npmVersion(version: string): string {
  const match = /^(\d+\.\d+\.\d+)(?:(?:a([1-9]\d*))?\.dev(\d+))?$/.exec(version);
  if (match === null) {
    throw new Error(`Invalid release or preview version: ${version}`);
  }
  const [, release, pull, dev] = match;
  if (pull !== undefined) {
    return `${release}-pr.${pull}.${dev}`;
  }
  return dev === undefined ? `${release}` : `${release}-dev.${dev}`;
}

function capture(command: string, args: ReadonlyArray<string>): string {
  return execFileSync(command, args, {
    encoding: "utf8",
    stdio: ["ignore", "pipe", "inherit"],
  }).trim();
}

function readNpmManifest(): object {
  const manifest: unknown = JSON.parse(readFileSync(NPM_MANIFEST, "utf8"));
  if (typeof manifest !== "object" || manifest === null || Array.isArray(manifest)) {
    throw new Error(`${NPM_MANIFEST} must contain a JSON object`);
  }
  return manifest;
}

/** Reads the Python version and requires the npm manifest to carry the same release. */
function readVersion(): string {
  // uv colors the version when FORCE_COLOR is set, as task runners do.
  const version = capture("uv", [
    "version",
    "--package",
    "marimo-export",
    "--frozen",
    "--short",
    "--color",
    "never",
  ]);
  const manifest = readNpmManifest();
  const mirror = "version" in manifest ? manifest.version : undefined;
  if (mirror !== npmVersion(version)) {
    throw new Error(
      `Version mismatch: ${PYTHON_MANIFEST} has ${version}, ${NPM_MANIFEST} has ${String(mirror)}`,
    );
  }
  return version;
}

function setVersion(version: string): void {
  const mirror = npmVersion(version);
  execFileSync("uv", ["version", "--package", "marimo-export", "--no-sync", version], {
    stdio: ["ignore", "inherit", "inherit"],
  });
  writeFileSync(
    NPM_MANIFEST,
    `${JSON.stringify({ ...readNpmManifest(), version: mirror }, null, 2)}\n`,
  );
}

function previewVersion(commit: string, pull?: string, run?: string): string {
  // The parent supplies the base, so tagging this commit later keeps its preview
  // version. The tag glob also matches suffixes such as -rc1, and only final
  // tags supply the base.
  const base = capture("git", [
    "tag",
    "--merged",
    `${commit}^`,
    "--list",
    "v*",
    "--sort=-v:refname",
  ])
    .split("\n")
    .map((tag) => /^v(\d+)\.(\d+)\.(\d+)$/.exec(tag))
    .find((match) => match !== null);
  if (base === undefined) {
    throw new Error(
      `No vX.Y.Z release tag precedes ${commit}. Fetch tags and full history, then retry.`,
    );
  }
  const [tag, major, minor, patch] = base;
  const release = `${major}.${minor}.${Number(patch) + 1}`;
  if (pull !== undefined) {
    return `${release}a${pull}.dev${run}`;
  }
  const count = capture("git", ["rev-list", "--count", `${tag}..${commit}`]);
  return `${release}.dev${count}`;
}

function main(args: ReadonlyArray<string>): void {
  const [command, value, ...rest] = args;
  if (command === undefined) {
    process.stdout.write(`${JSON.stringify({ version: readVersion() })}\n`);
  } else if (command === "set" && value !== undefined && rest.length === 0) {
    setVersion(value);
  } else if (
    command === "preview" &&
    value !== undefined &&
    /^[0-9a-f]{40}$/.test(value) &&
    (rest.length === 0 || (rest.length === 2 && rest.every((part) => /^[1-9]\d*$/.test(part))))
  ) {
    process.stdout.write(`${previewVersion(value, rest[0], rest[1])}\n`);
  } else {
    throw new UsageError(USAGE);
  }
}

if (import.meta.main) {
  try {
    main(process.argv.slice(2));
  } catch (error) {
    process.stderr.write(`ERROR: ${error instanceof Error ? error.message : String(error)}\n`);
    process.exitCode = error instanceof UsageError ? 2 : 1;
  }
}
