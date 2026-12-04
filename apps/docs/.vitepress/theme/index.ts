/// <reference types="vite/client" />

import { h, nextTick, watch } from "vue";
import DefaultTheme from "vitepress/theme";
import { inBrowser, useData } from "vitepress";
import type { Theme } from "vitepress";
import { createMermaidRenderer } from "vitepress-mermaid-renderer";

import { installAccessibilityEnhancements } from "./accessibility";
import EntityRef from "./components/explainer/EntityRef.vue";
import FlowMap from "./components/explainer/FlowMap.vue";
import ReadFigure from "./components/ReadFigure.vue";
import Scrolly from "./components/Scrolly.vue";
import ScrollyStep from "./components/ScrollyStep.vue";
import StatesFigure from "./components/StatesFigure.vue";
import StaticApp from "./components/StaticApp.vue";
import "vitepress-mermaid-renderer/css";
// Faces of one family are tried last to first, so the box-drawing face loads
// before the latin faces that answer for ordinary text.
import "@fontsource/fira-mono/symbols2-400.css";
import "@fontsource/fira-mono/latin-400.css";
import "@fontsource/fira-mono/latin-500.css";
import "@fontsource/rubik/latin-500.css";
import "./custom.css";

export default {
  extends: DefaultTheme,
  Layout: () => {
    const { isDark } = useData();
    const configureMermaid = (): void => {
      const renderer = createMermaidRenderer({
        flowchart: { htmlLabels: false, useMaxWidth: true },
        layout: "dagre",
        look: "classic",
        securityLevel: "strict",
        startOnLoad: false,
        theme: isDark.value ? "dark" : "neutral",
      });
      renderer.setToolbar({
        downloadFormat: "svg",
        fullscreenMode: "dialog",
        showLanguageLabel: false,
        desktop: {
          copyCode: "enabled",
          resetView: "enabled",
          toggleFullscreen: "enabled",
          zoomIn: "enabled",
          zoomLevel: "enabled",
          zoomOut: "enabled",
        },
        mobile: {
          copyCode: "disabled",
          resetView: "disabled",
          toggleFullscreen: "disabled",
          zoomIn: "disabled",
          zoomLevel: "disabled",
          zoomOut: "disabled",
        },
      });
    };

    if (inBrowser) {
      void nextTick(configureMermaid);
      watch(isDark, configureMermaid);
    }

    return h(DefaultTheme.Layout);
  },
  enhanceApp({ app }) {
    app.component("EntityRef", EntityRef);
    app.component("FlowMap", FlowMap);
    app.component("ReadFigure", ReadFigure);
    app.component("Scrolly", Scrolly);
    app.component("ScrollyStep", ScrollyStep);
    app.component("StatesFigure", StatesFigure);
    app.component("StaticApp", StaticApp);
    if (inBrowser) {
      installAccessibilityEnhancements();
    }
  },
} satisfies Theme;
