import type { JsonObject, JsonValue } from "../portable-json";

export type Event = {
  readonly kind: string;
  readonly data: JsonObject;
  readonly id: string | null;
};

/** The language and SHA-256 identity of a transform or rules source. */
export interface SourceInfo {
  readonly language: string;
  readonly sha256: string;
}

export interface Provenance {
  readonly notebookId: string;
  readonly source: string | null;
  readonly documentEtag: string | null;
  /** The rules of the recording's reads, in session order. */
  readonly rules: ReadonlyArray<SourceInfo>;
}

export interface StateDescriptor {
  readonly names: ReadonlyArray<string>;
  readonly inputs: JsonObject;
}

export interface MediaInfo {
  readonly mimetype: string;
  readonly size: number;
  readonly width?: number;
  readonly height?: number;
}

export interface MediaValue extends MediaInfo {
  readonly bytes: Uint8Array;
  text(): string;
  json(): JsonValue;
}

export interface Revision {
  readonly executionId: string;
  readonly update: number;
}

export interface ReadInfo {
  readonly variable: string;
  readonly variableId: string;
  readonly pointer: string;
  readonly transform?: SourceInfo;
  readonly accept: ReadonlyArray<string>;
  /** The entry of `accept` that produced the media: a concrete type for data, or the wildcard for display. */
  readonly accepted: string;
  readonly revision: Revision;
  readonly media: MediaInfo;
}

export type ReadProblem = {
  readonly type: string;
  readonly title: string;
  readonly status: 404 | 406 | 413;
  readonly detail?: string;
};

/** A recorded host problem. It answers every entry of `accept`, or the wildcard when `accept` is empty. */
export interface ReadProblemInfo {
  readonly variable: string;
  readonly variableId: string;
  readonly pointer: string;
  readonly transform?: SourceInfo;
  readonly accept: ReadonlyArray<string>;
  readonly revision: Revision;
  readonly problem: ReadProblem;
}

export interface ControlBinding {
  readonly objectId: string;
  readonly domain: JsonObject | null;
}

export interface WidgetSnapshot {
  readonly runtimeId: string;
  readonly values: JsonObject;
  readonly models: ReadonlyArray<JsonValue>;
}

export interface NotebookSnapshot {
  readonly events: ReadonlyArray<Event>;
  readonly controls: Readonly<Record<string, ControlBinding>>;
  readonly widgets: WidgetSnapshot | null;
}

export interface ReadOptions {
  readonly signal?: AbortSignal;
}

export interface StateReadOptions extends ReadOptions {
  /**
   * Media preferences in order. Without it, `read` returns the recorded answer.
   * With it, the recorded answer must match an entry as `negotiate` decides.
   */
  readonly accept?: ReadonlyArray<string>;
}

export interface RecordingLimits {
  readonly manifestBytes?: number;
  readonly memberBytes?: number;
  readonly totalBytes?: number;
}

export interface RecordingLoader {
  read(
    path: string,
    options: {
      readonly maxBytes: number;
      readonly expectedBytes?: number;
      readonly signal?: AbortSignal;
    },
  ): Promise<Uint8Array>;
}

export interface OpenRecordingOptions {
  readonly fetch?: typeof globalThis.fetch;
  readonly limits?: RecordingLimits;
  readonly signal?: AbortSignal;
}

export interface ExtensionHandle<T extends JsonValue = JsonValue> {
  readonly namespace: string;
  readonly data: T;
  readonly mediaNames: ReadonlyArray<string>;
  media(name: string, options?: ReadOptions): Promise<MediaValue>;
  mediaMeta(name: string): MediaInfo | undefined;
}

export interface State {
  readonly names: ReadonlyArray<string>;
  readonly inputs: JsonObject;
  readonly readNames: ReadonlyArray<string>;
  readonly readProblemNames: ReadonlyArray<string>;
  readonly filePaths: ReadonlyArray<string>;
  read(name: string, options?: StateReadOptions): Promise<MediaValue>;
  readMeta(name: string): ReadInfo | undefined;
  readProblem(name: string): ReadProblemInfo | undefined;
  file(path: string, options?: ReadOptions): Promise<MediaValue>;
  fileMeta(path: string): MediaInfo | undefined;
  extension<T extends JsonValue = JsonValue>(namespace: string): ExtensionHandle<T> | undefined;
  extensions(): ReadonlyArray<string>;
  snapshot(): NotebookSnapshot;
}

export interface Recording {
  readonly defaultState: string;
  readonly inputs: Readonly<Record<string, "control" | "ordinary">>;
  readonly states: ReadonlyArray<StateDescriptor>;
  readonly provenance: Provenance;
  readonly outputs: "all" | ReadonlyArray<string>;
  readonly catalog: ReadonlyArray<Event>;
  state(selection?: string | JsonObject, options?: ReadOptions): Promise<State>;
  extension<T extends JsonValue = JsonValue>(namespace: string): ExtensionHandle<T> | undefined;
  extensions(): ReadonlyArray<string>;
  verify(options?: ReadOptions): Promise<void>;
}

// Internal Recording v1 wire shapes.
export type BlobRef = { readonly sha256: string; readonly size: number };

export type WireSource = { readonly language: string; readonly sha256: string };

export type WireMedia = BlobRef & {
  readonly mimetype: string;
  readonly width?: number | null;
  readonly height?: number | null;
};

export type WireExtension = {
  readonly data: JsonValue;
  readonly media: Readonly<Record<string, WireMedia>>;
};

export type StateEntry = {
  readonly names: ReadonlyArray<string>;
  readonly inputs: JsonObject;
  readonly state: BlobRef;
};

export type Manifest = {
  readonly version: 1;
  readonly provenance: {
    readonly notebook_id: string;
    readonly source: string | null;
    readonly document_etag: string | null;
    readonly rules: ReadonlyArray<WireSource>;
  };
  readonly catalog: ReadonlyArray<Event>;
  readonly outputs: "all" | ReadonlyArray<string>;
  readonly inputs: Readonly<Record<string, "control" | "ordinary">>;
  readonly states: ReadonlyArray<StateEntry>;
  readonly default: string;
  readonly extensions: Readonly<Record<string, WireExtension>>;
};

type WireReadRecord = {
  readonly variable: string;
  readonly variable_id: string;
  readonly pointer: string;
  readonly transform?: WireSource;
  readonly accept: ReadonlyArray<string>;
  readonly revision: { readonly execution_id: string; readonly update: number };
};

type WireRead = WireReadRecord & { readonly accepted: string; readonly media: WireMedia };

type WireReadProblem = WireReadRecord & { readonly problem: ReadProblem };

export type WireState = {
  readonly notebook: ReadonlyArray<Event>;
  readonly controls: Readonly<
    Record<string, { readonly object_id: string; readonly domain: JsonObject | null }>
  >;
  readonly widgets: {
    readonly runtime_id: string;
    readonly values: JsonObject;
    readonly models: ReadonlyArray<JsonValue>;
  } | null;
  readonly reads: Readonly<Record<string, WireRead>>;
  readonly read_problems?: Readonly<Record<string, WireReadProblem>>;
  readonly files: Readonly<Record<string, WireMedia>>;
  readonly extensions: Readonly<Record<string, WireExtension>>;
};
