import { isRecordingError, RecordingError } from "./errors";

export function normalizeBase(base: string | URL): URL {
  let url: URL;
  if (typeof base !== "string") {
    url = new URL(base.href);
  } else {
    const documentBase = globalThis.document?.baseURI;
    if (documentBase === undefined) {
      try {
        url = new URL(base);
      } catch (error) {
        throw new RecordingError(
          "invalid-format",
          "A string recording base must be absolute outside a document.",
          { cause: error },
        );
      }
    } else {
      try {
        url = new URL(base, documentBase);
      } catch (error) {
        throw new RecordingError("invalid-format", "Recording base URL is invalid.", {
          cause: error,
        });
      }
    }
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new RecordingError("unsupported", "Recording base URL must use HTTP or HTTPS.");
  }
  if (url.username !== "" || url.password !== "") {
    throw new RecordingError(
      "invalid-format",
      "Recording base URL must not contain user information.",
    );
  }
  if (url.hash !== "") {
    throw new RecordingError("invalid-format", "Recording base URL must not contain a fragment.");
  }
  if (!url.pathname.endsWith("/")) {
    url.pathname += "/";
  }
  return url;
}

export function memberUrl(directory: URL, path: string): URL {
  const url = new URL(path, directory);
  url.search = directory.search;
  return url;
}

export async function fetchBytes(
  fetcher: typeof globalThis.fetch,
  url: URL,
  path: string,
  options: {
    readonly maxBytes: number;
    readonly signal?: AbortSignal;
    readonly expectedBytes?: number;
  },
): Promise<Uint8Array> {
  throwIfAborted(options.signal);
  let response: Response;
  try {
    response = await fetcher(url, options.signal ? { signal: options.signal } : {});
  } catch (error) {
    if (options.signal?.aborted && !(isRecordingError(error) && error.code === "aborted")) {
      throw new RecordingError("aborted", "Reading the recording was aborted.", { cause: error });
    }
    if (isRecordingError(error)) {
      throw error;
    }
    throw new RecordingError(
      options.expectedBytes !== undefined ? "integrity" : "not-found",
      `Could not read recording file ${path}.`,
      { cause: error },
    );
  }
  if (!response.ok) {
    cancelBody(response);
    const code =
      options.expectedBytes !== undefined || response.status !== 404 ? "integrity" : "not-found";
    throw new RecordingError(
      code,
      `Could not read recording file ${path} (HTTP ${response.status}).`,
    );
  }
  const declared = decodedContentLength(response);
  if (declared !== undefined && declared > options.maxBytes) {
    cancelBody(response);
    throw new RecordingError("limit-exceeded", `Recording file ${path} exceeds its byte limit.`);
  }
  if (
    options.expectedBytes !== undefined &&
    declared !== undefined &&
    declared !== options.expectedBytes
  ) {
    cancelBody(response);
    throw new RecordingError(
      "integrity",
      `Recording file ${path} has an unexpected declared size.`,
    );
  }
  const bytes = await readBody(
    response,
    path,
    options.maxBytes,
    options.expectedBytes,
    options.signal,
  );
  if (options.expectedBytes !== undefined && bytes.byteLength !== options.expectedBytes) {
    throw new RecordingError("integrity", `Recording file ${path} has an unexpected size.`);
  }
  return bytes;
}

async function readBody(
  response: Response,
  path: string,
  maxBytes: number,
  expectedBytes: number | undefined,
  signal: AbortSignal | undefined,
): Promise<Uint8Array> {
  if (response.body === null) {
    throw new RecordingError("integrity", `Recording file ${path} has no response body.`);
  }
  const readLimit = expectedBytes !== undefined ? Math.min(maxBytes, expectedBytes) : maxBytes;
  const reader = response.body.getReader();
  let buffer = new Uint8Array(Math.min(64 * 1024, readLimit));
  let size = 0;
  let pendingRead: Promise<ReadableStreamReadResult<Uint8Array>> | undefined;
  let deferredRelease = false;
  try {
    while (true) {
      throwIfAborted(signal);
      // Response chunks must remain ordered.
      pendingRead = reader.read();
      const next = await waitForRead(pendingRead, reader, signal);
      pendingRead = undefined;
      if (next.done) {
        break;
      }
      const chunk = next.value;
      if (chunk.byteLength > maxBytes - size) {
        throw new RecordingError(
          "limit-exceeded",
          `Recording file ${path} exceeds its byte limit.`,
        );
      }
      if (expectedBytes !== undefined && chunk.byteLength > expectedBytes - size) {
        throw new RecordingError("integrity", `Recording file ${path} has an unexpected size.`);
      }
      const required = size + chunk.byteLength;
      if (required > buffer.byteLength) {
        let capacity = Math.max(buffer.byteLength, 1);
        while (capacity < required) {
          capacity = Math.min(readLimit, Math.max(required, capacity * 2));
        }
        const grown = new Uint8Array(capacity);
        grown.set(buffer);
        buffer = grown;
      }
      buffer.set(chunk, size);
      size = required;
    }
  } catch (error) {
    void reader.cancel(error).catch(() => undefined);
    if (pendingRead !== undefined) {
      deferredRelease = true;
      void pendingRead
        .finally(() => {
          reader.releaseLock();
        })
        .catch(() => undefined);
    }
    if (signal?.aborted && !(isRecordingError(error) && error.code === "aborted")) {
      throw new RecordingError("aborted", "Reading the recording was aborted.", { cause: error });
    }
    if (isRecordingError(error)) {
      throw error;
    }
    throw new RecordingError("integrity", `Could not read recording file ${path}.`, {
      cause: error,
    });
  } finally {
    if (!deferredRelease) {
      reader.releaseLock();
    }
  }
  throwIfAborted(signal);
  return size === buffer.length ? buffer : buffer.slice(0, size);
}

async function waitForRead(
  read: Promise<ReadableStreamReadResult<Uint8Array>>,
  reader: ReadableStreamDefaultReader<Uint8Array>,
  signal: AbortSignal | undefined,
): Promise<ReadableStreamReadResult<Uint8Array>> {
  if (signal === undefined) {
    return read;
  }
  throwIfAborted(signal);
  let abort: (() => void) | undefined;
  const aborted = new Promise<never>((_resolve, reject) => {
    abort = () => {
      const error = new RecordingError("aborted", "Reading the recording was aborted.");
      void reader.cancel(signal.reason).catch(() => undefined);
      reject(error);
    };
    signal.addEventListener("abort", abort, { once: true });
  });
  try {
    return await Promise.race([read, aborted]);
  } finally {
    if (abort !== undefined) {
      signal.removeEventListener("abort", abort);
    }
  }
}

function decodedContentLength(response: Response): number | undefined {
  const encoding = response.headers.get("Content-Encoding");
  if (encoding !== null && encoding.trim().toLowerCase() !== "identity") {
    return undefined;
  }
  const header = response.headers.get("Content-Length");
  if (header === null || !/^\d+$/u.test(header)) {
    return undefined;
  }
  const value = Number(header);
  return Number.isSafeInteger(value) ? value : undefined;
}

export function throwIfAborted(signal?: AbortSignal): void {
  if (signal?.aborted) {
    throw new RecordingError("aborted", "Reading the recording was aborted.");
  }
}

function cancelBody(response: Response): void {
  if (response.body !== null) {
    void response.body.cancel().catch(() => undefined);
  }
}
