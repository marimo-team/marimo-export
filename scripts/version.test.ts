import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { afterEach, describe, expect, it } from "vite-plus/test";

const SCRIPT = fileURLToPath(new URL("version.ts", import.meta.url));
const GIT_IDENTITY = {
  GIT_AUTHOR_NAME: "Export",
  GIT_AUTHOR_EMAIL: "export@example.test",
  GIT_COMMITTER_NAME: "Export",
  GIT_COMMITTER_EMAIL: "export@example.test",
  GIT_CONFIG_GLOBAL: "/dev/null",
  GIT_CONFIG_NOSYSTEM: "1",
};

const directories: Array<string> = [];

afterEach(() => {
  for (const directory of directories.splice(0)) {
    rmSync(directory, { recursive: true, force: true });
  }
});

const temporary = (): string => {
  const directory = mkdtempSync(join(tmpdir(), "marimo-export-version-"));
  directories.push(directory);
  return directory;
};

const execute = (cwd: string, command: string, args: ReadonlyArray<string>) => {
  const result = spawnSync(command, args, {
    cwd,
    encoding: "utf8",
    env: { ...process.env, ...GIT_IDENTITY },
  });
  return { status: result.status, stdout: result.stdout.trim(), stderr: result.stderr };
};

const version = (cwd: string, ...args: ReadonlyArray<string>) =>
  execute(cwd, process.execPath, [SCRIPT, ...args]);

/** A uv workspace with the two manifests that carry the release version. */
const workspace = (python: string, npm: string): string => {
  const root = temporary();
  mkdirSync(join(root, "packages/python"), { recursive: true });
  mkdirSync(join(root, "packages/js"), { recursive: true });
  writeFileSync(
    join(root, "pyproject.toml"),
    '[tool.uv.workspace]\nmembers = ["packages/python"]\n',
  );
  writeFileSync(
    join(root, "packages/python/pyproject.toml"),
    `[project]\nname = "marimo-export"\nversion = "${python}"\nrequires-python = ">=3.10"\n`,
  );
  writeFileSync(
    join(root, "packages/js/package.json"),
    `${JSON.stringify({ name: "@marimo-team/marimo-export", version: npm, type: "module" }, null, 2)}\n`,
  );
  expect(execute(root, "uv", ["lock"]).status).toBe(0);
  return root;
};

const manifests = (root: string) => ({
  python: readFileSync(join(root, "packages/python/pyproject.toml"), "utf8"),
  npm: JSON.parse(readFileSync(join(root, "packages/js/package.json"), "utf8")) as unknown,
});

const repository = (): string => {
  const root = temporary();
  execute(root, "git", ["init", "--quiet"]);
  return root;
};

const commit = (root: string): string => {
  execute(root, "git", ["commit", "--allow-empty", "-m", "change"]);
  return execute(root, "git", ["rev-parse", "HEAD"]).stdout;
};

// Each case launches uv or git, which take seconds on a cold CI runner.
describe("release version", { timeout: 30_000 }, () => {
  it("prints the version that both manifests carry", () => {
    const result = version(workspace("1.2.3", "1.2.3"));

    expect(result).toMatchObject({ status: 0, stdout: '{"version":"1.2.3"}' });
  });

  it("reads a preview version through its npm form", () => {
    const result = version(workspace("1.2.4.dev7", "1.2.4-dev.7"));

    expect(result).toMatchObject({ status: 0, stdout: '{"version":"1.2.4.dev7"}' });
  });

  it("rejects manifests that carry different versions", () => {
    const result = version(workspace("1.2.3", "1.2.2"));

    expect(result.status).toBe(1);
    expect(result.stderr).toContain("Version mismatch");
    expect(result.stdout).toBe("");
  });

  it("sets a release version in both manifests", () => {
    const root = workspace("1.2.3", "1.2.3");

    expect(version(root, "set", "1.3.0").status).toBe(0);

    expect(manifests(root).python).toContain('version = "1.3.0"');
    expect(manifests(root).npm).toEqual({
      name: "@marimo-team/marimo-export",
      version: "1.3.0",
      type: "module",
    });
    expect(version(root).stdout).toBe('{"version":"1.3.0"}');
    expect(execute(root, "uv", ["lock", "--check"]).status).toBe(0);
  });

  it("sets a preview version in the form each registry expects", () => {
    const root = workspace("1.2.3", "1.2.3");

    expect(version(root, "set", "1.2.4.dev12").status).toBe(0);

    expect(manifests(root).python).toContain('version = "1.2.4.dev12"');
    expect(manifests(root).npm).toMatchObject({ version: "1.2.4-dev.12" });
  });

  it("rejects a version outside the release and preview forms", () => {
    const root = workspace("1.2.3", "1.2.3");

    expect(version(root, "set", "1.3.0rc1").status).toBe(1);

    expect(manifests(root).python).toContain('version = "1.2.3"');
    expect(manifests(root).npm).toMatchObject({ version: "1.2.3" });
  });

  it.each([[["set"]], [["set", "1.3.0", "extra"]], [["preview", "abc123"]], [["publish"]]])(
    "exits with a usage error for %j",
    (args) => {
      const result = version(temporary(), ...args);

      expect(result.status).toBe(2);
      expect(result.stderr).toContain("Usage:");
    },
  );
});

describe("preview version", { timeout: 30_000 }, () => {
  it("counts commits after the latest release and keeps its number once tagged", () => {
    const root = repository();
    commit(root);
    execute(root, "git", ["tag", "-a", "v0.1.4", "-m", "release"]);
    const first = commit(root);
    const candidate = commit(root);
    const beforeTag = version(root, "preview", candidate).stdout;
    execute(root, "git", ["tag", "-a", "v0.1.5", "-m", "release", candidate]);
    const next = commit(root);

    expect([
      version(root, "preview", first).stdout,
      beforeTag,
      version(root, "preview", candidate).stdout,
      version(root, "preview", next).stdout,
    ]).toEqual(["0.1.5.dev1", "0.1.5.dev2", "0.1.5.dev2", "0.1.6.dev1"]);
  });

  it("names PR builds by their head's release base, PR number and CI run", () => {
    const root = repository();
    commit(root);
    execute(root, "git", ["tag", "v0.2.2"]);
    const head = commit(root);
    execute(root, "git", ["tag", "v0.3.0", commit(root)]);
    expect(version(root, "preview", head, "141", "87").stdout).toBe("0.2.3a141.dev87");
    expect(version(root, "preview", head, "142", "88").stdout).toBe("0.2.3a142.dev88");
  });

  it("sets a PR build version in the form each registry expects", () => {
    const root = workspace("0.2.2", "0.2.2");

    expect(version(root, "set", "0.2.3a141.dev87").status).toBe(0);

    expect(manifests(root).npm).toMatchObject({ version: "0.2.3-pr.141.87" });
    expect(version(root).stdout).toBe('{"version":"0.2.3a141.dev87"}');
  });

  it("orders release tags by number", () => {
    const root = repository();
    commit(root);
    execute(root, "git", ["tag", "v0.9.0"]);
    commit(root);
    execute(root, "git", ["tag", "v0.10.0"]);
    const candidate = commit(root);

    expect(version(root, "preview", candidate).stdout).toBe("0.10.1.dev1");
  });

  it("ignores suffixed tags and tags outside the commit's history", () => {
    const root = repository();
    const released = commit(root);
    execute(root, "git", ["tag", "v0.1.4", released]);
    execute(root, "git", ["checkout", "--quiet", "--detach", released]);
    execute(root, "git", ["commit", "--allow-empty", "-m", "side branch"]);
    execute(root, "git", ["tag", "v9.0.0"]);
    execute(root, "git", ["checkout", "--quiet", "--detach", released]);
    commit(root);
    execute(root, "git", ["tag", "v0.1.5-rc1"]);
    execute(root, "git", ["tag", "v0.1.5.dev10"]);
    const candidate = commit(root);

    expect(version(root, "preview", candidate)).toMatchObject({ status: 0, stdout: "0.1.5.dev2" });
  });

  it("requires an earlier release tag", () => {
    const root = repository();
    commit(root);
    const candidate = commit(root);

    const result = version(root, "preview", candidate);

    expect(result.status).toBe(1);
    expect(result.stderr).toContain("No vX.Y.Z release tag precedes");
  });
});
