"use client";

import { Search01Icon } from "@hugeicons/core-free-icons";
import { HugeiconsIcon } from "@hugeicons/react";
import { useSearchContext } from "fumadocs-ui/contexts/search";
import type {
  FullSearchTriggerProps,
  SearchTriggerProps,
} from "fumadocs-ui/layouts/shared/slots/search-trigger";

export function DocsSearchTrigger({
  hideIfDisabled,
  className,
  onClick,
  color: _color,
  size: _size,
  ...props
}: SearchTriggerProps) {
  const { enabled, setOpenSearch } = useSearchContext();
  if (hideIfDisabled && !enabled) return null;

  return (
    <button
      {...props}
      type="button"
      className={["vestry-search-trigger", className].filter(Boolean).join(" ")}
      aria-label="Open search"
      onClick={(event) => {
        onClick?.(event);
        if (!event.defaultPrevented) setOpenSearch(true);
      }}
    >
      <HugeiconsIcon
        icon={Search01Icon}
        size={16}
        strokeWidth={1.7}
        aria-hidden
      />
    </button>
  );
}

export function DocsFullSearchTrigger({
  hideIfDisabled,
  className,
  onClick,
  ...props
}: FullSearchTriggerProps) {
  const { enabled, setOpenSearch } = useSearchContext();
  if (hideIfDisabled && !enabled) return null;

  return (
    <button
      {...props}
      type="button"
      className={["vestry-search-full", className].filter(Boolean).join(" ")}
      aria-label="Open search"
      onClick={(event) => {
        onClick?.(event);
        if (!event.defaultPrevented) setOpenSearch(true);
      }}
    >
      <HugeiconsIcon
        icon={Search01Icon}
        size={15}
        strokeWidth={1.7}
        aria-hidden
      />
    </button>
  );
}
