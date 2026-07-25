export const appName = "Vestry Docs";
export const docsRoute = "/docs";
export const docsImageRoute = "/og/docs";
export const docsContentRoute = "/llms.mdx/docs";

export const gitConfig = {
  user: "Vestry",
  repo: "vestry",
  branch: "main",
};

export function getPageImagePath(slugs: string[], locale?: string) {
  return `/${[locale, ...docsImageRoute.split("/"), ...slugs, "image.webp"].filter(Boolean).join("/")}`;
}
