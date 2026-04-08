import type { Argv } from "yargs";

import { confirmOrFail } from "../output";
import { createApiFromArgv, handleError, output, requireValue } from "./runtime";

export function registerPiggyCommands(yargs: Argv): Argv {
  return yargs.command(
    "piggy <action> [resourceId]",
    "Manage piggy banks",
    (cmd) =>
      cmd
        .positional("action", { choices: ["list", "create", "deposit", "withdraw", "delete"] as const })
        .positional("resourceId", { type: "string", describe: "Piggy bank ID (for deposit/withdraw/delete)" })
        .option("id", { type: "string", describe: "Piggy bank ID" })
        .option("ledger-id", { type: "string", describe: "Ledger ID" })
        .option("account-id", { type: "string", describe: "Single funding account ID (legacy)" })
        .option("account-ids", {
          type: "string",
          describe: "Comma-separated funding account UUIDs (same currency)"
        })
        .option("name", { type: "string" })
        .option("target-amount", { type: "number" })
        .option("current-amount", { type: "number" })
        .option("start-date", { type: "string" })
        .option("target-date", { type: "string" })
        .option("notes", { type: "string" })
        .option("group-title", { type: "string" })
        .option("amount", { type: "number" })
        .option("from-account-id", { type: "string", describe: "Transfer source asset account UUID" })
        .option("to-account-id", { type: "string", describe: "Transfer destination asset account UUID" })
        .option("yes", { type: "boolean", default: false }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const accountId = argv.accountId as string | undefined;
          const res = accountId
            ? await api.get("/piggy-banks/account/{account_id}", {
                path: { account_id: accountId },
                query: { ledger_id: argv.ledgerId }
              })
            : await api.get("/piggy-banks/list", {
                query: { ledger_id: argv.ledgerId }
              });
          output(argv, res);
          return;
        }

        if (action === "create") {
          const name = requireValue(argv.name as string | undefined, "Missing required option: --name");
          const csv = (argv.accountIds as string | undefined)?.trim();
          const single = (argv.accountId as string | undefined)?.trim();
          const account_ids: string[] = [];
          if (csv) {
            account_ids.push(...csv.split(",").map((s) => s.trim()).filter(Boolean));
          }
          if (single && !account_ids.includes(single)) {
            account_ids.unshift(single);
          }
          if (account_ids.length === 0) {
            throw new Error("Missing required option: --account-id or --account-ids.");
          }
          if (argv.targetAmount !== undefined && Number(argv.targetAmount) < 0) {
            throw new Error("Target amount cannot be negative.");
          }
          if (argv.currentAmount !== undefined && Number(argv.currentAmount) < 0) {
            throw new Error("Current amount cannot be negative.");
          }
          const res = await api.post("/piggy-banks", {
            query: { ledger_id: argv.ledgerId },
            body: {
              name,
              account_ids,
              target_amount: argv.targetAmount,
              current_amount: argv.currentAmount,
              start_date: argv.startDate,
              target_date: argv.targetDate,
              notes: argv.notes,
              object_group_title: argv.groupTitle
            }
          });
          output(argv, res);
          return;
        }

        if (action === "deposit") {
          const piggyBankId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required piggy bank ID."
          );
          const amount = Number(argv.amount ?? NaN);
          if (!Number.isFinite(amount) || amount <= 0) {
            throw new Error("Amount must be greater than 0.");
          }
          const fromAccountId = requireValue(
            argv.fromAccountId as string | undefined,
            "Missing required option: --from-account-id."
          );
          const toAccountId = requireValue(
            argv.toAccountId as string | undefined,
            "Missing required option: --to-account-id."
          );
          const res = await api.post("/piggy-banks/{piggy_bank_id}/add", {
            path: { piggy_bank_id: piggyBankId },
            query: { ledger_id: argv.ledgerId },
            body: { amount, from_account_id: fromAccountId, to_account_id: toAccountId }
          });
          output(argv, res);
          return;
        }

        if (action === "withdraw") {
          const piggyBankId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required piggy bank ID."
          );
          const amount = Number(argv.amount ?? NaN);
          if (!Number.isFinite(amount) || amount <= 0) {
            throw new Error("Amount must be greater than 0.");
          }
          const fromAccountId = requireValue(
            argv.fromAccountId as string | undefined,
            "Missing required option: --from-account-id."
          );
          const toAccountId = requireValue(
            argv.toAccountId as string | undefined,
            "Missing required option: --to-account-id."
          );
          const res = await api.post("/piggy-banks/{piggy_bank_id}/remove", {
            path: { piggy_bank_id: piggyBankId },
            query: { ledger_id: argv.ledgerId },
            body: { amount, from_account_id: fromAccountId, to_account_id: toAccountId }
          });
          output(argv, res);
          return;
        }

        const piggyBankId = requireValue(
          (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
          "Missing required piggy bank ID."
        );
        await confirmOrFail(`Delete piggy bank ${piggyBankId}`, argv.yes as boolean);
        const res = await api.delete("/piggy-banks/{piggy_bank_id}", {
          path: { piggy_bank_id: piggyBankId },
          query: { ledger_id: argv.ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Piggy command failed");
      }
    }
  );
}
