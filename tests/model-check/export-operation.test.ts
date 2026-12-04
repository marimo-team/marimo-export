import { readFile } from "node:fs/promises";

import { check } from "tla";
import { describe, expect, test } from "vite-plus/test";

const [source, config] = await Promise.all([
  readFile(new URL("./ExportOperation.tla", import.meta.url), "utf8"),
  readFile(new URL("./ExportOperation.cfg", import.meta.url), "utf8"),
]);

function withConstants(baseConfig: string, overrides: Record<string, string>): string {
  let next = baseConfig;
  for (const [name, value] of Object.entries(overrides)) {
    const pattern = new RegExp(`^(\\s*${name}\\s*=\\s*).*$`, "m");
    if (!pattern.test(next)) {
      throw new Error(`Constant ${name} not found in ExportOperation.cfg`);
    }
    next = next.replace(pattern, `$1${value}`);
  }
  return next;
}

function appendDefinition(baseSource: string, definition: string): string {
  return baseSource.replace(/^=+\s*$/m, `${definition}\n$&`);
}

const guardedSingleStepConfig = withConstants(config, {
  CasMode: '"guarded"',
  AllowToctou: "FALSE",
});

const guardedToctouConfig = withConstants(config, {
  CasMode: '"guarded"',
  AllowToctou: "TRUE",
});

const noPreflightConfig = withConstants(config, { Preflight: "FALSE" });

const sharedScenarios: ReadonlyArray<readonly [string, string]> = [
  [
    "a native cancellation returns the borrowed inputs",
    String.raw`outcome = "cancelled" /\ cancel = "native" /\ restoration = "restored" /\ inputs = "baseline"`,
  ],
  [
    "an author edit before restoration reports a conflict and keeps the edit",
    String.raw`outcome = "failed" /\ restoration = "conflict" /\ inputs = "author"`,
  ],
  [
    "a cancelled capture keeps the prior destination",
    String.raw`outcome = "cancelled" /\ cancel = "cooperative" /\ publication = "unchanged" /\ dest = "prior"`,
  ],
  [
    "a cooperative cancellation after the commit keeps succeeded",
    String.raw`outcome = "succeeded" /\ cancel = "cooperative" /\ publication = "committed" /\ dest = "new"`,
  ],
  [
    "a native cancellation after the commit reports the committed recording",
    String.raw`outcome = "cancelled" /\ publication = "committed" /\ dest = "new"`,
  ],
];

describe("export operation model", () => {
  test("atomic CAS with read-to-send interleaving keeps every operation contract", async () => {
    const result = await check({ source, config });
    expect(result.status, result.violation?.name ?? result.failure?.message).toBe("success");
    expect(result.queuedStates).toBe(0);
  });

  test("guarded single-step mode keeps every operation contract", async () => {
    const result = await check({ source, config: guardedSingleStepConfig });
    expect(result.status, result.violation?.name ?? result.failure?.message).toBe("success");
    expect(result.queuedStates).toBe(0);
  });

  // Each scenario is a terminal state the Python export operation reaches.
  // The checker reports its negation as violated with a trace that reaches it.
  test.each(sharedScenarios)("atomic CAS reaches: %s", async (_name, scenario) => {
    const result = await check({
      source: appendDefinition(source, `Witness == ~(${scenario})`),
      config: `${config}\nINVARIANT Witness\n`,
    });
    expect(result.violation?.name, result.failure?.message).toBe("Witness");
  });

  test.each(sharedScenarios)("guarded mode reaches: %s", async (_name, scenario) => {
    const result = await check({
      source: appendDefinition(source, `Witness == ~(${scenario})`),
      config: `${guardedSingleStepConfig}\nINVARIANT Witness\n`,
    });
    expect(result.violation?.name, result.failure?.message).toBe("Witness");
  });

  test("atomic CAS witnesses conflict rejection when an author edit lands between move read and send", async () => {
    const scenario = String.raw`outcome = "failed" /\ casConflict = "move" /\ restoration = "not_needed" /\ inputs = "author" /\ publication = "unchanged" /\ dest = "prior"`;
    const result = await check({
      source: appendDefinition(source, `Witness == ~(${scenario})`),
      config: `${config}\nINVARIANT Witness\n`,
    });
    expect(result.violation?.name, result.failure?.message).toBe("Witness");
    const trace = result.violation?.trace ?? [];
    const actions = trace.map((step) => step.action);
    const moveReadIdx = actions.indexOf("MoveRead");
    const authorEditIdx = actions.indexOf("AuthorEdit");
    const moveSendIdx = actions.indexOf("MoveSend");
    expect(moveReadIdx).toBeGreaterThan(0);
    expect(authorEditIdx).toBeGreaterThan(moveReadIdx);
    expect(moveSendIdx).toBeGreaterThan(authorEditIdx);
    // The stale move commit never overwrote the author's edit.
    expect(trace.every((step) => step.state.inputs !== "moved")).toBe(true);
    expect(trace.at(-1)?.state.inputs).toBe("author");
    expect(trace.at(-1)?.state.casConflict).toBe("move");
  });

  test("atomic CAS witnesses conflict rejection when an author edit lands between restore read and send", async () => {
    const scenario = String.raw`outcome = "failed" /\ casConflict = "restore" /\ restoration = "conflict" /\ inputs = "author" /\ publication = "unchanged" /\ dest = "prior"`;
    const result = await check({
      source: appendDefinition(source, `Witness == ~(${scenario})`),
      config: `${config}\nINVARIANT Witness\n`,
    });
    expect(result.violation?.name, result.failure?.message).toBe("Witness");
    const trace = result.violation?.trace ?? [];
    const actions = trace.map((step) => step.action);
    const restoreReadIdx = actions.indexOf("RestoreRead");
    const authorEditIdx = actions.indexOf("AuthorEdit");
    const restoreSendIdx = actions.indexOf("RestoreSend");
    expect(restoreReadIdx).toBeGreaterThan(0);
    expect(authorEditIdx).toBeGreaterThan(restoreReadIdx);
    expect(restoreSendIdx).toBeGreaterThan(authorEditIdx);
    // Once the author edited, restoration never overwrote it back to baseline.
    expect(trace.slice(authorEditIdx).every((step) => step.state.inputs === "author")).toBe(true);
    expect(trace.at(-1)?.state.restoration).toBe("conflict");
    expect(trace.at(-1)?.state.casConflict).toBe("restore");
  });

  test("the read preflight refuses an unsupported plan before any input changes", async () => {
    const scenario = String.raw`reads = "unsupported" /\ outcome = "failed" /\ error = "unsupported" /\ restoration = "not_needed" /\ inputs = "baseline" /\ dest = "prior"`;
    const result = await check({
      source: appendDefinition(source, `Witness == ~(${scenario})`),
      config: `${config}\nINVARIANT Witness\n`,
    });
    expect(result.violation?.name, result.failure?.message).toBe("Witness");
    const actions = (result.violation?.trace ?? []).map((step) => step.action);
    expect(actions).toContain("CheckReads");
    expect(actions).not.toContain("MoveSend");
  });

  test("removing the read preflight writes an input for a plan the reader cannot serve", async () => {
    const result = await check({ source, config: noPreflightConfig });
    expect(result.status).toBe("invariant-violation");
    expect(result.violation?.name).toBe("NoInputWriteForUnsupportedReads");
    const trace = result.violation?.trace ?? [];
    const actions = trace.map((step) => step.action);
    expect(actions.indexOf("CheckReads")).toBeLessThan(actions.indexOf("MoveSend"));
    expect(trace.at(-1)?.state.reads).toBe("unsupported");
    expect(trace.at(-1)?.state.wrote).toBe(true);
  });

  test("removing CAS violates AuthorEditSurvives when an author edit lands between move read and send", async () => {
    const result = await check({ source, config: guardedToctouConfig });
    expect(result.status).toBe("invariant-violation");
    expect(result.violation?.name).toBe("AuthorEditSurvives");
    const trace = result.violation?.trace ?? [];
    const actions = trace.map((step) => step.action);
    const moveReadIdx = actions.indexOf("MoveRead");
    const authorEditIdx = actions.indexOf("AuthorEdit");
    const moveSendIdx = actions.indexOf("MoveSend");
    expect(moveReadIdx).toBeGreaterThan(0);
    expect(authorEditIdx).toBeGreaterThan(moveReadIdx);
    expect(moveSendIdx).toBeGreaterThan(authorEditIdx);
    expect(trace.at(-1)?.state.edited).toBe(true);
    expect(trace.at(-1)?.state.inputs).toBe("moved");
  });

  test("removing CAS violates AuthorEditSurvives when an author edit lands between restore read and send", async () => {
    const result = await check({
      source: appendDefinition(source, `NoMoveToctou == ~(step = "move_send" /\\ edited)`),
      config: `${guardedToctouConfig}\nCONSTRAINT NoMoveToctou\n`,
    });
    expect(result.status).toBe("invariant-violation");
    expect(result.violation?.name).toBe("AuthorEditSurvives");
    const trace = result.violation?.trace ?? [];
    const actions = trace.map((step) => step.action);
    const restoreReadIdx = actions.indexOf("RestoreRead");
    const authorEditIdx = actions.indexOf("AuthorEdit");
    const restoreSendIdx = actions.indexOf("RestoreSend");
    expect(restoreReadIdx).toBeGreaterThan(0);
    expect(authorEditIdx).toBeGreaterThan(restoreReadIdx);
    expect(restoreSendIdx).toBeGreaterThan(authorEditIdx);
    expect(trace.at(-1)?.state.edited).toBe(true);
    expect(trace.at(-1)?.state.inputs).toBe("baseline");
  });
});
