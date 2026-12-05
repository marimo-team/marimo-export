import renderer from "../../python/src/marimo_export/values.py?raw";
import reader from "../../python/src/marimo_export/host/_read_program.py?raw";

export interface ReadProgramRequest {
  readonly nonce: string;
  readonly name: string;
  readonly tokens: ReadonlyArray<string>;
  readonly accept: ReadonlyArray<string>;
  readonly size: { readonly width?: number | null; readonly height?: number | null } | null;
  readonly limit: number;
  readonly start: number;
  readonly slice: number;
}

/** Python source that a read loads in a fresh private namespace. */
export interface ReadProgramRules {
  readonly source: string;
  /** The read program runs `"python"`, the default. */
  readonly language?: string;
  /** Names the source in problems, such as `rules.py`. */
  readonly filename?: string;
}

/** Python source that turns the selected value into the value to represent. */
export interface ReadProgramTransform extends ReadProgramRules {
  /** The function to apply. Without it, `source` is one expression that evaluates to a callable. */
  readonly call?: string | null;
}

export interface ReadProgramOptions {
  readonly transform?: ReadProgramTransform | null;
  readonly rules?: ReadonlyArray<ReadProgramRules>;
}

export type ReadProgramEnvelope =
  | {
      readonly read: string;
      readonly kind: "bytes";
      readonly mimetype: string;
      readonly size: number;
      readonly sha256: string;
      readonly start: number;
      readonly data: string;
      readonly width: number | null;
      readonly height: number | null;
    }
  | {
      readonly read: string;
      readonly kind: "error";
      readonly code:
        | "invalid-request"
        | "not-found"
        | "not-acceptable"
        | "nondeterministic"
        | "too-large"
        | "read-failed";
      readonly message: string;
      /** JSON Pointer of the item a conversion could not represent. */
      readonly path?: string;
      /** The item's type as `module:QualName`. */
      readonly value_type?: string | null;
      readonly available?: ReadonlyArray<string>;
      /** A rule or transform that converts the item, when one applies. */
      readonly fix?: string | null;
    };

export const readProgramSource = (renderer + "\n" + reader).replaceAll(/\r\n?/g, "\n");

function python<T extends ReadProgramRules>(source: T, label: string): T {
  const language = source.language ?? "python";
  if (language !== "python") {
    throw new TypeError(`The read program runs Python ${label}, not ${language}.`);
  }
  return source;
}

export function buildReadCode(
  request: ReadProgramRequest,
  { transform = null, rules = [] }: ReadProgramOptions = {},
): string {
  const body = {
    ...request,
    transform:
      transform === null
        ? null
        : {
            source: python(transform, "transforms").source,
            call: transform.call ?? null,
            filename: transform.filename ?? "<transform>",
          },
    rules: rules.map((item) => ({
      source: python(item, "rules").source,
      filename: item.filename ?? "<rules>",
    })),
  };
  return [
    "_export_inputs = globals().copy()",
    "_export_module = {'__name__': '__main__'}",
    `exec(${JSON.stringify(readProgramSource)}, _export_module)`,
    `_export_module['read_value'](_export_inputs, _export_module['json'].loads(${JSON.stringify(JSON.stringify(body))}))`,
  ].join("\n");
}
