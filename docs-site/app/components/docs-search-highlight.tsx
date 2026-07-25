"use client";

import type {
  SearchDialogProps,
  SearchItemType,
} from "fumadocs-ui/components/dialog/search";
import DefaultSearchDialog, {
  type DefaultSearchDialogProps,
} from "fumadocs-ui/components/dialog/search-default";
import { type ComponentType, useEffect } from "react";
import { useLocation } from "react-router";

const HIGHLIGHT_NAME = "vestry-search-hit";
const STORAGE_KEY = "vestry:docs-search-selection";
const SELECT_EVENT = "vestry:docs-search-select";

type StoredSearchSelection = {
  applied?: boolean;
  terms: string[];
  url: string;
};

function extractHighlightedTerms(content: string) {
  const template = document.createElement("template");
  template.innerHTML = content;

  return Array.from(template.content.querySelectorAll("mark"))
    .map((mark) => mark.textContent?.trim() ?? "")
    .filter((term, index, terms) => {
      if (term.length < 2) return false;
      return (
        terms.findIndex(
          (candidate) =>
            candidate.toLocaleLowerCase() === term.toLocaleLowerCase(),
        ) === index
      );
    });
}

function rememberSearchSelection(item: SearchItemType) {
  if (
    item.type === "action" ||
    item.external ||
    typeof item.content !== "string"
  ) {
    return;
  }

  const terms = extractHighlightedTerms(item.content);
  if (terms.length === 0) return;

  const selection: StoredSearchSelection = {
    terms,
    url: item.url,
  };

  sessionStorage.setItem(STORAGE_KEY, JSON.stringify(selection));
  window.dispatchEvent(new CustomEvent(SELECT_EVENT));
}

const SearchDialogWithSelection = DefaultSearchDialog as ComponentType<
  DefaultSearchDialogProps & Pick<SearchDialogProps, "onSelect">
>;

export function DocsSearchDialog(props: DefaultSearchDialogProps) {
  return (
    <SearchDialogWithSelection {...props} onSelect={rememberSearchSelection} />
  );
}

function readSelection() {
  const stored = sessionStorage.getItem(STORAGE_KEY);
  if (!stored) return null;

  try {
    return JSON.parse(stored) as StoredSearchSelection;
  } catch {
    sessionStorage.removeItem(STORAGE_KEY);
    return null;
  }
}

function addMatches(
  ranges: Range[],
  root: Element,
  term: string,
  matchLimit: number,
) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const normalizedTerm = term.toLocaleLowerCase();

  while (walker.nextNode() && ranges.length < matchLimit) {
    const node = walker.currentNode;
    const parent = node.parentElement;
    const text = node.textContent;

    if (
      !parent ||
      !text ||
      parent.closest("script, style, [aria-hidden='true']")
    ) {
      continue;
    }

    const normalizedText = text.toLocaleLowerCase();
    let fromIndex = 0;

    while (ranges.length < matchLimit) {
      const matchIndex = normalizedText.indexOf(normalizedTerm, fromIndex);
      if (matchIndex === -1) break;

      const range = new Range();
      range.setStart(node, matchIndex);
      range.setEnd(node, matchIndex + term.length);
      ranges.push(range);
      fromIndex = matchIndex + term.length;
    }
  }
}

function applyStoredHighlight() {
  if (!("highlights" in CSS) || typeof Highlight === "undefined") return;

  CSS.highlights.delete(HIGHLIGHT_NAME);

  const selection = readSelection();
  if (!selection) return;

  const selectedUrl = new URL(selection.url, window.location.origin);
  const isTarget =
    selectedUrl.pathname === window.location.pathname &&
    (!selectedUrl.hash || selectedUrl.hash === window.location.hash);

  if (!isTarget) {
    if (selection.applied) sessionStorage.removeItem(STORAGE_KEY);
    return;
  }

  const roots = Array.from(
    document.querySelectorAll("#nd-page > h1, #nd-page .vestry-docs-body"),
  );
  const ranges: Range[] = [];

  for (const term of selection.terms) {
    for (const root of roots) {
      addMatches(ranges, root, term, 100);
      if (ranges.length >= 100) break;
    }
  }

  if (ranges.length > 0) {
    CSS.highlights.set(HIGHLIGHT_NAME, new Highlight(...ranges));
    sessionStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ ...selection, applied: true }),
    );
  }
}

export function DocsSearchHighlight() {
  const location = useLocation();
  const locationKey = `${location.pathname}${location.hash}`;

  useEffect(() => {
    if (!locationKey) return;

    const apply = () => requestAnimationFrame(applyStoredHighlight);
    apply();
    window.addEventListener(SELECT_EVENT, apply);

    return () => {
      window.removeEventListener(SELECT_EVENT, apply);
      if ("highlights" in CSS) CSS.highlights.delete(HIGHLIGHT_NAME);
    };
  }, [locationKey]);

  return null;
}
