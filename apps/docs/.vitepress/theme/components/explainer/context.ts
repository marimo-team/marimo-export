import type { InjectionKey, Ref } from "vue";

export interface ScrollyContext {
  /** Returns the step's position among its siblings, in render order. */
  readonly register: () => number;
  /** The number of steps in the part. Zero until the part has mounted. */
  readonly count: Ref<number>;
  readonly active: Ref<number>;
  /** Increments each time a step reaches the reading line. */
  readonly activation: Ref<number>;
  readonly wide: Ref<boolean>;
}

export interface FigureProps {
  /** The step of the figure's story, counted from zero. */
  readonly state: number;
  /** The beat of the current step's animation. `settled` shows the step's final frame. */
  readonly tick: number;
}

export const scrollyKey: InjectionKey<ScrollyContext> = Symbol("scrolly");

// The sticky layout depends on the active step, which only a script can track,
// and on a viewport tall enough to hold the tallest figure under the nav bar.
// The stylesheet repeats this query.
export const wideQuery = "(min-width: 1200px) and (min-height: 780px) and (scripting: enabled)";

export const settled = Number.POSITIVE_INFINITY;

export const useBeats = (props: FigureProps) => ({
  /** True once the figure has reached `tick` of `state`. */
  at: (state: number, tick = 0): boolean =>
    props.state > state || (props.state === state && props.tick >= tick),
  /** True only while `tick` of `state` plays. */
  during: (state: number, tick: number): boolean => props.state === state && props.tick === tick,
});
