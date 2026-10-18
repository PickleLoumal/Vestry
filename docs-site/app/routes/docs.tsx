import browserCollections from "collections/browser";
import { useFumadocsLoader } from "fumadocs-core/source/client";
import { DocsLayout } from "fumadocs-ui/layouts/docs";
import {
  DocsBody,
  DocsDescription,
  DocsPage,
  DocsTitle,
} from "fumadocs-ui/layouts/docs/page";
import { redirect } from "react-router";
import { DocsFooter } from "@/components/docs-footer";
import { DocsMobileHeader } from "@/components/docs-mobile-header";
import { DocsPageActions } from "@/components/docs-page-actions";
import { DocsSearchHighlight } from "@/components/docs-search-highlight";
import { DocsSidebarResizer } from "@/components/docs-sidebar-resizer";
import { docsSidebarComponents } from "@/components/docs-sidebar-tree";
import {
  DocsToc,
  DocsTocPopover,
  DocsTocProvider,
} from "@/components/docs-toc";
import { getMDXComponents } from "@/components/mdx";
import { baseOptions } from "@/lib/layout.shared";
import { retiredDocsDestination } from "@/lib/retired-routes";
import { getPageImagePath } from "@/lib/shared";
import { getPageMarkdownUrl, source } from "@/lib/source";
import { WebGLHero } from "../../../frontend/src/components/welcome/LeviathanHero";
import type { Route } from "./+types/docs";

export async function loader({ params }: Route.LoaderArgs) {
  const destination = retiredDocsDestination(params["*"]);
  if (destination) throw redirect(destination, 301);
  const slugs = params["*"].split("/").filter((v) => v.length > 0);
  const page = source.getPage(slugs);
  if (!page) throw new Response("Not found", { status: 404 });

  return {
    path: page.path,
    markdownUrl: getPageMarkdownUrl(page).url,
    pageTree: await source.serializePageTree(source.getPageTree()),
    imagePath: getPageImagePath(page.slugs, page.locale),
    heroImage: (() => {
      const slug = page.slugs.join("/");
      if (slug === "vestry-intelligence/evidence") {
        return {
          alt: "Vestry Evidence view showing cited values, supporting evidence, and calculation inputs",
          src: "/images/evidence-overview.png",
        };
      }
      return null;
    })(),
    isWelcome: page.slugs.join("/") === "",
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
      isWelcome,
      lastModified,
      markdownUrl,
    }: {
      heroImage: { alt: string; src: string } | null;
      isWelcome: boolean;
      markdownUrl: string;
      path: string;
      imagePath: string;
      lastModified: string | null;
    },
  ) {
    return (
      <DocsPage
        toc={toc}
        className={
          isWelcome
            ? "vestry-docs-page vestry-welcome-page"
            : "vestry-docs-page"
        }
        breadcrumb={{ enabled: false }}
        footer={{ enabled: false }}
        slots={{
          toc: {
            provider: DocsTocProvider,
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
        {isWelcome ? (
          <figure className="vestry-page-hero vestry-wordmark-hero">
            <WebGLHero label="Leviathanvestry¹" />
          </figure>
        ) : heroImage ? (
          <figure className="vestry-page-hero">
            <img src={heroImage.src} alt={heroImage.alt} />
          </figure>
        ) : null}
        <DocsBody className="vestry-docs-body">
          {!isWelcome ? (
            <DocsDescription className="vestry-docs-description">
              {frontmatter.description}
            </DocsDescription>
          ) : null}
          <Mdx components={getMDXComponents()} />
        </DocsBody>
        <DocsFooter lastModified={lastModified} />
        <DocsSearchHighlight />
      </DocsPage>
    );
  },
});

export default function Page({ loaderData }: Route.ComponentProps) {
  const {
    path,
    pageTree,
    imagePath,
    heroImage,
    isWelcome,
    markdownUrl,
    lastModified,
  } = useFumadocsLoader(loaderData);
  const layoutOptions = baseOptions();

  return (
    <>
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
          isWelcome,
          lastModified,
        })}
      </DocsLayout>
      <DocsSidebarResizer />
    </>
  );
}
