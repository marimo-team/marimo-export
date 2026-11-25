import type { JsonObject, JsonValue } from "@marimo-team/portable-json";

export type BlobRef = { readonly sha256: string; readonly size: number };

export type Media = BlobRef & {
  readonly mimetype: string;
  readonly width?: number | null;
  readonly height?: number | null;
};

export type Extension = {
  readonly data: JsonValue;
  readonly media: Readonly<Record<string, Media>>;
};

export type Event = {
  readonly kind: string;
  readonly data: JsonObject;
  readonly id: string | null;
};

export type StateEntry = {
  readonly names: readonly string[];
  readonly inputs: JsonObject;
  readonly state: BlobRef;
};

export type Manifest = {
  readonly version: 1;
  readonly provenance: {
    readonly notebook_id: string;
    readonly source: string | null;
    readonly document_etag: string | null;
  };
  readonly catalog: readonly Event[];
  readonly outputs: "all" | readonly string[];
  readonly inputs: Readonly<Record<string, "control" | "ordinary">>;
  readonly states: readonly StateEntry[];
  readonly default: string;
  readonly extensions: Readonly<Record<string, Extension>>;
};

export type RecordedRead = {
  readonly variable: string;
  readonly variable_id: string;
  readonly pointer: string;
  readonly accept: readonly string[];
  readonly revision: { readonly execution_id: string; readonly update: number };
  readonly media: Media;
};

export type RecordedState = {
  readonly notebook: readonly Event[];
  readonly controls: Readonly<
    Record<string, { readonly object_id: string; readonly domain: JsonObject | null }>
  >;
  readonly widgets: {
    readonly runtime_id: string;
    readonly values: JsonObject;
    readonly models: readonly JsonValue[];
  } | null;
  readonly reads: Readonly<Record<string, RecordedRead>>;
  readonly files: Readonly<Record<string, Media>>;
  readonly extensions: Readonly<Record<string, Extension>>;
};
