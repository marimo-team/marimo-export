import { expect, test } from "vite-plus/test";
import { isTextMediaType, negotiate } from "@marimo-team/marimo-export";
import suite from "../../../protocols/recording/cases.json" with { type: "json" };

test.each(suite.negotiate)("negotiate: $name", ({ accept, offers, chosen }) => {
  expect(negotiate(accept, offers)).toBe(chosen ?? undefined);
});

test.each(suite.text)("isTextMediaType($media_type)", ({ media_type, text }) => {
  expect(isTextMediaType(media_type)).toBe(text);
});
