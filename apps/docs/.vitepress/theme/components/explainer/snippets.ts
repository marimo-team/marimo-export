import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

/** Highlighted source, one HTML string per line. */
export interface Snippets {
  readonly cells: Readonly<Record<"Hbol" | "MJUe" | "vblA" | "bkHC", ReadonlyArray<string>>>;
  readonly plan: ReadonlyArray<string>;
  readonly reader: ReadonlyArray<string>;
}

/** The part of Shiki this loader calls. */
interface Shiki {
  readonly createHighlighter: (options: {
    readonly langs: ReadonlyArray<string>;
    readonly themes: ReadonlyArray<object>;
  }) => Promise<{
    readonly codeToHtml: (
      code: string,
      options: {
        readonly defaultColor: false;
        readonly lang: string;
        readonly themes: { readonly dark: string; readonly light: string };
      },
    ) => string;
    readonly dispose: () => void;
  }>;
}

interface Mark {
  readonly pattern: RegExp;
  readonly e?: string;
  readonly s?: string;
}

// Syntax colors from marimo's CodeMirror themes, so a cell reads as it does in
// the marimo editor. Comments are darkened in light mode and lightened in dark
// mode to reach a 4.5:1 contrast ratio.
const scopes = (colors: Record<string, string>) => [
  { scope: "comment", settings: { foreground: colors.comment } },
  { scope: ["keyword", "storage"], settings: { foreground: colors.keyword } },
  { scope: "keyword.operator", settings: { foreground: colors.operator } },
  { scope: "string", settings: { foreground: colors.string } },
  { scope: "constant.numeric", settings: { foreground: colors.number } },
  { scope: "constant.language", settings: { foreground: colors.atom } },
  { scope: "entity.name.function", settings: { foreground: colors.call } },
  {
    scope: [
      "meta.function-call.generic",
      "meta.attribute",
      "variable.other.property",
      "entity.name.tag",
      "support.type.property-name",
    ],
    settings: { foreground: colors.property },
  },
];

const light = {
  name: "marimo-light",
  type: "light" as const,
  colors: { "editor.background": "#ffffff", "editor.foreground": "#000000" },
  tokenColors: scopes({
    atom: "#221199",
    call: "#0000cc",
    comment: "#5f6f80",
    keyword: "#770088",
    number: "#116644",
    operator: "#aa22ff",
    property: "#0055aa",
    string: "#aa1111",
  }),
};

const dark = {
  name: "marimo-dark",
  type: "dark" as const,
  colors: { "editor.background": "#1b1b1f", "editor.foreground": "#abb2bf" },
  tokenColors: scopes({
    atom: "#d19a66",
    call: "#61afef",
    comment: "#8b93a1",
    keyword: "#c678dd",
    number: "#d19a66",
    operator: "#56b6c2",
    property: "#e5c07b",
    string: "#98c379",
  }),
};

const cells = {
  Hbol: "import marimo as mo",
  MJUe: 'days = mo.ui.slider(1, 30, value=7, label="Days")\ndays',
  vblA: 'summary = {"days": days.value, "label": f"Last {days.value} days"}\nsummary',
  bkHC: String.raw`report = mo.md(f"## {summary['label']}\n\nSelected window: **{days.value} days**")
report`,
};

const plan = `default_state: weekly
states:
  weekly: {}
  monthly:
    days: 30
outputs: []
widgets: false
reads:
  summary: { variable: summary, accept: [application/json] }
  report: { variable: report }`;

const reader = `const recording = await openRecording(base)
recording.defaultState  // "weekly"
const monthly = await recording.state("monthly")
monthly.inputs  // {"days":30}
const summary = await monthly.read("summary")
summary.json()  // {"days":30,"label":"Last 30 days"}
const report = await monthly.read("report")
report.text()  // rendered HTML, 175 bytes`;

// A name counts as a reference where the notebook reads or defines the
// variable, and not where the same word sits inside a string.
const cellMarks: ReadonlyArray<Mark> = [
  { pattern: /\bdays(?= = |\.value|$)/g, e: "days" },
  { pattern: /\bsummary(?= = |\[|$)/g, e: "summary" },
  { pattern: /\breport(?= = |$)/g, e: "report" },
];

const planMarks: ReadonlyArray<Mark> = [
  { pattern: /\bweekly\b/g, s: "weekly" },
  { pattern: /\bmonthly\b/g, s: "monthly" },
  { pattern: /\bdays\b|\b30\b/g, e: "days", s: "monthly" },
  { pattern: /\bsummary\b/g, e: "summary" },
  { pattern: /\breport\b/g, e: "report" },
];

const readerMarks: ReadonlyArray<Mark> = [
  { pattern: /"monthly"|\bmonthly\b/g, s: "monthly" },
  { pattern: /"summary"|\bsummary\b/g, e: "summary", s: "monthly" },
  { pattern: /"report"|\breport\b/g, e: "report", s: "monthly" },
  { pattern: /\{"days":30\}/g, e: "days", s: "monthly" },
  { pattern: /\{"days":30,"label":"Last 30 days"\}/g, e: "summary", s: "monthly" },
  { pattern: /rendered HTML, 175 bytes/g, e: "report", s: "monthly" },
];

const characterReference = /^&(?:#x[0-9a-f]+|#\d+|[a-z]+);/i;

/** Splits escaped HTML text into units that each render as one character. */
const units = (text: string): Array<string> => {
  const result: Array<string> = [];
  let rest = text;
  while (rest.length > 0) {
    const reference = characterReference.exec(rest)?.[0];
    const unit = reference ?? rest.slice(0, 1);
    result.push(unit);
    rest = rest.slice(unit.length);
  }
  return result;
};

const decode = (unit: string): string => {
  if (unit.length === 1) {
    return unit;
  }
  const named = new Map([
    ["&amp;", "&"],
    ["&gt;", ">"],
    ["&lt;", "<"],
    ["&quot;", '"'],
  ]).get(unit);
  if (named !== undefined) {
    return named;
  }
  const code = unit.startsWith("&#x")
    ? Number.parseInt(unit.slice(3, -1), 16)
    : Number(unit.slice(2, -1));
  return String.fromCodePoint(code);
};

/** Wraps each match of `marks` in a line of highlighted HTML with an entity mark. */
const markLine = (line: string, marks: ReadonlyArray<Mark>): string => {
  const pieces = line.match(/<[^>]+>|[^<]+/g) ?? [];
  const texts = pieces.map((piece) => (piece.startsWith("<") ? undefined : units(piece)));
  const plain = texts.map((text) => text?.map(decode).join("") ?? "").join("");

  const opens = new Map<number, string>();
  const closes = new Set<number>();
  for (const { pattern, e, s } of marks) {
    for (const match of plain.matchAll(pattern)) {
      const entity = e === undefined ? "" : ` data-e="${e}"`;
      const state = s === undefined ? "" : ` data-s="${s}"`;
      opens.set(match.index, `<span class="hw-e"${entity}${state}>`);
      closes.add(match.index + match[0].length);
    }
  }

  let offset = 0;
  let output = "";
  for (const [index, piece] of pieces.entries()) {
    const text = texts[index];
    if (text === undefined) {
      output += piece;
      continue;
    }
    let open = false;
    for (const unit of text) {
      if (closes.has(offset) && open) {
        output += "</span>";
        open = false;
      }
      const tag = opens.get(offset);
      if (tag !== undefined) {
        output += tag;
        open = true;
      }
      output += unit;
      offset += 1;
    }
    if (open) {
      if (!closes.has(offset)) {
        throw new Error(`A mark in "${plain}" spans more than one syntax token.`);
      }
      output += "</span>";
    }
  }
  return output;
};

const isShiki = (value: unknown): value is Shiki =>
  typeof value === "object" &&
  value !== null &&
  "createHighlighter" in value &&
  typeof value.createHighlighter === "function";

// VitePress highlights with Shiki and keeps one renderer, themed for the site's
// code blocks. Cells need marimo's colors, so this loader asks the same Shiki
// package for a second highlighter. Shiki is a dependency of VitePress, which
// is where Node finds it.
const loadShiki = async (): Promise<Shiki> => {
  const fromHere = createRequire(import.meta.url);
  const fromVitePress = createRequire(fromHere.resolve("vitepress/package.json"));
  const shiki: unknown = await import(pathToFileURL(fromVitePress.resolve("shiki")).href);
  if (!isShiki(shiki)) {
    throw new Error("The Shiki package that VitePress ships has no createHighlighter.");
  }
  return shiki;
};

/** Highlights every snippet the figures show. Runs once, at build time. */
export const loadSnippets = async (): Promise<Snippets> => {
  const { createHighlighter } = await loadShiki();
  const highlighter = await createHighlighter({
    langs: ["python", "yaml", "javascript"],
    themes: [light, dark],
  });

  const highlight = (lang: string, source: string, marks: ReadonlyArray<Mark>): Array<string> => {
    const html = highlighter.codeToHtml(source, {
      defaultColor: false,
      lang,
      themes: { dark: dark.name, light: light.name },
    });
    const code = /<code[^>]*>([\s\S]*)<\/code>/.exec(html)?.[1];
    if (code === undefined) {
      throw new Error(`The ${lang} snippet did not render as a code block.`);
    }
    return code
      .split("\n")
      .map((line) => line.replace(/^<span class="line">/, "").replace(/<\/span>$/, ""))
      .map((line) => markLine(line, marks));
  };

  const result: Snippets = {
    cells: {
      Hbol: highlight("python", cells.Hbol, cellMarks),
      MJUe: highlight("python", cells.MJUe, cellMarks),
      vblA: highlight("python", cells.vblA, cellMarks),
      bkHC: highlight("python", cells.bkHC, cellMarks),
    },
    plan: highlight("yaml", plan, planMarks),
    reader: highlight("javascript", reader, readerMarks),
  };
  highlighter.dispose();
  return result;
};
