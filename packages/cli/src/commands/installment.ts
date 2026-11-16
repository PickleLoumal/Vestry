import type { Argv } from "yargs";
import type { components } from "@vestry/runtime-contracts/openapi";

import { confirmOrFail } from "../output";
import { createApiFromArgv, handleError, output, requireValue } from "./runtime";

type Create = components["schemas"]["InstallmentCreateRequest"];
type Pay = components["schemas"]["InstallmentPayRequest"];
type Delete = components["schemas"]["InstallmentDeleteRequest"];
type DeletePreview = components["schemas"]["InstallmentDeletePreviewResponse"];

export function registerInstallmentCommands(yargs: Argv): Argv {
  return yargs.command(
    "installment <action> [resourceId]",
    "Manage installments",
    (cmd) =>
      cmd
        .positional("action", { choices: ["list", "create", "pay", "delete"] as const })
        .positional("resourceId", { type: "string", describe: "Installment ID (for pay/delete)" })
        .option("id", { type: "string", describe: "Installment ID" })
        .option("active-only", { type: "boolean", default: false })
        .option("name", { type: "string" })
        .option("amount-basis", { type: "string" })
        .option("amount", { type: "string" })
        .option("fee-basis", { type: "string", default: "none" })
        .option("fee-amount", { type: "string" })
        .option("installments-total", { type: "number" })
        .option("frequency", { type: "string", default: "monthly" })
        .option("start-date", { type: "string" })
        .option("adjustment-date", { type: "string" })
        .option("first-payment-date", { type: "string" })
        .option("payment-date", { type: "string" })
        .option("expected-payment-number", { type: "number" })
        .option("idempotency-key", { type: "string" })
        .option("account-id", { type: "string" })
        .option("category-id", { type: "string" })
        .option("source-transaction-id", { type: "string" })
        .option("currency", { type: "string", default: "HKD" })
        .option("tags", { type: "array", string: true })
        .option("auto-post", { type: "boolean", default: false })
        .option("delete-generated-transactions", { type: "boolean", default: false })
        .option("yes", { type: "boolean", default: false }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const res = await api.get("/installments", { query: { active_only: argv.activeOnly } });
          output(argv, res);
          return;
        }

        if (action === "create") {
          const body: Create = {
            name: argv.name as string,
            amount_basis: argv.amountBasis as Create["amount_basis"],
            amount: argv.amount as string,
            fee_basis: argv.feeBasis as Create["fee_basis"],
            fee_amount: argv.feeAmount as string | undefined,
            installments_total: argv.installmentsTotal as number,
            installments_paid: 0,
            frequency: argv.frequency as Create["frequency"],
            start_date: argv.startDate as string,
            adjustment_date: argv.adjustmentDate as string | undefined,
            first_payment_date: argv.firstPaymentDate as string | undefined,
            account_id: argv.accountId as string,
            category_id: argv.categoryId as string | undefined,
            source_transaction_id: argv.sourceTransactionId as string | undefined,
            currency: argv.currency as string,
            tags: argv.tags as string[] | undefined,
            auto_post: argv.autoPost as boolean,
            exclude_from_budget: false,
            exclude_from_ei: false,
            idempotency_key: argv.idempotencyKey as string,
          };
          const res = await api.post("/installments", {
            body
          });
          output(argv, res);
          return;
        }

        if (action === "pay") {
          const installmentId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required installment ID."
          );
          const body: Pay = {
            payment_date: argv.paymentDate as string | undefined,
            expected_payment_number: argv.expectedPaymentNumber as number,
            idempotency_key: argv.idempotencyKey as string,
          };
          const res = await api.post("/installments/{installment_id}/pay", {
            path: { installment_id: installmentId },
            body
          });
          output(argv, res);
          return;
        }

        const installmentId = requireValue(
          (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
          "Missing required installment ID."
        );
        const preview = await api.get("/installments/{installment_id}/delete-preview", {
          path: { installment_id: installmentId },
        }) as DeletePreview;
        const deleteGenerated = argv.deleteGeneratedTransactions as boolean;
        await confirmOrFail(
          `Delete installment ${installmentId}${deleteGenerated ? ` and ${preview.transactions.length} generated transactions` : ""}`,
          argv.yes as boolean,
        );
        const body: Delete = {
          expected_snapshot: preview.snapshot,
          delete_generated_transactions: deleteGenerated,
        };
        const res = await api.delete("/installments/{installment_id}", {
          path: { installment_id: installmentId },
          body
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Installment command failed");
      }
    }
  );
}
