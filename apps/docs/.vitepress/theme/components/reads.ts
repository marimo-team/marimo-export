interface StoredRead {
  readonly kind: "stored";
  readonly mediaType: string;
  /** The first bytes as text, or a description of binary bytes. */
  readonly preview: string;
  readonly binary?: boolean;
}

interface FailedRead {
  readonly kind: "failed";
  readonly message: string;
  readonly fix: string;
  readonly available: ReadonlyArray<string>;
}

interface ReadVariable {
  readonly name: string;
  readonly source: string;
  /** One outcome per entry of `acceptChoices`, in the same order. */
  readonly outcomes: ReadonlyArray<StoredRead | FailedRead>;
}

/** The `accept` list of a named read. An empty list asks for display form. */
export const acceptChoices = [
  { label: "application/json", accept: ["application/json"] },
  {
    label: "application/vnd.apache.arrow.stream",
    accept: ["application/vnd.apache.arrow.stream"],
  },
  { label: "image/png", accept: ["image/png"] },
  { label: "omitted", accept: [] },
] as const;

const stored = (mediaType: string, preview: string, binary = false): StoredRead => ({
  kind: "stored",
  mediaType,
  preview,
  binary,
});

const failed = (message: string, fix: string, available: ReadonlyArray<string>): FailedRead => ({
  kind: "failed",
  message,
  fix,
  available,
});

// Every outcome is what `marimo_export.read()` returned or raised for these
// four variables on an owned marimo 0.26.0 host. A host release can change the
// display form and the error text, so read them again from a host when the
// tested release moves.
export const readVariables: ReadonlyArray<ReadVariable> = [
  {
    name: "summary",
    source: 'summary = {"days": 30, "label": "Last 30 days"}',
    outcomes: [
      stored("application/json", '{"days":30,"label":"Last 30 days"}'),
      failed(
        "builtins:dict has no representation as application/vnd.apache.arrow.stream. The value is a builtins:dict, and an Arrow table needs a list of records.",
        "a transform such as lambda columns: [dict(zip(columns, row)) for row in zip(*columns.values())]",
        ["*/*"],
      ),
      failed(
        "builtins:dict has no representation as image/png.",
        'rules.media("builtins:dict", "image/png", lambda value: ...)',
        ["*/*"],
      ),
      stored("application/json", '{"days": 30, "label": "Last 30 days"}'),
    ],
  },
  {
    name: "visits",
    source: 'visits = [{"day": "Mon", "visits": 120}, {"day": "Tue", "visits": 98}]',
    outcomes: [
      stored("application/json", '[{"day":"Mon","visits":120},{"day":"Tue","visits":98}]'),
      stored(
        "application/vnd.apache.arrow.stream",
        "Arrow IPC stream of 2 rows with columns day (large_string) and visits (int64)",
        true,
      ),
      failed(
        "builtins:list has no representation as image/png.",
        'rules.media("builtins:list", "image/png", lambda value: ...)',
        ["*/*"],
      ),
      stored("application/json", '[{"day": "Mon", "visits": 120}, {"day": "Tue", "visits": 98}]'),
    ],
  },
  {
    name: "report",
    source: String.raw`report = mo.md("## Last 30 days\n\nSelected window: **30 days**")`,
    outcomes: [
      stored(
        "application/json",
        String.raw`{"_serialized_mime_bundle":{"mimetype":"text/markdown","data":"<span class=\"markdown prose dark:prose-invert contents\"><h2 id=\"last-30-days\">Last 30 days</h2>…`,
      ),
      failed(
        "marimo._output.md:_md has no representation as application/vnd.apache.arrow.stream. The value is a marimo._output.md:_md, and an Arrow table needs a list of records.",
        'accept "text/html"',
        ["text/html", "text/markdown", "*/*"],
      ),
      failed("marimo._output.md:_md has no representation as image/png.", 'accept "text/html"', [
        "text/html",
        "text/markdown",
        "*/*",
      ]),
      stored(
        "text/markdown",
        '<span class="markdown prose dark:prose-invert contents"><h2 id="last-30-days">Last 30 days</h2>\n<span class="paragraph">Selected window: <strong>30 days</strong></span></span>',
      ),
    ],
  },
  {
    name: "figure",
    source: "figure, axes = plt.subplots(figsize=(3, 2))\naxes.plot([1, 2, 3], [2, 4, 3])",
    outcomes: [
      failed(
        "matplotlib.figure:Figure has no representation as application/json. The value is a matplotlib.figure:Figure with no data rule.",
        'accept "image/png"',
        ["image/png", "image/svg+xml", "application/pdf", "text/html", "*/*"],
      ),
      failed(
        "matplotlib.figure:Figure has no representation as application/vnd.apache.arrow.stream. The value is a matplotlib.figure:Figure with no data rule.",
        'accept "image/png"',
        ["image/png", "image/svg+xml", "application/pdf", "text/html", "*/*"],
      ),
      stored("image/png", "PNG image of the figure", true),
      stored(
        "application/vnd.marimo+mimebundle",
        '{"image/png": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAA…',
      ),
    ],
  },
];
