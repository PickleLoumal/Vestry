type StorageKind = "localStorage" | "sessionStorage";

/** Match against the original text so Unicode casing cannot shift DOM offsets. */
export function* textMatchOffsets(text: string, term: string) {
  if (!term) return;
  const literal = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  for (const match of text.matchAll(new RegExp(literal, "giu"))) {
    yield { start: match.index, end: match.index + match[0].length };
  }
}

/** Optional preferences must never make a navigation or resize action fail. */
export function readBrowserState(
  key: string,
  kind: StorageKind = "localStorage",
) {
  try {
    return window[kind].getItem(key);
  } catch {
    return null;
  }
}

export function writeBrowserState(
  key: string,
  value: string | null,
  kind: StorageKind = "localStorage",
) {
  try {
    if (value === null) window[kind].removeItem(key);
    else window[kind].setItem(key, value);
  } catch {
    // Private browsing, blocked storage, and exhausted quotas are optional state.
  }
}

export type SearchSelection = {
  applied?: boolean;
  terms: string[];
  url: string;
};

const SEARCH_KEY = "vestry:docs-search-selection";

function parseSelection(
  value: unknown,
  origin: string,
): SearchSelection | null {
  if (!value || typeof value !== "object") return null;
  const candidate = value as Partial<SearchSelection>;
  if (typeof candidate.url !== "string" || !Array.isArray(candidate.terms)) {
    return null;
  }
  let url: URL;
  try {
    url = new URL(candidate.url, origin);
  } catch {
    return null;
  }
  if (
    url.origin !== origin ||
    (url.pathname !== "/docs" && !url.pathname.startsWith("/docs/"))
  ) {
    return null;
  }
  const terms = candidate.terms.filter(
    (term): term is string =>
      typeof term === "string" && term.length >= 2 && term.length <= 128,
  );
  if (terms.length === 0) return null;
  return {
    url: `${url.pathname}${url.search}${url.hash}`,
    terms: [...new Set(terms)].slice(0, 20),
    applied: candidate.applied === true,
  };
}

/** In-memory state also supports same-tab navigation when storage is blocked. */
export function createSearchSelectionStore() {
  let current: SearchSelection | null | undefined;
  return {
    read(origin: string) {
      if (current !== undefined) return current;
      try {
        const stored = readBrowserState(SEARCH_KEY, "sessionStorage");
        current = stored ? parseSelection(JSON.parse(stored), origin) : null;
      } catch {
        current = null;
      }
      if (!current) writeBrowserState(SEARCH_KEY, null, "sessionStorage");
      return current;
    },
    write(value: SearchSelection | null, origin: string) {
      current = parseSelection(value, origin);
      writeBrowserState(
        SEARCH_KEY,
        current ? JSON.stringify(current) : null,
        "sessionStorage",
      );
    },
  };
}
