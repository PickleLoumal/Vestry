import type { Argv } from "yargs";

import type { components } from "../api/schema";
import { confirmOrFail } from "../output";
import { createApiFromArgv, handleError, output, requireValue, resolveLedgerId } from "./runtime";

type Schedule =
  | components["schemas"]["WeeklyScheduleInput"]
  | components["schemas"]["MonthlyScheduleInput"]
  | components["schemas"]["QuarterlyScheduleInput"]
  | components["schemas"]["YearlyScheduleInput"];

const VALID_FREQUENCIES = new Set(["weekly", "monthly", "quarterly", "yearly"]);

function requiredDate(value: unknown, option: string): string {
  return requireValue(value as string | undefined, `Missing required option: --${option}`);
}

function buildSchedule(argv: Record<string, unknown>, frequencyOption = "frequency"): Schedule {
  const rawFrequency = requiredDate(argv[frequencyOption], frequencyOption);
  const frequency = rawFrequency.trim().toLowerCase();
  if (!VALID_FREQUENCIES.has(frequency)) {
    throw new Error("Frequency must be one of: weekly, monthly, quarterly, yearly.");
  }
  const base = {
    effective_from: requiredDate(argv.effectiveFrom, "effective-from"),
    timezone: requiredDate(argv.timezone, "timezone")
  };
  if (frequency === "weekly") {
    const weekday = Number(argv.weekday);
    if (!Number.isInteger(weekday) || weekday < 0 || weekday > 6) {
      throw new Error("--weekday must be an integer from 0 to 6.");
    }
    return { ...base, frequency: "weekly", weekday };
  }
  const dayMode = requiredDate(argv.dayMode, "day-mode");
  if (dayMode !== "day_of_month" && dayMode !== "end_of_month") {
    throw new Error("--day-mode must be day_of_month or end_of_month.");
  }
  const dayRule = dayMode === "end_of_month"
    ? { day_mode: "end_of_month" as const, day_of_month: undefined }
    : {
        day_mode: "day_of_month" as const,
        day_of_month: Number(argv.dayOfMonth)
      };
  if (dayMode === "day_of_month" && (!Number.isInteger(dayRule.day_of_month) || Number(dayRule.day_of_month) < 1 || Number(dayRule.day_of_month) > 31)) {
    throw new Error("--day-of-month must be an integer from 1 to 31.");
  }
  if (frequency === "monthly") return { ...base, frequency: "monthly", ...dayRule };
  if (frequency === "quarterly") {
    const quarterPhaseMonth = Number(argv.quarterPhaseMonth);
    if (!Number.isInteger(quarterPhaseMonth) || quarterPhaseMonth < 1 || quarterPhaseMonth > 3) {
      throw new Error("--quarter-phase-month must be an integer from 1 to 3.");
    }
    return { ...base, frequency: "quarterly", quarter_phase_month: quarterPhaseMonth, ...dayRule };
  }
  const monthOfYear = Number(argv.monthOfYear);
  if (!Number.isInteger(monthOfYear) || monthOfYear < 1 || monthOfYear > 12) {
    throw new Error("--month-of-year must be an integer from 1 to 12.");
  }
  return { ...base, frequency: "yearly", month_of_year: monthOfYear, ...dayRule };
}

function scheduleOptions(cmd: Argv): Argv {
  return cmd
    .option("frequency", { type: "string" })
    .option("schedule-frequency", { type: "string" })
    .option("effective-from", { type: "string", describe: "YYYY-MM-DD" })
    .option("timezone", { type: "string", describe: "IANA timezone" })
    .option("weekday", { type: "number" })
    .option("day-mode", { choices: ["day_of_month", "end_of_month"] as const })
    .option("day-of-month", { type: "number" })
    .option("month-of-year", { type: "number" })
    .option("quarter-phase-month", { type: "number" });
}

export function registerSubscriptionCommands(yargs: Argv): Argv {
  return yargs.command(
    "sub <action> [resourceId]",
    "Manage subscriptions",
    (command) => scheduleOptions(command
      .positional("action", { choices: ["list", "create", "update", "pause", "resume", "delete", "auto-post"] as const })
      .positional("resourceId", { type: "string", describe: "Subscription ID" })
      .option("id", { type: "string", describe: "Subscription ID" })
      .option("ledger-id", { type: "string", describe: "Ledger ID" })
      .option("active-only", { type: "boolean", default: true })
      .option("name", { type: "string" })
      .option("amount", { type: "number" })
      .option("currency", { type: "string" })
      .option("category-id", { type: "string" })
      .option("account-id", { type: "string" })
      .option("tags", { type: "array", string: true })
      .option("auto-post", { type: "boolean" })
      .option("expected-version", { type: "number" })
      .option("as-of", { type: "string", describe: "YYYY-MM-DD" })
      .option("yes", { type: "boolean", default: false })),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        await resolveLedgerId(api, argv.ledgerId as string | undefined);
        const asOf = requiredDate(argv.asOf, "as-of");
        if (action === "list") {
          output(argv, await api.get("/subscriptions", { query: { as_of: asOf, active_only: argv.activeOnly } }));
          return;
        }
        if (action === "create") {
          const amount = Number(argv.amount);
          if (!Number.isFinite(amount) || amount <= 0) throw new Error("Amount must be greater than 0.");
          const body = {
            name: requireValue(argv.name as string | undefined, "Missing required option: --name"),
            amount,
            currency: requireValue(argv.currency as string | undefined, "Missing required option: --currency"),
            schedule: buildSchedule(argv as Record<string, unknown>),
            as_of: asOf,
            account_id: requireValue(argv.accountId as string | undefined, "Missing required option: --account-id"),
            category_id: argv.categoryId as string | undefined,
            tags: (argv.tags as string[] | undefined) ?? [],
            auto_post: argv.autoPost ?? false
          };
          output(argv, await api.post("/subscriptions", { body }));
          return;
        }
        if (action === "auto-post") {
          output(argv, await api.post("/subscriptions/auto-post/run", { body: { as_of: asOf } }));
          return;
        }
        const subscriptionId = requireValue((argv.resourceId as string | undefined) ?? (argv.id as string | undefined), "Missing required subscription ID.");
        const expectedVersion = Number(argv.expectedVersion);
        if (!Number.isInteger(expectedVersion) || expectedVersion < 1) throw new Error("--expected-version must be a positive integer.");
        if (action === "update") {
          const patch = Object.fromEntries(Object.entries({ name: argv.name, amount: argv.amount, currency: argv.currency, category_id: argv.categoryId, account_id: argv.accountId, tags: argv.tags, auto_post: argv.autoPost }).filter(([, value]) => value !== undefined));
          const hasSchedule = argv.scheduleFrequency !== undefined;
          if (Object.keys(patch).length === 0 && !hasSchedule) throw new Error("No update fields provided.");
          const schedule_change = hasSchedule ? buildSchedule(argv as Record<string, unknown>, "scheduleFrequency") : undefined;
          output(argv, await api.patch("/subscriptions/{subscription_id}", { path: { subscription_id: subscriptionId }, body: { expected_version: expectedVersion, as_of: asOf, patch: Object.keys(patch).length ? patch : undefined, schedule_change } }));
          return;
        }
        if (action === "pause") {
          output(argv, await api.post("/subscriptions/{subscription_id}/pause", { path: { subscription_id: subscriptionId }, body: { expected_version: expectedVersion, effective_on: asOf } }));
          return;
        }
        if (action === "resume") {
          output(argv, await api.post("/subscriptions/{subscription_id}/resume", { path: { subscription_id: subscriptionId }, body: { expected_version: expectedVersion, effective_on: asOf } }));
          return;
        }
        await confirmOrFail(`Delete subscription ${subscriptionId}`, argv.yes as boolean);
        output(argv, await api.delete("/subscriptions/{subscription_id}", { path: { subscription_id: subscriptionId }, query: { expected_version: expectedVersion } }));
      } catch (error) {
        handleError(error, "Subscription command failed");
      }
    }
  );
}
