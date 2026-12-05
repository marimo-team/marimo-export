const marimoText = new Set([
  "application/vnd.marimo+error",
  "application/vnd.marimo+mimebundle",
  "application/vnd.marimo+traceback",
]);

/**
 * Whether media of this type is UTF-8 text: `text/*`, JSON and XML types with
 * their `+json` and `+xml` suffixes, `application/javascript`, and marimo's
 * error, mimebundle, and traceback types.
 */
export function isTextMediaType(mediaType: string): boolean {
  const type = mediaType.toLowerCase();
  const slash = type.indexOf("/");
  const kind = slash === -1 ? type : type.slice(0, slash);
  const subtype = slash === -1 ? "" : type.slice(slash + 1);
  return (
    kind === "text" ||
    subtype.endsWith("+xml") ||
    subtype.endsWith("+json") ||
    subtype === "json" ||
    subtype === "javascript" ||
    subtype === "xml" ||
    marimoText.has(type)
  );
}

/**
 * The index of the offer that answers `accept`, or `undefined`.
 *
 * Each offer is the accept entry that produced an answer: a concrete media
 * type for data, or the wildcard entry for the display form. `accept` lists
 * entries in preference order, and an empty list asks for the display form.
 * The first entry that equals an offer chooses the first such offer, so a
 * concrete type never selects a display answer. Entries compare
 * case-insensitively. Type ranges such as `image/*` and parameters match
 * nothing.
 */
export function negotiate(
  accept: ReadonlyArray<string>,
  offers: ReadonlyArray<string>,
): number | undefined {
  const available = offers.map((offer) => offer.toLowerCase());
  for (const entry of accept.length ? accept : ["*/*"]) {
    const index = available.indexOf(entry.toLowerCase());
    if (index !== -1) {
      return index;
    }
  }
  return undefined;
}
