import fs from "node:fs";

import type { Argv } from "yargs";

import { createApiFromArgv, handleError, output } from "./runtime";

export function registerImportCommands(yargs: Argv): Argv {
  return yargs.command(
    "import <source> <file>",
    "Import data into ledger",
    (cmd) =>
      cmd
        .positional("source", { choices: ["cookie"] as const })
        .positional("file", { type: "string", describe: "Path to CSV file" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const source = String(argv.source);
      const filePath = String(argv.file);
      try {
        if (source !== "cookie") {
          throw new Error(`Unsupported import source: ${source}`);
        }
        if (!fs.existsSync(filePath)) {
          throw new Error(`File not found: ${filePath}`);
        }
        const res = await api.postMultipart("/admin/import/cookie", "file", filePath);
        output(argv, res);
      } catch (error) {
        handleError(error, "Import command failed");
      }
    }
  );
}
