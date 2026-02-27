import type { Argv } from "yargs";

import { confirmOrFail } from "../output";
import { createApiFromArgv, handleError, output, requireValue, resolveLedgerId } from "./runtime";

function normalizeCategoryType(value: string | undefined): string | undefined {
  if (value === undefined) return undefined;
  const normalized = value.trim().toLowerCase();
  if (normalized !== "expense" && normalized !== "income") {
    throw new Error("Category type must be one of: expense, income.");
  }
  return normalized;
}

export function registerCategoryCommands(yargs: Argv): Argv {
  return yargs.command(
    "category <action> [resourceId]",
    "Manage categories",
    (cmd) =>
      cmd
        .positional("action", {
          choices: ["list", "create", "get", "update", "delete"] as const
        })
        .positional("resourceId", { type: "string", describe: "Category ID (for get/update/delete)" })
        .option("id", { type: "string", describe: "Category ID" })
        .option("ledger-id", { type: "string", describe: "Ledger ID" })
        .option("name", { type: "string", describe: "Category name" })
        .option("type", { type: "string", describe: "expense|income" })
        .option("parent-id", { type: "string", describe: "Parent category ID" })
        .option("notes", { type: "string", describe: "Notes" })
        .option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);

      try {
        if (action === "list") {
          const res = await api.get("/categories", {
            query: { ledger_id: argv.ledgerId }
          });
          output(argv, res);
          return;
        }

        if (action === "create") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId as string | undefined);
          const name = requireValue(argv.name as string | undefined, "Missing required option: --name");
          const categoryType = normalizeCategoryType(argv.type as string | undefined) ?? "expense";
          const res = await api.post("/categories", {
            body: {
              ledger_id: ledgerId,
              name,
              category_type: categoryType,
              parent_id: argv.parentId,
              notes: argv.notes
            }
          });
          output(argv, res);
          return;
        }

        if (action === "get") {
          const categoryId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required category ID."
          );
          const res = await api.get("/categories/{category_id}", {
            path: { category_id: categoryId },
            query: { ledger_id: argv.ledgerId }
          });
          output(argv, res);
          return;
        }

        if (action === "update") {
          const categoryId = requireValue(
            (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
            "Missing required category ID."
          );
          const categoryType = normalizeCategoryType(argv.type as string | undefined);
          if (
            argv.name === undefined &&
            categoryType === undefined &&
            argv.parentId === undefined &&
            argv.notes === undefined
          ) {
            throw new Error("No update fields provided. Use --name, --type, --parent-id, or --notes.");
          }
          const res = await api.patch("/categories/{category_id}", {
            path: { category_id: categoryId },
            query: { ledger_id: argv.ledgerId },
            body: {
              name: argv.name,
              category_type: categoryType,
              parent_id: argv.parentId,
              notes: argv.notes
            }
          });
          output(argv, res);
          return;
        }

        const categoryId = requireValue(
          (argv.resourceId as string | undefined) ?? (argv.id as string | undefined),
          "Missing required category ID."
        );
        await confirmOrFail(`Delete category ${categoryId}`, argv.yes as boolean);
        const res = await api.delete("/categories/{category_id}", {
          path: { category_id: categoryId },
          query: { ledger_id: argv.ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Category command failed");
      }
    }
  );
}
