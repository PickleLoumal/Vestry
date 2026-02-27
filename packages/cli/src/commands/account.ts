import type { Argv } from "yargs";

import { confirmOrFail } from "../output";
import { createApiFromArgv, handleError, output, requireValue, resolveLedgerId } from "./runtime";

export function registerAccountCommands(yargs: Argv): Argv {
  return yargs.command(
    "account <action> [resourceId]",
    "Manage accounts",
    (cmd) =>
      cmd
        .positional("action", {
          choices: ["list", "create", "get", "update", "delete", "reconcile-opening"] as const
        })
        .positional("resourceId", { type: "string", describe: "Account ID (for get/update/delete)" })
        .option("id", { type: "string", describe: "Account ID" })
        .option("ledger-id", { type: "string", describe: "Ledger ID" })
        .option("type", { type: "string", describe: "Account type filter" })
        .option("name", { type: "string", describe: "Account name" })
        .option("account-type", { type: "string", default: "asset", describe: "Account type for create" })
        .option("currency-code", { type: "string", default: "HKD", describe: "Currency code" })
        .option("opening-balance", { type: "number", default: 0, describe: "Opening balance" })
        .option("include-net-worth", { type: "boolean", describe: "Include in net worth" })
        .option("notes", { type: "string", describe: "Notes" })
        .option("display-order", { type: "number", default: 0, describe: "Display order" })
        .option("account-role", { type: "string", describe: "Account role for update" })
        .option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "reconcile-opening") {
          const res = await api.post("/admin/accounts/reconcile-opening");
          output(argv, res);
          return;
        }

        if (action === "list") {
          const res = await api.get("/accounts/", {
            query: {
              ledger_id: argv.ledgerId,
              account_type: argv.type
            }
          });
          output(argv, res);
          return;
        }

        if (action === "create") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const name = requireValue(argv.name as string | undefined, "Missing required option: --name");
          const res = await api.post("/accounts/", {
            body: {
              ledger_id: ledgerId,
              name,
              account_type: argv.accountType,
              currency_code: argv.currencyCode,
              opening_balance: argv.openingBalance,
              include_net_worth: argv.includeNetWorth ?? true,
              notes: argv.notes,
              display_order: argv.displayOrder
            }
          });
          output(argv, res);
          return;
        }

        if (action === "get") {
          const accountId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required account ID."
          );
          const res = await api.get("/accounts/{account_id}", {
            path: { account_id: accountId },
            query: { ledger_id: argv.ledgerId }
          });
          output(argv, res);
          return;
        }

        if (action === "update") {
          const accountId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required account ID."
          );
          if (
            argv.name === undefined &&
            argv.currencyCode === undefined &&
            argv.accountRole === undefined &&
            argv.includeNetWorth === undefined &&
            argv.notes === undefined
          ) {
            throw new Error(
              "No update fields provided. Use one of --name --currency-code --account-role --include-net-worth --notes."
            );
          }
          const res = await api.put("/accounts/{account_id}", {
            path: { account_id: accountId },
            query: { ledger_id: argv.ledgerId },
            body: {
              name: argv.name,
              currency_code: argv.currencyCode,
              account_role: argv.accountRole,
              include_net_worth: argv.includeNetWorth,
              notes: argv.notes
            }
          });
          output(argv, res);
          return;
        }

        const accountId = requireValue(
          (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
          "Missing required account ID."
        );
        await confirmOrFail(`Delete account ${accountId}`, argv.yes as boolean);
        const res = await api.delete("/accounts/{account_id}", {
          path: { account_id: accountId },
          query: { ledger_id: argv.ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Account command failed");
      }
    }
  );
}
