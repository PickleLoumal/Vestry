"use client";

import { TOCItem } from "fumadocs-core/toc";
import {
  TOCProvider,
  type TOCProviderProps,
  useItems,
} from "fumadocs-ui/components/toc";
import type {
  TOCPopoverProps,
  TOCProps,
} from "fumadocs-ui/layouts/docs/page/slots/toc";
import { useEffect, useRef, useState } from "react";

function hasMountedHeadings(toc: TOCProviderProps["toc"]) {
  return toc.every((item) => {
    const id = decodeURIComponent(item.url.slice(1));
    return document.getElementById(id) !== null;
  });
}

/**
 * Fumadocs only looks up heading elements when its TOC data changes. During a
 * direct page load, that effect can run before the streamed MDX headings have
 * mounted, leaving the IntersectionObserver with no elements until another
 * document is opened. Refresh the TOC identity once the headings exist so the
 * observer binds on both direct loads and client-side navigation.
 */
export function DocsTocProvider({ toc, ...props }: TOCProviderProps) {
  const [observedToc, setObservedToc] = useState(() => ({
    source: toc,
    value: toc,
  }));
  const mountedToc = observedToc.source === toc ? observedToc.value : toc;

  useEffect(() => {
    if (toc.length === 0) return;

    let animationFrame = 0;
    let hasScheduledRefresh = false;

    const refreshObserver = () => {
      if (hasScheduledRefresh) return;
      hasScheduledRefresh = true;
      animationFrame = window.requestAnimationFrame(() => {
        setObservedToc({ source: toc, value: [...toc] });
      });
    };

    const mutationObserver = new MutationObserver(() => {
      if (hasMountedHeadings(toc)) {
        mutationObserver.disconnect();
        refreshObserver();
      }
    });

    if (hasMountedHeadings(toc)) {
      refreshObserver();
    } else {
      mutationObserver.observe(document.body, {
        childList: true,
        subtree: true,
      });
    }

    return () => {
      mutationObserver.disconnect();
      window.cancelAnimationFrame(animationFrame);
    };
  }, [toc]);

  return <TOCProvider toc={mountedToc} {...props} />;
}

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
