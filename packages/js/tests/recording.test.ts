import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { describe, expect, test } from "vite-plus/test";
import { openRecording, RecordingError, valueKey } from "@marimo-team/marimo-export";
import type { JsonValue, RecordingLoader } from "@marimo-team/marimo-export";
import { parsePortableJson } from "@marimo-team/marimo-export/portable-json";
import { isJsonArray, isJsonString, isRecordValue } from "../src/value-types";
import suite from "../../../protocols/recording/cases.json" with { type: "json" };

const report = new URL("../../../protocols/recording/fixtures/report/", import.meta.url);
const base = new URL("https://example.test/sub/recording/");

function fixture(
  overrides: Map<string, string | Uint8Array> = new Map(),
  requests: Array<string> = [],
  directory = report,
): typeof fetch {
  return async (request) => {
    const url = typeof request === "object" && "url" in request ? request.url : String(request);
    if (!url.startsWith(base.href)) {
      throw new Error("Unexpected recording URL");
    }
    const member = url.slice(base.href.length);
    requests.push(member);
    const override = overrides.get(member);
    if (override !== undefined) {
      return new Response(typeof override === "string" ? override : new Uint8Array(override));
    }
    try {
      return new Response(await readFile(new URL(member, directory)));
    } catch {
      return new Response(null, { status: 404 });
    }
  };
}

function fixtureLoader(
  overrides: Map<string, Uint8Array> = new Map(),
  requests: Array<string> = [],
  directory = report,
): RecordingLoader {
  return {
    async read(path) {
      requests.push(path);
      const override = overrides.get(path);
      if (override !== undefined) {
        return override;
      }
      return new Uint8Array(await readFile(new URL(path, directory)));
    },
  };
}

async function readWireJson(path: string, directory = report): Promise<JsonValue> {
  return parsePortableJson(await readFile(new URL(path, directory), "utf8"));
}

async function expectRecordingError(
  promise: Promise<unknown>,
  code: RecordingError["code"],
  message?: RegExp,
): Promise<RecordingError> {
  try {
    await promise;
  } catch (error) {
    expect(error).toBeInstanceOf(RecordingError);
    if (!(error instanceof RecordingError)) {
      throw error;
    }
    expect(error.code).toBe(code);
    if (message !== undefined) {
      expect(error.message).toMatch(message);
    }
    return error;
  }
  throw new Error(`Expected RecordingError(${code}) but promise resolved.`);
}

function change(
  node: JsonValue,
  path: ReadonlyArray<string | number>,
  value: JsonValue,
): JsonValue {
  if (path.length === 0) {
    return value;
  }
  const [head, ...tail] = path;
  if (isJsonArray(node)) {
    return node.map((child, index) => (index === head ? change(child, tail, value) : child));
  }
  if (!isRecordValue(node) || !isJsonString(head)) {
    throw new Error("Invalid test case path");
  }
  return {
    ...node,
    [head]: change(Object.getOwnPropertyDescriptor(node, head)?.value ?? null, tail, value),
  };
}

function withStateUpdate(
  manifest: JsonValue,
  stateDoc: JsonValue,
  overrides: Map<string, string | Uint8Array>,
): JsonValue {
  const text = JSON.stringify(stateDoc);
  const ref = {
    sha256: createHash("sha256").update(text).digest("hex"),
    size: Buffer.byteLength(text),
  };
  overrides.set(`states/${ref.sha256}.json`, text);
  return change(manifest, ["states", 0, "state"], ref);
}

describe("recording", () => {
  test("resolves aliases and input vectors, reads media and verifies unique members", async () => {
    const requests: Array<string> = [];
    const recording = await openRecording(base, { fetch: fixture(new Map(), requests) });
    expect(requests).toEqual(["recording.json"]);
    expect(recording.defaultState).toBe("weekly");
    expect(recording.inputs).toEqual({ days: "control" });
    expect(recording.outputs).toEqual(["c2"]);
    expect(recording.provenance).toEqual({
      notebookId: "n1",
      source: "report.py",
      documentEtag: "document-1",
      rules: [],
    });
    expect(recording.catalog.length).toBeGreaterThan(0);
    expect(recording.extensions()).toEqual([]);
    expect(recording.extension("org.example.missing")).toBeUndefined();
    expect("manifest" in recording).toBe(false);
    expect("media" in recording).toBe(false);
    expect("state" in recording.states[0]!).toBe(false);

    const weekly = await recording.state();
    const byAlias = await recording.state("default-week");
    expect(weekly.names).toEqual(["weekly", "default-week"]);
    expect(weekly.inputs).toEqual({ days: 7 });
    expect(byAlias.names).toEqual(weekly.names);
    expect(byAlias.inputs).toEqual(weekly.inputs);
    expect(weekly.readNames).toEqual(["total"]);
    expect(weekly.readProblemNames).toEqual([]);
    expect(weekly.filePaths).toEqual(["public/trend.svg"]);
    expect(weekly.extensions()).toEqual(["org.example.report"]);

    const totalMeta = weekly.readMeta("total");
    expect(totalMeta).toEqual({
      variable: "summary",
      variableId: "e-7-summary",
      pointer: "/total",
      accept: ["application/json"],
      accepted: "application/json",
      revision: { executionId: "e-7", update: 0 },
      media: { mimetype: "application/json", size: 2 },
    });
    expect("sha256" in totalMeta!.media).toBe(false);
    expect(Object.isFrozen(totalMeta!.media)).toBe(true);
    expect(weekly.readMeta("missing")).toBeUndefined();

    const fortnight = await recording.state({ days: 14 });
    const total = await fortnight.read("total");
    expect(total.mimetype).toBe("application/json");
    expect(total.size).toBe(2);
    expect(total.text()).toBe("84");
    expect(total.json()).toBe(84);
    expect("sha256" in total).toBe(false);

    const trendMeta = weekly.fileMeta("public/trend.svg");
    expect(trendMeta).toEqual({
      mimetype: "image/svg+xml",
      size: 146,
      width: 80,
      height: 24,
    });
    expect(weekly.fileMeta("missing.svg")).toBeUndefined();
    const trend = await weekly.file("public/trend.svg");
    expect(trend.mimetype).toBe("image/svg+xml");
    expect(trend.width).toBe(80);
    expect(trend.height).toBe(24);
    expect(trend.text()).toContain("<svg");

    const reportExt = weekly.extension<{ readonly title: string; readonly version: number }>(
      "org.example.report",
    );
    expect(reportExt).toBeDefined();
    expect(reportExt!.namespace).toBe("org.example.report");
    expect(reportExt!.data).toMatchObject({ title: "7-day report", version: 1 });
    expect(reportExt!.mediaNames).toEqual(["preview"]);
    expect(reportExt!.mediaMeta("preview")).toEqual({
      mimetype: "image/svg+xml",
      size: 146,
      width: 80,
      height: 24,
    });
    expect(reportExt!.mediaMeta("missing")).toBeUndefined();
    const preview = await reportExt!.media("preview");
    expect(preview.text()).toContain("<svg");

    const snapshot = weekly.snapshot();
    expect(snapshot.events.some(({ kind }) => kind === "output")).toBe(true);
    expect(snapshot.controls.days).toEqual({
      objectId: "c1-0",
      domain: { kind: "range", start: 7, step: 7, stop: 14 },
    });
    expect(snapshot.widgets).toEqual({
      runtimeId: "r1",
      values: { "c1-0": 7 },
      models: [],
    });

    requests.length = 0;
    await recording.verify();
    expect(requests.length).toBe(5);
    expect(new Set(requests).size).toBe(requests.length);
  });

  test("opens and verifies a recording through a custom RecordingLoader", async () => {
    const requests: Array<string> = [];
    const recording = await openRecording(fixtureLoader(new Map(), requests));
    expect(requests).toEqual(["recording.json"]);
    const state = await recording.state("weekly");
    const total = await state.read("total");
    expect(total.json()).toBe(42);
    const trend = await state.file("public/trend.svg");
    expect(trend.bytes.byteLength).toBe(146);
    const preview = await state.extension("org.example.report")!.media("preview");
    expect(preview.bytes.byteLength).toBe(146);
    requests.length = 0;
    await recording.verify();
    expect(requests.length).toBe(5);
  });

  test("enforces byte budgets and size checks on a naive RecordingLoader", async () => {
    const manifestBytes = (await readFile(new URL("recording.json", report))).byteLength;
    await expectRecordingError(
      openRecording(fixtureLoader(), { limits: { manifestBytes: manifestBytes - 1 } }),
      "limit-exceeded",
      /byte limit/,
    );

    const statePath =
      "states/f494263b7ad79d63a4dabc7e738bbdbb2fb019e82d30a76ad792d77f71fd2f87.json";
    const truncated = new Uint8Array([123, 125]);
    const recording = await openRecording(fixtureLoader(new Map([[statePath, truncated]])));
    await expectRecordingError(recording.state("weekly"), "integrity", /unexpected size/);
  });

  test("selects the state whose inputs have the value key of the requested inputs", async () => {
    const recording = await openRecording(base, { fetch: fixture(new Map(), []) });
    const pairs = recording.states.map(async (entry) => {
      const reordered = Object.fromEntries(Object.entries(entry.inputs).reverse());
      expect(valueKey(reordered)).toBe(valueKey(entry.inputs));
      return Promise.all([recording.state(reordered), recording.state(entry.names[0])]);
    });
    for (const [selected, named] of await Promise.all(pairs)) {
      expect(selected.names).toEqual(named.names);
      expect(selected.inputs).toEqual(named.inputs);
      expect(selected.snapshot()).toEqual(named.snapshot());
    }
    expect(valueKey({ days: 14 })).not.toBe(valueKey({ days: "14" }));
  });

  test("opens a recording that publishes a named read and no displayed outputs", async () => {
    const recording = await openRecording(base, {
      fetch: fixture(new Map(), [], new URL("../values-only/", report)),
    });
    expect(recording.outputs).toEqual([]);
    const state = await recording.state();
    expect(state.snapshot().events.some(({ kind }) => kind === "cell")).toBe(true);
    expect((await state.read("total")).text()).toBe("42");
    await recording.verify();
  });

  describe("replay by accepted entry", () => {
    const valuesOnly = new URL("../values-only/", report);
    const open = () => openRecording(base, { fetch: fixture(new Map(), [], valuesOnly) });
    const doubled = {
      language: "python",
      sha256: "7fca1b25d7b12e9b3181993608da506c34e00b556bbcd1c7502787c310278741",
    };

    test("names the accepted entry and the transform of each read", async () => {
      const state = await (await open()).state();
      expect(state.readMeta("total")).toMatchObject({ accepted: "application/json" });
      expect(state.readMeta("total")).not.toHaveProperty("transform");
      expect(state.readMeta("doubled")).toMatchObject({
        accepted: "application/json",
        transform: doubled,
      });
      expect(state.readMeta("display")).toMatchObject({
        accept: [],
        accepted: "*/*",
        media: { mimetype: "text/plain" },
      });
      expect(state.readProblem("missing")).toMatchObject({
        accept: ["application/json", "text/plain"],
      });
    });

    test("lists the session rules in provenance", async () => {
      expect((await open()).provenance.rules).toEqual([
        {
          language: "python",
          sha256: "cdc5e90208640a6a348ffa8428d8cdf5dba2b542972ee49e4e28b3a2dee21add",
        },
      ]);
    });

    test.each(suite.replay)("replays $name", async ({ read, accept, answer, available }) => {
      const state = await (await open()).state();
      const reading = state.read(read, accept === null ? undefined : { accept });
      if (answer === "media") {
        expect((await reading).bytes.length).toBeGreaterThan(0);
        return;
      }
      const error = await expectRecordingError(
        reading,
        answer === "read-problem" ? "read-problem" : "not-acceptable",
      );
      expect(error.code).toBe(answer);
      expect(error.available).toEqual(available);
      if (answer === "not-acceptable") {
        expect(error.problem?.status).toBe(406);
      }
    });
  });

  test.each([
    ...suite.cases.map((item) => ({ ...item, valid: false })),
    ...suite.valid.map((item) => ({ ...item, valid: true })),
  ])("$name", async ({ target, path, value, valid }) => {
    const originalManifest = await readWireJson("recording.json");
    const firstStateSha = "f494263b7ad79d63a4dabc7e738bbdbb2fb019e82d30a76ad792d77f71fd2f87";
    let mutated: JsonValue;
    const overrides = new Map<string, string | Uint8Array>();
    if (target === "manifest") {
      mutated = change(originalManifest, path, value);
    } else {
      const originalState = await readWireJson(`states/${firstStateSha}.json`);
      const state = change(originalState, path, value);
      mutated = withStateUpdate(originalManifest, state, overrides);
    }
    overrides.set("recording.json", JSON.stringify(mutated));
    const verify = async () => (await openRecording(base, { fetch: fixture(overrides) })).verify();
    if (valid) {
      await expect(verify()).resolves.toBeUndefined();
    } else {
      await expect(verify()).rejects.toBeInstanceOf(RecordingError);
    }
  });

  test("checks widget values against every input vector sharing a state document", async () => {
    const originalManifest = await readWireJson("recording.json");
    const ref = {
      sha256: "f494263b7ad79d63a4dabc7e738bbdbb2fb019e82d30a76ad792d77f71fd2f87",
      size: 3477,
    };
    const manifest = change(originalManifest, ["states", 1, "state"], ref);
    const recording = await openRecording(base, {
      fetch: fixture(new Map([["recording.json", JSON.stringify(manifest)]])),
    });
    expect((await recording.state("weekly")).snapshot().widgets?.values).toEqual({ "c1-0": 7 });
    await expectRecordingError(recording.state("fortnight"), "invalid-format", /widget value/);
    await expectRecordingError(recording.verify(), "invalid-format", /widget value/);
  });

  test("surfaces structured RecordingError codes across failure modes", async () => {
    const originalManifest = await readWireJson("recording.json");
    const originalState = await readWireJson(
      "states/f494263b7ad79d63a4dabc7e738bbdbb2fb019e82d30a76ad792d77f71fd2f87.json",
    );

    // unsupported: manifest version > 1 and non-HTTP URL
    const unsupportedManifest = change(originalManifest, ["version"], 2);
    await expectRecordingError(
      openRecording(base, {
        fetch: fixture(new Map([["recording.json", JSON.stringify(unsupportedManifest)]])),
      }),
      "unsupported",
      /version/,
    );
    await expectRecordingError(openRecording("ftp://example.test/recording/"), "unsupported");

    // not-found: missing HTTP file, state, read, file, extension media
    await expectRecordingError(
      openRecording("https://example.test/sub/recording/missing/", {
        fetch: async () => new Response(null, { status: 404 }),
      }),
      "not-found",
    );
    const recording = await openRecording(base, { fetch: fixture() });
    await expectRecordingError(recording.state("missing"), "not-found");
    await expectRecordingError(recording.state({ days: 999 }), "not-found");
    const state = await recording.state("weekly");
    await expectRecordingError(state.read("missing"), "not-found");
    await expectRecordingError(state.file("missing.svg"), "not-found");
    await expectRecordingError(
      state.extension("org.example.report")!.media("missing"),
      "not-found",
    );

    // read-problem: state.read throws RecordingError("read-problem") with .problem populated
    const problemPayload = {
      type: "urn:marimo:problem:not-found",
      title: "Not found",
      status: 404 as const,
      detail: "The pointer selects no value.",
    };
    const stateWithProblem = change(originalState, ["read_problems"], {
      missing_field: {
        variable: "summary",
        variable_id: "e-7-summary",
        pointer: "/missing",
        accept: ["application/json"],
        revision: { execution_id: "e-7", update: 0 },
        problem: problemPayload,
      },
    });
    const problemOverrides = new Map<string, string | Uint8Array>();
    const manifestWithProblem = withStateUpdate(
      originalManifest,
      stateWithProblem,
      problemOverrides,
    );
    problemOverrides.set("recording.json", JSON.stringify(manifestWithProblem));
    const problemRecording = await openRecording(base, { fetch: fixture(problemOverrides) });
    const problemState = await problemRecording.state("weekly");
    expect(problemState.readProblemNames).toEqual(["missing_field"]);
    expect(problemState.readProblem("missing_field")).toEqual({
      variable: "summary",
      variableId: "e-7-summary",
      pointer: "/missing",
      accept: ["application/json"],
      revision: { executionId: "e-7", update: 0 },
      problem: problemPayload,
    });
    expect(problemState.readProblem("total")).toBeUndefined();
    const readProblemError = await expectRecordingError(
      problemState.read("missing_field"),
      "read-problem",
      /pointer selects no value/,
    );
    expect(readProblemError.problem).toEqual(problemPayload);

    // invalid-format: invalid UTF-8 / invalid JSON on MediaValue.text() and MediaValue.json()
    const badUtf8 = new Uint8Array([0xff, 0xfe]);
    const badUtf8Sha = createHash("sha256").update(badUtf8).digest("hex");
    const badJson = new TextEncoder().encode("{not-json");
    const badJsonSha = createHash("sha256").update(badJson).digest("hex");
    const mediaOverrides = new Map<string, string | Uint8Array>([
      [`media/${badUtf8Sha}`, badUtf8],
      [`media/${badJsonSha}`, badJson],
    ]);
    let stateWithBadMedia = change(originalState, ["files", "bad.bin"], {
      sha256: badUtf8Sha,
      size: badUtf8.byteLength,
      mimetype: "application/octet-stream",
    });
    stateWithBadMedia = change(stateWithBadMedia, ["files", "bad.json"], {
      sha256: badJsonSha,
      size: badJson.byteLength,
      mimetype: "application/json",
    });
    const manifestWithBadMedia = withStateUpdate(
      originalManifest,
      stateWithBadMedia,
      mediaOverrides,
    );
    mediaOverrides.set("recording.json", JSON.stringify(manifestWithBadMedia));
    const badMediaRecording = await openRecording(base, { fetch: fixture(mediaOverrides) });
    const badMediaState = await badMediaRecording.state("weekly");
    const binFile = await badMediaState.file("bad.bin");
    expect(() => binFile.text()).toThrow(RecordingError);
    try {
      binFile.text();
    } catch (error) {
      expect(error).toBeInstanceOf(RecordingError);
      if (error instanceof RecordingError) {
        expect(error.code).toBe("invalid-format");
      }
    }
    const jsonFile = await badMediaState.file("bad.json");
    expect(() => jsonFile.json()).toThrow(RecordingError);
    try {
      jsonFile.json();
    } catch (error) {
      expect(error).toBeInstanceOf(RecordingError);
      if (error instanceof RecordingError) {
        expect(error.code).toBe("invalid-format");
      }
    }

    // invalid-format: non-portable state selection object
    await expectRecordingError(recording.state({ days: Number.NaN }), "invalid-format");
  });

  test("applies byte budgets at the operation that reads each member", async () => {
    const bytes = await readFile(new URL("recording.json", report));
    await expectRecordingError(
      openRecording(base, {
        fetch: fixture(),
        limits: { manifestBytes: bytes.length - 1 },
      }),
      "limit-exceeded",
      /limit/,
    );
    const recording = await openRecording(base, {
      fetch: fixture(),
      limits: { manifestBytes: bytes.length, memberBytes: 0 },
    });
    await expectRecordingError(recording.state(), "limit-exceeded", /member/);
    const lazy = await openRecording(base, { fetch: fixture(), limits: { totalBytes: 0 } });
    expect((await lazy.state()).readMeta("total")!.variable).toBe("summary");
    await expectRecordingError(lazy.verify(), "limit-exceeded", /verification byte limit/);
  });

  test("admits a larger declared member when the caller raises its budget", async () => {
    const originalManifest = await readWireJson("recording.json");
    const size = 65 * 1024 * 1024;
    const manifest = change(originalManifest, ["states", 0, "state", "size"], size);
    const fetch = fixture(new Map([["recording.json", JSON.stringify(manifest)]]));
    const recording = await openRecording(base, { fetch });
    await expectRecordingError(recording.state(), "limit-exceeded", /member/);
    const raised = await openRecording(base, { fetch, limits: { memberBytes: size } });
    await expectRecordingError(raised.state(), "integrity", /unexpected size/);
  });

  test("rejects changed media with the original byte length", async () => {
    const overrides = new Map<string, string | Uint8Array>();
    const recording = await openRecording(base, { fetch: fixture(overrides) });
    const state = await recording.state();
    overrides.set("media/73475cb40a568e8da8a045ced110137e159f890ac4da883b6b17dc651b3a8049", "41");
    await expectRecordingError(state.read("total"), "integrity", /digest/);
    await expectRecordingError(recording.verify(), "integrity", /digest/);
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
    await expectRecordingError(
      openRecording(base, { fetch, limits: { manifestBytes: 16 } }),
      "limit-exceeded",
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
      const url = typeof request === "object" && "url" in request ? request.url : String(request);
      if (url.endsWith("/recording.json")) {
        return fetchManifest(request, init);
      }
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
    await expectRecordingError(reading, "aborted", /abort/i);
    expect(cancelled).toBe(true);
  });

  test("rejects an aborted media read before fetching", async () => {
    const requests: Array<string> = [];
    const recording = await openRecording(base, { fetch: fixture(new Map(), requests) });
    const state = await recording.state();
    requests.length = 0;
    await expectRecordingError(
      state.read("total", { signal: AbortSignal.abort() }),
      "aborted",
      /abort/i,
    );
    expect(requests).toEqual([]);
  });

  test("wraps HTTP, network, and custom loader failures in RecordingError", async () => {
    await expectRecordingError(
      openRecording(base, {
        fetch: async () => new Response("server error", { status: 500 }),
      }),
      "integrity",
      /HTTP 500/,
    );
    await expectRecordingError(
      openRecording(base, {
        fetch: async () => {
          throw new TypeError("Failed to fetch");
        },
      }),
      "not-found",
      /recording\.json/,
    );
    const recording = await openRecording(base, {
      fetch: async (input) => {
        const url = new Request(input).url;
        if (url.endsWith("recording.json")) {
          return fixture()(input);
        }
        return new Response("missing", { status: 404 });
      },
    });
    await expectRecordingError(recording.state("weekly"), "integrity", /HTTP 404/);

    const loaderError = await openRecording({
      async read(path) {
        if (path === "recording.json") {
          return fixtureLoader().read(path, { maxBytes: 1024 * 1024 });
        }
        throw new Error("storage offline");
      },
    });
    await expectRecordingError(loaderError.state("weekly"), "integrity", /states\//);
  });

  test("handles prototype property names as control object IDs and strict media decoding", async () => {
    const originalManifest = await readWireJson("recording.json");
    const firstStateSha = "f494263b7ad79d63a4dabc7e738bbdbb2fb019e82d30a76ad792d77f71fd2f87";
    const originalState = await readWireJson(`states/${firstStateSha}.json`);
    const dupJson = new TextEncoder().encode('{"a":1,"a":2}');
    const dupSha = createHash("sha256").update(dupJson).digest("hex");
    const bomText = new Uint8Array([0xef, 0xbb, 0xbf, 0x68, 0x69]);
    const bomSha = createHash("sha256").update(bomText).digest("hex");
    const overrides = new Map<string, string | Uint8Array>([
      [`media/${dupSha}`, dupJson],
      [`media/${bomSha}`, bomText],
    ]);
    let updatedState = change(originalState, ["controls", "days", "object_id"], "constructor");
    updatedState = change(updatedState, ["widgets", "values"], {});
    updatedState = change(updatedState, ["files", "dup.json"], {
      sha256: dupSha,
      size: dupJson.byteLength,
      mimetype: "application/json",
    });
    updatedState = change(updatedState, ["files", "bom.txt"], {
      sha256: bomSha,
      size: bomText.byteLength,
      mimetype: "text/plain",
    });
    const updatedManifest = withStateUpdate(originalManifest, updatedState, overrides);
    overrides.set("recording.json", JSON.stringify(updatedManifest));
    const recording = await openRecording(base, { fetch: fixture(overrides) });
    const state = await recording.state("weekly");
    expect(state.snapshot().controls.days?.objectId).toBe("constructor");
    const bom = await state.file("bom.txt");
    expect(bom.text()).toBe("\uFEFFhi");
    const dup = await state.file("dup.json");
    expect(() => dup.json()).toThrow(RecordingError);
  });
});
