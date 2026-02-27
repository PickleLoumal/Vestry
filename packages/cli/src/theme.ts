import chalk from "chalk";

export const theme = {
  background: "#1a1a1a",
  surface: "#27272a",
  panel: "#3f3f46",
  primary: chalk.hex("#ffb000"),
  success: chalk.hex("#22c55e"),
  error: chalk.hex("#ef4444"),
  dim: chalk.hex("#71717a"),
  muted: chalk.hex("#a1a1aa"),
  text: chalk.hex("#f4f4f5"),
  inverse: chalk.bgHex("#ffb000").hex("#1a1a1a").bold,
  panelTitle: (s: string) => chalk.hex("#ffb000").bold(s),
  header: (s: string) => chalk.hex("#ffb000").bold(s.toUpperCase())
};
