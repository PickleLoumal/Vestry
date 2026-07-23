import type { BaseLayoutProps } from "fumadocs-ui/layouts/shared";

export function baseOptions(): BaseLayoutProps {
  return {
    nav: {
      title: (
        <span className="vestry-docs-brand">
          <img
            className="vestry-nav-logo"
            src="/vestry-logo-rounded.svg"
            alt="Vestry Docs"
          />
        </span>
      ),
      url: "/docs",
      transparentMode: "none",
    },
    links: [],
    themeSwitch: {
      enabled: false,
    },
    searchToggle: {
      enabled: false,
    },
  };
}
