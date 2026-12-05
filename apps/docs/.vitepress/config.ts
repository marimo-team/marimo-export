import { fileURLToPath } from "node:url";
import { defineConfig } from "vitepress";
import type { DefaultTheme, HeadConfig, UserConfig } from "vitepress";
import llmstxt from "vitepress-plugin-llms";

import { documentationSidebar, llmsSidebar, topNavigation } from "../navigation";

const repository = "https://github.com/marimo-team/marimo-export";
const siteUrl = new URL("https://marimo-team.github.io/marimo-export/");
const description =
  "Export chosen notebook states, cell outputs, and named values as static files for Python and browser applications.";
const socialTitle = "Export marimo notebook results.";
const socialImageAlt = "marimo-export logo.";
const socialImageUrl = new URL("brand/marimo-export-og.png", siteUrl).href;
const baseName = process.env.BASE_PATH?.trim().replaceAll(/^\/+|\/+$/g, "");
const basePath = baseName ? `/${baseName}` : "";
const publicDir = fileURLToPath(new URL("../public", import.meta.url));
const publicPath = (path: string): string => `${basePath}${path}`;
const llmsDomain = basePath ? siteUrl.origin : siteUrl.href.replace(/\/$/, "");
const themeNavigation: Array<DefaultTheme.NavItem> = topNavigation;
const themeSidebar: DefaultTheme.Sidebar = documentationSidebar;
const llmsNavigation: DefaultTheme.Sidebar = llmsSidebar;
const canonicalUrl = (page: string): string => {
  const route = page
    .replace(/^\/+/, "")
    .replace(/(^|\/)index\.md$/, "$1")
    .replace(/\.md$/, "");
  return new URL(route, siteUrl).href;
};

const viteConfig: UserConfig["vite"] = {
  plugins: llmstxt({
    domain: llmsDomain,
    excludeIndexPage: false,
    sidebar: llmsNavigation,
  }),
  publicDir,
  server: {
    host: "127.0.0.1",
    port: Number(process.env.PORT ?? 54_173),
    strictPort: true,
  },
};

export default defineConfig({
  base: basePath ? `${basePath}/` : "/",
  cleanUrls: true,
  description,
  head: [
    [
      "link",
      {
        href: publicPath("/brand/marimo-export-favicon-light.svg"),
        media: "(prefers-color-scheme: light)",
        rel: "icon",
        type: "image/svg+xml",
      },
    ],
    [
      "link",
      {
        href: publicPath("/brand/marimo-export-favicon-dark.svg"),
        media: "(prefers-color-scheme: dark)",
        rel: "icon",
        type: "image/svg+xml",
      },
    ],
    [
      "link",
      {
        href: publicPath("/brand/marimo-export-mark-dark.png"),
        rel: "apple-touch-icon",
      },
    ],
  ],
  lang: "en-US",
  lastUpdated: true,
  // A custom tag that opens a line is parsed as a block, which ends the
  // paragraph and leaves its content as raw text. EntityRef sits in prose.
  markdown: { component: { inlineTags: ["EntityRef"] } },
  sitemap: { hostname: siteUrl.href },
  srcDir: "../../docs",
  title: "marimo-export",
  transformHead({ assets, description: pageDescription, page, title }): Array<HeadConfig> {
    const canonical = canonicalUrl(page);
    const summary = pageDescription || description;
    const pageTitle = title || socialTitle;
    // Headings are set in Rubik and inline code in Fira Mono. Fetching both
    // with the document lets the first paint use them, so text keeps its line
    // breaks.
    const fonts = assets.filter((asset) =>
      /\/(?:rubik-latin-500|fira-mono-latin-400)-normal\.[\w-]+\.woff2$/.test(asset),
    );
    return [
      ...fonts.map((href): HeadConfig => [
        "link",
        { as: "font", crossorigin: "", href, rel: "preload", type: "font/woff2" },
      ]),
      ["link", { href: canonical, rel: "canonical" }],
      ["meta", { property: "og:type", content: "website" }],
      ["meta", { property: "og:site_name", content: "marimo-export" }],
      ["meta", { property: "og:locale", content: "en_US" }],
      ["meta", { property: "og:title", content: pageTitle }],
      ["meta", { property: "og:description", content: summary }],
      ["meta", { property: "og:url", content: canonical }],
      ["meta", { property: "og:image", content: socialImageUrl }],
      ["meta", { property: "og:image:secure_url", content: socialImageUrl }],
      ["meta", { property: "og:image:type", content: "image/png" }],
      ["meta", { property: "og:image:width", content: "2400" }],
      ["meta", { property: "og:image:height", content: "1260" }],
      ["meta", { property: "og:image:alt", content: socialImageAlt }],
      ["meta", { name: "twitter:card", content: "summary_large_image" }],
      ["meta", { name: "twitter:title", content: pageTitle }],
      ["meta", { name: "twitter:description", content: summary }],
      ["meta", { name: "twitter:image", content: socialImageUrl }],
      ["meta", { name: "twitter:image:alt", content: socialImageAlt }],
    ];
  },
  themeConfig: {
    editLink: {
      pattern: `${repository}/edit/main/docs/:path`,
      text: "Edit this page on GitHub",
    },
    footer: {
      copyright: "Copyright © 2026-Present marimo-export maintainers.",
      message: "Released under the Apache 2.0 License.",
    },
    logo: {
      light: "/brand/marimo-export-lockup-horizontal-light.svg",
      dark: "/brand/marimo-export-lockup-horizontal-dark.svg",
      alt: "marimo-export",
    },
    nav: themeNavigation,
    outline: [2, 3],
    search: { provider: "local" },
    sidebar: themeSidebar,
    siteTitle: false,
    socialLinks: [{ icon: "github", link: repository }],
  },
  vite: viteConfig,
});
