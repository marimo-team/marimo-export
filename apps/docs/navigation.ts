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
  { text: "Overview", link: "/overview" },
  { text: "When to use marimo-export", link: "/why" },
  { text: "Get started", link: "/guide/getting-started" },
] satisfies ReadonlyArray<NavigationItem>;

const guideItems = [
  {
    text: "Notebook recordings",
    collapsed: false,
    items: [
      { text: "States and inputs", link: "/concepts/states-and-inputs" },
      { text: "Cell output and named reads", link: "/concepts/outputs-and-representations" },
      { text: "Notebook computation cache", link: "/concepts/caching" },
      { text: "Verification and trust", link: "/concepts/integrity-and-trust" },
    ],
  },
  {
    text: "Work with recordings",
    collapsed: false,
    items: [
      { text: "Choose states and reads", link: "/guide/choose-states" },
      { text: "Read a recording in a browser", link: "/guide/browser-applications" },
      { text: "Deploy a recording", link: "/guide/deploy" },
      { text: "Troubleshooting", link: "/guide/troubleshooting" },
    ],
  },
] satisfies ReadonlyArray<NavigationItem>;

const exampleItems = [
  { text: "Market dashboard", link: "/guide/market-dashboard" },
] satisfies ReadonlyArray<NavigationItem>;

const referenceItems = [
  { text: "Reference overview", link: "/reference/" },
  { text: "Recording plan", link: "/reference/recording-plan" },
  { text: "Command-line interface", link: "/reference/cli" },
  { text: "Python API", link: "/reference/python-api" },
  { text: "Record notebook states", link: "/reference/recorder" },
  { text: "Python host client", link: "/reference/python/host-client" },
  { text: "Runtime value read program", link: "/reference/read-program" },
  { text: "Select and represent values", link: "/reference/python/values" },
  { text: "Browser API", link: "/reference/browser-api" },
  { text: "Recording reader and format", link: "/reference/recording" },
  { text: "Portable JSON", link: "/reference/portable-json" },
  { text: "Compatibility", link: "/reference/compatibility" },
] satisfies ReadonlyArray<NavigationItem>;

export const documentationSections = [
  { key: "introduction", text: "Introduction", items: introductionItems },
  { key: "guide", text: "Guide", items: guideItems },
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
    text: "Guide",
    items: [
      { text: "Get started", link: page("/guide/getting-started").link },
      { text: "Choose states and reads", link: page("/guide/choose-states").link },
      { text: "Browser applications", link: page("/guide/browser-applications").link },
      { text: "Deploy a recording", link: page("/guide/deploy").link },
      { text: "Notebook computation cache", link: page("/concepts/caching").link },
    ],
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
  "/reference/": [
    {
      text: "Reference",
      collapsed: false,
      items: referenceItems,
    },
  ],
  "/": [
    {
      text: "Introduction",
      collapsed: false,
      items: introductionItems.slice(1),
    },
    {
      text: "Guide",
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
