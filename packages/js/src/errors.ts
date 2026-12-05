import type { ReadProblem } from "./recording/types";

export type RecordingErrorCode =
  | "not-found"
  | "integrity"
  | "limit-exceeded"
  | "invalid-format"
  | "read-problem"
  | "not-acceptable"
  | "aborted"
  | "unsupported";

export interface RecordingErrorOptions extends ErrorOptions {
  readonly problem?: ReadProblem;
  readonly available?: ReadonlyArray<string>;
}

export class RecordingError extends Error {
  readonly code: RecordingErrorCode;
  /** The recorded problem of a `"read-problem"`, or the 406 problem of a `"not-acceptable"`. */
  readonly problem?: ReadProblem;
  /** The accept entries a `"not-acceptable"` read can answer. A `"read-problem"` has none. */
  readonly available?: ReadonlyArray<string>;

  constructor(code: RecordingErrorCode, message: string, options?: RecordingErrorOptions) {
    super(message, options);
    this.name = "RecordingError";
    this.code = code;
    if (options?.problem !== undefined) {
      this.problem = options.problem;
    }
    if (options?.available !== undefined) {
      this.available = options.available;
    }
  }
}

export function isRecordingError(error: unknown): error is RecordingError {
  return (
    typeof error === "object" &&
    error !== null &&
    "name" in error &&
    error.name === "RecordingError" &&
    "code" in error &&
    typeof error.code === "string"
  );
}
