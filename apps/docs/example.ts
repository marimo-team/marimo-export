const repository = "https://github.com/marimo-team/marimo-export";

export const documentationExamples = {
  market: {
    defaultTab: "application",
    name: "Technology watchlist",
    source: {
      application: `${repository}/tree/main/examples/vite-vanilla/src`,
      notebook: `${repository}/blob/main/examples/vite-vanilla/finance.py`,
      plan: `${repository}/blob/main/examples/vite-vanilla/finance.plan.yaml`,
    },
    tabs: [
      {
        caption: "The marimo notebook and its outputs, saved as static HTML.",
        href: "/examples/market-dashboard/notebook/index.html",
        key: "notebook",
        label: "Notebook",
        title: "Original finance notebook",
      },
      {
        caption: "Static app reading a recording, with no Python running.",
        href: "/examples/market-dashboard/application/index.html",
        key: "application",
        label: "Exported app",
        title: "Technology watchlist static application",
      },
    ],
  },
  quickstart: {
    defaultTab: "application",
    name: "Recorded report",
    source: {
      application: `${repository}/tree/main/examples/quickstart/src`,
      notebook: `${repository}/blob/main/examples/quickstart/report.py`,
      plan: `${repository}/blob/main/examples/quickstart/report.plan.yaml`,
    },
    tabs: [
      {
        caption: "The marimo notebook and its outputs, saved as static HTML.",
        href: "/examples/quickstart/notebook/index.html",
        key: "notebook",
        label: "Notebook",
        title: "Original quickstart notebook",
      },
      {
        caption: "Static app reading a recording, with no Python running.",
        href: "/examples/quickstart/application/index.html",
        key: "application",
        label: "Exported app",
        title: "Recorded report static application",
      },
    ],
  },
} as const;

export type DocumentationExampleName = keyof typeof documentationExamples;
