import browserCollections from "collections/browser";
import { useFumadocsLoader } from "fumadocs-core/source/client";
import { DocsLayout } from "fumadocs-ui/layouts/docs";
import {
  DocsBody,
  DocsDescription,
  DocsPage,
  DocsTitle,
} from "fumadocs-ui/layouts/docs/page";
import { TOCProvider } from "fumadocs-ui/layouts/docs/page/slots/toc";
import { DocsFooter } from "@/components/docs-footer";
import { DocsMobileHeader } from "@/components/docs-mobile-header";
import { DocsPageActions } from "@/components/docs-page-actions";
import { docsSidebarComponents } from "@/components/docs-sidebar-tree";
import { DocsToc, DocsTocPopover } from "@/components/docs-toc";
import { getMDXComponents } from "@/components/mdx";
import { baseOptions } from "@/lib/layout.shared";
import { getPageImagePath } from "@/lib/shared";
import { getPageMarkdownUrl, source } from "@/lib/source";
import type { Route } from "./+types/docs";

export async function loader({ params }: Route.LoaderArgs) {
  const slugs = params["*"].split("/").filter((v) => v.length > 0);
  const page = source.getPage(slugs);
  if (!page) throw new Response("Not found", { status: 404 });

  return {
    path: page.path,
    markdownUrl: getPageMarkdownUrl(page).url,
    pageTree: await source.serializePageTree(source.getPageTree()),
    imagePath: getPageImagePath(page.slugs, page.locale),
    heroImage:
      page.slugs.join("/") === "vestry-intelligence/evidence"
        ? {
            alt: "Vestry Evidence view showing cited values, supporting evidence, and calculation inputs",
            src: "/images/evidence-overview.png",
          }
        : null,
    lastModified: page.data.lastModified?.toISOString() ?? null,
  };
}

const clientLoader = browserCollections.docs.createClientLoader({
  component(
    { toc, frontmatter, default: Mdx },
    // you can define props for the `<Content />` component
    {
      imagePath,
      heroImage,
      lastModified,
      markdownUrl,
    }: {
      heroImage: { alt: string; src: string } | null;
      markdownUrl: string;
      path: string;
      imagePath: string;
      lastModified: string | null;
    },
  ) {
    return (
      <DocsPage
        toc={toc}
        className="vestry-docs-page"
        breadcrumb={{ enabled: false }}
        footer={{ enabled: false }}
        slots={{
          toc: {
            provider: TOCProvider,
            main: DocsToc,
            popover: DocsTocPopover,
          },
        }}
      >
        <title>{frontmatter.title} — Vestry Docs</title>
        <meta name="description" content={frontmatter.description} />
        <meta property="og:image" content={imagePath} />
        <DocsTitle className="vestry-docs-title">{frontmatter.title}</DocsTitle>
        <DocsPageActions markdownUrl={markdownUrl} />
        {heroImage ? (
          <figure className="vestry-page-hero">
            <img src={heroImage.src} alt={heroImage.alt} />
          </figure>
        ) : null}
        <DocsBody className="vestry-docs-body">
          <DocsDescription className="vestry-docs-description">
            {frontmatter.description}
          </DocsDescription>
          <Mdx components={getMDXComponents()} />
        </DocsBody>
        <DocsFooter lastModified={lastModified} />
      </DocsPage>
    );
  },
});

export default function Page({ loaderData }: Route.ComponentProps) {
  const { path, pageTree, imagePath, heroImage, markdownUrl, lastModified } =
    useFumadocsLoader(loaderData);
  const layoutOptions = baseOptions();

  return (
    <DocsLayout
      {...layoutOptions}
      tree={pageTree}
      sidebar={{
        collapsible: false,
        components: docsSidebarComponents,
      }}
      slots={{ ...layoutOptions.slots, header: DocsMobileHeader }}
      containerProps={{ className: "vestry-docs-layout" }}
    >
      {clientLoader.useContent(path, {
        markdownUrl,
        path,
        imagePath,
        heroImage,
        lastModified,
      })}
    </DocsLayout>
  );
}
