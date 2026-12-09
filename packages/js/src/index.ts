import { isRecordingError, RecordingError } from "./errors";
import { negotiate } from "./media-types";
import { parsePortableJson, portableJsonObject } from "./portable-json";
import type { JsonObject, JsonPrimitive, JsonValue } from "./portable-json";
import {
  extensionMedia,
  parseManifest,
  parseState,
  validateStateInputs,
  valueKey,
} from "./recording/schema";
import type {
  BlobRef,
  ControlBinding,
  Event,
  ExtensionHandle,
  MediaInfo,
  MediaValue,
  NotebookSnapshot,
  OpenRecordingOptions,
  Provenance,
  ReadInfo,
  ReadOptions,
  ReadProblem,
  ReadProblemInfo,
  Recording,
  RecordingLimits,
  RecordingLoader,
  Revision,
  SourceInfo,
  State,
  StateDescriptor,
  StateEntry,
  StateReadOptions,
  WidgetSnapshot,
  WireExtension,
  WireMedia,
  WireSource,
  WireState,
} from "./recording/types";
import { fetchBytes, memberUrl, normalizeBase, throwIfAborted } from "./transport";
import { isStringValue } from "./value-types";

export { RecordingError } from "./errors";
export { isTextMediaType, negotiate } from "./media-types";
export type { RecordingErrorCode, RecordingErrorOptions } from "./errors";
export { valueKey } from "./recording/schema";
export type {
  ControlBinding,
  Event,
  ExtensionHandle,
  JsonObject,
  JsonPrimitive,
  JsonValue,
  MediaInfo,
  MediaValue,
  NotebookSnapshot,
  OpenRecordingOptions,
  Provenance,
  ReadInfo,
  ReadOptions,
  ReadProblem,
  ReadProblemInfo,
  Recording,
  RecordingLimits,
  RecordingLoader,
  Revision,
  SourceInfo,
  State,
  StateDescriptor,
  StateReadOptions,
  WidgetSnapshot,
};

function budget(value: number | undefined, fallback: number): number {
  if (value === undefined) {
    return fallback;
  }
  if (!Number.isSafeInteger(value) || value < 0) {
    throw new RecordingError(
      "invalid-format",
      "Recording byte limits must be nonnegative safe integers.",
    );
  }
  return value;
}

function isRecordingLoader(source: string | URL | RecordingLoader): source is RecordingLoader {
  return (
    typeof source === "object" &&
    source !== null &&
    "read" in source &&
    typeof source.read === "function"
  );
}

interface MutableMediaInfo {
  mimetype: string;
  size: number;
  width?: number;
  height?: number;
}

interface MutableReadOptions {
  maxBytes: number;
  expectedBytes?: number;
  signal?: AbortSignal;
}

function toMediaInfo(media: WireMedia): MediaInfo {
  const info: MutableMediaInfo = {
    mimetype: media.mimetype,
    size: media.size,
  };
  if (media.width !== undefined && media.width !== null) {
    info.width = media.width;
  }
  if (media.height !== undefined && media.height !== null) {
    info.height = media.height;
  }
  return Object.freeze(info);
}

function sourceInfo(source: WireSource): SourceInfo {
  return Object.freeze({ language: source.language, sha256: source.sha256 });
}

function transformInfo(transform: WireSource | undefined): { transform?: SourceInfo } {
  return transform === undefined ? {} : { transform: sourceInfo(transform) };
}

function createMediaValue(info: MediaInfo, bytes: Uint8Array): MediaValue {
  function decodeText(): string {
    try {
      return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
    } catch (error) {
      throw new RecordingError("invalid-format", "Recording media is not valid UTF-8.", {
        cause: error,
      });
    }
  }
  return Object.freeze({
    ...info,
    bytes,
    text(): string {
      return decodeText();
    },
    json(): JsonValue {
      const text = decodeText();
      try {
        return parsePortableJson(text);
      } catch (error) {
        throw new RecordingError("invalid-format", "Recording media is not valid JSON.", {
          cause: error,
        });
      }
    },
  });
}

function createExtensionHandle<T extends JsonValue = JsonValue>(
  namespace: string,
  wire: WireExtension,
  readMedia: (ref: WireMedia, signal?: AbortSignal) => Promise<MediaValue>,
): ExtensionHandle<T> {
  const mediaNames = Object.freeze(Object.keys(wire.media));
  return Object.freeze({
    namespace,
    // oxlint-disable-next-line typescript/no-unsafe-type-assertion -- Caller supplies the expected extension payload type for this namespace.
    data: wire.data as T,
    mediaNames,
    async media(name: string, options?: ReadOptions): Promise<MediaValue> {
      throwIfAborted(options?.signal);
      const ref = Object.hasOwn(wire.media, name) ? wire.media[name] : undefined;
      if (ref === undefined) {
        throw new RecordingError(
          "not-found",
          `Extension ${JSON.stringify(namespace)} has no media named ${JSON.stringify(name)}.`,
        );
      }
      return readMedia(ref, options?.signal);
    },
    mediaMeta(name: string): MediaInfo | undefined {
      const ref = Object.hasOwn(wire.media, name) ? wire.media[name] : undefined;
      return ref === undefined ? undefined : toMediaInfo(ref);
    },
  });
}

function createStateHandle(
  entry: StateEntry,
  wire: WireState,
  readMedia: (ref: WireMedia, signal?: AbortSignal) => Promise<MediaValue>,
): State {
  const readNames = Object.freeze(Object.keys(wire.reads));
  const readProblemNames = Object.freeze(
    wire.read_problems === undefined ? [] : Object.keys(wire.read_problems),
  );
  const filePaths = Object.freeze(Object.keys(wire.files));
  const extensionNames = Object.freeze(Object.keys(wire.extensions));
  const notebookSnapshot: NotebookSnapshot = Object.freeze({
    events: wire.notebook,
    controls: Object.freeze(
      Object.fromEntries(
        Object.entries(wire.controls).map(([key, control]) => [
          key,
          Object.freeze({
            objectId: control.object_id,
            domain: control.domain,
          }),
        ]),
      ),
    ),
    widgets:
      wire.widgets === null
        ? null
        : Object.freeze({
            runtimeId: wire.widgets.runtime_id,
            values: wire.widgets.values,
            models: wire.widgets.models,
          }),
  });

  return Object.freeze({
    names: entry.names,
    inputs: entry.inputs,
    readNames,
    readProblemNames,
    filePaths,
    async read(name: string, options?: StateReadOptions): Promise<MediaValue> {
      throwIfAborted(options?.signal);
      const problemItem =
        wire.read_problems !== undefined && Object.hasOwn(wire.read_problems, name)
          ? wire.read_problems[name]
          : undefined;
      const item = Object.hasOwn(wire.reads, name) ? wire.reads[name] : undefined;
      const recorded = item ?? problemItem;
      if (recorded === undefined) {
        throw new RecordingError(
          "not-found",
          `The state has no read named ${JSON.stringify(name)}.`,
        );
      }
      const accept = options?.accept;
      const offers =
        item !== undefined ? [item.accepted] : recorded.accept.length ? recorded.accept : ["*/*"];
      if (accept !== undefined && negotiate(accept, offers) === undefined) {
        const detail =
          item !== undefined
            ? `The read ${JSON.stringify(name)} is available as ${item.accepted}.`
            : `The read ${JSON.stringify(name)} recorded a problem for ${offers.join(", ")}.`;
        throw new RecordingError(
          "not-acceptable",
          `The read ${JSON.stringify(name)} answers none of the requested types.`,
          {
            problem: Object.freeze({
              type: "urn:marimo:problem:not-acceptable",
              title: "Not acceptable",
              status: 406,
              detail,
            }),
            available: Object.freeze(item !== undefined ? [item.accepted] : []),
          },
        );
      }
      if ("problem" in recorded) {
        const { problem } = recorded;
        throw new RecordingError("read-problem", problem.detail ?? problem.title, {
          problem,
          available: Object.freeze([]),
        });
      }
      return readMedia(recorded.media, options?.signal);
    },
    readMeta(name: string): ReadInfo | undefined {
      const item = Object.hasOwn(wire.reads, name) ? wire.reads[name] : undefined;
      if (item === undefined) {
        return undefined;
      }
      return Object.freeze({
        variable: item.variable,
        variableId: item.variable_id,
        pointer: item.pointer,
        ...transformInfo(item.transform),
        accept: item.accept,
        accepted: item.accepted,
        revision: Object.freeze({
          executionId: item.revision.execution_id,
          update: item.revision.update,
        }),
        media: toMediaInfo(item.media),
      });
    },
    readProblem(name: string): ReadProblemInfo | undefined {
      const item =
        wire.read_problems !== undefined && Object.hasOwn(wire.read_problems, name)
          ? wire.read_problems[name]
          : undefined;
      if (item === undefined) {
        return undefined;
      }
      return Object.freeze({
        variable: item.variable,
        variableId: item.variable_id,
        pointer: item.pointer,
        ...transformInfo(item.transform),
        accept: item.accept,
        revision: Object.freeze({
          executionId: item.revision.execution_id,
          update: item.revision.update,
        }),
        problem: item.problem,
      });
    },
    async file(path: string, options?: ReadOptions): Promise<MediaValue> {
      throwIfAborted(options?.signal);
      const ref = Object.hasOwn(wire.files, path) ? wire.files[path] : undefined;
      if (ref === undefined) {
        throw new RecordingError("not-found", `The state has no file at ${JSON.stringify(path)}.`);
      }
      return readMedia(ref, options?.signal);
    },
    fileMeta(path: string): MediaInfo | undefined {
      const ref = Object.hasOwn(wire.files, path) ? wire.files[path] : undefined;
      return ref === undefined ? undefined : toMediaInfo(ref);
    },
    extension<T extends JsonValue = JsonValue>(namespace: string): ExtensionHandle<T> | undefined {
      const ext = Object.hasOwn(wire.extensions, namespace)
        ? wire.extensions[namespace]
        : undefined;
      return ext === undefined ? undefined : createExtensionHandle<T>(namespace, ext, readMedia);
    },
    extensions(): ReadonlyArray<string> {
      return extensionNames;
    },
    snapshot(): NotebookSnapshot {
      return notebookSnapshot;
    },
  });
}

export async function openRecording(
  source: string | URL | RecordingLoader,
  options: OpenRecordingOptions = {},
): Promise<Recording> {
  const loader: RecordingLoader = isRecordingLoader(source)
    ? source
    : (() => {
        const directory = normalizeBase(source);
        const fetcher = options.fetch ?? globalThis.fetch;
        return {
          read(path, readOptions) {
            return fetchBytes(fetcher, memberUrl(directory, path), path, readOptions);
          },
        };
      })();

  const manifestBytes = budget(options.limits?.manifestBytes, 16 * 1024 * 1024);
  const memberBytes = budget(options.limits?.memberBytes, 64 * 1024 * 1024);
  const totalBytes = budget(options.limits?.totalBytes, 512 * 1024 * 1024);

  async function readBytes(
    path: string,
    readOptions: {
      readonly maxBytes: number;
      readonly expectedBytes?: number;
      readonly signal?: AbortSignal;
    },
  ): Promise<Uint8Array> {
    throwIfAborted(readOptions.signal);
    let bytes: Uint8Array;
    try {
      bytes = await loader.read(path, readOptions);
    } catch (error) {
      if (readOptions.signal?.aborted && !(isRecordingError(error) && error.code === "aborted")) {
        throw new RecordingError("aborted", "Reading the recording was aborted.", { cause: error });
      }
      if (isRecordingError(error)) {
        throw error;
      }
      throw new RecordingError(
        readOptions.expectedBytes !== undefined ? "integrity" : "not-found",
        `Could not read recording file ${path}.`,
        { cause: error },
      );
    }
    throwIfAborted(readOptions.signal);
    if (bytes.byteLength > readOptions.maxBytes) {
      throw new RecordingError("limit-exceeded", `Recording file ${path} exceeds its byte limit.`);
    }
    if (readOptions.expectedBytes !== undefined && bytes.byteLength !== readOptions.expectedBytes) {
      throw new RecordingError("integrity", `Recording file ${path} has an unexpected size.`);
    }
    return bytes;
  }

  const manifestPath = "recording.json";
  const manifestReadOptions: MutableReadOptions = {
    maxBytes: manifestBytes,
  };
  if (options.signal !== undefined) {
    manifestReadOptions.signal = options.signal;
  }
  const manifest = parseManifest(await readBytes(manifestPath, manifestReadOptions));

  const aliases = new Map<string, StateEntry>();
  const inputs = new Map<string, StateEntry>();
  for (const entry of manifest.states) {
    for (const alias of entry.names) {
      aliases.set(alias, entry);
    }
    inputs.set(valueKey(entry.inputs), entry);
  }

  const stateDescriptors: ReadonlyArray<StateDescriptor> = Object.freeze(
    manifest.states.map((entry) =>
      Object.freeze({
        names: entry.names,
        inputs: entry.inputs,
      }),
    ),
  );
  const provenance: Provenance = Object.freeze({
    notebookId: manifest.provenance.notebook_id,
    source: manifest.provenance.source,
    documentEtag: manifest.provenance.document_etag,
    rules: Object.freeze(manifest.provenance.rules.map(sourceInfo)),
  });
  const extensionNames = Object.freeze(Object.keys(manifest.extensions));

  async function verifiedBytes(path: string, ref: BlobRef, signal?: AbortSignal) {
    throwIfAborted(signal);
    if (ref.size > memberBytes) {
      throw new RecordingError("limit-exceeded", "Recording member exceeds the byte limit.");
    }
    const memberReadOptions: MutableReadOptions = {
      maxBytes: memberBytes,
      expectedBytes: ref.size,
    };
    if (signal !== undefined) {
      memberReadOptions.signal = signal;
    }
    const bytes = await readBytes(path, memberReadOptions);
    const subtle = globalThis.crypto?.subtle;
    if (!subtle) {
      throw new RecordingError(
        "unsupported",
        "Reading a recording requires Web Crypto SHA-256 (HTTPS or localhost).",
      );
    }
    const digest = await subtle.digest("SHA-256", new Uint8Array(bytes).buffer);
    throwIfAborted(signal);
    const hex = Array.from(new Uint8Array(digest), (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("");
    if (hex !== ref.sha256) {
      throw new RecordingError("integrity", `Recording digest mismatch for ${path}.`);
    }
    return bytes;
  }

  async function readMedia(ref: WireMedia, signal?: AbortSignal): Promise<MediaValue> {
    const bytes = await verifiedBytes(`media/${ref.sha256}`, ref, signal);
    return createMediaValue(toMediaInfo(ref), bytes);
  }

  async function readWireState(ref: BlobRef, signal?: AbortSignal): Promise<WireState> {
    return parseState(await verifiedBytes(`states/${ref.sha256}.json`, ref, signal), manifest);
  }

  return Object.freeze({
    defaultState: manifest.default,
    inputs: manifest.inputs,
    states: stateDescriptors,
    provenance,
    outputs: manifest.outputs,
    catalog: manifest.catalog,
    async state(
      selection: string | JsonObject = manifest.default,
      { signal }: ReadOptions = {},
    ): Promise<State> {
      throwIfAborted(signal);
      let entry: StateEntry | undefined;
      if (isStringValue(selection)) {
        entry = aliases.get(selection);
      } else {
        let normalized: JsonObject;
        try {
          normalized = portableJsonObject(selection);
        } catch (error) {
          throw new RecordingError(
            "invalid-format",
            "State selection must be a portable JSON object.",
            {
              cause: error,
            },
          );
        }
        entry = inputs.get(valueKey(normalized));
      }
      if (!entry) {
        throw new RecordingError("not-found", "The recording has no matching state.");
      }
      const wireState = await readWireState(entry.state, signal);
      validateStateInputs(wireState, entry);
      return createStateHandle(entry, wireState, readMedia);
    },
    extension<T extends JsonValue = JsonValue>(namespace: string): ExtensionHandle<T> | undefined {
      const ext = Object.hasOwn(manifest.extensions, namespace)
        ? manifest.extensions[namespace]
        : undefined;
      return ext === undefined ? undefined : createExtensionHandle<T>(namespace, ext, readMedia);
    },
    extensions(): ReadonlyArray<string> {
      return extensionNames;
    },
    async verify({ signal }: ReadOptions = {}): Promise<void> {
      throwIfAborted(signal);
      const objects = new Map<string, number>();
      const media = new Map<string, BlobRef>();
      let total = 0;
      function add(path: string, ref: BlobRef) {
        const previous = objects.get(path);
        if (previous !== undefined) {
          if (previous !== ref.size) {
            throw new RecordingError("integrity", "Recording references disagree on byte length.");
          }
          return false;
        }
        if (ref.size > memberBytes) {
          throw new RecordingError("limit-exceeded", "Recording member exceeds the byte limit.");
        }
        if (ref.size > totalBytes - total) {
          throw new RecordingError(
            "limit-exceeded",
            "Recording exceeds the verification byte limit.",
          );
        }
        total += ref.size;
        objects.set(path, ref.size);
        return true;
      }
      function addMedia(ref: BlobRef) {
        if (add(`media/${ref.sha256}`, ref)) {
          media.set(ref.sha256, ref);
        }
      }
      for (const item of extensionMedia(manifest)) {
        addMedia(item);
      }
      const groups = new Map<string, [StateEntry, ...Array<StateEntry>]>();
      for (const entry of manifest.states) {
        add(`states/${entry.state.sha256}.json`, entry.state);
        const group = groups.get(entry.state.sha256);
        if (group) {
          group.push(entry);
        } else {
          groups.set(entry.state.sha256, [entry]);
        }
      }
      for (const entries of groups.values()) {
        const state = await readWireState(entries[0].state, signal);
        for (const entry of entries) {
          validateStateInputs(state, entry);
        }
        for (const read of Object.values(state.reads)) {
          addMedia(read.media);
        }
        for (const file of Object.values(state.files)) {
          addMedia(file);
        }
        for (const item of extensionMedia(state)) {
          addMedia(item);
        }
      }
      for (const ref of media.values()) {
        await verifiedBytes(`media/${ref.sha256}`, ref, signal);
      }
    },
  });
}
