"use client";

import { Menu01Icon } from "@hugeicons/core-free-icons";
import { HugeiconsIcon } from "@hugeicons/react";
import { useDocsLayout } from "fumadocs-ui/layouts/docs";
import type { ComponentProps } from "react";

export function DocsMobileHeader({
  className,
  ...props
}: ComponentProps<"header">) {
  const {
    slots,
    props: { nav },
  } = useDocsLayout();

  return (
    <header
      id="nd-subnav"
      {...props}
      className={["vestry-mobile-header", className].filter(Boolean).join(" ")}
    >
      {slots.navTitle && <slots.navTitle className="vestry-mobile-brand" />}
      <div className="vestry-mobile-header-spacer">{nav?.children}</div>
      {slots.searchTrigger && (
        <slots.searchTrigger.sm hideIfDisabled className="p-2" />
      )}
      {slots.sidebar && (
        <slots.sidebar.trigger
          className="vestry-mobile-menu-trigger"
          aria-label="Open documentation navigation"
        >
          <HugeiconsIcon
            icon={Menu01Icon}
            size={18}
            strokeWidth={1.7}
            aria-hidden
          />
        </slots.sidebar.trigger>
      )}
    </header>
  );
}
