import renderer from "../../python/src/marimo_export/values.py?raw";
import reader from "../../python/src/marimo_export/host/_read_program.py?raw";

export interface ReadProgramRequest {
  readonly nonce: string;
  readonly name: string;
  readonly tokens: readonly string[];
  readonly accept: readonly string[];
  readonly size: { readonly width?: number | null; readonly height?: number | null } | null;
  readonly limit: number;
  readonly start: number;
  readonly slice: number;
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
      readonly code: "not-found" | "too-large" | "conflict";
      readonly message: string;
    };

export const readProgramSource = (renderer + "\n" + reader).replace(/\r\n?/g, "\n");

export function buildReadCode(request: ReadProgramRequest): string {
  return [
    "_export_inputs = globals().copy()",
    "_export_module = {'__name__': '__main__'}",
    `exec(${JSON.stringify(readProgramSource)}, _export_module)`,
    `_export_module['read_value'](_export_inputs, _export_module['json'].loads(${JSON.stringify(JSON.stringify(request))}))`,
  ].join("\n");
}
