import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export interface StoredConfig {
  apiUrl?: string;
  token?: string;
}

export interface CliConfig {
  apiUrl: string;
  token?: string;
  configPath: string;
}

function resolveConfigPath(): string {
  const xdg = process.env.XDG_CONFIG_HOME;
  const base = xdg && xdg.trim() ? xdg : path.join(os.homedir(), ".config");
  return path.join(base, "vestry", "config.json");
}

function readStoredConfig(filePath: string): StoredConfig {
  try {
    if (!fs.existsSync(filePath)) {
      return {};
    }
    const content = fs.readFileSync(filePath, "utf-8");
    return JSON.parse(content) as StoredConfig;
  } catch {
    return {};
  }
}

export function loadCliConfig(overrides?: { apiUrl?: string; token?: string }): CliConfig {
  const configPath = resolveConfigPath();
  const stored = readStoredConfig(configPath);

  const apiUrl =
    overrides?.apiUrl ||
    process.env.VESTRY_API_URL ||
    stored.apiUrl ||
    "http://127.0.0.1:8000";

  const isLocalhost =
    apiUrl.includes("127.0.0.1") || apiUrl.includes("localhost");
  const token =
    overrides?.token ||
    process.env.VESTRY_API_TOKEN ||
    stored.token ||
    (isLocalhost ? "dev" : undefined);

  return {
    apiUrl: apiUrl.replace(/\/$/, ""),
    token,
    configPath
  };
}

export function saveStoredConfig(next: StoredConfig): string {
  const configPath = resolveConfigPath();
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  fs.writeFileSync(configPath, JSON.stringify(next, null, 2));
  return configPath;
}

export function clearStoredConfig(): string {
  const configPath = resolveConfigPath();
  if (fs.existsSync(configPath)) {
    fs.unlinkSync(configPath);
  }
  return configPath;
}

export function readStoredConfigPublic(): { configPath: string; config: StoredConfig } {
  const configPath = resolveConfigPath();
  return {
    configPath,
    config: readStoredConfig(configPath)
  };
}
