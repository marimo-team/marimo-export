import type { InjectionKey, Ref } from "vue";

export interface ScrollyContext {
  /** Returns the step's position among its siblings, in render order. */
  readonly register: () => number;
  readonly active: Ref<number>;
  readonly wide: Ref<boolean>;
}

export const scrollyKey: InjectionKey<ScrollyContext> = Symbol("scrolly");

// The sticky layout depends on the active step, which only a script can track,
// and on a viewport tall enough to hold the tallest figure under the nav bar.
// The stylesheet repeats this query.
export const wideQuery = "(min-width: 1200px) and (min-height: 780px) and (scripting: enabled)";
