import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { defineConfig, defineDocs } from "fumadocs-mdx/config";

export const docs = defineDocs({
  dir: "content/docs",
  docs: {
    lastModified: async (filePath) => {
      try {
        const content = await readFile(
          resolve(process.cwd(), filePath),
          "utf8",
        );
        const frontmatter = content.match(/^---\r?\n([\s\S]*?)\r?\n---/u)?.[1];
        const day = frontmatter?.match(
          /^lastUpdated: (\d{4}-\d{2}-\d{2})$/mu,
        )?.[1];
        // Editorial dates must survive fresh checkouts and deployment copies.
        return day ? new Date(`${day}T00:00:00+08:00`) : undefined;
      } catch {
        return undefined;
      }
    },
    postprocess: {
      includeProcessedMarkdown: true,
    },
  },
});

export default defineConfig();
