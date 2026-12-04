import { onBeforeUnmount, onMounted, shallowRef, watch } from "vue";

/** An entity, a state, or one entity in one state. */
export interface LinkTarget {
  readonly e: string | undefined;
  readonly s: string | undefined;
}

/** The target a reader pinned. It stays highlighted while nothing is hovered or focused. */
export const pinned = shallowRef<LinkTarget>();

/** A mark that pins its target when activated: a native button or an element in the button role. */
const pinnable = ':is(button, [role="button"]):is([data-e], [data-s])';

let hovered: LinkTarget | undefined;
let focused: LinkTarget | undefined;
/** The input that acted last. Its target wins while a pointer and the keyboard both rest on a mark. */
let latest: "hover" | "focus" = "hover";
let pointerX: number | undefined;
let pointerY: number | undefined;
let users = 0;
let stopWatching: (() => void) | undefined;

const targetOf = (
  node: EventTarget | null,
  selector = "[data-e], [data-s]",
): LinkTarget | undefined => {
  if (!(node instanceof Element)) {
    return undefined;
  }
  const mark = node.closest<HTMLElement>(selector);
  return mark === null ? undefined : { e: mark.dataset.e, s: mark.dataset.s };
};

const setAttribute = (name: string, value: string | undefined): void => {
  if (value === undefined) {
    document.documentElement.removeAttribute(name);
  } else {
    document.documentElement.setAttribute(name, value);
  }
};

// The stylesheet matches marks against these two attributes, so a mark that
// renders while a target is active is highlighted without being registered.
const apply = (): void => {
  const pointed = latest === "focus" ? (focused ?? hovered) : (hovered ?? focused);
  const active = pointed ?? pinned.value;
  setAttribute("data-hw-e", active?.e);
  setAttribute("data-hw-s", active?.s);
};

const onPointerOver = (event: PointerEvent): void => {
  // A finger that scrolls the page passes over marks without pointing at them.
  if (event.pointerType === "touch") {
    return;
  }
  hovered = targetOf(event.target);
  // The browser also reports a mark that scrolls under a resting pointer. Only
  // a pointer that moved takes precedence over keyboard focus.
  if (event.screenX !== pointerX || event.screenY !== pointerY) {
    pointerX = event.screenX;
    pointerY = event.screenY;
    latest = "hover";
  }
  apply();
};

const onPointerLeave = (): void => {
  hovered = undefined;
  apply();
};

const onFocusIn = (event: FocusEvent): void => {
  // A click also focuses a button. Focus points at a mark only when the
  // keyboard moved it there.
  const byKeyboard = event.target instanceof Element && event.target.matches(":focus-visible");
  focused = byKeyboard ? targetOf(event.target) : undefined;
  if (focused !== undefined) {
    latest = "focus";
  }
  apply();
};

const onFocusOut = (): void => {
  focused = undefined;
  apply();
};

export const sameTarget = (a: LinkTarget | undefined, b: LinkTarget): boolean =>
  a !== undefined && a.e === b.e && a.s === b.s;

const onClick = (event: MouseEvent): void => {
  const target = targetOf(event.target, pinnable);
  // Dragging across a record to select its text also ends in a click.
  if (target === undefined || window.getSelection()?.isCollapsed === false) {
    return;
  }
  pinned.value = sameTarget(pinned.value, target) ? undefined : target;
};

// A native button turns Enter and Space into a click. An element in the button
// role needs the same.
const onKeyDown = (event: KeyboardEvent): void => {
  if (
    (event.key === "Enter" || event.key === " ") &&
    event.target instanceof HTMLElement &&
    event.target.matches(`[role="button"]${pinnable}`)
  ) {
    event.preventDefault();
    event.target.click();
  }
};

/**
 * The attributes that turn a block mark, such as a record or a file row, into
 * a toggle button for `target`. Its text content is its accessible name.
 */
export const pinButton = (target: LinkTarget) => ({
  "aria-pressed": sameTarget(pinned.value, target),
  role: "button",
  tabindex: 0,
});

/** Starts entity linking for the page. Call the returned function to stop it. */
const installLinking = (): (() => void) => {
  users += 1;
  if (users === 1) {
    document.addEventListener("pointerover", onPointerOver);
    document.documentElement.addEventListener("pointerleave", onPointerLeave);
    document.addEventListener("focusin", onFocusIn);
    document.addEventListener("focusout", onFocusOut);
    document.addEventListener("click", onClick);
    document.addEventListener("keydown", onKeyDown);
    stopWatching = watch(pinned, apply);
  }
  return () => {
    users -= 1;
    if (users > 0) {
      return;
    }
    document.removeEventListener("pointerover", onPointerOver);
    document.documentElement.removeEventListener("pointerleave", onPointerLeave);
    document.removeEventListener("focusin", onFocusIn);
    document.removeEventListener("focusout", onFocusOut);
    document.removeEventListener("click", onClick);
    document.removeEventListener("keydown", onKeyDown);
    stopWatching?.();
    hovered = undefined;
    focused = undefined;
    pinned.value = undefined;
    apply();
  };
};

/** Keeps entity linking installed while the calling component is mounted. */
export const useLinking = (): void => {
  let stop: (() => void) | undefined;
  onMounted(() => {
    stop = installLinking();
  });
  onBeforeUnmount(() => stop?.());
};
