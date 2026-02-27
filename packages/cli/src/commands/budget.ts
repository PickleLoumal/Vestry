import type { Argv } from "yargs";

import { confirmOrFail } from "../output";
import { createApiFromArgv, handleError, output, requireValue, resolveLedgerId } from "./runtime";

const VALID_PERIOD_TYPES = new Set(["week", "month", "year"]);

function normalizePeriodType(
  value: string | undefined,
  options: { required: boolean }
): string | undefined {
  if (!value) {
    if (options.required) {
      throw new Error("Missing required option: --period-type (week|month|year).");
    }
    return undefined;
  }
  const normalized = value.trim().toLowerCase();
  if (!VALID_PERIOD_TYPES.has(normalized)) {
    throw new Error("Period type must be one of: week, month, year.");
  }
  return normalized;
}

export function registerBudgetCommands(yargs: Argv): Argv {
  return yargs.command(
    "budget <action> [resourceId]",
    "Manage budgets",
    (cmd) =>
      cmd
        .positional("action", { choices: ["list", "create", "compare", "delete"] as const })
        .positional("resourceId", { type: "string", describe: "Budget ID (for delete)" })
        .option("id", { type: "string", describe: "Budget ID" })
        .option("ledger-id", { type: "string", describe: "Ledger ID" })
        .option("period-type", { type: "string", describe: "week|month|year" })
        .option("period-value", { type: "string", describe: "Period value" })
        .option("amount", { type: "number", describe: "Budget amount" })
        .option("currency", { type: "string", default: "HKD" })
        .option("category-id", { type: "string", describe: "Category ID" })
        .option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const periodType = normalizePeriodType(argv.periodType as string | undefined, { required: false });
          const res = await api.get("/budgets", {
            query: {
              ledger_id: ledgerId,
              period_type: periodType
            }
          });
          output(argv, res);
          return;
        }

        if (action === "create") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const periodType = normalizePeriodType(argv.periodType as string | undefined, { required: true });
          const periodValue = requireValue(
            argv.periodValue as string | undefined,
            "Missing required option: --period-value"
          );
          const amount = Number(argv.amount ?? NaN);
          if (!Number.isFinite(amount) || amount <= 0) {
            throw new Error("Amount must be greater than 0.");
          }
          const res = await api.put("/budgets", {
            body: {
              ledger_id: ledgerId,
              period_type: periodType,
              period_value: periodValue,
              amount,
              currency: argv.currency,
              category_id: argv.categoryId
            }
          });
          output(argv, res);
          return;
        }

        if (action === "compare") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const periodType = normalizePeriodType(argv.periodType as string | undefined, { required: true });
          const periodValue = requireValue(
            argv.periodValue as string | undefined,
            "Missing required option: --period-value"
          );
          const res = await api.get("/budgets/comparison", {
            query: {
              ledger_id: ledgerId,
              period_type: periodType,
              period_value: periodValue
            }
          });
          output(argv, res);
          return;
        }

        const budgetId = requireValue(
          (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
          "Missing required budget ID."
        );
        await confirmOrFail(`Delete budget ${budgetId}`, argv.yes as boolean);
        const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
        const res = await api.delete("/budgets/{budget_id}", {
          path: { budget_id: budgetId },
          query: { ledger_id: ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Budget command failed");
      }
    }
  );
}
