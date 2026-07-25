import type { Argv } from "yargs";

import { confirmOrFail } from "../output";
import { createApiFromArgv, handleError, output, requireValue } from "./runtime";

export function registerLedgerCommands(yargs: Argv): Argv {
  return yargs.command(
    "ledger <action> [resourceId]",
    "Manage ledgers",
    (cmd) =>
      cmd
        .positional("action", {
          choices: ["list", "create", "get", "update", "delete"] as const
        })
        .positional("resourceId", { type: "string", describe: "Ledger ID (for get/update/delete)" })
        .option("id", { type: "string", describe: "Ledger ID" })
        .option("name", { type: "string", describe: "Ledger name" })
        .option("reporting-currency", { type: "string", describe: "Reporting currency" })
        .option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const res = await api.get("/ledgers");
          output(argv, res);
          return;
        }
        if (action === "create") {
          const name = requireValue(argv.name as string | undefined, "Missing required option: --name");
          const reportingCurrency = requireValue(
            argv.reportingCurrency as string | undefined,
            "Missing required option: --reporting-currency"
          );
          const res = await api.post("/ledgers", {
            body: {
              name,
              reporting_currency: reportingCurrency
            }
          });
          output(argv, res);
          return;
        }
        if (action === "get") {
          const ledgerId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required ledger ID."
          );
          const res = await api.get("/ledgers/{ledger_id}", { path: { ledger_id: ledgerId } });
          output(argv, res);
          return;
        }
        if (action === "update") {
          const ledgerId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required ledger ID."
          );
          if (argv.name === undefined && argv.reportingCurrency === undefined) {
            throw new Error("No update fields provided. Use --name and/or --reporting-currency.");
          }
          const res = await api.patch("/ledgers/{ledger_id}", {
              path: { ledger_id: ledgerId },
              body: {
                name: argv.name,
                reporting_currency: argv.reportingCurrency
              }
          });
          output(argv, res);
          return;
        }
        const ledgerId = requireValue(
          (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
          "Missing required ledger ID."
        );
        await confirmOrFail(`Delete ledger ${ledgerId}`, argv.yes as boolean);
        const res = await api.delete("/ledgers/{ledger_id}", { path: { ledger_id: ledgerId } });
        output(argv, res);
      } catch (error) {
        handleError(error, "Ledger command failed");
      }
    }
  );
}
