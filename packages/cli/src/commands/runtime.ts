import type { Arguments } from "yargs";

import { ApiClient, ApiClientError } from "../api/client";
import { loadCliConfig } from "../config";
import { fail, printJson, printText } from "../output";

export interface GlobalArgs {
  apiUrl?: string;
  token?: string;
  outputFormat?: "json" | "text";
}

export function createApiFromArgv(argv: Arguments): ApiClient {
  const cfg = loadCliConfig({
    apiUrl: (argv.apiUrl as string | undefined) ?? undefined,
    token: (argv.token as string | undefined) ?? undefined
  });
  return new ApiClient(cfg);
}

export async function resolveLedgerId(api: ApiClient, candidate?: string): Promise<string> {
  if (candidate && candidate.trim()) return candidate;
  const ledgers = (await api.get("/ledgers")) as { items?: Array<{ id: string }> };
  const items = ledgers.items ?? [];
  if (items.length === 1) return String(items[0].id);
  fail(
    "Missing --ledger-id and unable to infer default ledger.",
    {
      hint: "Provide --ledger-id explicitly or keep exactly one ledger in the system.",
      ledgers_count: items.length
    }
  );
}

export function output(argv: Arguments, payload: unknown): void {
  const format = (argv.outputFormat as string | undefined) ?? "json";
  if (format === "text" && typeof payload === "string") {
    printText(payload);
    return;
  }
  printJson(payload);
}

export function handleError(error: unknown, fallbackMessage: string): never {
  if (error instanceof ApiClientError) {
    let exitCode = 2;
    if (error.status === 0) exitCode = 1; // Network / unreachable
    else if (error.status >= 500) exitCode = 1; // Server fault
    else if (error.status === 401 || error.status === 403) exitCode = 3; // Auth failure
    else if (error.status === 422) exitCode = 4; // Validation failure
    fail(error.message, { status: error.status, payload: error.payload }, exitCode);
  }
  if (error instanceof Error) {
    fail(fallbackMessage, error.message);
  }
  fail(fallbackMessage, error);
}

export function requireValue(value: string | undefined, message: string): string {
  if (!value || !value.trim()) {
    fail(message);
  }
  return value;
}
