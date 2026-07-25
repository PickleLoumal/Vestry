import { stat } from "node:fs/promises";
import { resolve } from "node:path";
import { defineConfig, defineDocs } from "fumadocs-mdx/config";

export const docs = defineDocs({
  dir: "content/docs",
  docs: {
    lastModified: async (filePath) => {
      try {
        return (await stat(resolve(process.cwd(), filePath))).mtime;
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
