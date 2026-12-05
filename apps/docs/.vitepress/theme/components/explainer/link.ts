import { onBeforeUnmount, onMounted, shallowRef, watch } from "vue";

/** The entity a reader pinned. It stays highlighted while nothing is hovered or focused. */
export const pinned = shallowRef<string>();

let hovered: string | undefined;
let focused: string | undefined;
/** The input that acted last. Its entity wins while a pointer and the keyboard both rest on a mark. */
let latest: "hover" | "focus" = "hover";
let pointerX: number | undefined;
let pointerY: number | undefined;
let users = 0;
let stopWatching: (() => void) | undefined;

const entityOf = (node: EventTarget | null, selector = "[data-e]"): string | undefined =>
  node instanceof Element ? node.closest<HTMLElement>(selector)?.dataset.e : undefined;

// The stylesheet matches marks against this attribute, so a mark that renders
// while an entity is active is highlighted without being registered.
const apply = (): void => {
  const pointed = latest === "focus" ? (focused ?? hovered) : (hovered ?? focused);
  const active = pointed ?? pinned.value;
  if (active === undefined) {
    document.documentElement.removeAttribute("data-hw-e");
  } else {
    document.documentElement.setAttribute("data-hw-e", active);
  }
};

const onPointerOver = (event: PointerEvent): void => {
  // A finger that scrolls the page passes over marks without pointing at them.
  if (event.pointerType === "touch") {
    return;
  }
  hovered = entityOf(event.target);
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
  focused = byKeyboard ? entityOf(event.target) : undefined;
  if (focused !== undefined) {
    latest = "focus";
  }
  apply();
};

const onFocusOut = (): void => {
  focused = undefined;
  apply();
};

const onClick = (event: MouseEvent): void => {
  const entity = entityOf(event.target, "button[data-e]");
  if (entity !== undefined) {
    pinned.value = pinned.value === entity ? undefined : entity;
  }
};

/** Starts entity linking for the page. Call the returned function to stop it. */
const installLinking = (): (() => void) => {
  users += 1;
  if (users === 1) {
    document.addEventListener("pointerover", onPointerOver);
    document.documentElement.addEventListener("pointerleave", onPointerLeave);
    document.addEventListener("focusin", onFocusIn);
    document.addEventListener("focusout", onFocusOut);
    document.addEventListener("click", onClick);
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
