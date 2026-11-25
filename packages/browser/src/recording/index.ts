import { portableJsonObject, type JsonObject } from "@marimo-team/portable-json";
import { canonicalJson } from "../schema.js";
import { fetchBytes, normalizeBase, resolveExportUrl, throwIfAborted } from "../transport.js";
import { isStringValue } from "../value-types.js";
import {
  extensionMedia,
  parseManifest,
  parseState,
  validateMedia,
  validateStateInputs,
} from "./schema.js";
import type { BlobRef, Manifest, Media, RecordedState, StateEntry } from "./types.js";
export type {
  BlobRef,
  Event,
  Extension,
  Manifest,
  Media,
  RecordedRead,
  RecordedState,
  StateEntry,
} from "./types.js";

type ReadOptions = { readonly signal?: AbortSignal };

export type RecordingLimits = {
  readonly manifestBytes?: number;
  readonly memberBytes?: number;
  readonly totalBytes?: number;
};

function budget(value: number | undefined, fallback: number): number {
  if (value === undefined) return fallback;
  if (!Number.isSafeInteger(value) || value < 0) {
    throw new RangeError("Recording byte limits must be nonnegative safe integers.");
  }
  return value;
}

export interface Recording {
  readonly manifest: Manifest;
  state(selection?: string | JsonObject, options?: ReadOptions): Promise<RecordedState>;
  media(ref: Media, options?: ReadOptions): Promise<Uint8Array>;
  verify(options?: ReadOptions): Promise<void>;
}

export async function openRecording(
  base: string | URL,
  options: ReadOptions & {
    readonly fetch?: typeof globalThis.fetch;
    readonly limits?: RecordingLimits;
  } = {},
): Promise<Recording> {
  const directory = normalizeBase(base);
  const fetcher = options.fetch ?? globalThis.fetch;
  const manifestBytes = budget(options.limits?.manifestBytes, 16 * 1024 * 1024);
  const memberBytes = budget(options.limits?.memberBytes, 64 * 1024 * 1024);
  const totalBytes = budget(options.limits?.totalBytes, 512 * 1024 * 1024);
  const manifestPath = "recording.json";
  const manifest = parseManifest(
    await fetchBytes(fetcher, resolveExportUrl(directory, manifestPath), manifestPath, {
      maxBytes: manifestBytes,
      ...(options.signal && { signal: options.signal }),
    }),
  );
  const aliases = new Map<string, StateEntry>();
  const inputs = new Map<string, StateEntry>();
  for (const entry of manifest.states) {
    for (const alias of entry.names) aliases.set(alias, entry);
    inputs.set(canonicalJson(entry.inputs), entry);
  }
  async function verifiedBytes(path: string, ref: BlobRef, signal?: AbortSignal) {
    if (ref.size > memberBytes) throw new RangeError("Recording member exceeds the byte limit.");
    const bytes = await fetchBytes(fetcher, resolveExportUrl(directory, path), path, {
      maxBytes: ref.size,
      expectedBytes: ref.size,
      ...(signal && { signal }),
    });
    const subtle = globalThis.crypto?.subtle;
    if (!subtle)
      throw new Error("Reading a recording requires Web Crypto SHA-256 (HTTPS or localhost).");
    const digest = await subtle.digest("SHA-256", new Uint8Array(bytes).buffer);
    throwIfAborted(signal);
    const hex = Array.from(new Uint8Array(digest), (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("");
    if (hex !== ref.sha256) throw new Error(`Recording digest mismatch for ${path}.`);
    return bytes;
  }
  async function readState(ref: BlobRef, signal?: AbortSignal) {
    return parseState(await verifiedBytes(`states/${ref.sha256}.json`, ref, signal), manifest);
  }
  return Object.freeze({
    manifest,
    async state(selection: string | JsonObject = manifest.default, { signal }: ReadOptions = {}) {
      const entry = isStringValue(selection)
        ? aliases.get(selection)
        : inputs.get(canonicalJson(portableJsonObject(selection)));
      if (!entry) throw new RangeError("The recording has no matching state.");
      const state = await readState(entry.state, signal);
      validateStateInputs(state, entry);
      return state;
    },
    async media(ref: Media, { signal }: ReadOptions = {}) {
      const safe = portableJsonObject(ref);
      validateMedia(safe);
      return verifiedBytes(`media/${safe.sha256}`, safe, signal);
    },
    async verify({ signal }: ReadOptions = {}) {
      const objects = new Map<string, number>();
      const media = new Map<string, BlobRef>();
      let total = 0;
      function add(path: string, ref: BlobRef) {
        const previous = objects.get(path);
        if (previous !== undefined) {
          if (previous !== ref.size)
            throw new Error("Recording references disagree on byte length.");
          return false;
        }
        if (ref.size > memberBytes)
          throw new RangeError("Recording member exceeds the byte limit.");
        if (ref.size > totalBytes - total)
          throw new RangeError("Recording exceeds the verification byte limit.");
        total += ref.size;
        objects.set(path, ref.size);
        return true;
      }
      function addMedia(ref: BlobRef) {
        if (add(`media/${ref.sha256}`, ref)) media.set(ref.sha256, ref);
      }
      for (const item of extensionMedia(manifest)) addMedia(item);
      const groups = new Map<string, StateEntry[]>();
      for (const entry of manifest.states) {
        add(`states/${entry.state.sha256}.json`, entry.state);
        const group = groups.get(entry.state.sha256);
        if (group) group.push(entry);
        else groups.set(entry.state.sha256, [entry]);
      }
      for (const entries of groups.values()) {
        // oxlint-disable-next-line no-await-in-loop
        const state = await readState(entries[0]!.state, signal);
        for (const entry of entries) validateStateInputs(state, entry);
        for (const read of Object.values(state.reads)) addMedia(read.media);
        for (const file of Object.values(state.files)) addMedia(file);
        for (const item of extensionMedia(state)) addMedia(item);
      }
      for (const ref of media.values()) {
        // oxlint-disable-next-line no-await-in-loop
        await verifiedBytes(`media/${ref.sha256}`, ref, signal);
      }
    },
  });
}
