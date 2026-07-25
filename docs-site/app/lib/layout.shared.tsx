import type { BaseLayoutProps } from "fumadocs-ui/layouts/shared";
import {
  DocsFullSearchTrigger,
  DocsSearchTrigger,
} from "@/components/docs-search-trigger";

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
    links: [
      {
        text: "Docs",
        url: "/docs",
        active: "nested-url",
      },
      {
        text: "Learn",
        url: "/learn",
        active: "nested-url",
      },
    ],
    themeSwitch: {
      enabled: false,
    },
    searchToggle: {
      enabled: true,
    },
    slots: {
      searchTrigger: {
        sm: DocsSearchTrigger,
        full: DocsFullSearchTrigger,
      },
    },
  };
}
