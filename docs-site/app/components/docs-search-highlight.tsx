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
import {
  createSearchSelectionStore,
  textMatchOffsets,
} from "@/lib/browser-state";

const HIGHLIGHT_NAME = "vestry-search-hit";
const SELECT_EVENT = "vestry:docs-search-select";
const selections = createSearchSelectionStore();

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

  const selection = {
    terms,
    url: item.url,
  };

  selections.write(selection, window.location.origin);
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

function addMatches(
  ranges: Range[],
  root: Element,
  term: string,
  matchLimit: number,
) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);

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

    for (const match of textMatchOffsets(text, term)) {
      if (ranges.length >= matchLimit) break;
      const range = new Range();
      range.setStart(node, match.start);
      range.setEnd(node, match.end);
      ranges.push(range);
    }
  }
}

function applyStoredHighlight() {
  if (
    typeof CSS === "undefined" ||
    !("highlights" in CSS) ||
    typeof Highlight === "undefined"
  )
    return;

  CSS.highlights.delete(HIGHLIGHT_NAME);

  const selection = selections.read(window.location.origin);
  if (!selection) return;

  const selectedUrl = new URL(selection.url, window.location.origin);
  const isTarget =
    selectedUrl.pathname === window.location.pathname &&
    (!selectedUrl.hash || selectedUrl.hash === window.location.hash);

  if (!isTarget) {
    if (selection.applied) selections.write(null, window.location.origin);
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
    selections.write({ ...selection, applied: true }, window.location.origin);
  }
}

export function DocsSearchHighlight() {
  const location = useLocation();
  const locationKey = `${location.pathname}${location.hash}`;

  useEffect(() => {
    if (!locationKey) return;

    let frame = 0;
    const apply = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(applyStoredHighlight);
    };
    apply();
    window.addEventListener(SELECT_EVENT, apply);

    return () => {
      window.removeEventListener(SELECT_EVENT, apply);
      cancelAnimationFrame(frame);
      if (typeof CSS !== "undefined" && "highlights" in CSS)
        CSS.highlights.delete(HIGHLIGHT_NAME);
      const selection = selections.read(window.location.origin);
      if (selection?.applied) {
        const target = new URL(selection.url, window.location.origin);
        if (
          target.pathname !== window.location.pathname ||
          (target.hash && target.hash !== window.location.hash)
        ) {
          selections.write(null, window.location.origin);
        }
      }
    };
  }, [locationKey]);

  return null;
}
