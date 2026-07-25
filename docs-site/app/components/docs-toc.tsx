"use client";

import { TOCItem } from "fumadocs-core/toc";
import { useItems } from "fumadocs-ui/components/toc";
import type {
  TOCPopoverProps,
  TOCProps,
} from "fumadocs-ui/layouts/docs/page/slots/toc";
import { useRef } from "react";

function DocsTocLinks({ onNavigate }: { onNavigate?: () => void }) {
  const items = useItems();

  return (
    <nav className="vestry-toc-links" aria-label="On this page">
      {items.map((item) => (
        <TOCItem
          key={item.original.url}
          href={item.original.url}
          className="vestry-toc-link"
          data-depth={item.original.depth}
          onClick={onNavigate}
        >
          {item.original.title}
        </TOCItem>
      ))}
    </nav>
  );
}

export function DocsToc({ container, header, footer }: TOCProps) {
  const items = useItems();
  if (items.length === 0 && !header && !footer) {
    return <div id="nd-toc-placeholder" />;
  }

  return (
    <aside
      id="nd-toc"
      className={["vestry-toc", container?.className].filter(Boolean).join(" ")}
    >
      {header}
      <div className="vestry-toc-title">On this page</div>
      <DocsTocLinks />
      {footer}
    </aside>
  );
}

export function DocsTocPopover({ container, header, footer }: TOCPopoverProps) {
  const items = useItems();
  const detailsRef = useRef<HTMLDetailsElement>(null);
  if (items.length === 0 && !header && !footer) return null;

  return (
    <details
      ref={detailsRef}
      className={["vestry-toc-popover", container?.className]
        .filter(Boolean)
        .join(" ")}
    >
      <summary>On this page</summary>
      <div className="vestry-toc-popover-content">
        {header}
        <DocsTocLinks
          onNavigate={() => {
            if (detailsRef.current) detailsRef.current.open = false;
          }}
        />
        {footer}
      </div>
    </details>
  );
}
