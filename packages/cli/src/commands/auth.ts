import type { Argv } from "yargs";

import { clearStoredConfig, readStoredConfigPublic, saveStoredConfig } from "../config";
import { fail, maskToken, printJson } from "../output";

export function registerAuthCommands(yargs: Argv): Argv {
  return yargs.command(
    "auth <action>",
    "Manage API auth/token settings",
    (cmd) =>
      cmd
        .positional("action", {
          describe: "Auth action",
          choices: ["set", "show", "clear"] as const
        })
        .option("token", { type: "string", describe: "API bearer token" })
        .option("api-url", { type: "string", describe: "API base URL override" }),
    async (argv) => {
      try {
        const action = String(argv.action);
        if (action === "set") {
          const current = readStoredConfigPublic().config;
          const token = (argv.token as string | undefined) ?? current.token;
          const apiUrl = (argv.apiUrl as string | undefined) ?? current.apiUrl;
          if (!token && !apiUrl) {
            throw new Error("Provide --token and/or --api-url for auth set");
          }
          const configPath = saveStoredConfig({ token, apiUrl });
          printJson({ success: true, config_path: configPath, token: maskToken(token), api_url: apiUrl ?? null });
          return;
        }

        if (action === "show") {
          const { configPath, config } = readStoredConfigPublic();
          printJson({
            config_path: configPath,
            api_url: process.env.VESTRY_API_URL || config.apiUrl || "http://127.0.0.1:8000",
            token_source: process.env.VESTRY_API_TOKEN ? "env" : config.token ? "file" : "missing",
            token: maskToken(process.env.VESTRY_API_TOKEN || config.token)
          });
          return;
        }

        const configPath = clearStoredConfig();
        printJson({ success: true, config_path: configPath, cleared: true });
      } catch (error) {
        fail("Auth command failed.", error instanceof Error ? error.message : error);
      }
    }
  );
}
