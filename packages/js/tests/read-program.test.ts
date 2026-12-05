import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

import { describe, expect, test } from "vite-plus/test";

import { buildReadCode } from "@marimo-team/marimo-export/internal/read-program";
import type {
  ReadProgramEnvelope,
  ReadProgramOptions,
  ReadProgramRequest,
} from "@marimo-team/marimo-export/internal/read-program";

const root = fileURLToPath(new URL("../../..", import.meta.url));

// Runs scratch code as a host's runtime.execute does: statements, then the
// last expression's display through `_mime_()`.
const runner = `
import ast, datetime, json, sys
namespace = {"report": {"days": [datetime.date(2026, 1, 2), datetime.date(2026, 1, 3)]}}
tree = ast.parse(sys.stdin.read())
last = tree.body.pop()
exec(compile(tree, "<scratch>", "exec"), namespace)
result = eval(compile(ast.Expression(last.value), "<scratch>", "eval"), namespace)
print(result._mime_()[1])
`;

function isEnvelope(value: unknown): value is ReadProgramEnvelope {
  return (
    typeof value === "object" &&
    value !== null &&
    "read" in value &&
    typeof value.read === "string" &&
    "kind" in value &&
    (value.kind === "bytes" || value.kind === "error")
  );
}

function run(
  request: Partial<ReadProgramRequest>,
  options?: ReadProgramOptions,
): ReadProgramEnvelope {
  const code = buildReadCode(
    {
      nonce: "read-1",
      name: "report",
      tokens: [],
      accept: ["application/json"],
      size: null,
      limit: 1024,
      start: 0,
      slice: 1024,
      ...request,
    },
    options,
  );
  const output = execFileSync("uv", ["run", "--frozen", "python", "-I", "-c", runner], {
    cwd: root,
    input: code,
    encoding: "utf8",
  });
  const envelope: unknown = JSON.parse(output);
  if (!isEnvelope(envelope)) {
    throw new Error(`The read program answered ${output}.`);
  }
  return envelope;
}

function text(envelope: ReadProgramEnvelope): string {
  if (envelope.kind !== "bytes") {
    throw new Error(envelope.message);
  }
  return Buffer.from(envelope.data, "base64").toString("utf8");
}

// The first `uv run` installs the locked Python environment.
describe("read program", { timeout: 120_000 }, () => {
  test("applies a transform after the pointer and represents with caller rules", () => {
    const envelope = run(
      { tokens: ["days"] },
      {
        transform: { source: "def latest(days):\n    return days[-1:]\n", call: "latest" },
        rules: [
          {
            source: "def register(rules):\n    rules.data('datetime:date', lambda day: day.day)\n",
          },
        ],
      },
    );

    expect(text(envelope)).toBe("[3]");
  });

  test("names the transform file and line when a transform raises", () => {
    const envelope = run(
      {},
      {
        transform: {
          source: "def broken(report):\n    raise KeyError('rows')\n",
          call: "broken",
          filename: "views.py",
        },
      },
    );

    expect(envelope).toMatchObject({
      kind: "error",
      code: "read-failed",
      message: "The transform raised KeyError: 'rows' (views.py, line 2).",
    });
  });

  test("refuses sources in another language", () => {
    expect(() =>
      buildReadCode(
        {
          nonce: "n",
          name: "report",
          tokens: [],
          accept: [],
          size: null,
          limit: 1,
          start: 0,
          slice: 1,
        },
        { transform: { source: "x => x", language: "javascript" } },
      ),
    ).toThrow(TypeError);
  });
});
