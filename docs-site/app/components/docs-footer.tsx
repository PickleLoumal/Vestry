import type { ComponentProps } from "react";

type DocsFooterProps = ComponentProps<"footer"> & {
  lastModified?: string | null;
};

const lastUpdatedFormatter = new Intl.DateTimeFormat("en-US", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "Asia/Hong_Kong",
});

export function DocsFooter({
  lastModified,
  className,
  ...props
}: DocsFooterProps) {
  if (!lastModified) return null;
  const date = new Date(lastModified);
  if (Number.isNaN(date.getTime())) return null;

  return (
    <footer
      {...props}
      className={["vestry-docs-footer", className].filter(Boolean).join(" ")}
    >
      Last updated:{" "}
      <time dateTime={date.toISOString()}>
        {lastUpdatedFormatter.format(date)}
      </time>
    </footer>
  );
}
