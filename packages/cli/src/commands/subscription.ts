import type { Argv } from "yargs";

import { confirmOrFail } from "../output";
import { createApiFromArgv, handleError, output, requireValue, resolveLedgerId } from "./runtime";

const VALID_FREQUENCIES = new Set(["weekly", "monthly", "quarterly", "yearly"]);

function normalizeFrequency(value: string | undefined): string | undefined {
  if (value === undefined) return undefined;
  const normalized = value.trim().toLowerCase();
  if (!VALID_FREQUENCIES.has(normalized)) {
    throw new Error("Frequency must be one of: weekly, monthly, quarterly, yearly.");
  }
  return normalized;
}

export function registerSubscriptionCommands(yargs: Argv): Argv {
  return yargs.command(
    "sub <action> [resourceId]",
    "Manage subscriptions",
    (cmd) =>
      cmd
        .positional("action", { choices: ["list", "create", "update", "delete", "auto-post"] as const })
        .positional("resourceId", { type: "string", describe: "Subscription ID (for update/delete)" })
        .option("id", { type: "string", describe: "Subscription ID" })
        .option("ledger-id", { type: "string", describe: "Ledger ID" })
        .option("active-only", { type: "boolean", default: true })
        .option("name", { type: "string" })
        .option("amount", { type: "number" })
        .option("currency", { type: "string" })
        .option("frequency", { type: "string" })
        .option("billing-anchor-date", { type: "string" })
        .option("category-id", { type: "string" })
        .option("account-id", { type: "string" })
        .option("auto-post", { type: "boolean" })
        .option("active", { type: "boolean" })
        .option("as-of", { type: "string", describe: "YYYY-MM-DD" })
        .option("yes", { type: "boolean", default: false }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const res = await api.get("/subscriptions", {
            query: { ledger_id: ledgerId, active_only: argv.activeOnly }
          });
          output(argv, res);
          return;
        }

        if (action === "create") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const ledger = await api.get("/ledgers/{ledger_id}", {
            path: { ledger_id: ledgerId }
          });
          const name = requireValue(argv.name as string | undefined, "Missing required option: --name");
          const accountId = requireValue(argv.accountId as string | undefined, "Missing required option: --account-id");
          const billingAnchorDate = requireValue(
            argv.billingAnchorDate as string | undefined,
            "Missing required option: --billing-anchor-date"
          );
          const amount = Number(argv.amount ?? NaN);
          if (!Number.isFinite(amount) || amount <= 0) {
            throw new Error("Amount must be greater than 0.");
          }
          const frequency = normalizeFrequency(argv.frequency as string | undefined) ?? "monthly";
          const res = await api.post("/subscriptions", {
            body: {
              ledger_id: ledgerId,
              name,
              amount,
              currency: argv.currency ?? ledger.reporting_currency,
              frequency,
              billing_anchor_date: billingAnchorDate,
              category_id: argv.categoryId,
              account_id: accountId,
              auto_post: argv.autoPost ?? false,
              active: argv.active ?? true
            }
          });
          output(argv, res);
          return;
        }

        if (action === "update") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const subscriptionId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required subscription ID."
          );
          const frequency = normalizeFrequency(argv.frequency as string | undefined);
          if (argv.amount !== undefined) {
            const amount = Number(argv.amount);
            if (!Number.isFinite(amount) || amount <= 0) {
              throw new Error("Amount must be greater than 0.");
            }
          }
          const hasAnyUpdate =
            argv.name !== undefined ||
            argv.amount !== undefined ||
            argv.currency !== undefined ||
            frequency !== undefined ||
            argv.billingAnchorDate !== undefined ||
            argv.categoryId !== undefined ||
            argv.accountId !== undefined ||
            argv.autoPost !== undefined ||
            argv.active !== undefined;
          if (!hasAnyUpdate) {
            throw new Error("No update fields provided.");
          }
          const res = await api.patch("/subscriptions/{subscription_id}", {
            path: { subscription_id: subscriptionId },
            query: { ledger_id: ledgerId },
            body: {
              name: argv.name,
              amount: argv.amount,
              currency: argv.currency,
              frequency,
              billing_anchor_date: argv.billingAnchorDate,
              category_id: argv.categoryId,
              account_id: argv.accountId,
              auto_post: argv.autoPost,
              active: argv.active
            }
          });
          output(argv, res);
          return;
        }

        if (action === "auto-post") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const res = await api.post("/subscriptions/auto-post/run", {
            body: {
              ledger_id: ledgerId,
              as_of: argv.asOf
            }
          });
          output(argv, res);
          return;
        }

        const subscriptionId = requireValue(
          (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
          "Missing required subscription ID."
        );
        await confirmOrFail(`Delete subscription ${subscriptionId}`, argv.yes as boolean);
        const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
        const res = await api.delete("/subscriptions/{subscription_id}", {
          path: { subscription_id: subscriptionId },
          query: { ledger_id: ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Subscription command failed");
      }
    }
  );
}
