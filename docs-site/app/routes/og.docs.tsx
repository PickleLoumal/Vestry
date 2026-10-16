import { generate as DefaultImage } from "fumadocs-ui/og/takumi";
import { ImageResponse } from "takumi-js/response";
import { appName } from "@/lib/shared";
import { source } from "@/lib/source";
import type { Route } from "./+types/og.docs";

export function loader({ params }: Route.LoaderArgs) {
  if (params["*"].split("/").at(-1) !== "image.webp") {
    throw new Response("Not found", { status: 404 });
  }
  const slugs = params["*"]
    .split("/")
    .filter((v) => v.length > 0)
    .slice(0, -1);
  const page = source.getPage(slugs);

  if (!page) throw new Response(undefined, { status: 404 });

  return new ImageResponse(
    <DefaultImage
      title={page.data.title}
      description={page.data.description}
      site={appName}
    />,
    {
      width: 1200,
      height: 630,
      format: "webp",
    },
  );
}
