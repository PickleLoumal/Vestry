"use client";

import { Link01Icon, Tick02Icon } from "@hugeicons/core-free-icons";
import { HugeiconsIcon } from "@hugeicons/react";
import defaultMdxComponents from "fumadocs-ui/mdx";
import type { MDXComponents } from "mdx/types";
import {
  type ComponentProps,
  type ReactNode,
  useEffect,
  useRef,
  useState,
} from "react";

type HeadingElement = "h2" | "h3" | "h4";

function DocsHeading({
  as: Element,
  children,
  className,
  id,
  ...props
}: ComponentProps<HeadingElement> & { as: HeadingElement }) {
  const [copied, setCopied] = useState(false);
  const resetTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (resetTimer.current) clearTimeout(resetTimer.current);
    },
    [],
  );

  async function copyAnchor() {
    if (!id) return;

    const url = new URL(window.location.href);
    url.hash = id;

    try {
      await navigator.clipboard.writeText(url.href);
      setCopied(true);
      if (resetTimer.current) clearTimeout(resetTimer.current);
      resetTimer.current = setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  if (!id) {
    return (
      <Element className={className} {...props}>
        {children}
      </Element>
    );
  }

  return (
    <Element
      id={id}
      className={["vestry-docs-heading", className].filter(Boolean).join(" ")}
      {...props}
    >
      <a className="vestry-docs-heading-link" href={`#${id}`}>
        {children}
      </a>
      <button
        type="button"
        className="vestry-docs-heading-copy"
        aria-label={copied ? "Section link copied" : "Copy section link"}
        onClick={copyAnchor}
      >
        <span
          className="vestry-copy-icon vestry-docs-heading-copy-icon"
          data-copied={copied ? "true" : "false"}
          aria-hidden
        >
          <span className="vestry-copy-icon-state vestry-copy-icon-idle">
            <HugeiconsIcon icon={Link01Icon} size={15} strokeWidth={1.8} />
          </span>
          <span className="vestry-copy-icon-state vestry-copy-icon-success">
            <HugeiconsIcon icon={Tick02Icon} size={15} strokeWidth={1.9} />
          </span>
        </span>
        <span className="sr-only" aria-live="polite">
          {copied ? "Section link copied" : ""}
        </span>
      </button>
    </Element>
  );
}

function PlainGroup({ children }: { children?: ReactNode }) {
  return <>{children}</>;
}

function PlainCallout({
  title,
  children,
}: {
  title?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="vestry-plain-note">
      {title && (
        <p>
          <strong>{title}</strong>
        </p>
      )}
      {children}
    </div>
  );
}

function PlainBlockquote({
  className,
  ...props
}: ComponentProps<"blockquote">) {
  return (
    <blockquote
      {...props}
      className={["vestry-plain-quote", className].filter(Boolean).join(" ")}
    />
  );
}

function PlainCodeBlock({ className, ...props }: ComponentProps<"pre">) {
  return (
    <pre
      {...props}
      className={["vestry-code-block", className].filter(Boolean).join(" ")}
    />
  );
}

function WelcomeGrid({ children }: { children?: ReactNode }) {
  return <div className="vestry-welcome-grid">{children}</div>;
}

function BetaInviteLink() {
  return (
    <a className="vestry-beta-invite-link" href="/beta">
      <span>Beta access information</span>
      <span aria-hidden>↗</span>
    </a>
  );
}

function WelcomeCard({
  eyebrow,
  title,
  href,
  children,
}: {
  eyebrow: string;
  title: string;
  href: string;
  children?: ReactNode;
}) {
  return (
    <a className="vestry-welcome-card" href={href}>
      <span className="vestry-welcome-card-eyebrow">{eyebrow}</span>
      <span className="vestry-welcome-card-title">
        {title}
        <span aria-hidden>↗</span>
      </span>
      <span className="vestry-welcome-card-body">{children}</span>
    </a>
  );
}

export function getMDXComponents(components?: MDXComponents) {
  return {
    ...defaultMdxComponents,
    h2: (props: ComponentProps<"h2">) => <DocsHeading as="h2" {...props} />,
    h3: (props: ComponentProps<"h3">) => <DocsHeading as="h3" {...props} />,
    h4: (props: ComponentProps<"h4">) => <DocsHeading as="h4" {...props} />,
    pre: PlainCodeBlock,
    blockquote: PlainBlockquote,
    Callout: PlainCallout,
    Steps: PlainGroup,
    Step: PlainGroup,
    BetaInviteLink,
    WelcomeGrid,
    WelcomeCard,
    ...components,
  } satisfies MDXComponents;
}

export const useMDXComponents = getMDXComponents;

declare global {
  type MDXProvidedComponents = ReturnType<typeof getMDXComponents>;
}
