import type { Argv } from "yargs";

import { confirmOrFail, fail } from "../output";
import { createApiFromArgv, handleError, output, requireValue } from "./runtime";
import { dateKeyInTimezone, type UserTimezoneResponse } from "../timezone";

const VALID_TYPES = new Set(["expense", "income", "transfer"]);

function requireDatePair(start?: string, end?: string): void {
  if ((start && !end) || (!start && end)) {
    fail("Both --start-date and --end-date are required together.");
  }
}

function normalizeType(
  value: string | undefined,
  options: { required: boolean }
): string | undefined {
  if (!value) {
    if (options.required) {
      fail("Missing required option: --type (expense|income|transfer).");
    }
    return undefined;
  }
  const normalized = value.trim().toLowerCase();
  if (!VALID_TYPES.has(normalized)) {
    fail("Transaction type must be one of: expense, income, transfer.");
  }
  return normalized;
}

function normalizeTags(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((item) => String(item));
}

export function registerTransactionCommands(yargs: Argv): Argv {
  return yargs.command(
    "tx <action> [resourceId]",
    "Manage transactions",
    (cmd) =>
      cmd
        .positional("action", { choices: ["list", "create", "update", "delete"] as const })
        .positional("resourceId", { type: "string", describe: "Transaction ID (for update/delete)" })
        .option("id", { type: "string", describe: "Transaction ID" })
        .option("ledger-id", { type: "string", describe: "Ledger ID" })
        .option("page", { type: "number", default: 1 })
        .option("limit", { type: "number", default: 50 })
        .option("start-date", { type: "string", describe: "Start date YYYY-MM-DD" })
        .option("end-date", { type: "string", describe: "End date YYYY-MM-DD" })
        .option("type", { type: "string", describe: "expense|income|transfer" })
        .option("amount", { type: "number", describe: "Amount" })
        .option("description", { type: "string", describe: "Description" })
        .option("source-account-id", { type: "string", describe: "Source account ID" })
        .option("destination-account-id", { type: "string", describe: "Destination account ID" })
        .option("date", { type: "string", describe: "Date YYYY-MM-DD" })
        .option("category-name", { type: "string", describe: "Category name" })
        .option("tag", { type: "array", describe: "Repeatable tags" })
        .option("notes", { type: "string", describe: "Notes" })
        .option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);

      try {
        if (action === "list") {
          requireDatePair(argv.startDate as string | undefined, argv.endDate as string | undefined);
          const res = await api.get("/transactions/list", {
            query: {
              page: argv.page,
              limit: argv.limit,
              start_date: argv.startDate,
              end_date: argv.endDate,
              ledger_id: argv.ledgerId
            }
          });
          output(argv, res);
          return;
        }

        if (action === "create") {
          const type = normalizeType(argv.type as string | undefined, { required: true })!;
          const amount = Number(argv.amount ?? NaN);
          if (!Number.isFinite(amount) || amount <= 0) {
            fail("Amount must be greater than 0.");
          }
          const description = requireValue(
            argv.description as string | undefined,
            "Missing required option: --description"
          );
          const destination = (argv.destinationAccountId as string | undefined) ?? null;
          const source = (argv.sourceAccountId as string | undefined) || destination;
          if (type === "transfer" && (!argv.sourceAccountId || !argv.destinationAccountId)) {
            fail("Transfer requires both --source-account-id and --destination-account-id.");
          }
          if (!source) {
            fail("Provide at least one of --source-account-id or --destination-account-id.");
          }
          const profile = argv.date
            ? null
            : (await api.get("/auth/me")) as UserTimezoneResponse;
          const res = await api.post("/transactions", {
            query: { ledger_id: argv.ledgerId },
            body: {
              type,
              amount,
              description,
              date: argv.date || dateKeyInTimezone(new Date(), profile!.timezone),
              source_account_id: source,
              destination_account_id: destination,
              category_name: argv.categoryName,
              tags: normalizeTags(argv.tag),
              notes: argv.notes
            }
          });
          output(argv, res);
          return;
        }

        if (action === "update") {
          const transactionId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required transaction ID."
          );
          const mappedType = normalizeType(argv.type as string | undefined, { required: false });
          const hasAnyUpdate =
            mappedType !== undefined ||
            argv.amount !== undefined ||
            argv.description !== undefined ||
            argv.sourceAccountId !== undefined ||
            argv.destinationAccountId !== undefined ||
            argv.date !== undefined ||
            argv.categoryName !== undefined ||
            argv.tag !== undefined;
          if (!hasAnyUpdate) {
            fail("No update fields provided.");
          }
          if (argv.amount !== undefined) {
            const amount = Number(argv.amount);
            if (!Number.isFinite(amount) || amount <= 0) {
              fail("Amount must be greater than 0.");
            }
          }
          const destination = (argv.destinationAccountId as string | undefined) ?? null;
          const source = (argv.sourceAccountId as string | undefined) || destination || undefined;
          const res = await api.put("/transactions/{transaction_id}", {
            path: { transaction_id: transactionId },
            query: { ledger_id: argv.ledgerId },
            body: {
              type: mappedType,
              amount: argv.amount,
              description: argv.description,
              date: argv.date,
              source_account_id: source,
              destination_account_id: destination,
              category_name: argv.categoryName,
              tags: argv.tag ? normalizeTags(argv.tag) : undefined
            }
          });
          output(argv, res);
          return;
        }

        const transactionId = requireValue(
          (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
          "Missing required transaction ID."
        );
        await confirmOrFail(`Delete transaction ${transactionId}`, argv.yes as boolean);
        const res = await api.delete("/transactions/{transaction_id}", {
          path: { transaction_id: transactionId },
          query: { ledger_id: argv.ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Transaction command failed");
      }
    }
  );
}
