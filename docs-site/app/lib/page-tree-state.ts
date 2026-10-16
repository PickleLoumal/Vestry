import type * as PageTree from "fumadocs-core/page-tree";

export function isActivePath(pathname: string, url: string) {
  const normalize = (value: string) =>
    value.length > 1 ? value.replace(/\/+$/, "") : value;
  return normalize(pathname) === normalize(url);
}

/** Explicitly listed index pages can be children instead of a folder index. */
export function isActiveFolder(
  folder: PageTree.Folder,
  pathname: string,
): boolean {
  return (
    (folder.index !== undefined && isActivePath(pathname, folder.index.url)) ||
    folder.children.some((child) =>
      child.type === "folder"
        ? isActiveFolder(child, pathname)
        : child.type === "page" && isActivePath(pathname, child.url),
    )
  );
}
