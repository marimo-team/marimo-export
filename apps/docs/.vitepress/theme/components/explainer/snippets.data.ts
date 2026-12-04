import { defineLoader } from "vitepress";

import { loadSnippets } from "./snippets";
import type { Snippets } from "./snippets";

/**
 * VitePress runs this loader at build time and replaces the module with its
 * result. The loader's work lives in `snippets.ts`, because the dev server
 * reloads a loader when a module it imports changes and keeps it across edits
 * to this file.
 *
 * @public
 */
export default defineLoader({ load: loadSnippets });

declare const data: Snippets;
export { data };
