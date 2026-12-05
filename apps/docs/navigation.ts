interface NavigationPage {
  readonly text: string;
  readonly link: string;
}

interface NavigationGroup {
  readonly text: string;
  readonly collapsed?: boolean;
  readonly items: ReadonlyArray<NavigationItem>;
}

type NavigationItem = NavigationPage | NavigationGroup;

interface DocumentationSection {
  readonly key: string;
  readonly text: string;
  readonly items: ReadonlyArray<NavigationItem>;
}

const introductionItems = [
  { text: "marimo-export", link: "/" },
  { text: "What is marimo-export?", link: "/overview" },
  { text: "How it works", link: "/how-it-works" },
  { text: "When to use marimo-export", link: "/why" },
  { text: "Get started", link: "/guide/getting-started" },
] satisfies ReadonlyArray<NavigationItem>;

const conceptItems = [
  { text: "States and inputs", link: "/concepts/states-and-inputs" },
  { text: "Reads and representations", link: "/concepts/outputs-and-representations" },
  { text: "Recordings", link: "/concepts/recordings" },
  { text: "Hosts and adapters", link: "/concepts/hosts-and-adapters" },
  { text: "Computation cache", link: "/concepts/caching" },
  { text: "Verification and trust", link: "/concepts/integrity-and-trust" },
  { text: "Glossary", link: "/concepts/glossary" },
] satisfies ReadonlyArray<NavigationItem>;

const guideItems = [
  { text: "Choose states and matrices", link: "/guide/choose-states" },
  { text: "Read values with transforms and rules", link: "/guide/read-values" },
  { text: "Use a running notebook", link: "/guide/live-notebooks" },
  { text: "Use a recording in a browser app", link: "/guide/browser-applications" },
  { text: "CI snapshots and deployment", link: "/guide/deploy" },
  { text: "Troubleshooting", link: "/guide/troubleshooting" },
] satisfies ReadonlyArray<NavigationItem>;

const exampleItems = [
  { text: "Market dashboard", link: "/guide/market-dashboard" },
] satisfies ReadonlyArray<NavigationItem>;

const referenceItems = [
  {
    text: "Reference",
    collapsed: false,
    items: [{ text: "Overview", link: "/reference/" }],
  },
  {
    text: "CLI and plans",
    collapsed: false,
    items: [
      { text: "Command-line interface", link: "/reference/cli" },
      { text: "Recording plan", link: "/reference/recording-plan" },
    ],
  },
  {
    text: "Python API",
    collapsed: false,
    items: [
      { text: "Python API", link: "/reference/python-api" },
      { text: "Recorder", link: "/reference/recorder" },
      { text: "Host client and adapters", link: "/reference/python/host-client" },
      { text: "Values, transforms, and rules", link: "/reference/python/values" },
    ],
  },
  {
    text: "Browser and formats",
    collapsed: false,
    items: [
      { text: "Browser API", link: "/reference/browser-api" },
      { text: "Recording format", link: "/reference/recording" },
      { text: "Portable JSON", link: "/reference/portable-json" },
      { text: "Runtime value read program", link: "/reference/read-program" },
      { text: "Compatibility", link: "/reference/compatibility" },
    ],
  },
] satisfies ReadonlyArray<NavigationItem>;

export const documentationSections = [
  { key: "introduction", text: "Introduction", items: introductionItems },
  { key: "concepts", text: "Concepts", items: conceptItems },
  { key: "guides", text: "Guides", items: guideItems },
  { key: "examples", text: "Examples", items: exampleItems },
  { key: "reference", text: "Reference", items: referenceItems },
] satisfies ReadonlyArray<DocumentationSection>;

const flattenNavigationPages = (items: ReadonlyArray<NavigationItem>): Array<NavigationPage> =>
  items.flatMap((item) => ("link" in item ? [item] : flattenNavigationPages(item.items)));

export const documentationPages = documentationSections.flatMap((section) =>
  flattenNavigationPages(section.items),
);

const pageByLink = new Map(documentationPages.map((page) => [page.link, page]));

const page = (link: string): NavigationPage => {
  const item = pageByLink.get(link);
  if (!item) {
    throw new Error(`Navigation route is not declared: ${link}`);
  }
  return item;
};

export const topNavigation = [
  {
    text: "Overview",
    link: page("/overview").link,
    activeMatch: "^/(?:overview|why)$",
  },
  {
    text: "Guides",
    items: [
      { text: "Get started", link: page("/guide/getting-started").link },
      { text: "Choose states and matrices", link: page("/guide/choose-states").link },
      { text: "Read values with transforms and rules", link: page("/guide/read-values").link },
      { text: "Use a running notebook", link: page("/guide/live-notebooks").link },
      { text: "Use a recording in a browser app", link: page("/guide/browser-applications").link },
      { text: "CI snapshots and deployment", link: page("/guide/deploy").link },
      { text: "Troubleshooting", link: page("/guide/troubleshooting").link },
    ],
  },
  {
    text: "Concepts",
    link: page("/concepts/states-and-inputs").link,
    activeMatch: "^/concepts/",
  },
  {
    text: "Examples",
    link: page("/guide/market-dashboard").link,
    activeMatch: "^/guide/market-dashboard$",
  },
  { text: "Reference", link: page("/reference/").link, activeMatch: "^/reference/" },
  {
    text: "Project",
    items: [
      {
        text: "Issues and support",
        link: "https://github.com/marimo-team/marimo-export/issues",
      },
      {
        text: "Security policy",
        link: "https://github.com/marimo-team/marimo-export/blob/main/SECURITY.md",
      },
      {
        text: "Contributing",
        link: "https://github.com/marimo-team/marimo-export/blob/main/CONTRIBUTING.md",
      },
    ],
  },
];

export const documentationSidebar = {
  "/reference/": referenceItems,
  "/": [
    {
      text: "Introduction",
      collapsed: false,
      items: introductionItems.slice(1),
    },
    {
      text: "Concepts",
      collapsed: false,
      items: conceptItems,
    },
    {
      text: "Guides",
      collapsed: false,
      items: guideItems,
    },
    {
      text: "Examples",
      collapsed: false,
      items: exampleItems,
    },
    {
      text: "Reference",
      items: [{ text: "API and file formats", link: page("/reference/").link }],
    },
  ],
};

// The pinned LLM bundle plugin drops VitePress's deployment base when it
// descends into nested sidebar groups. A flat copy preserves page order while
// keeping every generated URL under the configured base.
export const llmsSidebar = documentationSections.map(({ text, items }) => ({
  text,
  items: flattenNavigationPages(items),
}));
