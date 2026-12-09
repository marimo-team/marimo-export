import { openRecording } from "@marimo-team/marimo-export";
import type { State } from "@marimo-team/marimo-export";

import "./style.css";

const app = document.querySelector<HTMLElement>("#app");
if (!app) {
  throw new Error("The application needs a root element.");
}

async function imageData(bytes: Uint8Array, mimetype: string): Promise<string> {
  const file = new FileReader();
  const loaded = new Promise<string>((resolve, reject) => {
    file.onload = () => resolve(String(file.result));
    file.onerror = () => reject(file.error);
  });
  file.readAsDataURL(new Blob([new Uint8Array(bytes)], { type: mimetype }));
  return loaded;
}

async function cellOutput(
  data: unknown,
  state: State,
  signal: AbortSignal,
): Promise<HTMLElement | undefined> {
  if (typeof data !== "object" || data === null || !("media" in data)) {
    return;
  }
  const media = data.media;
  if (typeof media !== "object" || media === null || !("data" in media)) {
    return;
  }
  if (typeof media.data !== "string" || !("mimetype" in media)) {
    return;
  }

  if (media.mimetype === "text/html") {
    const body = document.createElement("template");
    body.innerHTML = media.data;
    await Promise.all(
      Array.from(body.content.querySelectorAll("img[src]"), async (img) => {
        const src = img.getAttribute("src")!.replace(/^(?:\.\/|\/)/, "");
        const fileMeta = state.fileMeta(src);
        if (fileMeta && fileMeta.mimetype.startsWith("image/")) {
          const file = await state.file(src, { signal });
          img.setAttribute("src", await imageData(file.bytes, file.mimetype));
        }
      }),
    );
    const frame = document.createElement("iframe");
    frame.setAttribute("sandbox", "");
    frame.title = "Notebook output";
    frame.srcdoc =
      `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">` +
      body.innerHTML;
    return frame;
  }

  if (media.mimetype === "text/plain" || media.mimetype === "application/json") {
    const text = document.createElement("pre");
    text.textContent = media.data;
    return text;
  }
}

async function start(root: HTMLElement) {
  const directory = new URL("./recording/", document.baseURI);
  const recording = await openRecording(directory);
  const heading = document.createElement("h1");
  heading.textContent = document.title;
  const selector = document.createElement("select");
  selector.setAttribute("aria-label", "State");
  for (const state of recording.states) {
    const option = document.createElement("option");
    option.value = state.names[0]!;
    option.textContent = option.value;
    option.selected = state.names.includes(recording.defaultState);
    selector.add(option);
  }
  const content = document.createElement("section");
  root.replaceChildren(heading, ...(selector.length > 1 ? [selector] : []), content);

  let active: AbortController | undefined;
  async function render(name: string) {
    active?.abort();
    const controller = new AbortController();
    active = controller;
    const { signal } = controller;
    try {
      const state: State = await recording.state(name, { signal });
      const next = document.createDocumentFragment();
      const displays = await Promise.all(
        state
          .snapshot()
          .events.filter((event) => event.kind === "output")
          .map((event) => cellOutput(event.data.output, state, signal)),
      );
      for (const item of displays) {
        if (item) {
          next.append(item);
        }
      }
      for (const alias of state.readNames) {
        const meta = state.readMeta(alias);
        if (!meta) {
          continue;
        }
        const label = document.createElement("h2");
        label.textContent = alias;
        next.append(label);
        if (meta.media.mimetype === "application/json" || meta.media.mimetype.startsWith("text/")) {
          const value = await state.read(alias, { signal });
          const text = document.createElement("pre");
          text.textContent = value.text();
          next.append(text);
        } else {
          const button = document.createElement("button");
          button.textContent = `Download ${meta.media.mimetype}`;
          button.addEventListener("click", async () => {
            try {
              const value = await state.read(alias, { signal });
              signal.throwIfAborted();
              const blob = new Blob([new Uint8Array(value.bytes)], { type: value.mimetype });
              const link = document.createElement("a");
              link.href = URL.createObjectURL(blob);
              link.download = alias;
              link.click();
              setTimeout(() => URL.revokeObjectURL(link.href), 0);
            } catch (error) {
              if (!signal.aborted) {
                button.textContent = String(error);
              }
            }
          });
          next.append(button);
        }
      }
      signal.throwIfAborted();
      if (!next.childNodes.length) {
        next.append("This state has no displayable results.");
      }
      content.replaceChildren(next);
    } catch (error) {
      if (!signal.aborted) {
        content.textContent = String(error);
      }
    }
  }
  selector.addEventListener("change", () => void render(selector.value));
  await render(recording.defaultState);
}

void start(app).catch((error: unknown) => {
  app.textContent = String(error);
});
