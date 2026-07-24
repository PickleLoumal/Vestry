"use client";

import { usePathname } from "fumadocs-core/framework";
import Link from "fumadocs-core/link";
import type * as PageTree from "fumadocs-core/page-tree";
import {
  SidebarFolder,
  SidebarFolderContent,
  SidebarFolderLink,
  SidebarFolderTrigger,
} from "fumadocs-ui/components/sidebar/base";
import type { ReactNode } from "react";

function isActivePath(pathname: string, url: string) {
  const normalize = (value: string) =>
    value.length > 1 ? value.replace(/\/+$/, "") : value;

  return normalize(pathname) === normalize(url);
}

function getVisibleName(name: ReactNode) {
  return typeof name === "string" && name.trim() === "Ask Vestry"
    ? "Vestry Intelligence"
    : name;
}

function DocsSidebarLink({
  item,
  children,
}: {
  item: PageTree.Item;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const active = isActivePath(pathname, item.url);

  return (
    <Link
      href={item.url}
      external={item.external}
      data-active={active}
      className="vestry-sidebar-page"
    >
      <span>{children}</span>
    </Link>
  );
}

function DocsSidebarItem({ item }: { item: PageTree.Item }) {
  const label = item.url === "/docs" ? "Overview" : getVisibleName(item.name);
  return (
    <DocsSidebarLink item={item}>
      {item.icon}
      {label}
    </DocsSidebarLink>
  );
}

function DocsSidebarFolder({
  item,
  children,
}: {
  item: PageTree.Folder;
  children: ReactNode;
}) {
  const pathname = usePathname();
  const folderActive =
    item.index !== undefined &&
    (isActivePath(pathname, item.index.url) ||
      pathname.startsWith(`${item.index.url.replace(/\/+$/, "")}/`));

  if (item.collapsible === true) {
    return (
      <SidebarFolder
        active={folderActive}
        collapsible
        defaultOpen={item.defaultOpen}
        className="vestry-sidebar-subtree"
      >
        {item.index ? (
          <SidebarFolderLink
            href={item.index.url}
            external={item.index.external}
            active={isActivePath(pathname, item.index.url)}
            className="vestry-sidebar-subtree-trigger"
          >
            {item.icon}
            <span>{getVisibleName(item.name)}</span>
          </SidebarFolderLink>
        ) : (
          <SidebarFolderTrigger className="vestry-sidebar-subtree-trigger">
            {item.icon}
            <span>{getVisibleName(item.name)}</span>
          </SidebarFolderTrigger>
        )}
        <SidebarFolderContent className="vestry-sidebar-subtree-content">
          {children}
        </SidebarFolderContent>
      </SidebarFolder>
    );
  }

  return (
    <section className="vestry-sidebar-section">
      <div className="vestry-sidebar-section-title">
        {getVisibleName(item.name)}
      </div>
      <div className="vestry-sidebar-section-pages">
        {item.index && (
          <DocsSidebarLink item={item.index}>Overview</DocsSidebarLink>
        )}
        {children}
      </div>
    </section>
  );
}

function DocsSidebarSeparator({ item }: { item: PageTree.Separator }) {
  if (!item.name) return null;
  return <div className="vestry-sidebar-section-title">{item.name}</div>;
}

export const docsSidebarComponents = {
  Folder: DocsSidebarFolder,
  Item: DocsSidebarItem,
  Separator: DocsSidebarSeparator,
};
