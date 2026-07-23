import defaultMdxComponents from "fumadocs-ui/mdx";
import type { MDXComponents } from "mdx/types";
import type { ComponentProps, ReactNode } from "react";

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

export function getMDXComponents(components?: MDXComponents) {
  return {
    ...defaultMdxComponents,
    h2: (props: ComponentProps<"h2">) => <h2 {...props} />,
    h3: (props: ComponentProps<"h3">) => <h3 {...props} />,
    h4: (props: ComponentProps<"h4">) => <h4 {...props} />,
    pre: PlainCodeBlock,
    blockquote: PlainBlockquote,
    Callout: PlainCallout,
    Steps: PlainGroup,
    Step: PlainGroup,
    ...components,
  } satisfies MDXComponents;
}

export const useMDXComponents = getMDXComponents;

declare global {
  type MDXProvidedComponents = ReturnType<typeof getMDXComponents>;
}
