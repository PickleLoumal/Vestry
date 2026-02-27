import type { Argv } from "yargs";

import { createApiFromArgv, handleError, output } from "./runtime";

export function registerDiagCommands(yargs: Argv): Argv {
  return yargs.command(
    "diag month",
    "Diagnostic month summary",
    (cmd) =>
      cmd
        .option("year", { type: "number", default: 2026 })
        .option("month", { type: "number", default: 2 }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      try {
        const res = await api.get("/admin/diag/month", {
          query: {
            year: argv.year,
            month: argv.month
          }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Diag command failed");
      }
    }
  );
}
