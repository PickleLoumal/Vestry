#!/usr/bin/env node

// src/index.tsx
import { render } from "ink";
import yargs from "yargs";
import { hideBin } from "yargs/helpers";

// src/interactive/app.tsx
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Box as Box2, Text as Text2, useApp, useInput } from "ink";
import TextInput from "ink-text-input";

// src/components/StatusBar.tsx
import { Box, Text } from "ink";

// src/theme.ts
import chalk from "chalk";
var theme = {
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
  panelTitle: (s) => chalk.hex("#ffb000").bold(s),
  header: (s) => chalk.hex("#ffb000").bold(s.toUpperCase())
};

// src/components/StatusBar.tsx
import { jsx, jsxs } from "react/jsx-runtime";
function StatusBar({ ledgerName, currency, connected, version, dateKey }) {
  const right = `${version} | ${connected ? "ONLINE" : "OFFLINE"}`;
  return /* @__PURE__ */ jsxs(Box, { justifyContent: "space-between", borderStyle: "single", borderColor: theme.panel, paddingX: 1, children: [
    /* @__PURE__ */ jsx(Text, { children: theme.primary(`LEDGER ${ledgerName} [${currency}]`) }),
    /* @__PURE__ */ jsx(Text, { children: theme.muted(dateKey) }),
    /* @__PURE__ */ jsx(Text, { children: connected ? theme.muted(right) : theme.error(right) })
  ] });
}

// src/components/TransactionTable.tsx
function renderTransactionRows(transactions) {
  const lines = [];
  lines.push("DATE         TYPE      AMOUNT        DESCRIPTION");
  lines.push("--------------------------------------------------------------");
  for (const tx of transactions) {
    const date = (tx.date ?? "").slice(0, 10).padEnd(12);
    const type = String(tx.type ?? "").slice(0, 8).toUpperCase().padEnd(10);
    const amount = Number(tx.amount ?? 0).toFixed(2).padStart(10);
    const description = String(tx.description ?? "").slice(0, 44);
    lines.push(`${date}${type}${amount}  ${description}`);
  }
  return lines;
}

// src/timezone.ts
function dateKeyInTimezone(date, timezone) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit"
  }).formatToParts(date);
  const value = (type) => parts.find((part) => part.type === type)?.value ?? "";
  return `${value("year")}-${value("month")}-${value("day")}`;
}

// src/interactive/app.tsx
import { jsx as jsx2, jsxs as jsxs2 } from "react/jsx-runtime";
var SLASH_COMMANDS = [
  { command: "/book", description: "Quick-add transaction", template: "/book " },
  { command: "/query", description: "Query transactions", template: "/query week" },
  { command: "/help", description: "Show command help", template: "/help" },
  { command: "/exit", description: "Exit terminal", template: "/exit" }
];
function extractAmountFromText(text) {
  const matches = text.match(/\d+(?:\.\d+)?/g);
  if (!matches || matches.length === 0) return 0;
  const last = Number(matches[matches.length - 1]);
  return Number.isFinite(last) ? last : 0;
}
function computeRange(scope, timezone) {
  const today = dateKeyInTimezone(/* @__PURE__ */ new Date(), timezone);
  const [year, month, day] = today.split("-").map(Number);
  const now = new Date(Date.UTC(year, month - 1, day));
  const normalized = scope.trim().toLowerCase();
  if (normalized === "today") {
    return { start: today, end: today, label: "today" };
  }
  if (normalized === "week") {
    const monday = new Date(now);
    const day2 = monday.getDay();
    const diff = day2 === 0 ? 6 : day2 - 1;
    monday.setDate(monday.getDate() - diff);
    return { start: monday.toISOString().slice(0, 10), end: today, label: "week" };
  }
  return { start: `${year}-${String(month).padStart(2, "0")}-01`, end: today, label: "month" };
}
function VestryInkApp({ api, initialCommand }) {
  const { exit } = useApp();
  const [input, setInput] = useState("");
  const [logs, setLogs] = useState([]);
  const [busy, setBusy] = useState(false);
  const [ledgers, setLedgers] = useState([]);
  const [ledgerId, setLedgerId] = useState(null);
  const [ledgerName, setLedgerName] = useState("Loading...");
  const [ledgerCurrency, setLedgerCurrency] = useState("\u2014");
  const [connected, setConnected] = useState(true);
  const [profileTimezone, setProfileTimezone] = useState(null);
  const [needLedgerSelect, setNeedLedgerSelect] = useState(false);
  const [ledgerSelectionIndex, setLedgerSelectionIndex] = useState(0);
  const [pendingBooking, setPendingBooking] = useState(null);
  const [slashSelection, setSlashSelection] = useState(0);
  const [commandPrefix, setCommandPrefix] = useState("");
  const logIdRef = useRef(0);
  const version = useMemo(() => "v0.1.0", []);
  const appendLine = useCallback((text) => {
    logIdRef.current += 1;
    setLogs((prev) => [...prev, { id: logIdRef.current, text }].slice(-120));
  }, []);
  const selectLedger = useCallback(
    (ledger) => {
      setLedgerId(ledger.id);
      setLedgerName(ledger.name);
      setLedgerCurrency(ledger.reporting_currency);
      setNeedLedgerSelect(false);
      appendLine(theme.success(`Using ledger: ${ledger.name}`));
    },
    [appendLine]
  );
  const slashMenu = useMemo(() => {
    if (commandPrefix) return [];
    const trimmed = input.trimStart();
    if (!trimmed.startsWith("/")) return [];
    const commandToken = trimmed.split(/\s+/)[0] ?? "/";
    const query = commandToken.slice(1).toLowerCase();
    const filtered = SLASH_COMMANDS.filter(
      (item) => item.command.slice(1).toLowerCase().includes(query)
    );
    return filtered.length > 0 ? filtered : SLASH_COMMANDS;
  }, [commandPrefix, input]);
  const slashMenuVisible = commandPrefix.length === 0 && input.trimStart().startsWith("/") && slashMenu.length > 0 && !needLedgerSelect && pendingBooking === null;
  useEffect(() => {
    if (slashSelection >= slashMenu.length) {
      setSlashSelection(0);
    }
  }, [slashMenu.length, slashSelection]);
  const applySlashSelection = useCallback((command) => {
    setCommandPrefix(`${command.command} `);
    setInput("");
  }, []);
  useInput((_value, key) => {
    if (needLedgerSelect && ledgers.length > 0) {
      if (key.upArrow) {
        setLedgerSelectionIndex((prev) => prev <= 0 ? ledgers.length - 1 : prev - 1);
        return;
      }
      if (key.downArrow) {
        setLedgerSelectionIndex((prev) => (prev + 1) % ledgers.length);
        return;
      }
      if (key.return) {
        const selected = ledgers[ledgerSelectionIndex];
        if (selected) {
          selectLedger(selected);
          setInput("");
        }
      }
      return;
    }
    if (key.escape) {
      if (commandPrefix) {
        setCommandPrefix("");
        setInput("");
        return;
      }
    }
    if (key.backspace && commandPrefix && input.length === 0) {
      setCommandPrefix("");
      return;
    }
    if (slashMenuVisible) {
      if (key.upArrow) {
        setSlashSelection((prev) => prev <= 0 ? slashMenu.length - 1 : prev - 1);
        return;
      }
      if (key.downArrow) {
        setSlashSelection((prev) => (prev + 1) % slashMenu.length);
        return;
      }
      if (key.tab) {
        const selected = slashMenu[slashSelection] ?? slashMenu[0];
        if (selected) {
          applySlashSelection(selected);
          return;
        }
      }
    }
  });
  const loadLedgers = useCallback(async () => {
    try {
      const payload = await api.get("/ledgers");
      const items = payload.items ?? [];
      setConnected(true);
      setLedgers(items);
      if (items.length === 0) {
        setLedgerName("No Ledger");
        appendLine(theme.error("No ledgers found. Create one with `vestry ledger create --name ...`."));
        return;
      }
      if (items.length === 1) {
        selectLedger(items[0]);
        return;
      }
      setNeedLedgerSelect(true);
      setLedgerSelectionIndex(0);
      setLedgerName("Select Ledger");
      appendLine(theme.primary("Multiple ledgers detected. Use \u2191/\u2193 and Enter to select."));
    } catch (error) {
      setConnected(false);
      setLedgerName("Offline");
      setLedgerCurrency("--");
      appendLine(theme.error(`Failed to load ledgers: ${String(error)}`));
    }
  }, [api, appendLine, selectLedger]);
  const runQuery = useCallback(
    async (scopeRaw) => {
      if (!ledgerId) {
        appendLine(theme.error("Select a ledger first."));
        return;
      }
      if (!profileTimezone) {
        appendLine(theme.error("User profile timezone is unavailable."));
        return;
      }
      const { start, end, label } = computeRange(scopeRaw || "month", profileTimezone);
      setBusy(true);
      appendLine(theme.muted(`Querying ${label} transactions...`));
      try {
        const payload = await api.get("/transactions/list", {
          query: {
            page: 1,
            limit: 200,
            start_date: start,
            end_date: end,
            ledger_id: ledgerId
          }
        });
        const txs = (payload.transactions ?? []).map((tx) => ({
          id: String(tx.id ?? ""),
          date: String(tx.date ?? tx.transaction_date ?? ""),
          type: String(tx.type ?? tx.transaction_type ?? ""),
          amount: Number(tx.amount ?? 0),
          description: String(tx.description ?? "")
        }));
        if (txs.length === 0) {
          appendLine(theme.muted(`No transactions found for ${label}.`));
          return;
        }
        for (const row of renderTransactionRows(txs)) {
          appendLine(theme.text(row));
        }
        let income = 0;
        let expense = 0;
        let transfer = 0;
        for (const tx of txs) {
          const t = tx.type.toLowerCase();
          if (t === "income" || t === "deposit") income += tx.amount;
          else if (t === "expense" || t === "withdrawal") expense += tx.amount;
          else if (t === "transfer") transfer += tx.amount;
        }
        const net = income - expense;
        appendLine(theme.muted(`Rows: ${payload.total ?? txs.length}`));
        appendLine(
          `${theme.error(`EXPENSE ${expense.toFixed(2)}`)}    ${theme.success(`INCOME ${income.toFixed(2)}`)}    ${net >= 0 ? theme.success(`NET ${net.toFixed(2)}`) : theme.error(`NET ${net.toFixed(2)}`)}    ${theme.muted(`TRANSFER ${transfer.toFixed(2)}`)}`
        );
      } catch (error) {
        appendLine(theme.error(`Query failed: ${String(error)}`));
      } finally {
        setBusy(false);
      }
    },
    [api, appendLine, ledgerId, profileTimezone]
  );
  const runBook = useCallback(
    async (text) => {
      if (!ledgerId) {
        appendLine(theme.error("Select a ledger first."));
        return;
      }
      if (!profileTimezone) {
        appendLine(theme.error("User profile timezone is unavailable."));
        return;
      }
      setBusy(true);
      appendLine(theme.muted(`Parsing: ${text}`));
      try {
        const parsed = await api.post("/transactions/parse", {
          query: { ledger_id: ledgerId },
          body: { text, ledger_id: ledgerId }
        });
        const parsedType = parsed.type || "expense";
        let parsedAmount = Number(parsed.amount || 0);
        if (parsedAmount <= 0) {
          parsedAmount = extractAmountFromText(text);
        }
        if (parsedAmount <= 0) {
          appendLine(theme.error("Unable to infer amount. Try: /book lunch 50"));
          return;
        }
        const accountOptions = await api.get("/transactions/accounts/for-type", {
          query: {
            transaction_type: parsedType,
            ledger_id: ledgerId
          }
        });
        const sourceCandidates = accountOptions.source_accounts ?? [];
        const destinationCandidates = accountOptions.destination_accounts ?? [];
        let sourceAccountId = parsed.source_account_id || sourceCandidates[0]?.id || null;
        let destinationAccountId = null;
        if (parsedType === "transfer") {
          destinationAccountId = destinationCandidates.find((item) => item.id !== sourceAccountId)?.id ?? destinationCandidates[0]?.id ?? null;
        }
        if (!sourceAccountId) {
          appendLine(theme.error("Unable to determine source account. Use `tx create` for manual mode."));
          return;
        }
        const sourceMeta = sourceCandidates.find((item) => item.id === sourceAccountId);
        const sourceName = sourceMeta?.name ?? sourceAccountId;
        const sourceCurrency = sourceMeta?.currency_code ?? ledgerCurrency;
        const payload = {
          type: parsedType,
          amount: parsedAmount,
          description: parsed.description || text,
          date: parsed.date || dateKeyInTimezone(/* @__PURE__ */ new Date(), profileTimezone),
          source_account_id: sourceAccountId,
          destination_account_id: destinationAccountId,
          category_name: parsed.category_name || null,
          tags: [],
          notes: null
        };
        setPendingBooking({
          payload,
          sourceAccountName: sourceName,
          currency: sourceCurrency
        });
        appendLine(theme.panelTitle("Transaction Preview"));
        appendLine(theme.muted(`  Ledger: ${ledgerName}`));
        appendLine(theme.muted(`  Type: ${payload.type}`));
        appendLine(theme.muted(`  Amount: ${sourceCurrency} ${payload.amount.toFixed(2)}`));
        appendLine(theme.muted(`  Description: ${payload.description}`));
        appendLine(theme.muted(`  Account: ${sourceName}`));
        appendLine(theme.muted(`  Category: ${payload.category_name ?? "-"}`));
        appendLine(theme.muted(`  Date: ${payload.date}`));
        appendLine(theme.primary("Confirm booking? (y/n)"));
      } catch (error) {
        appendLine(theme.error(`Book parse failed: ${String(error)}`));
      } finally {
        setBusy(false);
      }
    },
    [api, appendLine, ledgerCurrency, ledgerId, ledgerName, profileTimezone]
  );
  const handleBookingConfirmation = useCallback(
    async (answer) => {
      const pending = pendingBooking;
      if (!pending) return;
      const normalized = answer.trim().toLowerCase();
      if (!["y", "yes", "n", "no"].includes(normalized)) {
        appendLine(theme.muted("Please answer with y or n."));
        return;
      }
      if (normalized === "n" || normalized === "no") {
        setPendingBooking(null);
        appendLine(theme.muted("Booking cancelled."));
        return;
      }
      setBusy(true);
      try {
        await api.post("/transactions", {
          query: { ledger_id: ledgerId },
          body: pending.payload
        });
        appendLine(
          `${theme.success("\u2713 booked")} ${pending.payload.description} ${pending.currency} ${pending.payload.amount.toFixed(2)}`
        );
      } catch (error) {
        appendLine(theme.error(`Create failed: ${String(error)}`));
      } finally {
        setPendingBooking(null);
        setBusy(false);
      }
    },
    [api, appendLine, ledgerId, pendingBooking]
  );
  const runCommand = useCallback(
    async (line) => {
      const trimmed = line.trim();
      if (!trimmed) return;
      appendLine(theme.dim(`> ${trimmed}`));
      if (needLedgerSelect) {
        const idx = Number.parseInt(trimmed, 10);
        if (Number.isNaN(idx) || idx < 1 || idx > ledgers.length) {
          appendLine(theme.error("Invalid ledger index. Use \u2191/\u2193 + Enter, or input a valid number."));
          return;
        }
        const selected = ledgers[idx - 1];
        if (selected) {
          selectLedger(selected);
        }
        return;
      }
      if (pendingBooking) {
        await handleBookingConfirmation(trimmed);
        return;
      }
      if (trimmed.startsWith("/")) {
        const [command, ...restParts] = trimmed.split(/\s+/);
        const rest = restParts.join(" ").trim();
        if (command === "/help") {
          appendLine(theme.panelTitle("Commands"));
          appendLine(theme.muted("  /book <desc> [amount]      Quick-add transaction"));
          appendLine(theme.muted("  /query [today|week|month]  Query transactions"));
          appendLine(theme.muted("  /help                      Show help"));
          appendLine(theme.muted("  /exit                      Quit terminal"));
          return;
        }
        if (command === "/exit" || command === "/quit") {
          exit();
          return;
        }
        if (command === "/query") {
          await runQuery(rest || "month");
          return;
        }
        if (command === "/book") {
          if (!rest) {
            appendLine(theme.error("Usage: /book <description> [amount]"));
            return;
          }
          await runBook(rest);
          return;
        }
        appendLine(theme.error(`Unknown command: ${command}`));
        return;
      }
      await runBook(trimmed);
    },
    [appendLine, exit, handleBookingConfirmation, ledgers, needLedgerSelect, pendingBooking, runBook, runQuery, selectLedger]
  );
  useEffect(() => {
    appendLine(theme.panelTitle("VESTRY TERMINAL"));
    appendLine(theme.muted("Type /help. Press / to open command menu."));
    void loadLedgers();
    void api.get("/auth/me").then((value) => {
      const timezone = value.timezone?.trim();
      if (timezone) setProfileTimezone(timezone);
    }).catch((error) => appendLine(theme.error(`Failed to load profile timezone: ${String(error)}`)));
  }, [api, appendLine, loadLedgers]);
  useEffect(() => {
    if (initialCommand) {
      void runCommand(initialCommand);
    }
  }, [initialCommand, runCommand]);
  return /* @__PURE__ */ jsxs2(Box2, { flexDirection: "column", children: [
    /* @__PURE__ */ jsx2(
      StatusBar,
      {
        ledgerName,
        currency: ledgerCurrency,
        connected,
        version,
        dateKey: profileTimezone ? dateKeyInTimezone(/* @__PURE__ */ new Date(), profileTimezone) : "---- -- --"
      }
    ),
    /* @__PURE__ */ jsxs2(Box2, { borderStyle: "single", borderColor: theme.panel, flexDirection: "column", marginTop: 1, paddingX: 1, children: [
      /* @__PURE__ */ jsx2(Text2, { children: theme.panelTitle("OUTPUT") }),
      logs.map((entry, idx) => /* @__PURE__ */ jsx2(Text2, { children: entry.text }, `${entry.id}-${idx}`))
    ] }),
    needLedgerSelect && /* @__PURE__ */ jsxs2(
      Box2,
      {
        borderStyle: "single",
        borderColor: theme.panel,
        flexDirection: "column",
        marginTop: 1,
        paddingX: 1,
        children: [
          /* @__PURE__ */ jsx2(Text2, { children: theme.panelTitle("LEDGER PICKER") }),
          ledgers.map((ledger, idx) => {
            const row = `${idx + 1}. ${ledger.name} [${ledger.reporting_currency}]`;
            return /* @__PURE__ */ jsx2(Text2, { children: idx === ledgerSelectionIndex ? theme.inverse(row) : theme.muted(row) }, `${ledger.id}-${idx}`);
          }),
          /* @__PURE__ */ jsx2(Text2, { children: theme.dim("Use \u2191/\u2193 + Enter, or type a number then Enter.") })
        ]
      }
    ),
    /* @__PURE__ */ jsxs2(Box2, { borderStyle: "single", borderColor: theme.panel, marginTop: 1, paddingX: 1, children: [
      /* @__PURE__ */ jsx2(Text2, { children: busy ? theme.dim("(busy) ") : theme.primary("vestry> ") }),
      commandPrefix ? /* @__PURE__ */ jsx2(Text2, { children: theme.muted(commandPrefix) }) : null,
      /* @__PURE__ */ jsx2(
        TextInput,
        {
          value: input,
          onChange: setInput,
          onSubmit: (value) => {
            const trimmed = value.trim();
            if (slashMenuVisible && commandPrefix.length === 0) {
              const token = trimmed.split(/\s+/)[0] ?? "";
              const hasArgs = trimmed.split(/\s+/).length > 1;
              const exact = SLASH_COMMANDS.find((item) => item.command === token);
              if (!hasArgs && (token === "/" || exact)) {
                const selected = exact ?? slashMenu[slashSelection] ?? slashMenu[0];
                if (selected) {
                  applySlashSelection(selected);
                  return;
                }
              }
            }
            const baseCommand = commandPrefix.trim();
            if (commandPrefix && trimmed.length === 0) {
              if (baseCommand === "/help" || baseCommand === "/query" || baseCommand === "/exit") {
                setInput("");
                setCommandPrefix("");
                void runCommand(baseCommand);
              }
              return;
            }
            setInput("");
            const merged = `${commandPrefix}${trimmed}`.trim();
            setCommandPrefix("");
            if (!merged) return;
            void runCommand(merged);
          }
        }
      )
    ] }),
    slashMenuVisible && /* @__PURE__ */ jsx2(
      Box2,
      {
        borderStyle: "single",
        borderColor: theme.panel,
        flexDirection: "column",
        marginLeft: 8,
        paddingX: 1,
        children: slashMenu.map((item, idx) => {
          const label = `${item.command.padEnd(8)}  ${item.description}`;
          return /* @__PURE__ */ jsx2(Text2, { children: idx === slashSelection ? theme.inverse(label) : theme.muted(label) }, item.command);
        })
      }
    )
  ] });
}

// src/app.tsx
import { jsx as jsx3 } from "react/jsx-runtime";
function App(props) {
  return /* @__PURE__ */ jsx3(VestryInkApp, { ...props });
}

// src/output.ts
import { createInterface } from "node:readline/promises";
import { stdin, stdout } from "node:process";
function printJson(payload) {
  process.stdout.write(`${JSON.stringify(payload, null, 2)}
`);
}
function printText(text) {
  process.stdout.write(`${text}
`);
}
function fail(message, details, code = 1) {
  const payload = { error: message };
  if (details !== void 0) payload.details = details;
  process.stderr.write(`${JSON.stringify(payload)}
`);
  process.exit(code);
}
async function confirmOrFail(action, yes) {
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
function maskToken(token) {
  if (!token) return "<empty>";
  if (token.length <= 8) return "*".repeat(token.length);
  return `${token.slice(0, 4)}...${token.slice(-4)}`;
}

// src/api/client.ts
import fs from "node:fs";
import createClient from "openapi-fetch";
var isRecord = (value) => typeof value === "object" && value !== null;
var requireRecord = (value, event) => {
  if (!isRecord(value)) {
    throw new Error(`SSE ${event} payload must be a JSON object`);
  }
  return value;
};
var requireString = (value, field, event, allowEmpty = false) => {
  if (typeof value !== "string" || !allowEmpty && value.length === 0) {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};
var requireEnum = (value, allowed, field, event) => {
  if (typeof value !== "string" || !allowed.includes(value)) {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};
var optionalString = (value) => typeof value === "string" ? value : null;
var requireNumber = (value, field, event) => {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};
var requireInteger = (value, field, event) => {
  const parsed = requireNumber(value, field, event);
  if (!Number.isInteger(parsed) || parsed < 0) {
    throw new Error(`SSE ${event} payload has invalid ${field}`);
  }
  return parsed;
};
var requireBoolean = (value, field, event) => {
  if (typeof value !== "boolean") {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};
var requireArray = (value, field, event) => {
  if (!Array.isArray(value)) {
    throw new Error(`SSE ${event} payload missing ${field}`);
  }
  return value;
};
var requireHash = (value, field, event) => {
  const hash = requireString(value, field, event);
  if (!/^[a-f0-9]{64}$/.test(hash)) {
    throw new Error(`SSE ${event} payload has invalid ${field}`);
  }
  return hash;
};
var requireStringArray = (value, field, event) => requireArray(value, field, event).map(
  (entry, index) => requireString(entry, `${field}[${index}]`, event)
);
var rejectField = (record, field, event) => {
  if (field in record) {
    throw new Error(`SSE ${event} payload contains removed field ${field}`);
  }
};
var splitSseFrames = (buffer) => {
  const frames = [];
  let normalized = buffer.replace(/\r\n/g, "\n");
  let separatorIndex = normalized.indexOf("\n\n");
  while (separatorIndex >= 0) {
    frames.push(normalized.slice(0, separatorIndex));
    normalized = normalized.slice(separatorIndex + 2);
    separatorIndex = normalized.indexOf("\n\n");
  }
  return { frames, remaining: normalized };
};
var parseSseFrame = (rawFrame) => {
  const lines = rawFrame.split("\n").map((line) => line.trimEnd()).filter((line) => !line.startsWith(":"));
  if (lines.length === 0) {
    return null;
  }
  let event = "message";
  const dataLines = [];
  for (const line of lines) {
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
      continue;
    }
    if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trimStart());
    }
  }
  if (!dataLines.length) {
    return null;
  }
  return { event, data: dataLines.join("\n") };
};
var validateRuntimeBase = (record, event) => {
  if (record.event !== event) {
    throw new Error(`SSE ${event} payload event mismatch`);
  }
  requireString(record.run_id, "run_id", event);
  requireInteger(record.sequence, "sequence", event);
  if (record.node !== null && typeof record.node !== "string") {
    throw new Error(`SSE ${event} payload has invalid node`);
  }
};
var validateInline = (value, event) => {
  const inline = requireRecord(value, event);
  requireString(inline.node_id, "document.blocks[].inlines[].node_id", event);
  const type = requireEnum(
    inline.type,
    [
      "text",
      "link",
      "inline_math",
      "soft_break",
      "hard_break",
      "evidence_value",
      "citation"
    ],
    "document.blocks[].inlines[].type",
    event
  );
  if (type === "text" || type === "link") {
    requireString(inline.text, "document.blocks[].inlines[].text", event, true);
    requireArray(inline.marks, "document.blocks[].inlines[].marks", event);
  }
  if (type === "link") {
    requireString(inline.href, "document.blocks[].inlines[].href", event);
  }
  if (type === "inline_math") {
    requireString(inline.value, "document.blocks[].inlines[].value", event, true);
  }
  if (type === "evidence_value") {
    requireString(inline.mention_id, "document evidence mention_id", event);
    requireString(inline.evidence_id, "document evidence evidence_id", event);
    requireString(inline.claim_id, "document evidence claim_id", event);
    requireString(inline.edge_id, "document evidence edge_id", event);
    requireArray(inline.marks, "document evidence marks", event);
  }
  if (type === "citation") {
    requireString(inline.mention_id, "document citation mention_id", event);
    requireStringArray(inline.evidence_ids, "document citation evidence_ids", event);
    requireString(inline.claim_id, "document citation claim_id", event);
    requireString(inline.edge_id, "document citation edge_id", event);
  }
};
var validateTableCell = (value, event) => {
  const cell = requireRecord(value, event);
  requireString(cell.cell_id, "document table cell_id", event);
  requireArray(cell.inlines, "document table inlines", event).forEach(
    (inline) => validateInline(inline, event)
  );
};
var validateAnswerBlock = (value, event) => {
  const block = requireRecord(value, event);
  requireString(block.block_id, "document.blocks[].block_id", event);
  const type = requireEnum(
    block.type,
    [
      "paragraph",
      "heading",
      "code_block",
      "math_block",
      "thematic_break",
      "notice",
      "artifact_ref",
      "proposal_ref",
      "table",
      "list",
      "blockquote"
    ],
    "document.blocks[].type",
    event
  );
  if (type === "paragraph" || type === "heading" || type === "notice") {
    requireArray(block.inlines, "document.blocks[].inlines", event).forEach(
      (inline) => validateInline(inline, event)
    );
  }
  if (type === "heading") {
    const level = requireInteger(block.level, "document heading level", event);
    if (level < 1 || level > 6) {
      throw new Error(`SSE ${event} payload has invalid document heading level`);
    }
  }
  if (type === "code_block" || type === "math_block") {
    requireString(block.value, "document block value", event, true);
  }
  if (type === "artifact_ref") {
    requireString(block.artifact_id, "document artifact_id", event);
  }
  if (type === "proposal_ref") {
    requireString(block.group_id, "document group_id", event);
  }
  if (type === "table") {
    requireArray(block.header, "document table header", event).forEach(
      (cell) => validateTableCell(cell, event)
    );
    requireArray(block.rows, "document table rows", event).forEach(
      (row) => requireArray(row, "document table row", event).forEach(
        (cell) => validateTableCell(cell, event)
      )
    );
  }
  if (type === "list") {
    requireBoolean(block.ordered, "document list ordered", event);
    requireArray(block.items, "document list items", event).forEach((value2) => {
      const item = requireRecord(value2, event);
      requireString(item.item_id, "document list item_id", event);
      requireArray(item.blocks, "document list blocks", event).forEach(
        (child) => validateAnswerBlock(child, event)
      );
    });
  }
  if (type === "blockquote") {
    requireArray(block.blocks, "document blockquote blocks", event).forEach(
      (child) => validateAnswerBlock(child, event)
    );
  }
};
var toAnswerDocument = (value, event) => {
  const document = requireRecord(value, event);
  if (document.schema_version !== 1) {
    throw new Error(`SSE ${event} payload has unsupported document schema_version`);
  }
  requireString(document.document_id, "document.document_id", event);
  const revision = requireInteger(document.revision, "document.revision", event);
  if (revision < 1) {
    throw new Error(`SSE ${event} payload has invalid document.revision`);
  }
  requireEnum(document.visibility, ["user", "transient"], "document.visibility", event);
  requireArray(document.blocks, "document.blocks", event).forEach(
    (block) => validateAnswerBlock(block, event)
  );
  requireString(document.plain_text, "document.plain_text", event, true);
  requireHash(document.digest, "document.digest", event);
  return document;
};
var toAttributionGraph = (value, event) => {
  const graph = requireRecord(value, event);
  if (graph.schema_version !== 1) {
    throw new Error(`SSE ${event} payload has unsupported attribution schema_version`);
  }
  requireString(graph.graph_id, "attribution.graph_id", event);
  requireString(graph.run_id, "attribution.run_id", event);
  requireString(graph.session_id, "attribution.session_id", event);
  requireString(graph.document_id, "attribution.document_id", event);
  const revision = requireInteger(graph.revision, "attribution.revision", event);
  if (revision < 1) {
    throw new Error(`SSE ${event} payload has invalid attribution.revision`);
  }
  for (const field of [
    "sources",
    "evidence",
    "evidence_spans",
    "claims",
    "answer_spans",
    "edges",
    "assessments",
    "formulas",
    "issues",
    "metrics"
  ]) {
    requireArray(graph[field], `attribution.${field}`, event);
  }
  requireHash(graph.graph_hash, "attribution.graph_hash", event);
  return graph;
};
var validateAttributedAnswer = (document, attribution, runId, event) => {
  if (document.document_id !== attribution.document_id) {
    throw new Error(`SSE ${event} document and attribution ids differ`);
  }
  if (document.revision !== attribution.revision) {
    throw new Error(`SSE ${event} document and attribution revisions differ`);
  }
  if (runId !== attribution.run_id) {
    throw new Error(`SSE ${event} run_id and attribution.run_id differ`);
  }
};
var toArtifactPayload = (value, event) => {
  const artifact = requireRecord(value, event);
  requireString(artifact.artifact_id, "artifact.artifact_id", event);
  requireEnum(
    artifact.kind,
    ["table", "chart", "json", "markdown", "text", "formula", "timeseries", "other"],
    "artifact.kind",
    event
  );
  requireString(artifact.mime_type, "artifact.mime_type", event);
  if (!("data" in artifact)) {
    throw new Error(`SSE ${event} payload missing artifact.data`);
  }
  requireStringArray(artifact.source_ids, "artifact.source_ids", event);
  requireRecord(artifact.metadata, event);
  return artifact;
};
var toRunOutput = (value, runId) => {
  const event = "run_completed";
  const output2 = requireRecord(value, event);
  const document = toAnswerDocument(output2.document, event);
  const attribution = toAttributionGraph(output2.attribution, event);
  validateAttributedAnswer(document, attribution, runId, event);
  requireArray(output2.artifacts, "output.artifacts", event).forEach(
    (artifact) => toArtifactPayload(artifact, event)
  );
  if (output2.usage !== null) {
    const usage = requireRecord(output2.usage, event);
    requireInteger(usage.input_tokens, "output.usage.input_tokens", event);
    requireInteger(usage.cached_input_tokens, "output.usage.cached_input_tokens", event);
    requireInteger(usage.output_tokens, "output.usage.output_tokens", event);
    requireInteger(usage.reasoning_tokens, "output.usage.reasoning_tokens", event);
  }
  if (output2.duration_ms !== null) {
    requireInteger(output2.duration_ms, "output.duration_ms", event);
  }
  if (output2.provider_model !== null) {
    requireString(output2.provider_model, "output.provider_model", event);
  }
  return output2;
};
var validateToolDisplay = (value, event) => {
  if (value === null) return;
  const display = requireRecord(value, event);
  if (display.schema_version !== 2) {
    throw new Error(`SSE ${event} payload has unsupported display schema_version`);
  }
  requireString(display.user_facing_name, "display.user_facing_name", event);
  requireString(display.group, "display.group", event);
  requireEnum(
    display.capability_kind,
    ["skill", "read", "search", "command", "analysis", "action"],
    "display.capability_kind",
    event
  );
  requireEnum(
    display.interaction_kind,
    ["none", "question", "permission", "proposal"],
    "display.interaction_kind",
    event
  );
  requireEnum(
    display.activity_surface,
    ["work", "interaction", "answer_body"],
    "display.activity_surface",
    event
  );
  requireEnum(
    display.result_surface,
    ["work", "interaction", "answer_body"],
    "display.result_surface",
    event
  );
};
var toAnalysisSseEvent = (event, payload) => {
  const record = requireRecord(payload, event);
  validateRuntimeBase(record, event);
  const envelope = () => ({
    event: record.event,
    data: record
  });
  switch (event) {
    case "run_started":
      rejectField(record, "graph", event);
      requireString(record.input, "input", event);
      requireRecord(record.metadata, event);
      return envelope();
    case "work_update":
      requireString(record.item_id, "item_id", event);
      requireInteger(record.provider_turn, "provider_turn", event);
      requireEnum(record.state, ["working"], "state", event);
      requireEnum(record.label_key, ["working"], "label_key", event);
      requireStringArray(record.related_call_ids, "related_call_ids", event);
      requireEnum(record.source, ["runtime_policy"], "source", event);
      return envelope();
    case "work_activity":
      requireString(record.item_id, "item_id", event);
      requireEnum(
        record.activity_key,
        [
          "preparing",
          "reviewing_context",
          "matching_capabilities",
          "assembling_context",
          "preparing_verification",
          "starting_analysis"
        ],
        "activity_key",
        event
      );
      requireEnum(record.status, ["started", "completed"], "status", event);
      if (record.duration_ms !== null) {
        requireInteger(record.duration_ms, "duration_ms", event);
      }
      requireRecord(record.metadata, event);
      requireEnum(record.source, ["orchestrator"], "source", event);
      return envelope();
    case "retrieval":
      requireEnum(
        record.source,
        ["memory", "knowledge", "success_cases", "domain_knowledge", "web", "market", "ledger", "skill", "other"],
        "source",
        event
      );
      requireString(record.query, "query", event);
      requireArray(record.items, "items", event);
      return envelope();
    case "tool_call":
      requireString(record.call_id, "call_id", event);
      requireString(record.tool_name, "tool_name", event);
      requireRecord(record.arguments, event);
      validateToolDisplay(record.display, event);
      return envelope();
    case "tool_permission_request":
      requireString(record.call_id, "call_id", event);
      requireString(record.tool_name, "tool_name", event);
      requireRecord(record.arguments, event);
      validateToolDisplay(record.display, event);
      return envelope();
    case "tool_permission_resolved":
      requireString(record.call_id, "call_id", event);
      requireString(record.tool_name, "tool_name", event);
      requireEnum(record.decision, ["allow", "ask", "deny", "passthrough"], "decision", event);
      validateToolDisplay(record.display, event);
      return envelope();
    case "tool_result":
      rejectField(record, "provenance", event);
      rejectField(record, "evidence", event);
      requireString(record.call_id, "call_id", event);
      requireString(record.tool_name, "tool_name", event);
      requireEnum(record.status, ["success", "error"], "status", event);
      requireArray(record.artifacts, "artifacts", event).forEach(
        (artifact) => toArtifactPayload(artifact, event)
      );
      validateToolDisplay(record.display, event);
      return envelope();
    case "verification":
      rejectField(record, "provenance", event);
      rejectField(record, "evidence", event);
      requireString(record.verifier, "verifier", event);
      requireEnum(record.status, ["passed", "flagged", "failed"], "status", event);
      requireString(record.summary, "summary", event);
      requireHash(record.graph_hash, "graph_hash", event);
      requireArray(record.issues, "issues", event);
      requireInteger(record.checked_claim_count, "checked_claim_count", event);
      requireInteger(record.checked_mention_count, "checked_mention_count", event);
      requireInteger(record.checked_formula_count, "checked_formula_count", event);
      return envelope();
    case "reasoning_delta":
      requireString(record.delta, "delta", event, true);
      return envelope();
    case "reasoning":
      requireInteger(record.reasoning_tokens, "reasoning_tokens", event);
      return envelope();
    case "assistant_message_started":
      requireString(record.item_id, "item_id", event);
      requireEnum(record.phase, ["commentary"], "phase", event);
      requireInteger(record.output_index, "output_index", event);
      return envelope();
    case "assistant_message_delta":
      requireString(record.item_id, "item_id", event);
      requireEnum(record.phase, ["commentary"], "phase", event);
      requireInteger(record.output_index, "output_index", event);
      requireString(record.delta, "delta", event, true);
      return envelope();
    case "assistant_message":
      requireString(record.item_id, "item_id", event);
      requireEnum(record.phase, ["commentary"], "phase", event);
      requireInteger(record.output_index, "output_index", event);
      requireString(record.text, "text", event);
      return envelope();
    case "answer_document": {
      const document = toAnswerDocument(record.document, event);
      const attribution = toAttributionGraph(record.attribution, event);
      validateAttributedAnswer(
        document,
        attribution,
        requireString(record.run_id, "run_id", event),
        event
      );
      return envelope();
    }
    case "artifact":
      rejectField(record, "provenance", event);
      toArtifactPayload(record.artifact, event);
      return envelope();
    case "run_completed":
      toRunOutput(record.output, requireString(record.run_id, "run_id", event));
      return envelope();
    case "run_failed": {
      const errorRecord = requireRecord(record.error, event);
      requireString(errorRecord.message, "error.message", event);
      requireBoolean(errorRecord.retryable, "error.retryable", event);
      requireRecord(errorRecord.details, event);
      return envelope();
    }
    default:
      return null;
  }
};
var parseAnalysisSseFrame = (rawFrame) => {
  const parsedFrame = parseSseFrame(rawFrame);
  if (!parsedFrame) {
    return null;
  }
  let payload;
  try {
    payload = JSON.parse(parsedFrame.data);
  } catch {
    return null;
  }
  if (!isRecord(payload)) {
    return null;
  }
  const payloadEvent = optionalString(payload.event);
  if (!payloadEvent) {
    return null;
  }
  if (parsedFrame.event && parsedFrame.event !== payloadEvent) {
    return null;
  }
  try {
    return toAnalysisSseEvent(payloadEvent, payload);
  } catch {
    return null;
  }
};
function parseAnalysisSseFrames(buffer) {
  const { frames, remaining } = splitSseFrames(buffer);
  const events = [];
  for (const frame of frames) {
    const parsed = parseAnalysisSseFrame(frame);
    if (parsed) {
      events.push(parsed);
    }
  }
  return { events, remaining };
}
var ApiClientError = class extends Error {
  status;
  payload;
  constructor(status, message, payload) {
    super(message);
    this.status = status;
    this.payload = payload;
    this.name = "ApiClientError";
  }
};
var ApiClient = class {
  config;
  client;
  constructor(config) {
    this.config = config;
    this.client = createClient({
      baseUrl: config.apiUrl,
      headers: this.buildHeaders()
    });
  }
  getConfig() {
    return this.config;
  }
  buildHeaders(extra, options) {
    const headers = {};
    if (options?.json !== false) {
      headers["Content-Type"] = "application/json";
    }
    if (this.config.token) {
      headers.Authorization = `Bearer ${this.config.token}`;
    }
    return { ...headers, ...extra || {} };
  }
  adminMutationHeaders(path2) {
    return path2 === "/admin" || path2.startsWith("/admin/") ? { "X-Vestry-Admin": "1" } : void 0;
  }
  toErrorMessage(status, payload) {
    if (typeof payload === "object" && payload !== null && "detail" in payload) {
      return String(payload.detail);
    }
    return `API Error ${status}`;
  }
  toNetworkError(error) {
    const detail = error instanceof Error ? error.message : String(error);
    return new ApiClientError(0, "Network request failed. Verify API URL and server availability.", {
      detail
    });
  }
  async execute(fn) {
    try {
      return await fn();
    } catch (error) {
      if (error instanceof ApiClientError) {
        throw error;
      }
      throw this.toNetworkError(error);
    }
  }
  ensureAuth() {
    if (!this.config.token) {
      throw new ApiClientError(
        401,
        "Missing API token. Set VESTRY_API_TOKEN or run `vestry auth set --token <token>`."
      );
    }
  }
  async get(path2, options) {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.GET(path2, {
        params: {
          query: options?.query ?? {},
          path: options?.path ?? {}
        }
      });
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }
  async post(path2, options) {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.POST(path2, {
        params: {
          query: options?.query ?? {},
          path: options?.path ?? {}
        },
        headers: this.buildHeaders(this.adminMutationHeaders(path2)),
        body: options?.body
      });
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }
  async put(path2, options) {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.PUT(path2, {
        params: {
          query: options?.query ?? {},
          path: options?.path ?? {}
        },
        headers: this.buildHeaders(this.adminMutationHeaders(path2)),
        body: options?.body
      });
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }
  async patch(path2, options) {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.PATCH(path2, {
        params: {
          query: options?.query ?? {},
          path: options?.path ?? {}
        },
        headers: this.buildHeaders(this.adminMutationHeaders(path2)),
        body: options?.body
      });
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }
  async delete(path2, options) {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.DELETE(path2, {
        params: {
          query: options?.query ?? {},
          path: options?.path ?? {}
        },
        headers: this.buildHeaders(this.adminMutationHeaders(path2))
      });
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return data;
    });
  }
  async postMultipart(path2, fileField, filePath, fields, extraHeaders) {
    this.ensureAuth();
    return this.execute(async () => {
      const form = new FormData();
      const blob = new Blob([fs.readFileSync(filePath)]);
      form.append(fileField, blob, filePath.split("/").pop() ?? "upload.csv");
      for (const [key, value] of Object.entries(fields ?? {})) {
        form.append(key, value);
      }
      const headers = this.buildHeaders(this.adminMutationHeaders(path2), { json: false });
      if (extraHeaders) {
        for (const [key, value] of Object.entries(extraHeaders)) {
          headers[key] = value;
        }
      }
      const response = await fetch(`${this.config.apiUrl}${path2}`, {
        method: "POST",
        headers,
        body: form
      });
      const payload = await response.json().catch(async () => ({ detail: await response.text() }));
      if (!response.ok) {
        throw new ApiClientError(response.status, this.toErrorMessage(response.status, payload), payload);
      }
      return payload;
    });
  }
  async streamNdjson(path2, body, onChunk) {
    this.ensureAuth();
    await this.execute(async () => {
      const response = await fetch(`${this.config.apiUrl}${path2}`, {
        method: "POST",
        headers: this.buildHeaders(),
        body: JSON.stringify(body)
      });
      if (!response.ok) {
        const payload = await response.text().catch(() => "");
        throw new ApiClientError(response.status, payload || `API Error ${response.status}`);
      }
      if (!response.body) {
        throw new ApiClientError(500, "Streaming response had no body");
      }
      const decoder = new TextDecoder();
      const reader = response.body.getReader();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) continue;
          try {
            onChunk(JSON.parse(trimmed));
          } catch {
            onChunk({ type: "raw", data: trimmed });
          }
        }
      }
      const tail = buffer.trim();
      if (tail) {
        try {
          onChunk(JSON.parse(tail));
        } catch {
          onChunk({ type: "raw", data: tail });
        }
      }
    });
  }
  async streamSse(path2, body, onEvent) {
    this.ensureAuth();
    await this.execute(async () => {
      const response = await fetch(`${this.config.apiUrl}${path2}`, {
        method: "POST",
        headers: this.buildHeaders({ Accept: "text/event-stream" }),
        body: JSON.stringify(body)
      });
      if (!response.ok) {
        const payload = await response.text().catch(() => "");
        throw new ApiClientError(response.status, payload || `API Error ${response.status}`);
      }
      if (!response.body) {
        throw new ApiClientError(500, "Streaming response had no body");
      }
      const decoder = new TextDecoder();
      const reader = response.body.getReader();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          buffer += decoder.decode();
          const parsed2 = parseAnalysisSseFrames(buffer);
          buffer = parsed2.remaining;
          for (const event of parsed2.events) {
            onEvent(event);
          }
          const tail = buffer.trim();
          if (tail) {
            const lastEvent = parseAnalysisSseFrame(tail);
            if (lastEvent) {
              onEvent(lastEvent);
            }
          }
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        const parsed = parseAnalysisSseFrames(buffer);
        buffer = parsed.remaining;
        for (const event of parsed.events) {
          onEvent(event);
        }
      }
    });
  }
};

// src/config.ts
import fs2 from "node:fs";
import os from "node:os";
import path from "node:path";
function resolveConfigPath() {
  const xdg = process.env.XDG_CONFIG_HOME;
  const base = xdg && xdg.trim() ? xdg : path.join(os.homedir(), ".config");
  return path.join(base, "vestry", "config.json");
}
function readStoredConfig(filePath) {
  try {
    if (!fs2.existsSync(filePath)) {
      return {};
    }
    const content = fs2.readFileSync(filePath, "utf-8");
    return JSON.parse(content);
  } catch {
    return {};
  }
}
function loadCliConfig(overrides) {
  const configPath = resolveConfigPath();
  const stored = readStoredConfig(configPath);
  const apiUrl = overrides?.apiUrl || process.env.VESTRY_API_URL || stored.apiUrl || "http://127.0.0.1:8000";
  const isLocalhost = apiUrl.includes("127.0.0.1") || apiUrl.includes("localhost");
  const token = overrides?.token || process.env.VESTRY_API_TOKEN || stored.token || (isLocalhost ? "dev" : void 0);
  return {
    apiUrl: apiUrl.replace(/\/$/, ""),
    token,
    configPath
  };
}
function saveStoredConfig(next) {
  const configPath = resolveConfigPath();
  fs2.mkdirSync(path.dirname(configPath), { recursive: true });
  fs2.writeFileSync(configPath, JSON.stringify(next, null, 2));
  return configPath;
}
function clearStoredConfig() {
  const configPath = resolveConfigPath();
  if (fs2.existsSync(configPath)) {
    fs2.unlinkSync(configPath);
  }
  return configPath;
}
function readStoredConfigPublic() {
  const configPath = resolveConfigPath();
  return {
    configPath,
    config: readStoredConfig(configPath)
  };
}

// src/commands/runtime.ts
function createApiFromArgv(argv) {
  const cfg = loadCliConfig({
    apiUrl: argv.apiUrl ?? void 0,
    token: argv.token ?? void 0
  });
  return new ApiClient(cfg);
}
async function resolveLedgerId(api, candidate) {
  if (candidate && candidate.trim()) return candidate;
  const ledgers = await api.get("/ledgers");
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
function output(argv, payload) {
  const format = argv.outputFormat ?? "json";
  if (format === "text" && typeof payload === "string") {
    printText(payload);
    return;
  }
  printJson(payload);
}
function handleError(error, fallbackMessage) {
  if (error instanceof ApiClientError) {
    let exitCode = 2;
    if (error.status === 0) exitCode = 1;
    else if (error.status >= 500) exitCode = 1;
    else if (error.status === 401 || error.status === 403) exitCode = 3;
    else if (error.status === 422) exitCode = 4;
    fail(error.message, { status: error.status, payload: error.payload }, exitCode);
  }
  if (error instanceof Error) {
    fail(fallbackMessage, error.message);
  }
  fail(fallbackMessage, error);
}
function requireValue(value, message) {
  if (!value || !value.trim()) {
    fail(message);
  }
  return value;
}

// src/commands/account.ts
function registerAccountCommands(yargs2) {
  return yargs2.command(
    "account <action> [resourceId]",
    "Manage accounts",
    (cmd) => cmd.positional("action", {
      choices: ["list", "create", "get", "update", "delete", "reconcile-opening"]
    }).positional("resourceId", { type: "string", describe: "Account ID (for get/update/delete)" }).option("id", { type: "string", describe: "Account ID" }).option("ledger-id", { type: "string", describe: "Ledger ID" }).option("type", { type: "string", describe: "Account type filter" }).option("name", { type: "string", describe: "Account name" }).option("account-type", { type: "string", default: "asset", describe: "Account type for create" }).option("currency-code", { type: "string", default: "HKD", describe: "Currency code" }).option("opening-balance", { type: "number", default: 0, describe: "Opening balance" }).option("include-net-worth", { type: "boolean", describe: "Include in net worth" }).option("notes", { type: "string", describe: "Notes" }).option("display-order", { type: "number", default: 0, describe: "Display order" }).option("account-role", { type: "string", describe: "Account role for update" }).option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "reconcile-opening") {
          const res2 = await api.post("/admin/accounts/reconcile-opening");
          output(argv, res2);
          return;
        }
        if (action === "list") {
          const res2 = await api.get("/accounts/", {
            query: {
              ledger_id: argv.ledgerId,
              account_type: argv.type
            }
          });
          output(argv, res2);
          return;
        }
        if (action === "create") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId);
          const name = requireValue(argv.name, "Missing required option: --name");
          const res2 = await api.post("/accounts/", {
            body: {
              ledger_id: ledgerId,
              name,
              account_type: argv.accountType,
              currency_code: argv.currencyCode,
              opening_balance: argv.openingBalance,
              include_net_worth: argv.includeNetWorth ?? true,
              notes: argv.notes,
              display_order: argv.displayOrder
            }
          });
          output(argv, res2);
          return;
        }
        if (action === "get") {
          const accountId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required account ID."
          );
          const res2 = await api.get("/accounts/{account_id}", {
            path: { account_id: accountId2 },
            query: { ledger_id: argv.ledgerId }
          });
          output(argv, res2);
          return;
        }
        if (action === "update") {
          const accountId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required account ID."
          );
          if (argv.name === void 0 && argv.currencyCode === void 0 && argv.accountRole === void 0 && argv.includeNetWorth === void 0 && argv.notes === void 0) {
            throw new Error(
              "No update fields provided. Use one of --name --currency-code --account-role --include-net-worth --notes."
            );
          }
          const res2 = await api.put("/accounts/{account_id}", {
            path: { account_id: accountId2 },
            query: { ledger_id: argv.ledgerId },
            body: {
              name: argv.name,
              currency_code: argv.currencyCode,
              account_role: argv.accountRole,
              include_net_worth: argv.includeNetWorth,
              notes: argv.notes
            }
          });
          output(argv, res2);
          return;
        }
        const accountId = requireValue(
          argv.resourceId ?? argv.id,
          "Missing required account ID."
        );
        await confirmOrFail(`Delete account ${accountId}`, argv.yes);
        const res = await api.delete("/accounts/{account_id}", {
          path: { account_id: accountId },
          query: { ledger_id: argv.ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Account command failed");
      }
    }
  );
}

// src/commands/auth.ts
function registerAuthCommands(yargs2) {
  return yargs2.command(
    "auth <action>",
    "Manage API auth/token settings",
    (cmd) => cmd.positional("action", {
      describe: "Auth action",
      choices: ["set", "show", "clear"]
    }).option("token", { type: "string", describe: "API bearer token" }).option("api-url", { type: "string", describe: "API base URL override" }),
    async (argv) => {
      try {
        const action = String(argv.action);
        if (action === "set") {
          const current = readStoredConfigPublic().config;
          const token = argv.token ?? current.token;
          const apiUrl = argv.apiUrl ?? current.apiUrl;
          if (!token && !apiUrl) {
            throw new Error("Provide --token and/or --api-url for auth set");
          }
          const configPath2 = saveStoredConfig({ token, apiUrl });
          printJson({ success: true, config_path: configPath2, token: maskToken(token), api_url: apiUrl ?? null });
          return;
        }
        if (action === "show") {
          const { configPath: configPath2, config } = readStoredConfigPublic();
          printJson({
            config_path: configPath2,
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

// src/commands/budget.ts
var VALID_PERIOD_TYPES = /* @__PURE__ */ new Set(["week", "month", "year"]);
function normalizePeriodType(value, options) {
  if (!value) {
    if (options.required) {
      throw new Error("Missing required option: --period-type (week|month|year).");
    }
    return void 0;
  }
  const normalized = value.trim().toLowerCase();
  if (!VALID_PERIOD_TYPES.has(normalized)) {
    throw new Error("Period type must be one of: week, month, year.");
  }
  return normalized;
}
function registerBudgetCommands(yargs2) {
  return yargs2.command(
    "budget <action> [resourceId]",
    "Manage budgets",
    (cmd) => cmd.positional("action", { choices: ["list", "create", "compare", "delete"] }).positional("resourceId", { type: "string", describe: "Budget ID (for delete)" }).option("id", { type: "string", describe: "Budget ID" }).option("ledger-id", { type: "string", describe: "Ledger ID" }).option("period-type", { type: "string", describe: "week|month|year" }).option("period-value", { type: "string", describe: "Period value" }).option("amount", { type: "number", describe: "Budget amount" }).option("currency", { type: "string", default: "HKD" }).option("category-id", { type: "string", describe: "Category ID" }).option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const periodType = normalizePeriodType(argv.periodType, { required: false });
          const res2 = await api.get("/budgets", {
            query: {
              ledger_id: ledgerId2,
              period_type: periodType
            }
          });
          output(argv, res2);
          return;
        }
        if (action === "create") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const periodType = normalizePeriodType(argv.periodType, { required: true });
          const periodValue = requireValue(
            argv.periodValue,
            "Missing required option: --period-value"
          );
          const amount = Number(argv.amount ?? NaN);
          if (!Number.isFinite(amount) || amount <= 0) {
            throw new Error("Amount must be greater than 0.");
          }
          const res2 = await api.put("/budgets", {
            body: {
              ledger_id: ledgerId2,
              period_type: periodType,
              period_value: periodValue,
              amount,
              currency: argv.currency,
              category_id: argv.categoryId
            }
          });
          output(argv, res2);
          return;
        }
        if (action === "compare") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const periodType = normalizePeriodType(argv.periodType, { required: true });
          const periodValue = requireValue(
            argv.periodValue,
            "Missing required option: --period-value"
          );
          const res2 = await api.get("/budgets/comparison", {
            query: {
              ledger_id: ledgerId2,
              period_type: periodType,
              period_value: periodValue
            }
          });
          output(argv, res2);
          return;
        }
        const budgetId = requireValue(
          argv.resourceId ?? argv.id,
          "Missing required budget ID."
        );
        await confirmOrFail(`Delete budget ${budgetId}`, argv.yes);
        const ledgerId = await resolveLedgerId(api, argv.ledgerId);
        const res = await api.delete("/budgets/{budget_id}", {
          path: { budget_id: budgetId },
          query: { ledger_id: ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Budget command failed");
      }
    }
  );
}

// src/commands/category.ts
function normalizeCategoryType(value) {
  if (value === void 0) return void 0;
  const normalized = value.trim().toLowerCase();
  if (normalized !== "expense" && normalized !== "income") {
    throw new Error("Category type must be one of: expense, income.");
  }
  return normalized;
}
function registerCategoryCommands(yargs2) {
  return yargs2.command(
    "category <action> [resourceId]",
    "Manage categories",
    (cmd) => cmd.positional("action", {
      choices: ["list", "create", "get", "update", "delete"]
    }).positional("resourceId", { type: "string", describe: "Category ID (for get/update/delete)" }).option("id", { type: "string", describe: "Category ID" }).option("ledger-id", { type: "string", describe: "Ledger ID" }).option("name", { type: "string", describe: "Category name" }).option("type", { type: "string", describe: "expense|income" }).option("parent-id", { type: "string", describe: "Parent category ID" }).option("notes", { type: "string", describe: "Notes" }).option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const res2 = await api.get("/categories", {
            query: { ledger_id: argv.ledgerId }
          });
          output(argv, res2);
          return;
        }
        if (action === "create") {
          const ledgerId = await resolveLedgerId(api, argv.ledgerId);
          const name = requireValue(argv.name, "Missing required option: --name");
          const categoryType = normalizeCategoryType(argv.type) ?? "expense";
          const res2 = await api.post("/categories", {
            body: {
              ledger_id: ledgerId,
              name,
              category_type: categoryType,
              parent_id: argv.parentId,
              notes: argv.notes
            }
          });
          output(argv, res2);
          return;
        }
        if (action === "get") {
          const categoryId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required category ID."
          );
          const res2 = await api.get("/categories/{category_id}", {
            path: { category_id: categoryId2 },
            query: { ledger_id: argv.ledgerId }
          });
          output(argv, res2);
          return;
        }
        if (action === "update") {
          const categoryId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required category ID."
          );
          const categoryType = normalizeCategoryType(argv.type);
          if (argv.name === void 0 && categoryType === void 0 && argv.parentId === void 0 && argv.notes === void 0) {
            throw new Error("No update fields provided. Use --name, --type, --parent-id, or --notes.");
          }
          const res2 = await api.patch("/categories/{category_id}", {
            path: { category_id: categoryId2 },
            query: { ledger_id: argv.ledgerId },
            body: {
              name: argv.name,
              category_type: categoryType,
              parent_id: argv.parentId,
              notes: argv.notes
            }
          });
          output(argv, res2);
          return;
        }
        const categoryId = requireValue(
          argv.resourceId ?? argv.id,
          "Missing required category ID."
        );
        await confirmOrFail(`Delete category ${categoryId}`, argv.yes);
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

// src/commands/diag.ts
function registerDiagCommands(yargs2) {
  return yargs2.command(
    "diag month",
    "Diagnostic month summary",
    (cmd) => cmd.option("year", { type: "number", default: 2026 }).option("month", { type: "number", default: 2 }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      try {
        const res = await api.get("/admin/diag/month", {
          query: {
            year: argv.year,
            month: argv.month
          }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Diag command failed");
      }
    }
  );
}

// src/commands/import.ts
import fs3 from "node:fs";
function registerImportCommands(yargs2) {
  return yargs2.command(
    "import <source> <file>",
    "Import data into ledger",
    (cmd) => cmd.positional("source", { choices: ["cookie"] }).positional("file", { type: "string", describe: "Path to CSV file" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const source = String(argv.source);
      const filePath = String(argv.file);
      try {
        if (source !== "cookie") {
          throw new Error(`Unsupported import source: ${source}`);
        }
        if (!fs3.existsSync(filePath)) {
          throw new Error(`File not found: ${filePath}`);
        }
        const res = await api.postMultipart("/admin/import/cookie", "file", filePath);
        output(argv, res);
      } catch (error) {
        handleError(error, "Import command failed");
      }
    }
  );
}

// src/commands/installment.ts
function registerInstallmentCommands(yargs2) {
  return yargs2.command(
    "installment <action> [resourceId]",
    "Manage installments",
    (cmd) => cmd.positional("action", { choices: ["list", "create", "pay", "delete"] }).positional("resourceId", { type: "string", describe: "Installment ID (for pay/delete)" }).option("id", { type: "string", describe: "Installment ID" }).option("ledger-id", { type: "string", describe: "Ledger ID" }).option("name", { type: "string" }).option("total-amount", { type: "number" }).option("installments-total", { type: "number" }).option("installment-amount", { type: "number" }).option("start-date", { type: "string" }).option("next-due-date", { type: "string" }).option("payment-date", { type: "string" }).option("account-id", { type: "string" }).option("category-id", { type: "string" }).option("currency", { type: "string", default: "HKD" }).option("yes", { type: "boolean", default: false }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const res2 = await api.get("/installments", { query: { ledger_id: ledgerId2 } });
          output(argv, res2);
          return;
        }
        if (action === "create") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const name = requireValue(argv.name, "Missing required option: --name");
          const accountId = requireValue(argv.accountId, "Missing required option: --account-id");
          const startDate = requireValue(argv.startDate, "Missing required option: --start-date");
          const installmentsTotal = Number(argv.installmentsTotal ?? NaN);
          const totalAmount = Number(argv.totalAmount ?? NaN);
          const installmentAmount = Number(argv.installmentAmount ?? NaN);
          if (!Number.isFinite(installmentsTotal) || installmentsTotal < 1) {
            throw new Error("Installments total must be an integer >= 1.");
          }
          if (!Number.isFinite(totalAmount) || totalAmount <= 0) {
            throw new Error("Total amount must be greater than 0.");
          }
          if (!Number.isFinite(installmentAmount) || installmentAmount <= 0) {
            throw new Error("Installment amount must be greater than 0.");
          }
          const res2 = await api.post("/installments", {
            body: {
              ledger_id: ledgerId2,
              name,
              total_amount: totalAmount,
              installments_total: installmentsTotal,
              installment_amount: installmentAmount,
              start_date: startDate,
              next_due_date: argv.nextDueDate,
              account_id: accountId,
              category_id: argv.categoryId,
              currency: argv.currency
            }
          });
          output(argv, res2);
          return;
        }
        if (action === "pay") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const installmentId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required installment ID."
          );
          const res2 = await api.post("/installments/{installment_id}/pay", {
            path: { installment_id: installmentId2 },
            query: { ledger_id: ledgerId2 },
            body: {
              payment_date: argv.paymentDate,
              next_due_date: argv.nextDueDate
            }
          });
          output(argv, res2);
          return;
        }
        const installmentId = requireValue(
          argv.resourceId ?? argv.id,
          "Missing required installment ID."
        );
        await confirmOrFail(`Delete installment ${installmentId}`, argv.yes);
        const ledgerId = await resolveLedgerId(api, argv.ledgerId);
        const res = await api.delete("/installments/{installment_id}", {
          path: { installment_id: installmentId },
          query: { ledger_id: ledgerId }
        });
        output(argv, res);
      } catch (error) {
        handleError(error, "Installment command failed");
      }
    }
  );
}

// src/commands/ledger.ts
function registerLedgerCommands(yargs2) {
  return yargs2.command(
    "ledger <action> [resourceId]",
    "Manage ledgers",
    (cmd) => cmd.positional("action", {
      choices: ["list", "create", "get", "update", "delete"]
    }).positional("resourceId", { type: "string", describe: "Ledger ID (for get/update/delete)" }).option("id", { type: "string", describe: "Ledger ID" }).option("name", { type: "string", describe: "Ledger name" }).option("reporting-currency", { type: "string", describe: "Reporting currency" }).option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const res2 = await api.get("/ledgers");
          output(argv, res2);
          return;
        }
        if (action === "create") {
          const name = requireValue(argv.name, "Missing required option: --name");
          const reportingCurrency = requireValue(
            argv.reportingCurrency,
            "Missing required option: --reporting-currency"
          );
          const res2 = await api.post("/ledgers", {
            body: {
              name,
              reporting_currency: reportingCurrency
            }
          });
          output(argv, res2);
          return;
        }
        if (action === "get") {
          const ledgerId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required ledger ID."
          );
          const res2 = await api.get("/ledgers/{ledger_id}", { path: { ledger_id: ledgerId2 } });
          output(argv, res2);
          return;
        }
        if (action === "update") {
          const ledgerId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required ledger ID."
          );
          if (argv.name === void 0 && argv.reportingCurrency === void 0) {
            throw new Error("No update fields provided. Use --name and/or --reporting-currency.");
          }
          const res2 = await api.patch("/ledgers/{ledger_id}", {
            path: { ledger_id: ledgerId2 },
            body: {
              name: argv.name,
              reporting_currency: argv.reportingCurrency
            }
          });
          output(argv, res2);
          return;
        }
        const ledgerId = requireValue(
          argv.resourceId ?? argv.id,
          "Missing required ledger ID."
        );
        await confirmOrFail(`Delete ledger ${ledgerId}`, argv.yes);
        const res = await api.delete("/ledgers/{ledger_id}", { path: { ledger_id: ledgerId } });
        output(argv, res);
      } catch (error) {
        handleError(error, "Ledger command failed");
      }
    }
  );
}

// src/commands/reset.ts
import fs4 from "node:fs";
function registerResetCommands(yargs2) {
  return yargs2.command(
    "reset run <file>",
    "Reset ledger from Cookie CSV",
    (cmd) => cmd.positional("file", { type: "string", describe: "Path to Cookie CSV" }).option("apply", { type: "boolean", default: false, describe: "Execute destructive reset" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const filePath = String(argv.file);
      const apply = Boolean(argv.apply);
      try {
        if (!fs4.existsSync(filePath)) {
          throw new Error(`File not found: ${filePath}`);
        }
        const res = await api.postMultipart(
          "/admin/reset/run",
          "file",
          filePath,
          { apply: apply ? "true" : "false" },
          apply ? { "X-Vestry-Admin-Confirm": "RESET" } : void 0
        );
        output(argv, res);
      } catch (error) {
        handleError(error, "Reset command failed");
      }
    }
  );
}

// src/commands/subscription.ts
var VALID_FREQUENCIES = /* @__PURE__ */ new Set(["weekly", "monthly", "quarterly", "yearly"]);
function normalizeFrequency(value) {
  if (value === void 0) return void 0;
  const normalized = value.trim().toLowerCase();
  if (!VALID_FREQUENCIES.has(normalized)) {
    throw new Error("Frequency must be one of: weekly, monthly, quarterly, yearly.");
  }
  return normalized;
}
function registerSubscriptionCommands(yargs2) {
  return yargs2.command(
    "sub <action> [resourceId]",
    "Manage subscriptions",
    (cmd) => cmd.positional("action", { choices: ["list", "create", "update", "delete", "auto-post"] }).positional("resourceId", { type: "string", describe: "Subscription ID (for update/delete)" }).option("id", { type: "string", describe: "Subscription ID" }).option("ledger-id", { type: "string", describe: "Ledger ID" }).option("active-only", { type: "boolean", default: true }).option("name", { type: "string" }).option("amount", { type: "number" }).option("currency", { type: "string" }).option("frequency", { type: "string" }).option("billing-anchor-date", { type: "string" }).option("category-id", { type: "string" }).option("account-id", { type: "string" }).option("auto-post", { type: "boolean" }).option("active", { type: "boolean" }).option("as-of", { type: "string", describe: "YYYY-MM-DD" }).option("yes", { type: "boolean", default: false }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const res2 = await api.get("/subscriptions", {
            query: { ledger_id: ledgerId2, active_only: argv.activeOnly }
          });
          output(argv, res2);
          return;
        }
        if (action === "create") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const ledger = await api.get("/ledgers/{ledger_id}", {
            path: { ledger_id: ledgerId2 }
          });
          const name = requireValue(argv.name, "Missing required option: --name");
          const accountId = requireValue(argv.accountId, "Missing required option: --account-id");
          const billingAnchorDate = requireValue(
            argv.billingAnchorDate,
            "Missing required option: --billing-anchor-date"
          );
          const amount = Number(argv.amount ?? NaN);
          if (!Number.isFinite(amount) || amount <= 0) {
            throw new Error("Amount must be greater than 0.");
          }
          const frequency = normalizeFrequency(argv.frequency) ?? "monthly";
          const res2 = await api.post("/subscriptions", {
            body: {
              ledger_id: ledgerId2,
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
          output(argv, res2);
          return;
        }
        if (action === "update") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const subscriptionId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required subscription ID."
          );
          const frequency = normalizeFrequency(argv.frequency);
          if (argv.amount !== void 0) {
            const amount = Number(argv.amount);
            if (!Number.isFinite(amount) || amount <= 0) {
              throw new Error("Amount must be greater than 0.");
            }
          }
          const hasAnyUpdate = argv.name !== void 0 || argv.amount !== void 0 || argv.currency !== void 0 || frequency !== void 0 || argv.billingAnchorDate !== void 0 || argv.categoryId !== void 0 || argv.accountId !== void 0 || argv.autoPost !== void 0 || argv.active !== void 0;
          if (!hasAnyUpdate) {
            throw new Error("No update fields provided.");
          }
          const res2 = await api.patch("/subscriptions/{subscription_id}", {
            path: { subscription_id: subscriptionId2 },
            query: { ledger_id: ledgerId2 },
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
          output(argv, res2);
          return;
        }
        if (action === "auto-post") {
          const ledgerId2 = await resolveLedgerId(api, argv.ledgerId);
          const res2 = await api.post("/subscriptions/auto-post/run", {
            body: {
              ledger_id: ledgerId2,
              as_of: argv.asOf
            }
          });
          output(argv, res2);
          return;
        }
        const subscriptionId = requireValue(
          argv.resourceId ?? argv.id,
          "Missing required subscription ID."
        );
        await confirmOrFail(`Delete subscription ${subscriptionId}`, argv.yes);
        const ledgerId = await resolveLedgerId(api, argv.ledgerId);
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

// src/commands/tx.ts
var VALID_TYPES = /* @__PURE__ */ new Set(["expense", "income", "transfer"]);
function requireDatePair(start, end) {
  if (start && !end || !start && end) {
    fail("Both --start-date and --end-date are required together.");
  }
}
function normalizeType(value, options) {
  if (!value) {
    if (options.required) {
      fail("Missing required option: --type (expense|income|transfer).");
    }
    return void 0;
  }
  const normalized = value.trim().toLowerCase();
  if (!VALID_TYPES.has(normalized)) {
    fail("Transaction type must be one of: expense, income, transfer.");
  }
  return normalized;
}
function normalizeTags(raw) {
  if (!Array.isArray(raw)) return [];
  return raw.map((item) => String(item));
}
function registerTransactionCommands(yargs2) {
  return yargs2.command(
    "tx <action> [resourceId]",
    "Manage transactions",
    (cmd) => cmd.positional("action", { choices: ["list", "create", "update", "delete"] }).positional("resourceId", { type: "string", describe: "Transaction ID (for update/delete)" }).option("id", { type: "string", describe: "Transaction ID" }).option("ledger-id", { type: "string", describe: "Ledger ID" }).option("page", { type: "number", default: 1 }).option("limit", { type: "number", default: 50 }).option("start-date", { type: "string", describe: "Start date YYYY-MM-DD" }).option("end-date", { type: "string", describe: "End date YYYY-MM-DD" }).option("type", { type: "string", describe: "expense|income|transfer" }).option("amount", { type: "number", describe: "Amount" }).option("description", { type: "string", describe: "Description" }).option("source-account-id", { type: "string", describe: "Source account ID" }).option("destination-account-id", { type: "string", describe: "Destination account ID" }).option("date", { type: "string", describe: "Date YYYY-MM-DD" }).option("category-name", { type: "string", describe: "Category name" }).option("tag", { type: "array", describe: "Repeatable tags" }).option("notes", { type: "string", describe: "Notes" }).option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          requireDatePair(argv.startDate, argv.endDate);
          const res2 = await api.get("/transactions/list", {
            query: {
              page: argv.page,
              limit: argv.limit,
              start_date: argv.startDate,
              end_date: argv.endDate,
              ledger_id: argv.ledgerId
            }
          });
          output(argv, res2);
          return;
        }
        if (action === "create") {
          const type = normalizeType(argv.type, { required: true });
          const amount = Number(argv.amount ?? NaN);
          if (!Number.isFinite(amount) || amount <= 0) {
            fail("Amount must be greater than 0.");
          }
          const description = requireValue(
            argv.description,
            "Missing required option: --description"
          );
          const destination = argv.destinationAccountId ?? null;
          const source = argv.sourceAccountId || destination;
          if (type === "transfer" && (!argv.sourceAccountId || !argv.destinationAccountId)) {
            fail("Transfer requires both --source-account-id and --destination-account-id.");
          }
          if (!source) {
            fail("Provide at least one of --source-account-id or --destination-account-id.");
          }
          const profile = argv.date ? null : await api.get("/auth/me");
          const res2 = await api.post("/transactions", {
            query: { ledger_id: argv.ledgerId },
            body: {
              type,
              amount,
              description,
              date: argv.date || dateKeyInTimezone(/* @__PURE__ */ new Date(), profile.timezone),
              source_account_id: source,
              destination_account_id: destination,
              category_name: argv.categoryName,
              tags: normalizeTags(argv.tag),
              notes: argv.notes
            }
          });
          output(argv, res2);
          return;
        }
        if (action === "update") {
          const transactionId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required transaction ID."
          );
          const mappedType = normalizeType(argv.type, { required: false });
          const hasAnyUpdate = mappedType !== void 0 || argv.amount !== void 0 || argv.description !== void 0 || argv.sourceAccountId !== void 0 || argv.destinationAccountId !== void 0 || argv.date !== void 0 || argv.categoryName !== void 0 || argv.tag !== void 0;
          if (!hasAnyUpdate) {
            fail("No update fields provided.");
          }
          if (argv.amount !== void 0) {
            const amount = Number(argv.amount);
            if (!Number.isFinite(amount) || amount <= 0) {
              fail("Amount must be greater than 0.");
            }
          }
          const destination = argv.destinationAccountId ?? null;
          const source = argv.sourceAccountId || destination || void 0;
          const res2 = await api.put("/transactions/{transaction_id}", {
            path: { transaction_id: transactionId2 },
            query: { ledger_id: argv.ledgerId },
            body: {
              type: mappedType,
              amount: argv.amount,
              description: argv.description,
              date: argv.date,
              source_account_id: source,
              destination_account_id: destination,
              category_name: argv.categoryName,
              tags: argv.tag ? normalizeTags(argv.tag) : void 0
            }
          });
          output(argv, res2);
          return;
        }
        const transactionId = requireValue(
          argv.resourceId ?? argv.id,
          "Missing required transaction ID."
        );
        await confirmOrFail(`Delete transaction ${transactionId}`, argv.yes);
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

// src/index.tsx
import { jsx as jsx4 } from "react/jsx-runtime";
async function launchInteractive(argv, initialCommand) {
  const api = createApiFromArgv(argv);
  render(/* @__PURE__ */ jsx4(App, { api, initialCommand }));
}
async function main() {
  const args = hideBin(process.argv);
  if (args[0]?.startsWith("/")) {
    const parser = yargs([]).option("api-url", { type: "string" }).option("token", { type: "string" }).option("output-format", { choices: ["json", "text"] });
    const argv = await parser.parse();
    await launchInteractive(argv, args.join(" "));
    return;
  }
  const cli = yargs(args).scriptName("vestry").parserConfiguration({ "camel-case-expansion": true }).option("api-url", { type: "string", describe: "API base URL" }).option("token", { type: "string", describe: "API bearer token" }).option("output-format", {
    choices: ["json", "text"],
    describe: "Output format"
  }).command(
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
  ).middleware((argv) => {
    if (argv.apiUrl) process.env.VESTRY_API_URL = String(argv.apiUrl);
    if (argv.token) process.env.VESTRY_API_TOKEN = String(argv.token);
  }).strict().help().wrap(120);
  registerAuthCommands(cli);
  registerLedgerCommands(cli);
  registerAccountCommands(cli);
  registerTransactionCommands(cli);
  registerCategoryCommands(cli);
  registerBudgetCommands(cli);
  registerSubscriptionCommands(cli);
  registerInstallmentCommands(cli);
  registerImportCommands(cli);
  registerResetCommands(cli);
  registerDiagCommands(cli);
  await cli.parseAsync();
}
void main();
//# sourceMappingURL=vestry.js.map
