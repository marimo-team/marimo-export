import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { describe, expect, test } from "vite-plus/test";
import { openRecording } from "../src/recording/index.js";
import type { JsonValue } from "@marimo-team/portable-json";
import { isJsonString, isRecordValue } from "../src/value-types.js";
import suite from "../../../protocols/recording/cases.json" with { type: "json" };

const report = new URL("../../../protocols/recording/fixtures/report/", import.meta.url);
const base = new URL("https://example.test/sub/recording/");

function fixture(
  overrides: Map<string, string> = new Map(),
  requests: string[] = [],
  directory = report,
): typeof fetch {
  return async (request) => {
    const url = request instanceof Request ? request.url : String(request);
    if (!url.startsWith(base.href)) throw new Error("Unexpected recording URL");
    const member = url.slice(base.href.length);
    requests.push(member);
    return new Response(overrides.get(member) ?? (await readFile(new URL(member, directory))));
  };
}

function change(node: JsonValue, path: readonly (string | number)[], value: JsonValue): JsonValue {
  if (path.length === 0) return value;
  const [head, ...tail] = path;
  if (Array.isArray(node)) {
    return node.map((child: JsonValue, index: number) =>
      index === head ? change(child, tail, value) : child,
    );
  }
  if (!isRecordValue(node) || !isJsonString(head)) throw new Error("Invalid test case path");
  return {
    ...node,
    [head]: change(Object.getOwnPropertyDescriptor(node, head)?.value ?? null, tail, value),
  };
}

describe("recording", () => {
  test("resolves aliases and input vectors, reads media and verifies unique members", async () => {
    const requests: string[] = [];
    const recording = await openRecording(base, { fetch: fixture(new Map(), requests) });
    expect(requests).toEqual(["recording.json"]);
    const weekly = await recording.state();
    expect(weekly).toEqual(await recording.state("default-week"));
    const fortnight = await recording.state({ days: 14 });
    expect(new TextDecoder().decode(await recording.media(fortnight.reads.total!.media))).toBe(
      "84",
    );
    expect(weekly.extensions["org.example.report"]!.data).toMatchObject({ title: "7-day report" });
    expect(Object.isFrozen(fortnight.reads.total!.media)).toBe(true);
    requests.length = 0;
    await recording.verify();
    expect(requests.length).toBe(5);
    expect(new Set(requests).size).toBe(requests.length);
  });

  test("opens a recording that publishes a named read and no displayed outputs", async () => {
    const recording = await openRecording(base, {
      fetch: fixture(new Map(), [], new URL("../values-only/", report)),
    });
    expect(recording.manifest.outputs).toEqual([]);
    const state = await recording.state();
    expect(state.notebook.some(({ kind }) => kind === "cell")).toBe(true);
    expect(new TextDecoder().decode(await recording.media(state.reads.total!.media))).toBe("42");
    await recording.verify();
  });

  test.each([
    ...suite.cases.map((item) => ({ ...item, valid: false })),
    ...suite.valid.map((item) => ({ ...item, valid: true })),
  ])("$name", async ({ target, path, value, valid }) => {
    const original = await openRecording(base, { fetch: fixture() });
    let mutated;
    const overrides = new Map<string, string>();
    if (target === "manifest") {
      mutated = change(original.manifest, path, value);
    } else {
      const state = change(await original.state(), path, value);
      const text = JSON.stringify(state);
      const ref = {
        sha256: createHash("sha256").update(text).digest("hex"),
        size: Buffer.byteLength(text),
      };
      overrides.set(`states/${ref.sha256}.json`, text);
      mutated = change(original.manifest, ["states", 0, "state"], ref);
    }
    overrides.set("recording.json", JSON.stringify(mutated));
    const verify = async () => (await openRecording(base, { fetch: fixture(overrides) })).verify();
    if (valid) await expect(verify()).resolves.toBeUndefined();
    else await expect(verify()).rejects.toThrow();
  });

  test("checks widget values against every input vector sharing a state document", async () => {
    const original = await openRecording(base, { fetch: fixture() });
    const ref = original.manifest.states[0]!.state;
    const manifest = change(original.manifest, ["states", 1, "state"], ref);
    const recording = await openRecording(base, {
      fetch: fixture(new Map([["recording.json", JSON.stringify(manifest)]])),
    });
    expect((await recording.state("weekly")).widgets?.values).toEqual({ "c1-0": 7 });
    await expect(recording.state("fortnight")).rejects.toThrow(/widget value/);
    await expect(recording.verify()).rejects.toThrow(/widget value/);
  });

  test("applies byte budgets at the operation that reads each member", async () => {
    const bytes = await readFile(new URL("recording.json", report));
    await expect(
      openRecording(base, {
        fetch: fixture(),
        limits: { manifestBytes: bytes.length - 1 },
      }),
    ).rejects.toThrow(/limit/);
    const recording = await openRecording(base, {
      fetch: fixture(),
      limits: { manifestBytes: bytes.length, memberBytes: 0 },
    });
    await expect(recording.state()).rejects.toThrow(/member/);
    const lazy = await openRecording(base, { fetch: fixture(), limits: { totalBytes: 0 } });
    expect((await lazy.state()).reads.total!.variable).toBe("summary");
    await expect(lazy.verify()).rejects.toThrow(/verification byte limit/);
  });

  test("admits a larger declared member when the caller raises its budget", async () => {
    const original = await openRecording(base, { fetch: fixture() });
    const size = 65 * 1024 * 1024;
    const manifest = change(original.manifest, ["states", 0, "state", "size"], size);
    const fetch = fixture(new Map([["recording.json", JSON.stringify(manifest)]]));
    const recording = await openRecording(base, { fetch });
    await expect(recording.state()).rejects.toThrow(/member/);
    const raised = await openRecording(base, { fetch, limits: { memberBytes: size } });
    await expect(raised.state()).rejects.toThrow(/unexpected size/);
  });

  test("rejects changed media with the original byte length", async () => {
    const overrides = new Map<string, string>();
    const recording = await openRecording(base, { fetch: fixture(overrides) });
    const ref = (await recording.state()).reads.total!.media;
    overrides.set(`media/${ref.sha256}`, "41");
    await expect(recording.media(ref)).rejects.toThrow(/digest/);
    await expect(recording.verify()).rejects.toThrow(/digest/);
  });

  test("cancels an oversized manifest stream while it is being read", async () => {
    let cancelled = false;
    const fetch = async () =>
      new Response(
        new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(new Uint8Array(17));
          },
          cancel() {
            cancelled = true;
          },
        }),
      );
    await expect(openRecording(base, { fetch, limits: { manifestBytes: 16 } })).rejects.toThrow(
      /byte limit/,
    );
    expect(cancelled).toBe(true);
  });

  test("aborting a pending state read closes its response body", async () => {
    let started!: () => void;
    const ready = new Promise<void>((resolve) => {
      started = resolve;
    });
    let cancelled = false;
    const fetchManifest = fixture();
    const fetch: typeof globalThis.fetch = async (request, init) => {
      const url = request instanceof Request ? request.url : String(request);
      if (url.endsWith("/recording.json")) return fetchManifest(request, init);
      return new Response(
        new ReadableStream<Uint8Array>({
          pull() {
            started();
          },
          cancel() {
            cancelled = true;
          },
        }),
      );
    };
    const recording = await openRecording(base, { fetch });
    const controller = new AbortController();
    const reading = recording.state("weekly", { signal: controller.signal });
    await ready;
    controller.abort();
    await expect(reading).rejects.toThrow(/abort/i);
    expect(cancelled).toBe(true);
  });

  test("rejects an aborted media read before fetching", async () => {
    const requests: string[] = [];
    const recording = await openRecording(base, { fetch: fixture(new Map(), requests) });
    const ref = (await recording.state()).reads.total!.media;
    requests.length = 0;
    await expect(recording.media(ref, { signal: AbortSignal.abort() })).rejects.toThrow(/abort/i);
    expect(requests).toEqual([]);
  });
});
