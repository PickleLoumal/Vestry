import React from "react";
import { render } from "ink";
import yargs from "yargs";
import type { Arguments } from "yargs";
import { hideBin } from "yargs/helpers";

import { App } from "./app";
import { registerAccountCommands } from "./commands/account";
import { registerAuthCommands } from "./commands/auth";
import { registerBudgetCommands } from "./commands/budget";
import { registerCategoryCommands } from "./commands/category";
import { registerDiagCommands } from "./commands/diag";
import { registerImportCommands } from "./commands/import";
import { registerInstallmentCommands } from "./commands/installment";
import { registerLedgerCommands } from "./commands/ledger";
import { registerPiggyCommands } from "./commands/piggy";
import { registerResetCommands } from "./commands/reset";
import { registerSubscriptionCommands } from "./commands/subscription";
import { registerTransactionCommands } from "./commands/tx";
import { createApiFromArgv, handleError } from "./commands/runtime";

async function launchInteractive(argv: Arguments, initialCommand?: string): Promise<void> {
  const api = createApiFromArgv(argv);
  render(<App api={api} initialCommand={initialCommand} />);
}

async function main(): Promise<void> {
  const args = hideBin(process.argv);

  if (args[0]?.startsWith("/")) {
    const parser = yargs([])
      .option("api-url", { type: "string" })
      .option("token", { type: "string" })
      .option("output-format", { choices: ["json", "text"] as const });
    const argv = await parser.parse();
    await launchInteractive(argv, args.join(" "));
    return;
  }

  const cli = yargs(args)
    .scriptName("vestry")
    .parserConfiguration({ "camel-case-expansion": true })
    .option("api-url", { type: "string", describe: "API base URL" })
    .option("token", { type: "string", describe: "API bearer token" })
    .option("output-format", {
      choices: ["json", "text"] as const,
      describe: "Output format"
    })
    .command(
      "$0",
      "Interactive mode",
      (cmd) => cmd,
      async (argv) => {
        try {
          await launchInteractive(argv);
        } catch (error) {
          handleError(error, "Failed to launch CLI");
        }
      }
    )
    .middleware((argv) => {
      if (argv.apiUrl) process.env.VESTRY_API_URL = String(argv.apiUrl);
      if (argv.token) process.env.VESTRY_API_TOKEN = String(argv.token);
    })
    .strict()
    .help()
    .wrap(120);

  registerAuthCommands(cli);
  registerLedgerCommands(cli);
  registerAccountCommands(cli);
  registerTransactionCommands(cli);
  registerCategoryCommands(cli);
  registerBudgetCommands(cli);
  registerSubscriptionCommands(cli);
  registerInstallmentCommands(cli);
  registerPiggyCommands(cli);
  registerImportCommands(cli);
  registerResetCommands(cli);
  registerDiagCommands(cli);

  await cli.parseAsync();
}

void main();
