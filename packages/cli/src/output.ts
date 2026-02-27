import { createInterface } from "node:readline/promises";
import { stdin, stdout } from "node:process";

export function printJson(payload: unknown): void {
  process.stdout.write(`${JSON.stringify(payload, null, 2)}\n`);
}

export function printText(text: string): void {
  process.stdout.write(`${text}\n`);
}

export function fail(message: string, details?: unknown, code = 1): never {
  const payload: Record<string, unknown> = { error: message };
  if (details !== undefined) payload.details = details;
  process.stderr.write(`${JSON.stringify(payload)}\n`);
  process.exit(code);
}

export async function confirmOrFail(action: string, yes?: boolean): Promise<void> {
  if (yes) return;
  const rl = createInterface({ input: stdin, output: stdout });
  try {
    const answer = (await rl.question(`${action}. Continue? [y/N] `)).trim().toLowerCase();
    if (answer !== "y" && answer !== "yes") {
      fail("Operation cancelled.");
    }
  } finally {
    rl.close();
  }
}

export function maskToken(token?: string): string {
  if (!token) return "<empty>";
  if (token.length <= 8) return "*".repeat(token.length);
  return `${token.slice(0, 4)}...${token.slice(-4)}`;
}
