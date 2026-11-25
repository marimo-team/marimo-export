export function normalizeBase(base: string | URL): URL {
  let url: URL;
  if (base instanceof URL) {
    url = new URL(base.href);
  } else {
    const documentBase = globalThis.document?.baseURI;
    if (documentBase === undefined) {
      try {
        url = new URL(base);
      } catch (error) {
        throw new TypeError("A string recording base must be absolute outside a document.", {
          cause: error,
        });
      }
    } else {
      url = new URL(base, documentBase);
    }
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new TypeError("Recording base URL must use HTTP or HTTPS.");
  }
  if (url.username !== "" || url.password !== "") {
    throw new TypeError("Recording base URL must not contain user information.");
  }
  if (url.hash !== "") throw new TypeError("Recording base URL must not contain a fragment.");
  if (!url.pathname.endsWith("/")) url.pathname += "/";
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
  const response = await fetcher(url, options.signal ? { signal: options.signal } : {});
  if (!response.ok) {
    cancelBody(response);
    throw new Error(`Could not read recording file ${path} (HTTP ${response.status}).`);
  }
  const declared = decodedContentLength(response);
  if (declared !== undefined && declared > options.maxBytes) {
    cancelBody(response);
    throw new RangeError(`Recording file ${path} exceeds its byte limit.`);
  }
  if (
    options.expectedBytes !== undefined &&
    declared !== undefined &&
    declared !== options.expectedBytes
  ) {
    cancelBody(response);
    throw new Error(`Recording file ${path} has an unexpected declared size.`);
  }
  const bytes = await readBody(response, path, options.maxBytes, options.signal);
  if (options.expectedBytes !== undefined && bytes.byteLength !== options.expectedBytes) {
    throw new Error(`Recording file ${path} has an unexpected size.`);
  }
  return bytes;
}

async function readBody(
  response: Response,
  path: string,
  maxBytes: number,
  signal: AbortSignal | undefined,
): Promise<Uint8Array> {
  if (response.body === null) throw new Error(`Recording file ${path} has no response body.`);
  const reader = response.body.getReader();
  let buffer = new Uint8Array(Math.min(64 * 1024, maxBytes));
  let size = 0;
  let pendingRead: Promise<ReadableStreamReadResult<Uint8Array>> | undefined;
  let deferredRelease = false;
  try {
    while (true) {
      throwIfAborted(signal);
      // Response chunks must remain ordered.
      pendingRead = reader.read();
      // oxlint-disable-next-line no-await-in-loop
      const next = await waitForRead(pendingRead, reader, signal);
      pendingRead = undefined;
      if (next.done) break;
      const chunk = next.value;
      if (chunk.byteLength > maxBytes - size) {
        throw new RangeError(`Recording file ${path} exceeds its byte limit.`);
      }
      const required = size + chunk.byteLength;
      if (required > buffer.byteLength) {
        let capacity = Math.max(buffer.byteLength, 1);
        while (capacity < required) capacity = Math.min(maxBytes, Math.max(required, capacity * 2));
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
    throw error;
  } finally {
    if (!deferredRelease) reader.releaseLock();
  }
  throwIfAborted(signal);
  return size === buffer.length ? buffer : buffer.slice(0, size);
}

async function waitForRead(
  read: Promise<ReadableStreamReadResult<Uint8Array>>,
  reader: ReadableStreamDefaultReader<Uint8Array>,
  signal: AbortSignal | undefined,
): Promise<ReadableStreamReadResult<Uint8Array>> {
  if (signal === undefined) return read;
  throwIfAborted(signal);
  let abort: (() => void) | undefined;
  const aborted = new Promise<never>((_resolve, reject) => {
    abort = () => {
      const error = new DOMException("Reading the recording was aborted.", "AbortError");
      void reader.cancel(signal.reason).catch(() => undefined);
      reject(error);
    };
    signal.addEventListener("abort", abort, { once: true });
  });
  try {
    return await Promise.race([read, aborted]);
  } finally {
    if (abort !== undefined) signal.removeEventListener("abort", abort);
  }
}

function decodedContentLength(response: Response): number | undefined {
  const encoding = response.headers.get("Content-Encoding");
  if (encoding !== null && encoding.trim().toLowerCase() !== "identity") return undefined;
  const header = response.headers.get("Content-Length");
  if (header === null || !/^\d+$/u.test(header)) return undefined;
  const value = Number(header);
  return Number.isSafeInteger(value) ? value : undefined;
}

export function throwIfAborted(signal?: AbortSignal): void {
  if (signal?.aborted) throw new DOMException("Reading the recording was aborted.", "AbortError");
}

function cancelBody(response: Response): void {
  if (response.body !== null) void response.body.cancel().catch(() => undefined);
}
