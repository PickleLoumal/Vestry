import type { Argv } from "yargs";

import { confirmOrFail } from "../output";
import { createApiFromArgv, handleError, output, requireValue, resolveLedgerId } from "./runtime";

export function registerInstallmentCommands(yargs: Argv): Argv {
  return yargs.command(
    "installment <action> [resourceId]",
    "Manage installments",
    (cmd) =>
      cmd
        .positional("action", { choices: ["list", "create", "pay", "delete"] as const })
        .positional("resourceId", { type: "string", describe: "Installment ID (for pay/delete)" })
        .option("id", { type: "string", describe: "Installment ID" })
        .option("ledger-id", { type: "string", describe: "Ledger ID" })
        .option("name", { type: "string" })
        .option("total-amount", { type: "number" })
        .option("installments-total", { type: "number" })
        .option("installment-amount", { type: "number" })
        .option("start-date", { type: "string" })
        .option("next-due-date", { type: "string" })
        .option("payment-date", { type: "string" })
        .option("account-id", { type: "string" })
        .option("category-id", { type: "string" })
        .option("currency", { type: "string", default: "HKD" })
        .option("yes", { type: "boolean", default: false }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const res = await api.get("/installments", { query: { ledger_id: ledgerId } });
          output(argv, res);
          return;
        }

        if (action === "create") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const name = requireValue(argv.name as string | undefined, "Missing required option: --name");
          const accountId = requireValue(argv.accountId as string | undefined, "Missing required option: --account-id");
          const startDate = requireValue(argv.startDate as string | undefined, "Missing required option: --start-date");
          const installmentsTotal = Number(argv.installmentsTotal ?? NaN);
          const totalAmount = Number(argv.totalAmount ?? NaN);
          const installmentAmount = Number(argv.installmentAmount ?? NaN);
          if (!Number.isFinite(installmentsTotal) || installmentsTotal < 1) {
            throw new Error("Installments total must be an integer >= 1.");
          }
          if (!Number.isFinite(totalAmount) || totalAmount <= 0) {
            throw new Error("Total amount must be greater than 0.");
          }
          if (!Number.isFinite(installmentAmount) || installmentAmount <= 0) {
            throw new Error("Installment amount must be greater than 0.");
          }
          const res = await api.post("/installments", {
            body: {
              ledger_id: ledgerId,
              name,
              total_amount: totalAmount,
              installments_total: installmentsTotal,
              installment_amount: installmentAmount,
              start_date: startDate,
              next_due_date: argv.nextDueDate,
              account_id: accountId,
              category_id: argv.categoryId,
              currency: argv.currency
            }
          });
          output(argv, res);
          return;
        }

        if (action === "pay") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const installmentId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required installment ID."
          );
          const res = await api.post("/installments/{installment_id}/pay", {
            path: { installment_id: installmentId },
            query: { ledger_id: ledgerId },
            body: {
              payment_date: argv.paymentDate,
              next_due_date: argv.nextDueDate
            }
          });
          output(argv, res);
          return;
        }

        const installmentId = requireValue(
          (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
          "Missing required installment ID."
        );
        await confirmOrFail(`Delete installment ${installmentId}`, argv.yes as boolean);
        const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
        const res = await api.delete("/installments/{installment_id}", {
          path: { installment_id: installmentId },
          query: { ledger_id: ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Installment command failed");
      }
    }
  );
}
