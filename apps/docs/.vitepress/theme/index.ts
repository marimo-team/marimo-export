/// <reference types="vite/client" />

import { h, nextTick, watch } from "vue";
import DefaultTheme from "vitepress/theme";
import { inBrowser, useData } from "vitepress";
import type { Theme } from "vitepress";
import { createMermaidRenderer } from "vitepress-mermaid-renderer";

import { installAccessibilityEnhancements } from "./accessibility";
import EntityRef from "./components/explainer/EntityRef.vue";
import FlowMap from "./components/explainer/FlowMap.vue";
import Scrolly from "./components/Scrolly.vue";
import ScrollyStep from "./components/ScrollyStep.vue";
import StaticApp from "./components/StaticApp.vue";
import "vitepress-mermaid-renderer/css";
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
    app.component("Scrolly", Scrolly);
    app.component("ScrollyStep", ScrollyStep);
    app.component("StaticApp", StaticApp);
    if (inBrowser) {
      installAccessibilityEnhancements();
    }
  },
} satisfies Theme;
