import fs from "node:fs";

import type { Argv } from "yargs";

import { createApiFromArgv, handleError, output } from "./runtime";

export function registerResetCommands(yargs: Argv): Argv {
  return yargs.command(
    "reset run <file>",
    "Reset ledger from Cookie CSV",
    (cmd) =>
      cmd
        .positional("file", { type: "string", describe: "Path to Cookie CSV" })
        .option("apply", { type: "boolean", default: false, describe: "Execute destructive reset" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const filePath = String(argv.file);
      const apply = Boolean(argv.apply);
      try {
        if (!fs.existsSync(filePath)) {
          throw new Error(`File not found: ${filePath}`);
        }
        const res = await api.postMultipart(
          "/admin/reset/run",
          "file",
          filePath,
          { apply: apply ? "true" : "false" },
          apply ? { "X-Vestry-Admin-Confirm": "RESET" } : undefined,
        );
        output(argv, res);
      } catch (error) {
        handleError(error, "Reset command failed");
      }
    }
  );
}
