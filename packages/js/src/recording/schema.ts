import { RecordingError } from "../errors";
import { parsePortableJson } from "../portable-json";
import type { JsonObject, JsonValue } from "../portable-json";
import { isJsonArray, isJsonNumber, isJsonString, isRecordValue } from "../value-types";
import type { BlobRef, Event, Manifest, StateEntry, WireMedia, WireState } from "./types";

const namespace = /^[a-z][a-z0-9]*(?:-[a-z0-9]+)*(?:\.[a-z][a-z0-9]*(?:-[a-z0-9]+)*)+$/u;
const mime = /^[a-z0-9][a-z0-9!#$&^_.+-]{0,126}\/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}$/u;
const digest = /^[0-9a-f]{64}$/u;
const language = /^[a-z][a-z0-9_+-]{0,31}$/u;
const pointerBytes = new TextEncoder();

function invalid(field: string): never {
  throw new RecordingError("invalid-format", `Invalid recording ${field}.`);
}

function name(value: JsonValue | undefined, field: string): string {
  if (!isJsonString(value) || value.length === 0) {
    invalid(field);
  }
  return value;
}

function integer(value: JsonValue | undefined, field: string): number {
  if (!isJsonNumber(value) || !Number.isSafeInteger(value) || value < 0) {
    invalid(field);
  }
  return value;
}

function isObject(value: JsonValue | undefined): value is JsonObject {
  return isRecordValue(value);
}

/** Derive an equality key for a value already validated as portable JSON. */
export function valueKey(value: JsonValue): string {
  if (Array.isArray(value)) {
    return `[${value.map(valueKey).join(",")}]`;
  }
  if (!isObject(value)) {
    return JSON.stringify(value);
  }
  return `{${Object.entries(value)
    .sort(([left], [right]) => (left < right ? -1 : 1))
    .map(([key, item]) => `${JSON.stringify(key)}:${valueKey(item)}`)
    .join(",")}}`;
}

function object(value: JsonValue | undefined, field: string): JsonObject {
  if (!isObject(value)) {
    invalid(field);
  }
  return value;
}

function array(value: JsonValue | undefined, field: string): ReadonlyArray<JsonValue> {
  if (!isJsonArray(value)) {
    invalid(field);
  }
  return value;
}

function fields(
  value: JsonValue | undefined,
  label: string,
  required: Array<string>,
  optional: Array<string> = [],
): JsonObject {
  const record = object(value, label);
  for (const key of required) {
    if (!Object.hasOwn(record, key)) {
      invalid(`${label}.${key}`);
    }
  }
  for (const key of Object.keys(record)) {
    if (!required.includes(key) && !optional.includes(key)) {
      invalid(`${label}.${key}`);
    }
  }
  return record;
}

function entries(value: JsonValue | undefined, label: string) {
  const items = Object.entries(object(value, label));
  if (items.some(([key]) => key === "")) {
    invalid(label);
  }
  return items;
}

function blob(ref: JsonObject): void {
  if (!digest.test(name(ref.sha256, "sha256"))) {
    invalid("sha256");
  }
  integer(ref.size, "size");
}

function source(value: JsonValue | undefined, label: string): void {
  const record = fields(value, label, ["language", "sha256"]);
  if (!language.test(name(record.language, `${label} language`))) {
    invalid(`${label} language`);
  }
  if (!digest.test(name(record.sha256, `${label} sha256`))) {
    invalid(`${label} sha256`);
  }
}

function validateMedia(value: JsonValue | undefined): asserts value is WireMedia {
  const media = fields(value, "media", ["sha256", "size", "mimetype"], ["width", "height"]);
  blob(media);
  if (!mime.test(name(media.mimetype, "mimetype"))) {
    invalid("mimetype");
  }
  for (const dim of ["width", "height"]) {
    if (media[dim] !== undefined && media[dim] !== null) {
      integer(media[dim], dim);
    }
  }
}

function extensions(value: JsonValue | undefined): void {
  for (const [key, entry] of entries(value, "extensions")) {
    if (!namespace.test(key)) {
      invalid("extension namespace");
    }
    const extension = fields(entry, "extension", ["data", "media"]);
    for (const [, media] of entries(extension.media, "extension media")) {
      validateMedia(media);
    }
  }
}

function stream(value: JsonValue | undefined): asserts value is ReadonlyArray<Event> {
  const events = array(value, "event stream");
  if (!events.length) {
    invalid("empty event stream");
  }
  for (const [index, item] of events.entries()) {
    const event = fields(item, "event", ["kind", "data", "id"]);
    const kind = name(event.kind, "event kind");
    if (kind === "reset" || (kind === "ready") !== (index === events.length - 1)) {
      invalid("event stream");
    }
    if (event.id !== null && !isJsonString(event.id)) {
      invalid("event id");
    }
    object(event.data, "event data");
  }
}

function validateManifest(value: JsonValue): asserts value is Manifest {
  const manifest = fields(value, "manifest", [
    "version",
    "provenance",
    "catalog",
    "outputs",
    "inputs",
    "states",
    "default",
    "extensions",
  ]);
  if (manifest.version !== 1) {
    if (
      isJsonNumber(manifest.version) &&
      Number.isSafeInteger(manifest.version) &&
      manifest.version > 0
    ) {
      throw new RecordingError("unsupported", `Unsupported recording version ${manifest.version}.`);
    }
    invalid("version");
  }
  const provenance = fields(manifest.provenance, "provenance", [
    "notebook_id",
    "source",
    "document_etag",
    "rules",
  ]);
  for (const rules of array(provenance.rules, "provenance rules")) {
    source(rules, "rules");
  }
  name(provenance.notebook_id, "notebook id");
  for (const key of ["source", "document_etag"]) {
    if (provenance[key] !== null && !isJsonString(provenance[key])) {
      invalid(key);
    }
  }
  stream(manifest.catalog);
  if (manifest.outputs !== "all") {
    const selected = array(manifest.outputs, "outputs");
    if (new Set(selected).size !== selected.length) {
      invalid("duplicate output cell id");
    }
    for (const cell of selected) {
      name(cell, "output cell id");
    }
  }
  extensions(manifest.extensions);
  const inputs = entries(manifest.inputs, "inputs");
  for (const [, kind] of inputs) {
    if (kind !== "ordinary" && kind !== "control") {
      invalid("input kind");
    }
  }
  const aliases = new Set<string>();
  const vectors = new Set<string>();
  const states = array(manifest.states, "states");
  if (!states.length) {
    invalid("empty states");
  }
  for (const item of states) {
    const entry = fields(item, "state entry", ["names", "inputs", "state"]);
    blob(fields(entry.state, "state reference", ["sha256", "size"]));
    const names = array(entry.names, "state aliases");
    if (!names.length) {
      invalid("empty alias list");
    }
    for (const raw of names) {
      const alias = name(raw, "alias");
      if (aliases.has(alias)) {
        invalid("duplicate alias");
      }
      aliases.add(alias);
    }
    const row = object(entry.inputs, "state inputs");
    if (
      Object.keys(row).length !== inputs.length ||
      inputs.some(([key]) => !Object.hasOwn(row, key))
    ) {
      invalid("state inputs");
    }
    const vector = valueKey(row);
    if (vectors.has(vector)) {
      invalid("duplicate input vector");
    }
    vectors.add(vector);
  }
  if (!aliases.has(name(manifest.default, "default"))) {
    invalid("default state");
  }
}

function validateSelectedOutputs(
  events: ReadonlyArray<Event>,
  selected: ReadonlyArray<string>,
): void {
  const allowed = new Set(selected);
  const owners = new Map<string, string | null>();
  for (const { kind, data } of events) {
    if (kind !== "execution") {
      continue;
    }
    const execution = object(data.execution, "execution");
    const id = name(execution.id, "execution id");
    const cell = execution.cell_id === null ? null : name(execution.cell_id, "execution cell id");
    if (owners.has(id) && owners.get(id) !== cell) {
      invalid("conflicting execution owners");
    }
    owners.set(id, cell);
  }
  for (const { kind, data } of events) {
    if (kind !== "output" && kind !== "console") {
      continue;
    }
    const item = object(data[kind], kind);
    const cell = owners.get(name(item.execution_id, "item execution id"));
    if (cell === undefined || cell === null || !allowed.has(cell)) {
      invalid(`${kind} outside selected cells`);
    }
  }
}

function readRecord(item: JsonValue, answer: ReadonlyArray<string>) {
  const read = fields(
    item,
    "read",
    ["variable", "variable_id", "pointer", "accept", "revision", ...answer],
    ["transform"],
  );
  if (read.transform !== undefined) {
    source(read.transform, "read transform");
  }
  name(read.variable, "variable");
  name(read.variable_id, "variable id");
  const pointer = read.pointer;
  if (
    !isJsonString(pointer) ||
    (pointer !== "" && !pointer.startsWith("/")) ||
    /~(?![01])/u.test(pointer) ||
    pointerBytes.encode(pointer).length > 4096 ||
    pointer.split("/").length > 65
  ) {
    invalid("read pointer");
  }
  const accept = array(read.accept, "read accept");
  if (accept.length > 32 || new Set(accept).size !== accept.length) {
    invalid("read accept");
  }
  for (const type of accept) {
    if (type !== "*/*" && !mime.test(name(type, "read accept"))) {
      invalid("read accept");
    }
  }
  const revision = fields(read.revision, "revision", ["execution_id", "update"]);
  name(revision.execution_id, "execution id");
  integer(revision.update, "revision update");
  return { read, accept };
}

function validateState(value: JsonValue, manifest: Manifest): asserts value is WireState {
  const state = fields(
    value,
    "state",
    ["notebook", "controls", "widgets", "reads", "files", "extensions"],
    ["read_problems"],
  );
  stream(state.notebook);
  if (manifest.outputs !== "all") {
    validateSelectedOutputs(state.notebook, manifest.outputs);
  }
  extensions(state.extensions);
  const controls = entries(state.controls, "controls");
  const ids = new Set<string>();
  if (
    controls.length !== Object.values(manifest.inputs).filter((kind) => kind === "control").length
  ) {
    invalid("control inputs");
  }
  for (const [key, item] of controls) {
    if (manifest.inputs[key] !== "control") {
      invalid("control input name");
    }
    const control = fields(item, "control", ["object_id", "domain"]);
    const id = name(control.object_id, "control id");
    if (ids.has(id)) {
      invalid("duplicate control id");
    }
    ids.add(id);
    if (control.domain !== null) {
      object(control.domain, "control domain");
    }
  }
  if (state.widgets !== null) {
    const widget = fields(state.widgets, "widget state", ["runtime_id", "values", "models"]);
    name(widget.runtime_id, "widget runtime id");
    object(widget.values, "widget values");
    array(widget.models, "widget models");
  }
  const reads = object(state.reads, "reads");
  for (const [, item] of entries(reads, "reads")) {
    const { read, accept } = readRecord(item, ["accepted", "media"]);
    const accepted = name(read.accepted, "accepted entry");
    if (accept.length ? !accept.includes(accepted) : accepted !== "*/*") {
      invalid("accepted entry outside the read's accept list");
    }
    const media = read.media;
    validateMedia(media);
    if (accepted !== "*/*" && media.mimetype !== accepted) {
      invalid("data media type unlike its accepted entry");
    }
  }
  if (state.read_problems !== undefined) {
    for (const [key, item] of entries(state.read_problems, "read problems")) {
      if (Object.hasOwn(reads, key)) {
        invalid("duplicate read name");
      }
      const { read } = readRecord(item, ["problem"]);
      const problem = fields(read.problem, "read problem", ["type", "title", "status"], ["detail"]);
      name(problem.type, "read problem type");
      name(problem.title, "read problem title");
      if (![404, 406, 413].some((status) => status === problem.status)) {
        invalid("read problem status");
      }
      if (problem.detail !== undefined && !isJsonString(problem.detail)) {
        invalid("read problem detail");
      }
    }
  }
  for (const [path, item] of entries(state.files, "files")) {
    if (
      /[\\:#?%]/u.test(path) ||
      Array.from(path).some((c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127) ||
      path.split("/").some((part) => !part || part === "." || part === "..")
    ) {
      invalid("file path");
    }
    validateMedia(item);
  }
}

function document(bytes: Uint8Array): JsonValue {
  try {
    return parsePortableJson(
      new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes),
    );
  } catch (error) {
    throw new RecordingError("invalid-format", "Invalid recording JSON document.", {
      cause: error,
    });
  }
}

export function parseManifest(bytes: Uint8Array): Manifest {
  const value = document(bytes);
  validateManifest(value);
  return value;
}

export function parseState(bytes: Uint8Array, manifest: Manifest): WireState {
  const value = document(bytes);
  validateState(value, manifest);
  return value;
}

export function validateStateInputs(state: WireState, entry: StateEntry): void {
  if (state.widgets === null) {
    return;
  }
  const values = state.widgets.values;
  for (const [input, control] of Object.entries(state.controls)) {
    const value = Object.hasOwn(values, control.object_id) ? values[control.object_id] : undefined;
    const expected = Object.hasOwn(entry.inputs, input) ? entry.inputs[input] : undefined;
    if (value !== undefined && (expected === undefined || valueKey(value) !== valueKey(expected))) {
      invalid("widget value for " + input);
    }
  }
}

export function* extensionMedia(owner: Pick<Manifest, "extensions">): Iterable<BlobRef> {
  for (const extension of Object.values(owner.extensions)) {
    yield* Object.values(extension.media);
  }
}
