#!/usr/bin/env node

// src/index.tsx
import { render } from "ink";
import yargs from "yargs";
import { hideBin } from "yargs/helpers";

// src/interactive/app.tsx
import { Box as Box2, Text as Text2, useApp, useInput } from "ink";
import TextInput from "ink-text-input";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

// src/interactive/booking.ts
function positiveDecimal(value) {
  return /^(?:\d+(?:\.\d+)?|\.\d+)$/.test(value) && /[1-9]/.test(value);
}
function reviewBooking(draft) {
  const { parsed, accounts } = draft;
  if (!positiveDecimal(parsed.amount_decimal))
    throw new Error("The parsed amount must be positive.");
  if (!accounts.length) throw new Error("This ledger has no accounts.");
  const source = accounts.find((account) => account.id === parsed.source_account_id);
  if (!source) return { kind: "source", draft, choices: accounts };
  const currency = parsed.currency ?? source.currency_code;
  let destination;
  let settled;
  if (parsed.type === "transfer") {
    const choices = accounts.filter((account) => account.id !== source.id);
    if (!choices.length) throw new Error("A transfer requires two distinct accounts.");
    destination = choices.find((account) => account.id === parsed.destination_account_id);
    if (!destination) return { kind: "destination", draft, choices };
    if (source.currency_code !== destination.currency_code) {
      const received = currency === destination.currency_code ? parsed.amount_decimal : draft.receivedAmount;
      if (!received) return { kind: "settlement", draft, currency: destination.currency_code };
      settled = { settled_amount: received, settled_currency: destination.currency_code };
    }
  }
  return {
    kind: "confirm",
    source,
    destination,
    category: parsed.category_path ?? parsed.category_name,
    payload: {
      type: parsed.type,
      amount: parsed.amount_decimal,
      currency,
      description: parsed.description,
      date: parsed.date,
      source_account_id: source.id,
      destination_account_id: destination?.id ?? null,
      category_id: parsed.category_id ?? null,
      ...settled
    }
  };
}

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
var formatAmount = (amount, currency) => new Intl.NumberFormat("en-US", {
  style: "currency",
  currency,
  currencyDisplay: "code"
}).format(amount);
function renderTransactionRows(transactions) {
  const lines = [];
  lines.push("DATE         TYPE      AMOUNT              DESCRIPTION");
  lines.push("--------------------------------------------------------------------");
  for (const tx of transactions) {
    const date = (tx.date ?? "").slice(0, 10).padEnd(12);
    const type = String(tx.type ?? "").slice(0, 8).toUpperCase().padEnd(10);
    const amount = formatAmount(Number(tx.amount ?? 0), tx.currency).padStart(18);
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
  {
    command: "/book",
    description: "Quick-add transaction",
    template: "/book "
  },
  {
    command: "/query",
    description: "Query transactions",
    template: "/query week"
  },
  { command: "/help", description: "Show command help", template: "/help" },
  { command: "/exit", description: "Exit terminal", template: "/exit" }
];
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
    return {
      start: monday.toISOString().slice(0, 10),
      end: today,
      label: "week"
    };
  }
  return {
    start: `${year}-${String(month).padStart(2, "0")}-01`,
    end: today,
    label: "month"
  };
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
        appendLine(
          theme.error("No ledgers found. Create one with `vestry ledger create --name ...`.")
        );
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
          amountBase: Number(tx.amount_base ?? 0),
          currency: String(tx.currency ?? ledgerCurrency),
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
          if (t === "income" || t === "deposit") income += tx.amountBase;
          else if (t === "expense" || t === "withdrawal") expense += tx.amountBase;
          else if (t === "transfer") transfer += tx.amountBase;
        }
        const net = income - expense;
        appendLine(theme.muted(`Rows: ${payload.total ?? txs.length}`));
        appendLine(
          `${theme.error(`EXPENSE ${formatAmount(expense, ledgerCurrency)}`)}    ${theme.success(`INCOME ${formatAmount(income, ledgerCurrency)}`)}    ${net >= 0 ? theme.success(`NET ${formatAmount(net, ledgerCurrency)}`) : theme.error(`NET ${formatAmount(net, ledgerCurrency)}`)}    ${theme.muted(`TRANSFER ${formatAmount(transfer, ledgerCurrency)}`)}`
        );
      } catch (error) {
        appendLine(theme.error(`Query failed: ${String(error)}`));
      } finally {
        setBusy(false);
      }
    },
    [api, appendLine, ledgerCurrency, ledgerId, profileTimezone]
  );
  const presentBooking = useCallback(
    (draft) => {
      const review = reviewBooking(draft);
      setPendingBooking(review);
      if (review.kind === "source" || review.kind === "destination") {
        appendLine(theme.primary(`Choose the ${review.kind} account by number, or type cancel:`));
        for (const [index, account] of review.choices.entries())
          appendLine(theme.muted(`  ${index + 1}. ${account.name} [${account.currency_code}]`));
      } else if (review.kind === "settlement") {
        appendLine(
          theme.primary(`Enter the amount received in ${review.currency}, or type cancel.`)
        );
      } else if (review.kind === "confirm") {
        const { payload, source, destination, category } = review;
        appendLine(theme.panelTitle("Transaction Preview"));
        appendLine(theme.muted(`  Ledger: ${ledgerName}`));
        appendLine(theme.muted(`  Type: ${payload.type}`));
        appendLine(theme.muted(`  Amount: ${payload.currency} ${payload.amount}`));
        appendLine(theme.muted(`  Description: ${payload.description}`));
        appendLine(theme.muted(`  Account: ${source.name} [${source.currency_code}]`));
        if (destination)
          appendLine(theme.muted(`  To: ${destination.name} [${destination.currency_code}]`));
        if (payload.settled_amount)
          appendLine(
            theme.muted(`  Received: ${payload.settled_currency} ${payload.settled_amount}`)
          );
        appendLine(theme.muted(`  Category: ${category ?? "-"}`));
        appendLine(theme.muted(`  Date: ${payload.date}`));
        if (draft.parsed.issues?.includes("payment_status_unknown"))
          appendLine(theme.muted("Payment status unknown. Confirm only if the payment completed."));
        appendLine(theme.primary("Confirm booking? (y/n)"));
      }
    },
    [appendLine, ledgerName]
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
        const [accountData, categoryData] = await Promise.all([
          api.get("/transactions/accounts/all"),
          api.get("/categories")
        ]);
        const { accounts } = accountData;
        const context = {
          accounts: accounts.map(({ id, name, currency_code, card_last4 }) => ({
            id,
            name,
            currency: currency_code,
            card_last4
          })),
          categories: categoryData.items.flatMap(
            ({ id, name, full_path, type, archived_at }) => !archived_at && (type === "expense" || type === "income") ? [{ id, name, full_path, type }] : []
          ),
          default_currency: ledgerCurrency,
          timezone: profileTimezone,
          as_of: dateKeyInTimezone(/* @__PURE__ */ new Date(), profileTimezone)
        };
        const parsed = await api.post("/transactions/parse", {
          body: { text, context }
        });
        presentBooking({ parsed, accounts });
      } catch (error) {
        appendLine(theme.error(`Book parse failed: ${String(error)}`));
      } finally {
        setBusy(false);
      }
    },
    [api, appendLine, ledgerCurrency, ledgerId, presentBooking, profileTimezone]
  );
  const handleBookingConfirmation = useCallback(
    async (answer) => {
      const pending = pendingBooking;
      if (!pending) return;
      const normalized = answer.trim().toLowerCase();
      if (["n", "no", "cancel"].includes(normalized)) {
        setPendingBooking(null);
        appendLine(theme.muted("Booking cancelled."));
        return;
      }
      if (pending.kind === "source" || pending.kind === "destination") {
        const selected = /^\d+$/.test(normalized) && pending.choices[Number(normalized) - 1];
        if (!selected) {
          appendLine(theme.muted("Enter one of the listed account numbers, or cancel."));
          return;
        }
        const field = pending.kind === "source" ? "source_account_id" : "destination_account_id";
        try {
          presentBooking({
            ...pending.draft,
            parsed: { ...pending.draft.parsed, [field]: selected.id }
          });
        } catch (error) {
          setPendingBooking(null);
          appendLine(theme.error(String(error)));
        }
        return;
      }
      if (pending.kind === "settlement") {
        if (!positiveDecimal(normalized)) {
          appendLine(theme.muted(`Enter a positive amount in ${pending.currency}, or cancel.`));
          return;
        }
        presentBooking({ ...pending.draft, receivedAmount: normalized });
        return;
      }
      if (pending.kind !== "confirm" || !["y", "yes"].includes(normalized)) {
        appendLine(theme.muted("Please answer with y or n."));
        return;
      }
      setBusy(true);
      try {
        await api.post("/transactions", { body: pending.payload });
        appendLine(
          `${theme.success("\u2713 booked")} ${pending.payload.description} ${pending.payload.currency} ${pending.payload.amount}`
        );
      } catch (error) {
        appendLine(theme.error(`Create failed: ${String(error)}`));
      } finally {
        setPendingBooking(null);
        setBusy(false);
      }
    },
    [api, appendLine, pendingBooking, presentBooking]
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
    [
      appendLine,
      exit,
      handleBookingConfirmation,
      ledgers,
      needLedgerSelect,
      pendingBooking,
      runBook,
      runQuery,
      selectLedger
    ]
  );
  useEffect(() => {
    appendLine(theme.panelTitle("VESTRY TERMINAL"));
    appendLine(theme.muted("Type /help. Press / to open command menu."));
    void loadLedgers();
    void api.get("/auth/me").then((value) => {
      const timezone = value.timezone?.trim();
      if (timezone) setProfileTimezone(timezone);
    }).catch(
      (error) => appendLine(theme.error(`Failed to load profile timezone: ${String(error)}`))
    );
  }, [api, appendLine, loadLedgers]);
  const initialInput = useRef(initialCommand);
  useEffect(() => {
    const command = initialInput.current;
    if (!command) return;
    if (!["/help", "/quit", "/exit"].includes(command.trim()) && (!ledgerId || !profileTimezone))
      return;
    initialInput.current = void 0;
    void runCommand(command);
  }, [ledgerId, profileTimezone, runCommand]);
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
    /* @__PURE__ */ jsxs2(
      Box2,
      {
        borderStyle: "single",
        borderColor: theme.panel,
        flexDirection: "column",
        marginTop: 1,
        paddingX: 1,
        children: [
          /* @__PURE__ */ jsx2(Text2, { children: theme.panelTitle("OUTPUT") }),
          logs.map((entry, idx) => /* @__PURE__ */ jsx2(Text2, { children: entry.text }, `${entry.id}-${idx}`))
        ]
      }
    ),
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
            if (busy) return;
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

// ../runtime-contracts/src/attribution.ts
import { sha256 } from "@noble/hashes/sha256";
import { bytesToHex } from "@noble/hashes/utils";
import { z } from "zod";

// ../runtime-contracts/src/canonicalJson.ts
var assertUnicodeScalarString = (value) => {
  for (let index = 0; index < value.length; index += 1) {
    const code = value.charCodeAt(index);
    if (code < 55296 || code > 57343) continue;
    if (code <= 56319 && index + 1 < value.length && value.charCodeAt(index + 1) >= 56320 && value.charCodeAt(index + 1) <= 57343) {
      index += 1;
      continue;
    }
    throw new TypeError("canonical JSON strings must contain only Unicode scalar values");
  }
};
var canonicalJsonString = (value) => {
  if (value === null) return "null";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "string") {
    assertUnicodeScalarString(value);
    return JSON.stringify(value);
  }
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new TypeError("canonical JSON numbers must be finite");
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) return `[${value.map(canonicalJsonString).join(",")}]`;
  if (typeof value !== "object") {
    throw new TypeError(`unsupported canonical JSON value: ${typeof value}`);
  }
  const object = value;
  return `{${Object.keys(object).sort().map((key) => {
    assertUnicodeScalarString(key);
    return `${JSON.stringify(key)}:${canonicalJsonString(object[key])}`;
  }).join(",")}}`;
};
var canonicalJsonBytes = (value) => new TextEncoder().encode(canonicalJsonString(value));

// ../runtime-contracts/src/attribution.ts
var Id = z.string().trim().min(1);
var SourceText = z.string();
var Hash = z.string().regex(/^[a-f0-9]{64}$/);
var NullableId = Id.nullable();
var OptionalNullableId = NullableId.optional().default(null);
var OptionalNullableString = z.string().nullable().optional().default(null);
var Confidence = z.number().min(0).max(1);
var DecimalString = z.string().regex(/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/);
var JsonValueSchema = z.lazy(
  () => z.union([
    z.string(),
    z.number().finite(),
    z.boolean(),
    z.null(),
    z.array(JsonValueSchema),
    z.record(z.string(), JsonValueSchema)
  ])
);
var TextMarkSchema = z.enum(["strong", "emphasis", "code", "strikethrough"]);
var QuantitySemanticKeyShape = {
  metric_id: Id,
  entity_id: OptionalNullableId,
  period_id: OptionalNullableId,
  aggregation: OptionalNullableId,
  scenario_id: OptionalNullableId,
  canonical_unit: Id
};
var QuantitySemanticKeySchema = z.object(QuantitySemanticKeyShape).strict();
var QuantityPresentationTransformShape = {
  transform_id: Id,
  operation: z.enum(["identity", "quantize"]),
  display_decimal: DecimalString,
  canonical_unit: Id,
  quantum: DecimalString,
  rounding_mode: z.enum(["ROUND_HALF_EVEN", "ROUND_HALF_UP", "ROUND_DOWN"]),
  notation_scale: DecimalString
};
var QuantityPresentationTransformSchema = z.object(QuantityPresentationTransformShape).strict();
var LiteralSemanticKeyShape = {
  field_id: Id,
  entity_id: Id,
  period_id: OptionalNullableId,
  scenario_id: OptionalNullableId
};
var LiteralSemanticKeySchema = z.object(LiteralSemanticKeyShape).strict();
var CanonicalLiteralShape = {
  lexical_value: SourceText,
  datatype: z.enum(["string", "date", "datetime", "boolean", "identifier", "null"]),
  semantic_key: LiteralSemanticKeySchema
};
var CanonicalLiteralSchema = z.object(CanonicalLiteralShape).strict().superRefine((literal, ctx) => {
  if ((literal.datatype === "date" || literal.datatype === "datetime") && literal.lexical_value.trim().length === 0) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["lexical_value"],
      message: "Calendar literals require a value"
    });
  }
  if (literal.datatype === "boolean" && literal.lexical_value !== "true" && literal.lexical_value !== "false") {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["lexical_value"],
      message: "Boolean literals must be 'true' or 'false'"
    });
  }
  if (literal.datatype === "null" && literal.lexical_value !== "null") {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["lexical_value"],
      message: "Null literals must use the JSON lexical value 'null'"
    });
  }
});
var CanonicalQuantityShape = {
  decimal_value: DecimalString,
  dimension: z.enum([
    "currency",
    "duration",
    "percentage",
    "ratio",
    "rate",
    "count",
    "scalar",
    "shares"
  ]),
  canonical_unit: Id,
  currency: z.string().length(3).regex(/^[A-Z]{3}$/).nullable().optional().default(null),
  per_unit: OptionalNullableId,
  measure: OptionalNullableId,
  entity_scope: OptionalNullableId,
  temporal_scope: OptionalNullableId,
  aggregation: OptionalNullableId,
  scenario_id: OptionalNullableId,
  semantic_key: QuantitySemanticKeySchema.nullable().optional().default(null),
  semantic_role: z.enum([
    "observation",
    "goal_threshold",
    "policy_threshold",
    "formula_constant",
    "conversion_factor"
  ]).optional().default("observation")
};
var CanonicalQuantitySchema = z.object(CanonicalQuantityShape).strict().superRefine((quantity, ctx) => {
  if (quantity.dimension === "currency" && quantity.currency === null) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["currency"],
      message: "Currency quantities require an ISO currency code"
    });
  }
  if (quantity.dimension !== "currency" && quantity.currency !== null) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["currency"],
      message: "currency is only valid for currency quantities"
    });
  }
});
var SourceRecordSchema = z.object({
  source_id: Id,
  source_kind: z.enum(["quant", "calc", "market", "ledger", "web", "user", "document"]),
  title: Id,
  source_revision: Id,
  captured_at: OptionalNullableString,
  uri: OptionalNullableString,
  content_hash: Hash,
  metadata: z.record(z.string(), JsonValueSchema)
}).strict();
var EvidenceItemShape = {
  evidence_id: Id,
  origin_run_id: Id,
  origin_call_id: Id,
  tool_name: Id,
  source: z.enum(["quant", "calc", "market", "ledger", "web", "user", "document"]),
  kind: z.enum(["fact", "quote", "observation", "calculation"]),
  label: Id,
  display_value: SourceText,
  presentation: z.object({ value: SourceText, amounts: z.record(z.string(), z.string()) }).strict().nullable().optional(),
  quantity: CanonicalQuantitySchema.nullable().optional().default(null),
  literal: CanonicalLiteralSchema.nullable().optional().default(null),
  structured: z.record(z.string(), z.unknown()).nullable().optional(),
  source_revision: Id,
  locator: Id,
  captured_at: OptionalNullableString,
  confidence: Confidence.nullable().optional().default(null),
  source_authority: z.enum([
    "current_run_live",
    "current_run_derivation",
    "user_current_turn",
    "historical_profile",
    "parametric_unattributed"
  ]).nullable().optional().default(null),
  presentations: z.array(QuantityPresentationTransformSchema).optional().default([]),
  source_span_ids: z.array(Id).min(1),
  metadata: z.record(z.string(), JsonValueSchema)
};
var EVIDENCE_WIRE_KEYS_BY_SCHEMA = Object.freeze({
  CanonicalLiteral: Object.freeze(Object.keys(CanonicalLiteralShape).sort()),
  CanonicalQuantity: Object.freeze(Object.keys(CanonicalQuantityShape).sort()),
  EvidenceItem: Object.freeze(Object.keys(EvidenceItemShape).sort()),
  LiteralSemanticKey: Object.freeze(Object.keys(LiteralSemanticKeyShape).sort()),
  QuantityPresentationTransform: Object.freeze(
    Object.keys(QuantityPresentationTransformShape).sort()
  ),
  QuantitySemanticKey: Object.freeze(Object.keys(QuantitySemanticKeyShape).sort())
});
var EvidenceItemSchema = z.object(EvidenceItemShape).strict().superRefine((evidence, ctx) => {
  if (evidence.quantity !== null && evidence.literal !== null) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["literal"],
      message: "Evidence cannot contain both a quantity and a literal"
    });
  }
  if (evidence.literal !== null && evidence.display_value !== evidence.literal.lexical_value) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["display_value"],
      message: "Literal evidence display_value must equal its canonical lexical_value"
    });
  }
});
var EvidenceHandleSchema = z.object({
  alias: z.string().regex(/^e_[a-f0-9]{20}$/),
  evidence_id: Id,
  display_value: SourceText
}).strict();
var MaterializedToolEvidenceSchema = z.object({
  references: z.array(z.string()).optional(),
  model_ref: z.string().regex(/^v[1-9][0-9]*$/),
  locator: OptionalNullableId,
  handle: EvidenceHandleSchema,
  item: EvidenceItemSchema
}).strict();
var TextEvidenceSpanSchema = z.object({
  kind: z.literal("text"),
  span_id: Id,
  source_id: Id,
  source_revision: Id,
  start_byte: z.number().int().nonnegative(),
  end_byte: z.number().int().nonnegative(),
  quote: Id,
  quote_hash: Hash.optional()
}).strict().refine((span) => span.end_byte >= span.start_byte, {
  message: "Text evidence span ends before it starts",
  path: ["end_byte"]
});
var StructuredEvidenceSpanSchema = z.object({
  kind: z.literal("structured"),
  span_id: Id,
  source_id: Id,
  source_revision: Id,
  locator: Id,
  record_key: OptionalNullableString
}).strict();
var EvidenceSpanSchema = z.union([TextEvidenceSpanSchema, StructuredEvidenceSpanSchema]);
var InlineBase = { node_id: Id };
var MarkedInlineBase = { ...InlineBase, marks: z.array(TextMarkSchema) };
var TextInlineSchema = z.object({ type: z.literal("text"), ...MarkedInlineBase, text: z.string() }).strict();
var LinkInlineSchema = z.object({
  type: z.literal("link"),
  ...MarkedInlineBase,
  href: Id,
  text: z.string(),
  title: OptionalNullableString
}).strict();
var InlineMathSchema = z.object({ type: z.literal("inline_math"), ...InlineBase, value: z.string() }).strict();
var SoftBreakInlineSchema = z.object({ type: z.literal("soft_break"), ...InlineBase }).strict();
var HardBreakInlineSchema = z.object({ type: z.literal("hard_break"), ...InlineBase }).strict();
var EvidenceValueInlineSchema = z.object({
  type: z.literal("evidence_value"),
  ...MarkedInlineBase,
  mention_id: Id,
  evidence_id: Id,
  claim_id: Id,
  edge_id: Id,
  display_value: z.string().nullable().optional()
}).strict();
var TerminalCitationInlineSchema = z.object({
  type: z.literal("terminal_citation"),
  ...InlineBase,
  citation_group_id: Id
}).strict();
var InlineNodeSchema = z.discriminatedUnion("type", [
  TextInlineSchema,
  LinkInlineSchema,
  InlineMathSchema,
  SoftBreakInlineSchema,
  HardBreakInlineSchema,
  EvidenceValueInlineSchema,
  TerminalCitationInlineSchema
]);
var TableCellSchema = z.object({
  cell_id: Id,
  inlines: z.array(InlineNodeSchema),
  alignment: z.enum(["left", "center", "right"]).nullable().optional()
}).strict();
var AnswerBlockSchema = z.lazy(
  () => z.discriminatedUnion("type", [
    z.object({ type: z.literal("paragraph"), block_id: Id, inlines: z.array(InlineNodeSchema) }).strict(),
    z.object({
      type: z.literal("heading"),
      block_id: Id,
      level: z.number().int().min(1).max(6),
      inlines: z.array(InlineNodeSchema)
    }).strict(),
    z.object({
      type: z.literal("code_block"),
      block_id: Id,
      value: z.string(),
      language: OptionalNullableString
    }).strict(),
    z.object({ type: z.literal("math_block"), block_id: Id, value: z.string() }).strict(),
    z.object({ type: z.literal("thematic_break"), block_id: Id }).strict(),
    z.object({
      type: z.literal("notice"),
      block_id: Id,
      tone: z.enum(["info", "warning", "error"]),
      inlines: z.array(InlineNodeSchema)
    }).strict(),
    z.object({ type: z.literal("artifact_ref"), block_id: Id, artifact_id: Id }).strict(),
    z.object({ type: z.literal("proposal_ref"), block_id: Id, group_id: Id }).strict(),
    z.object({
      type: z.literal("table"),
      block_id: Id,
      header: z.array(TableCellSchema),
      rows: z.array(z.array(TableCellSchema)),
      result_evidence_id: Id.optional(),
      result_columns: z.array(Id).optional()
    }).strict(),
    z.object({
      type: z.literal("list"),
      block_id: Id,
      ordered: z.boolean(),
      start: z.number().int().min(1).nullable().optional().default(null),
      items: z.array(
        z.object({
          item_id: Id,
          blocks: z.array(AnswerBlockSchema),
          checked: z.boolean().nullable().optional()
        }).strict()
      )
    }).strict(),
    z.object({ type: z.literal("blockquote"), block_id: Id, blocks: z.array(AnswerBlockSchema) }).strict()
  ])
);
var AnswerDocumentSchema = z.object({
  schema_version: z.literal(2),
  document_id: Id,
  revision: z.number().int().min(1),
  visibility: z.enum(["user", "transient"]),
  blocks: z.array(AnswerBlockSchema),
  plain_text: z.string(),
  suggested_actions: z.array(z.object({
    kind: z.enum(["task", "question"]),
    label: z.string().min(1).max(240),
    prompt: z.string().min(1).max(4e3)
  }).strict()).max(8).optional(),
  digest: Hash
}).strict();
var DocPointSchema = z.object({
  block_id: Id,
  container_id: Id,
  leaf_id: Id,
  utf8_offset: z.number().int().nonnegative(),
  affinity: z.enum(["before", "after"])
}).strict();
var AnswerSpanSchema = z.object({
  span_id: Id,
  claim_id: Id,
  start: DocPointSchema,
  end: DocPointSchema,
  quote: Id,
  quote_hash: Hash.optional()
}).strict().refine((span) => span.start.block_id === span.end.block_id, {
  message: "Answer span must remain within one block",
  path: ["end", "block_id"]
}).refine((span) => span.start.container_id === span.end.container_id, {
  message: "Answer span must remain within one inline container",
  path: ["end", "container_id"]
});
var SentenceSpanSchema = z.object({
  span_id: Id,
  citation_group_id: Id,
  start: DocPointSchema,
  end: DocPointSchema,
  quote: Id,
  quote_hash: Hash.optional()
}).strict();
var SentenceCitationGroupSchema = z.object({
  citation_group_id: Id,
  ordinal: z.number().int().nonnegative(),
  sentence_span_id: Id,
  claim_ids: z.array(Id).min(1),
  edge_ids: z.array(Id).min(1)
}).strict();
var AtomicClaimSchema = z.object({
  claim_id: Id,
  ordinal: z.number().int().nonnegative(),
  claim_text: Id,
  answer_span_id: Id,
  claim_type: z.enum(["numeric", "qualitative", "comparative", "derived", "recommendation"]),
  verifiability: z.enum(["verifiable", "interpretive", "normative"]),
  entity_scope: OptionalNullableId,
  temporal_scope: OptionalNullableId,
  polarity: z.enum(["positive", "negative"])
}).strict();
var EvidenceBindingSchema = z.object({
  evidence_id: Id,
  value_mention_ids: z.array(Id),
  evidence_span_ids: z.array(Id),
  role: z.enum(["premise", "context", "counterevidence"]),
  necessity: z.enum(["necessary", "redundant", "unknown"])
}).strict();
var ClaimEvidenceEdgeSchema = z.object({
  edge_id: Id,
  claim_id: Id,
  relation: z.enum(["supports", "contradicts", "insufficient"]),
  support_mode: z.enum(["direct", "derived", "joint"]),
  bindings: z.array(EvidenceBindingSchema),
  formula_id: OptionalNullableId,
  confidence: Confidence,
  evaluator: Id,
  explanation: OptionalNullableString
}).strict().superRefine((edge, ctx) => {
  if (edge.relation !== "insufficient" && edge.bindings.length === 0) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["bindings"],
      message: "Evidence is required"
    });
  }
  if (edge.support_mode === "joint" && edge.bindings.length < 2) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["bindings"],
      message: "Joint support needs two bindings"
    });
  }
  if (edge.support_mode === "derived" !== (edge.formula_id !== null)) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ["formula_id"],
      message: "Derived support requires exactly one formula"
    });
  }
});
var ClaimAssessmentSchema = z.object({
  assessment_id: Id,
  claim_id: Id,
  status: z.enum([
    "verified_direct",
    "verified_derived",
    "supported_external",
    "user_supplied",
    "unsupported",
    "contradicted",
    "unverifiable",
    "interpretive"
  ]),
  edge_ids: z.array(Id),
  confidence: Confidence,
  reason_codes: z.array(Id),
  authoritative: z.boolean()
}).strict();
var FormulaBaseShape = {
  formula_id: Id,
  output_evidence_id: Id,
  input_evidence_ids: z.array(Id)
};
var DecimalExpressionFormulaRecordSchema = z.object({
  ...FormulaBaseShape,
  kind: z.literal("decimal_expression"),
  expression: Id,
  evaluator_version: z.literal("decimal-expression-v1"),
  precision: z.number().int().min(1),
  rounding_mode: Id
}).strict();
var DateBucketFormulaRecordSchema = z.object({
  ...FormulaBaseShape,
  kind: z.literal("date_bucket"),
  input_evidence_ids: z.tuple([Id]),
  unit: z.enum(["year", "quarter", "month", "week", "day"]),
  timezone: z.string().optional(),
  evaluator_version: z.literal("arrow-calendar-v1")
}).strict();
var FormulaRecordSchema = z.discriminatedUnion("kind", [
  DecimalExpressionFormulaRecordSchema,
  DateBucketFormulaRecordSchema,
  z.object({
    ...FormulaBaseShape,
    kind: z.literal("period_equivalent"),
    input_evidence_ids: z.tuple([Id]),
    per_unit: z.enum(["year", "quarter", "month", "week", "day"])
  }).strict(),
  z.object({
    ...FormulaBaseShape,
    kind: z.literal("domain_function"),
    input_evidence_ids: z.tuple([Id]),
    output_path: Id
  }).strict(),
  z.object({
    ...FormulaBaseShape,
    kind: z.literal("literal_extremum"),
    input_evidence_ids: z.array(Id).min(1),
    operation: z.enum(["min", "max"]),
    evaluator_version: z.literal("arrow-extremum-v1")
  }).strict()
]);
var AttributionIssueSchema = z.object({
  code: Id,
  severity: z.enum(["info", "warning", "error"]),
  message: Id,
  claim_id: OptionalNullableId,
  evidence_id: OptionalNullableId,
  mention_id: OptionalNullableId,
  span_id: OptionalNullableId
}).strict();
var AttributionMetricSchema = z.object({
  name: Id,
  numerator: z.number().int().nonnegative(),
  denominator: z.number().int().nonnegative(),
  value: DecimalString
}).strict();
var AttributionGraphSnapshotSchema = z.object({
  schema_version: z.literal(4),
  graph_id: Id,
  run_id: Id,
  session_id: Id,
  document_id: Id,
  revision: z.number().int().min(1),
  sources: z.array(SourceRecordSchema),
  evidence: z.array(EvidenceItemSchema),
  evidence_spans: z.array(EvidenceSpanSchema),
  claims: z.array(AtomicClaimSchema),
  answer_spans: z.array(AnswerSpanSchema),
  sentence_spans: z.array(SentenceSpanSchema),
  citation_groups: z.array(SentenceCitationGroupSchema),
  edges: z.array(ClaimEvidenceEdgeSchema),
  assessments: z.array(ClaimAssessmentSchema),
  formulas: z.array(FormulaRecordSchema),
  issues: z.array(AttributionIssueSchema),
  metrics: z.array(AttributionMetricSchema),
  graph_hash: Hash
}).strict();
var AttributedAnswerSchema = z.object({ document: AnswerDocumentSchema, attribution: AttributionGraphSnapshotSchema }).strict().superRefine((answer, ctx) => validateClosure(answer, ctx));
var collectDocumentReferences = (document) => {
  const artifactIds = /* @__PURE__ */ new Set();
  const proposalGroupIds = /* @__PURE__ */ new Set();
  walkBlocks(document.blocks, (block) => {
    if (block.type === "artifact_ref") artifactIds.add(block.artifact_id);
    if (block.type === "proposal_ref") proposalGroupIds.add(block.group_id);
  });
  return { artifactIds, proposalGroupIds };
};
var issue = (ctx, message, path2 = []) => ctx.addIssue({ code: z.ZodIssueCode.custom, message, path: path2 });
var uniqueIndex = (values, idOf, label, ctx) => {
  const index = /* @__PURE__ */ new Map();
  for (const value of values) {
    const id = idOf(value);
    if (index.has(id)) issue(ctx, `Duplicate ${label} "${id}"`);
    index.set(id, value);
  }
  return index;
};
var walkBlocks = (blocks, visit) => {
  for (const block of blocks) {
    visit(block);
    if (block.type === "blockquote") walkBlocks(block.blocks, visit);
    if (block.type === "list") {
      for (const item of block.items) walkBlocks(item.blocks, visit);
    }
  }
};
var blockInlineContainers = (block) => {
  if (block.type === "paragraph" || block.type === "heading" || block.type === "notice") {
    return [{ containerId: block.block_id, inlines: block.inlines }];
  }
  if (block.type === "table") {
    return [...block.header, ...block.rows.flat()].map((cell) => ({
      containerId: cell.cell_id,
      inlines: cell.inlines
    }));
  }
  return [];
};
var inlineText = (inline, evidenceIndex) => {
  if (inline.type === "text" || inline.type === "link") return inline.text;
  if (inline.type === "evidence_value")
    return inline.display_value ?? evidenceIndex.get(inline.evidence_id)?.display_value ?? "";
  if (inline.type === "inline_math") return inline.value;
  if (inline.type === "soft_break" || inline.type === "hard_break") return "\n";
  return "";
};
var tableClaimContexts = (blocks, evidence) => {
  const contexts = /* @__PURE__ */ new Map();
  const visible = (inlines) => inlines.map((node) => inlineText(node, evidence)).join("").trim();
  const visit = (sequence, inheritedHeading = "") => {
    let heading = inheritedHeading;
    for (const block of sequence) {
      if (block.type === "heading") heading = visible(block.inlines);
      else if (block.type === "list") for (const item of block.items) visit(item.blocks, heading);
      else if (block.type === "blockquote") visit(block.blocks, heading);
      else if (block.type === "table") {
        const headers = block.header.map((cell) => visible(cell.inlines));
        for (const row of block.rows) {
          const axes = row.filter(
            (cell) => !cell.inlines.some(
              (node) => node.type === "evidence_value" && evidence.get(node.evidence_id)?.quantity != null
            )
          );
          row.forEach((cell, index) => {
            const column = headers[index] ?? "";
            const context = [
              ...heading ? [`section: ${heading}`] : [],
              ...column ? [`column: ${column}`] : [],
              ...axes.filter((axis) => axis.cell_id !== cell.cell_id).map((axis) => visible(axis.inlines)).filter(Boolean).map((axis) => `row: ${axis}`)
            ];
            contexts.set(cell.cell_id, context.length ? `[${context.join("; ")}] ` : "");
          });
        }
      }
    }
  };
  visit(blocks);
  return contexts;
};
var sliceUtf8 = (value, start, end) => {
  const encoded = new TextEncoder().encode(value);
  if (start > end || end > encoded.length) return null;
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(encoded.slice(start, end));
  } catch {
    return null;
  }
};
var validateClosure = (answer, ctx) => {
  const { document, attribution } = answer;
  if (document.document_id !== attribution.document_id)
    issue(ctx, "Document id does not match graph");
  if (document.revision !== attribution.revision)
    issue(ctx, "Document revision does not match graph");
  const sourceIndex = uniqueIndex(
    attribution.sources,
    (source) => source.source_id,
    "source id",
    ctx
  );
  const evidenceIndex = uniqueIndex(
    attribution.evidence,
    (item) => item.evidence_id,
    "evidence id",
    ctx
  );
  const evidenceSpanIndex = uniqueIndex(
    attribution.evidence_spans,
    (span) => span.span_id,
    "evidence span id",
    ctx
  );
  const claimIndex = uniqueIndex(attribution.claims, (claim) => claim.claim_id, "claim id", ctx);
  const answerSpanIndex = uniqueIndex(
    attribution.answer_spans,
    (span) => span.span_id,
    "answer span id",
    ctx
  );
  const sentenceSpanIndex = uniqueIndex(
    attribution.sentence_spans,
    (span) => span.span_id,
    "sentence span id",
    ctx
  );
  const citationGroupIndex = uniqueIndex(
    attribution.citation_groups,
    (group) => group.citation_group_id,
    "citation group id",
    ctx
  );
  const edgeIndex = uniqueIndex(attribution.edges, (edge) => edge.edge_id, "edge id", ctx);
  const formulaIndex = uniqueIndex(
    attribution.formulas,
    (formula) => formula.formula_id,
    "formula id",
    ctx
  );
  for (const span of attribution.evidence_spans) {
    const source = sourceIndex.get(span.source_id);
    if (!source)
      issue(ctx, `Evidence span "${span.span_id}" references unknown source "${span.source_id}"`);
    if (source && source.source_revision !== span.source_revision)
      issue(ctx, `Evidence span "${span.span_id}" has a source revision mismatch`);
  }
  for (const evidence of attribution.evidence) {
    for (const spanId of evidence.source_span_ids) {
      if (!evidenceSpanIndex.has(spanId))
        issue(ctx, `Evidence "${evidence.evidence_id}" references unknown source span "${spanId}"`);
    }
  }
  const blockIds = /* @__PURE__ */ new Set();
  const leafToLocation = /* @__PURE__ */ new Map();
  const containerLeaves = /* @__PURE__ */ new Map();
  const mentions = /* @__PURE__ */ new Map();
  const textNodes = /* @__PURE__ */ new Map();
  const textTargets = /* @__PURE__ */ new Map();
  for (const edge of attribution.edges) {
    for (const binding of edge.bindings) {
      for (const nodeId of binding.value_mention_ids) {
        textTargets.set(nodeId, { evidenceId: binding.evidence_id, claimId: edge.claim_id, edgeId: edge.edge_id });
      }
    }
  }
  const terminalCitations = /* @__PURE__ */ new Map();
  walkBlocks(document.blocks, (block) => {
    if (blockIds.has(block.block_id)) issue(ctx, `Duplicate answer block id "${block.block_id}"`);
    blockIds.add(block.block_id);
    for (const { containerId, inlines } of blockInlineContainers(block)) {
      for (const inline of inlines) {
        if (leafToLocation.has(inline.node_id))
          issue(ctx, `Duplicate answer leaf id "${inline.node_id}"`);
        leafToLocation.set(inline.node_id, { blockId: block.block_id, containerId });
        containerLeaves.set(containerId, [
          ...containerLeaves.get(containerId) ?? [],
          { leafId: inline.node_id, text: inlineText(inline, evidenceIndex) }
        ]);
        if (inline.type === "terminal_citation") {
          if (terminalCitations.has(inline.citation_group_id))
            issue(ctx, `Duplicate terminal citation "${inline.citation_group_id}"`);
          terminalCitations.set(inline.citation_group_id, inline.node_id);
          continue;
        }
        if (inline.type === "text") textNodes.set(inline.node_id, inline);
        if (inline.type !== "evidence_value") continue;
        if (mentions.has(inline.mention_id))
          issue(ctx, `Duplicate mention id "${inline.mention_id}"`);
        mentions.set(inline.mention_id, {
          evidenceIds: /* @__PURE__ */ new Set([inline.evidence_id]),
          claimId: inline.claim_id,
          edgeId: inline.edge_id
        });
      }
    }
  });
  for (const [nodeId, target] of textTargets) {
    const inline = textNodes.get(nodeId);
    if (!inline || mentions.has(nodeId)) continue;
    if (inline.text !== evidenceIndex.get(target.evidenceId)?.display_value)
      issue(ctx, `Bound text "${nodeId}" differs from its source value`);
    mentions.set(nodeId, { evidenceIds: /* @__PURE__ */ new Set([target.evidenceId]), claimId: target.claimId, edgeId: target.edgeId });
  }
  for (const claim of attribution.claims) {
    if (!answerSpanIndex.has(claim.answer_span_id))
      issue(ctx, `Claim "${claim.claim_id}" references unknown answer span`);
  }
  const tableContexts = tableClaimContexts(document.blocks, evidenceIndex);
  for (const span of attribution.answer_spans) {
    if (!claimIndex.has(span.claim_id))
      issue(ctx, `Answer span "${span.span_id}" references unknown claim`);
    for (const point of [span.start, span.end]) {
      const location = leafToLocation.get(point.leaf_id);
      if (location?.blockId !== point.block_id || location.containerId !== point.container_id)
        issue(ctx, `Answer span "${span.span_id}" points outside its block`);
    }
    const leaves = containerLeaves.get(span.start.container_id) ?? [];
    const startIndex = leaves.findIndex((leaf) => leaf.leafId === span.start.leaf_id);
    const endIndex = leaves.findIndex((leaf) => leaf.leafId === span.end.leaf_id);
    if (startIndex < 0 || endIndex < startIndex) {
      issue(ctx, `Answer span "${span.span_id}" has invalid leaf ordering`);
      continue;
    }
    const rendered = [];
    let invalidOffset = false;
    for (let index = startIndex; index <= endIndex; index += 1) {
      const leaf = leaves[index];
      const encodedLength = new TextEncoder().encode(leaf.text).length;
      const start = index === startIndex ? span.start.utf8_offset : 0;
      const end = index === endIndex ? span.end.utf8_offset : encodedLength;
      const sliced = sliceUtf8(leaf.text, start, end);
      if (sliced === null) {
        invalidOffset = true;
        break;
      }
      rendered.push(sliced);
    }
    if (invalidOffset) {
      issue(ctx, `Answer span "${span.span_id}" has an invalid UTF-8 offset`);
      continue;
    }
    if (rendered.join("") !== span.quote)
      issue(ctx, `Answer span "${span.span_id}" quote differs from the document`);
    const claim = claimIndex.get(span.claim_id);
    if (claim && claim.claim_text !== span.quote && claim.claim_text !== `${tableContexts.get(span.start.container_id) ?? ""}${span.quote}`)
      issue(ctx, `Claim "${claim.claim_id}" text differs from its answer span`);
  }
  if (terminalCitations.size !== citationGroupIndex.size || [...terminalCitations.keys()].some((groupId) => !citationGroupIndex.has(groupId))) {
    issue(ctx, "Terminal citation nodes and citation groups differ");
  }
  for (const group of attribution.citation_groups) {
    const sentenceSpan = sentenceSpanIndex.get(group.sentence_span_id);
    if (!sentenceSpan || sentenceSpan.citation_group_id !== group.citation_group_id) {
      issue(ctx, `Citation group "${group.citation_group_id}" has no reciprocal sentence span`);
      continue;
    }
    for (const point of [sentenceSpan.start, sentenceSpan.end]) {
      const location = leafToLocation.get(point.leaf_id);
      if (location?.blockId !== point.block_id || location.containerId !== point.container_id)
        issue(ctx, `Sentence span "${sentenceSpan.span_id}" points outside its container`);
    }
    const leaves = containerLeaves.get(sentenceSpan.start.container_id) ?? [];
    const startIndex = leaves.findIndex((leaf) => leaf.leafId === sentenceSpan.start.leaf_id);
    const endIndex = leaves.findIndex((leaf) => leaf.leafId === sentenceSpan.end.leaf_id);
    const rendered = [];
    if (startIndex < 0 || endIndex < startIndex) {
      issue(ctx, `Sentence span "${sentenceSpan.span_id}" has invalid leaf ordering`);
    } else {
      for (let index = startIndex; index <= endIndex; index += 1) {
        const leaf = leaves[index];
        const encodedLength = new TextEncoder().encode(leaf.text).length;
        const start = index === startIndex ? sentenceSpan.start.utf8_offset : 0;
        const end = index === endIndex ? sentenceSpan.end.utf8_offset : encodedLength;
        const sliced = sliceUtf8(leaf.text, start, end);
        if (sliced === null) {
          issue(ctx, `Sentence span "${sentenceSpan.span_id}" has invalid UTF-8 offsets`);
          break;
        }
        rendered.push(sliced);
      }
      if (rendered.join("") !== sentenceSpan.quote)
        issue(ctx, `Sentence span "${sentenceSpan.span_id}" quote differs from the document`);
    }
    for (const claimId of group.claim_ids) {
      if (!claimIndex.has(claimId))
        issue(ctx, `Citation group "${group.citation_group_id}" references unknown claim`);
    }
    for (const edgeId of group.edge_ids) {
      const edge = edgeIndex.get(edgeId);
      if (!edge) {
        issue(ctx, `Citation group "${group.citation_group_id}" references unknown edge`);
        continue;
      }
      if (!group.claim_ids.includes(edge.claim_id))
        issue(ctx, `Citation group "${group.citation_group_id}" contains another claim's edge`);
    }
  }
  for (const edge of attribution.edges) {
    if (!claimIndex.has(edge.claim_id))
      issue(ctx, `Edge "${edge.edge_id}" references unknown claim`);
    if (edge.formula_id && !formulaIndex.has(edge.formula_id))
      issue(ctx, `Edge "${edge.edge_id}" references unknown formula`);
    for (const binding of edge.bindings) {
      if (!evidenceIndex.has(binding.evidence_id))
        issue(ctx, `Edge "${edge.edge_id}" references unknown evidence "${binding.evidence_id}"`);
      for (const spanId of binding.evidence_span_ids) {
        if (!evidenceSpanIndex.has(spanId))
          issue(ctx, `Edge "${edge.edge_id}" references unknown evidence span "${spanId}"`);
        const evidence = evidenceIndex.get(binding.evidence_id);
        if (evidence && !evidence.source_span_ids.includes(spanId))
          issue(ctx, `Edge "${edge.edge_id}" localizes outside evidence "${binding.evidence_id}"`);
      }
      for (const mentionId of binding.value_mention_ids) {
        const mention = mentions.get(mentionId);
        if (!mention) {
          issue(ctx, `Edge "${edge.edge_id}" references unknown mention "${mentionId}"`);
        } else if (mention.claimId !== edge.claim_id || mention.edgeId !== edge.edge_id) {
          issue(ctx, `Edge "${edge.edge_id}" and mention "${mentionId}" disagree`);
        }
      }
    }
  }
  for (const [mentionId, mention] of mentions) {
    for (const evidenceId of mention.evidenceIds) {
      if (!evidenceIndex.has(evidenceId))
        issue(ctx, `Mention "${mentionId}" references unknown evidence "${evidenceId}"`);
    }
    if (!claimIndex.has(mention.claimId))
      issue(ctx, `Mention "${mentionId}" references unknown claim`);
    const edge = edgeIndex.get(mention.edgeId);
    if (!edge || edge.claim_id !== mention.claimId) {
      issue(ctx, `Mention "${mentionId}" references an invalid edge`);
      continue;
    }
    const boundEvidence = new Set(
      edge.bindings.filter((binding) => binding.value_mention_ids.includes(mentionId)).map((binding) => binding.evidence_id)
    );
    for (const evidenceId of mention.evidenceIds) {
      if (!boundEvidence.has(evidenceId))
        issue(ctx, `Mention "${mentionId}" is not bound to evidence "${evidenceId}" by its edge`);
    }
  }
  const authoritativeClaims = /* @__PURE__ */ new Set();
  uniqueIndex(
    attribution.assessments,
    (assessment) => assessment.assessment_id,
    "assessment id",
    ctx
  );
  for (const assessment of attribution.assessments) {
    if (!claimIndex.has(assessment.claim_id))
      issue(ctx, `Assessment "${assessment.assessment_id}" references unknown claim`);
    if (assessment.authoritative) authoritativeClaims.add(assessment.claim_id);
    for (const edgeId of assessment.edge_ids) {
      if (!edgeIndex.has(edgeId))
        issue(ctx, `Assessment "${assessment.assessment_id}" references unknown edge "${edgeId}"`);
    }
  }
  for (const claim of attribution.claims) {
    if (claim.verifiability === "verifiable" && !authoritativeClaims.has(claim.claim_id)) {
      issue(ctx, `Verifiable claim "${claim.claim_id}" has no authoritative assessment`);
    }
  }
  for (const formula of attribution.formulas) {
    if (!evidenceIndex.has(formula.output_evidence_id))
      issue(ctx, `Formula "${formula.formula_id}" has unknown output evidence`);
    for (const evidenceId of formula.input_evidence_ids) {
      if (!evidenceIndex.has(evidenceId))
        issue(ctx, `Formula "${formula.formula_id}" has unknown input evidence "${evidenceId}"`);
    }
  }
};

// ../runtime-contracts/src/genui.ts
import { z as z2 } from "zod";
var GENUI_MIME = "application/vnd.vestry.genui+json";
var PointSchema = z2.object({
  label: z2.string(),
  value: z2.string().refine((value) => value.trim() !== "" && Number.isFinite(Number(value))),
  evidence_id: z2.string().min(1)
}).strict();
var ChartDatasetSchema = z2.object({
  title: z2.string(),
  unit: z2.string(),
  axis: z2.enum(["time", "category"]),
  points: z2.array(PointSchema).min(1)
}).strict();
var GenUiDocumentSchema = z2.object({
  schema_version: z2.literal(1),
  view_id: z2.string().min(1),
  revision: z2.number().int().min(1),
  previous_artifact_id: z2.string().nullable(),
  spec: z2.object({
    root: z2.string(),
    state: z2.record(z2.string(), z2.unknown()).default({}),
    elements: z2.record(
      z2.string(),
      z2.object({
        type: z2.enum(["Stack", "Grid", "LineChart", "PieChart"]),
        props: z2.record(z2.string(), z2.union([z2.string(), z2.number().int()])),
        children: z2.array(z2.string()).default([])
      }).strict()
    )
  }).strict(),
  datasets: z2.record(z2.string(), ChartDatasetSchema),
  status: z2.enum(["composing", "complete", "incomplete"]).default("complete")
}).strict().superRefine((ui, ctx) => {
  const fail2 = (message) => ctx.addIssue({ code: "custom", message });
  const root = ui.spec.elements[ui.spec.root];
  if (!root || !["Stack", "Grid"].includes(root.type)) return fail2("GenUI requires a layout root");
  const visited = /* @__PURE__ */ new Set();
  const used = /* @__PURE__ */ new Set();
  const visit = (id) => {
    const element = ui.spec.elements[id];
    if (!element || visited.has(id)) return fail2("Missing, shared or cyclic element");
    visited.add(id);
    if (element.type === "Stack" || element.type === "Grid") {
      if (element.type === "Stack" ? Object.keys(element.props).length !== 0 : Object.keys(element.props).join() !== "columns" || ![2, 3].includes(Number(element.props.columns)))
        fail2("Invalid layout props");
      element.children.forEach(visit);
      return;
    }
    if (element.children.length || Object.keys(element.props).join() !== "datasetId")
      return fail2("Invalid chart component");
    const datasetId = String(element.props.datasetId);
    const dataset = ui.datasets[datasetId];
    if (!dataset) return fail2("Unknown chart dataset");
    used.add(datasetId);
    if (element.type === "LineChart" && dataset.axis !== "time")
      fail2("Line chart requires time data");
    if (element.type === "PieChart" && (dataset.axis !== "category" || dataset.points.some((p) => Number(p.value) < 0) || !dataset.points.some((p) => Number(p.value) > 0)))
      fail2("Pie chart requires nonnegative parts with a positive total");
  };
  visit(ui.spec.root);
  if (visited.size !== Object.keys(ui.spec.elements).length) fail2("Unreachable element");
  if (used.size !== Object.keys(ui.datasets).length) fail2("Unused chart datasets");
});

// ../runtime-contracts/src/runtimeEvents.ts
import { sha256 as sha2562 } from "@noble/hashes/sha256";
import { bytesToHex as bytesToHex2 } from "@noble/hashes/utils";
import { z as z3 } from "zod";
var runtimeObject = (shape) => z3.object(shape).strict();
var PreservedStringSchema = z3.string();
var TrimmedStringSchema = z3.string().trim();
var NonBlankStringSchema = TrimmedStringSchema.min(1);
var PreservedNonBlankStringSchema = PreservedStringSchema.min(1).refine(
  (value) => value.trim().length > 0,
  "Expected non-whitespace text"
);
var JsonValueSchema2 = z3.lazy(
  () => z3.union([
    PreservedStringSchema,
    z3.number().finite(),
    z3.boolean(),
    z3.null(),
    z3.array(JsonValueSchema2),
    z3.record(z3.string(), JsonValueSchema2)
  ])
);
var JsonObjectSchema = z3.record(z3.string(), JsonValueSchema2);
var RuntimeEventBaseSchema = runtimeObject({
  run_id: NonBlankStringSchema,
  sequence: z3.number().int().min(0),
  node: TrimmedStringSchema.nullable().optional().default(null)
});
var ProvenanceLocatorSchema = runtimeObject({
  uri: TrimmedStringSchema.nullable().optional().default(null),
  path: TrimmedStringSchema.nullable().optional().default(null),
  record_key: TrimmedStringSchema.nullable().optional().default(null),
  start_char: z3.number().int().min(0).nullable().optional().default(null),
  end_char: z3.number().int().min(0).nullable().optional().default(null)
}).superRefine((locator, ctx) => {
  if (locator.start_char !== null && locator.end_char !== null && locator.end_char < locator.start_char) {
    ctx.addIssue({
      code: z3.ZodIssueCode.custom,
      message: "end_char must be greater than or equal to start_char",
      path: ["end_char"]
    });
  }
});
var ProvenanceRecordSchema = runtimeObject({
  provenance_id: NonBlankStringSchema,
  source_kind: z3.enum([
    "ledger",
    "tool",
    "memory",
    "document",
    "web",
    "market",
    "user",
    "system",
    "derived"
  ]),
  title: NonBlankStringSchema,
  snippet: TrimmedStringSchema.nullable().optional().default(null),
  locator: ProvenanceLocatorSchema.nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({})
});
var ArtifactPayloadSchema = runtimeObject({
  schema_version: z3.literal(2),
  artifact_id: NonBlankStringSchema,
  kind: z3.enum([
    "table",
    "chart",
    "json",
    "markdown",
    "text",
    "formula",
    "timeseries",
    "document",
    "image",
    "file",
    "other"
  ]),
  name: NonBlankStringSchema,
  mime: NonBlankStringSchema,
  sha256: TrimmedStringSchema.regex(/^[a-f0-9]{64}$/),
  byte_length: z3.number().int().min(0),
  content: z3.discriminatedUnion("kind", [
    runtimeObject({ kind: z3.literal("inline"), data: JsonValueSchema2 }),
    runtimeObject({
      kind: z3.literal("stored"),
      href: TrimmedStringSchema.regex(
        /^\/agents\/sessions\/[^/?#]+\/analysis-artifacts\/[^/?#]+\/[^/?#]+\/[^/?#]+$/
      )
    })
  ]),
  source_ids: z3.array(NonBlankStringSchema),
  evidence_ids: z3.array(NonBlankStringSchema),
  derivation_ids: z3.array(NonBlankStringSchema)
}).superRefine((artifact, ctx) => {
  if (artifact.mime === GENUI_MIME) {
    const result = artifact.content.kind === "inline" ? GenUiDocumentSchema.safeParse(artifact.content.data) : null;
    if (artifact.kind !== "chart" || !result?.success) {
      ctx.addIssue({ code: "custom", message: "Invalid GenUI artifact", path: ["content"] });
    } else if (Object.values(result.data.datasets).some(
      (dataset) => dataset.points.some((point) => !artifact.evidence_ids.includes(point.evidence_id))
    )) {
      ctx.addIssue({ code: "custom", message: "GenUI datasets must be bound to artifact evidence", path: ["evidence_ids"] });
    }
  }
  for (const field of ["source_ids", "evidence_ids", "derivation_ids"]) {
    const seen = /* @__PURE__ */ new Set();
    for (const [index, id] of artifact[field].entries()) {
      if (seen.has(id)) {
        ctx.addIssue({
          code: z3.ZodIssueCode.custom,
          message: `${field} must not contain duplicate ids`,
          path: [field, index]
        });
      }
      seen.add(id);
    }
  }
  if (artifact.content.kind === "inline") {
    let encoded;
    try {
      encoded = canonicalJsonBytes(artifact.content.data);
    } catch (error) {
      ctx.addIssue({
        code: z3.ZodIssueCode.custom,
        message: error instanceof Error ? error.message : "Invalid inline artifact JSON",
        path: ["content", "data"]
      });
      return;
    }
    if (artifact.byte_length !== encoded.byteLength) {
      ctx.addIssue({
        code: z3.ZodIssueCode.custom,
        message: "inline artifact byte_length does not match content",
        path: ["byte_length"]
      });
    }
    if (artifact.sha256 !== bytesToHex2(sha2562(encoded))) {
      ctx.addIssue({
        code: z3.ZodIssueCode.custom,
        message: "inline artifact sha256 does not match content",
        path: ["sha256"]
      });
    }
  }
});
var ArtifactPayloadListSchema = z3.array(ArtifactPayloadSchema).superRefine((artifacts, ctx) => {
  const seen = /* @__PURE__ */ new Set();
  for (const [index, artifact] of artifacts.entries()) {
    if (seen.has(artifact.artifact_id)) {
      ctx.addIssue({
        code: z3.ZodIssueCode.custom,
        message: "Artifact ids must be unique",
        path: [index, "artifact_id"]
      });
    }
    seen.add(artifact.artifact_id);
  }
});
var RetrievalItemSchema = runtimeObject({
  provenance: ProvenanceRecordSchema,
  score: z3.number().min(0).max(1).nullable().optional().default(null)
});
var TokenUsageSchema = runtimeObject({
  input_tokens: z3.number().int().min(0).default(0),
  cached_input_tokens: z3.number().int().min(0).default(0),
  output_tokens: z3.number().int().min(0).default(0),
  reasoning_tokens: z3.number().int().min(0).default(0)
});
var ProviderAttemptSummarySchema = runtimeObject({
  started: z3.number().int().min(0).default(0),
  completed: z3.number().int().min(0).default(0),
  failed: z3.number().int().min(0).default(0),
  cancelled: z3.number().int().min(0).default(0),
  retried: z3.number().int().min(0).default(0),
  in_flight: z3.number().int().min(0).default(0),
  usage_reported_attempts: z3.number().int().min(0).default(0),
  usage_missing_attempts: z3.number().int().min(0).default(0),
  unknown_usage_attempts: z3.number().int().min(0).default(0),
  usage: TokenUsageSchema.prefault({}),
  provider_usage_evaluable: z3.boolean().default(false)
}).superRefine((attempts, ctx) => {
  const terminal = attempts.completed + attempts.failed + attempts.cancelled;
  if (terminal + attempts.in_flight !== attempts.started) {
    ctx.addIssue({
      code: z3.ZodIssueCode.custom,
      message: "Provider attempt terminals plus in_flight must equal started",
      path: ["started"]
    });
  }
  if (attempts.retried > attempts.failed + attempts.cancelled) {
    ctx.addIssue({
      code: z3.ZodIssueCode.custom,
      message: "Retried attempts require a failed or cancelled terminal",
      path: ["retried"]
    });
  }
  if (attempts.usage_reported_attempts + attempts.usage_missing_attempts !== attempts.completed) {
    ctx.addIssue({
      code: z3.ZodIssueCode.custom,
      message: "Every completed attempt must reconcile provider usage",
      path: ["usage_reported_attempts"]
    });
  }
  if (attempts.unknown_usage_attempts !== attempts.failed + attempts.cancelled) {
    ctx.addIssue({
      code: z3.ZodIssueCode.custom,
      message: "Every failed or cancelled attempt has unknown provider usage",
      path: ["unknown_usage_attempts"]
    });
  }
  const expectedEvaluable = Boolean(
    attempts.started && attempts.in_flight === 0 && attempts.completed === attempts.started && attempts.usage_reported_attempts === attempts.started && attempts.usage_missing_attempts === 0 && attempts.unknown_usage_attempts === 0 && attempts.failed === 0 && attempts.cancelled === 0 && attempts.retried === 0
  );
  if (attempts.provider_usage_evaluable !== expectedEvaluable) {
    ctx.addIssue({
      code: z3.ZodIssueCode.custom,
      message: "provider_usage_evaluable does not match provider attempt evidence",
      path: ["provider_usage_evaluable"]
    });
  }
}).prefault({});
var refineAttributedArtifactEnvelope = (output2, ctx) => {
  const parsed = AttributedAnswerSchema.safeParse({
    document: output2.document,
    attribution: output2.attribution
  });
  if (!parsed.success) {
    for (const issue2 of parsed.error.issues) ctx.addIssue({ ...issue2, path: issue2.path });
  }
  const sourceIds = new Set(output2.attribution.sources.map((source) => source.source_id));
  const evidenceIds = new Set(output2.attribution.evidence.map((evidence) => evidence.evidence_id));
  const derivationIds = new Set(output2.attribution.formulas.map((formula) => formula.formula_id));
  for (const [artifactIndex, artifact] of output2.artifacts.entries()) {
    for (const [sourceIndex, sourceId] of artifact.source_ids.entries()) {
      if (!sourceIds.has(sourceId)) {
        ctx.addIssue({
          code: z3.ZodIssueCode.custom,
          message: `Artifact "${artifact.artifact_id}" references unknown source "${sourceId}"`,
          path: ["artifacts", artifactIndex, "source_ids", sourceIndex]
        });
      }
    }
    for (const [evidenceIndex, evidenceId] of artifact.evidence_ids.entries()) {
      if (!evidenceIds.has(evidenceId)) {
        ctx.addIssue({
          code: z3.ZodIssueCode.custom,
          message: `Artifact "${artifact.artifact_id}" references unknown evidence "${evidenceId}"`,
          path: ["artifacts", artifactIndex, "evidence_ids", evidenceIndex]
        });
      }
    }
    for (const [derivationIndex, derivationId] of artifact.derivation_ids.entries()) {
      if (!derivationIds.has(derivationId)) {
        ctx.addIssue({
          code: z3.ZodIssueCode.custom,
          message: `Artifact "${artifact.artifact_id}" references unknown derivation "${derivationId}"`,
          path: ["artifacts", artifactIndex, "derivation_ids", derivationIndex]
        });
      }
    }
  }
  const availableArtifactIds = new Set(output2.artifacts.map((artifact) => artifact.artifact_id));
  for (const artifactId of collectDocumentReferences(output2.document).artifactIds) {
    if (!availableArtifactIds.has(artifactId)) {
      ctx.addIssue({
        code: z3.ZodIssueCode.custom,
        message: `Answer document references missing artifact "${artifactId}"`,
        path: ["document", "blocks"]
      });
    }
  }
};
var AttributedArtifactEnvelopeSchema = runtimeObject({
  document: AnswerDocumentSchema,
  attribution: AttributionGraphSnapshotSchema,
  artifacts: ArtifactPayloadListSchema
}).superRefine(refineAttributedArtifactEnvelope);
var RunOutputSchema = runtimeObject({
  document: AnswerDocumentSchema,
  attribution: AttributionGraphSnapshotSchema,
  artifacts: ArtifactPayloadListSchema.default([]),
  usage: TokenUsageSchema.nullable().optional().default(null),
  duration_ms: z3.number().int().min(0).nullable().optional().default(null),
  provider_model: TrimmedStringSchema.nullable().optional().default(null),
  provider_attempts: ProviderAttemptSummarySchema
}).superRefine(refineAttributedArtifactEnvelope);
var RunErrorSchema = runtimeObject({
  code: TrimmedStringSchema.nullable().optional().default(null),
  message: NonBlankStringSchema,
  retryable: z3.boolean().default(false),
  details: JsonObjectSchema.optional().default({})
});
var RunStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("run_started"),
  input: PreservedNonBlankStringSchema,
  thread_id: TrimmedStringSchema.nullable().optional().default(null),
  assistant_id: TrimmedStringSchema.nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({})
}).strict();
var WorkUpdateEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("work_update"),
  item_id: NonBlankStringSchema,
  provider_turn: z3.number().int().min(0),
  state: z3.literal("working").default("working"),
  label_key: z3.literal("working").default("working"),
  related_call_ids: z3.array(NonBlankStringSchema).default([]),
  source: z3.literal("runtime_policy").default("runtime_policy")
});
var WebSearchActivitySourceSchema = runtimeObject({
  url: NonBlankStringSchema,
  title: NonBlankStringSchema.nullable().optional().default(null),
  published_at: NonBlankStringSchema.nullable().optional().default(null),
  source: NonBlankStringSchema.nullable().optional().default(null)
});
var WebSearchActivityDetailsSchema = runtimeObject({
  schema_version: z3.literal(2),
  action: z3.enum(["search", "open_page", "find_in_page", "other"]).nullable().optional().default(null),
  query: NonBlankStringSchema.nullable().optional().default(null),
  queries: z3.array(NonBlankStringSchema).default([]),
  url: NonBlankStringSchema.nullable().optional().default(null),
  pattern: NonBlankStringSchema.nullable().optional().default(null),
  sources: z3.array(WebSearchActivitySourceSchema).default([]),
  error: NonBlankStringSchema.nullable().optional().default(null)
});
var WorkActivityEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("work_activity"),
  item_id: NonBlankStringSchema,
  activity_key: z3.enum([
    "preparing",
    "reviewing_context",
    "matching_capabilities",
    "assembling_context",
    "preparing_verification",
    "checking_evidence",
    "starting_analysis",
    "context_compaction",
    "web_search"
  ]),
  status: z3.enum(["started", "completed", "failed"]),
  duration_ms: z3.number().int().min(0).nullable().optional().default(null),
  metadata: JsonObjectSchema.optional().default({}),
  details: WebSearchActivityDetailsSchema.nullable().optional().default(null),
  source: z3.literal("orchestrator").default("orchestrator")
});
var ContextWindowUsageEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("context_window_usage"),
  active_context_tokens: z3.number().int().min(0),
  model_context_window: z3.number().int().positive(),
  provider_model: NonBlankStringSchema,
  source: z3.enum(["provider", "compaction", "request_estimate"])
});
var RetrievalEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("retrieval"),
  source: z3.enum([
    "memory",
    "knowledge",
    "success_cases",
    "domain_knowledge",
    "web",
    "market",
    "ledger",
    "skill",
    "other"
  ]),
  query: NonBlankStringSchema,
  items: z3.array(RetrievalItemSchema).default([]),
  duration_ms: z3.number().int().min(0).nullable().optional().default(null)
});
var ToolArtifactRefSchema = runtimeObject({
  reference_id: NonBlankStringSchema,
  summary: TrimmedStringSchema.nullable().optional().default(null),
  reference_kind: z3.enum(["json_ref", "text_ref"]).nullable().optional().default(null),
  fetch_tool_name: TrimmedStringSchema.nullable().optional().default(null)
});
var ToolDisplayBaseShape = {
  user_facing_name: NonBlankStringSchema,
  group: NonBlankStringSchema,
  collapse_kind: z3.enum(["default", "search", "read", "list", "skill"]).default("default"),
  result_kind: z3.enum(["text", "metric", "table", "document", "artifact_ref", "approval"]).default("text"),
  transparent_wrapper: z3.boolean().default(false),
  render_grouped: z3.boolean().default(false),
  hidden: z3.boolean().default(false),
  state: z3.enum(["running", "success", "error", "pending", "ask", "allow", "deny", "passthrough"]),
  label: TrimmedStringSchema.nullable().optional().default(null),
  tag: TrimmedStringSchema.nullable().optional().default(null),
  artifact_ref: ToolArtifactRefSchema.nullable().optional().default(null)
};
var ToolCapabilityKindSchema = z3.enum([
  "skill",
  "read",
  "search",
  "command",
  "analysis",
  "action"
]);
var ToolInteractionKindSchema = z3.enum(["none", "question", "permission", "proposal"]);
var ToolSurfaceSchema = z3.enum(["work", "interaction", "answer_body"]);
var ToolDisplayPayloadSchema = runtimeObject({
  schema_version: z3.literal(2),
  ...ToolDisplayBaseShape,
  capability_kind: ToolCapabilityKindSchema,
  interaction_kind: ToolInteractionKindSchema,
  activity_surface: ToolSurfaceSchema,
  result_surface: ToolSurfaceSchema
});
var ToolExecutionGroupSchema = runtimeObject({
  id: NonBlankStringSchema,
  mode: z3.enum(["parallel", "sequential"]),
  index: z3.number().int().min(0),
  size: z3.number().int().min(1)
}).refine((group) => group.index < group.size, {
  message: "execution group index must be smaller than size",
  path: ["index"]
});
var ToolCallEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("tool_call"),
  call_id: NonBlankStringSchema,
  tool_name: NonBlankStringSchema,
  item_id: NonBlankStringSchema.nullable().optional().default(null),
  output_index: z3.number().int().min(0).nullable().optional().default(null),
  provider_turn: z3.number().int().min(0).nullable().optional().default(null),
  arguments: JsonObjectSchema.optional().default({}),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
  execution_group: ToolExecutionGroupSchema.nullable().optional().default(null)
});
var ToolPermissionRequestEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("tool_permission_request"),
  call_id: NonBlankStringSchema,
  tool_name: NonBlankStringSchema,
  item_id: NonBlankStringSchema.nullable().optional().default(null),
  output_index: z3.number().int().min(0).nullable().optional().default(null),
  provider_turn: z3.number().int().min(0).nullable().optional().default(null),
  arguments: JsonObjectSchema.optional().default({}),
  reason: TrimmedStringSchema.nullable().optional().default(null),
  matched_rule: TrimmedStringSchema.nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null)
});
var ToolPermissionResolvedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("tool_permission_resolved"),
  call_id: NonBlankStringSchema,
  tool_name: NonBlankStringSchema,
  item_id: NonBlankStringSchema.nullable().optional().default(null),
  output_index: z3.number().int().min(0).nullable().optional().default(null),
  provider_turn: z3.number().int().min(0).nullable().optional().default(null),
  decision: z3.enum(["allow", "ask", "deny", "passthrough"]),
  answers: z3.record(z3.string(), PreservedStringSchema).nullable().optional().default(null),
  reason: TrimmedStringSchema.nullable().optional().default(null),
  matched_rule: TrimmedStringSchema.nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null)
});
var ToolInvocationOutcomeSchema = runtimeObject({
  schema_version: z3.literal(2),
  kind: z3.enum([
    "succeeded",
    "blocked",
    "deferred",
    "input_rejected",
    "preparation_failed",
    "handler_failed",
    "output_rejected",
    "dependency_unavailable",
    "timed_out",
    "cancelled",
    "execution_uncertain"
  ]),
  execution_state: z3.enum(["not_started", "started", "completed", "uncertain"]),
  side_effect_state: z3.enum(["none", "possible", "uncertain"]),
  response_action: z3.enum([
    "continue",
    "repair_call",
    "discover",
    "continue_without_result",
    "retry_runtime",
    "reconcile"
  ]),
  error_code: TrimmedStringSchema.nullable().optional().default(null)
});
var ToolResultEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("tool_result"),
  call_id: NonBlankStringSchema,
  tool_name: NonBlankStringSchema,
  item_id: NonBlankStringSchema.nullable().optional().default(null),
  output_index: z3.number().int().min(0).nullable().optional().default(null),
  provider_turn: z3.number().int().min(0).nullable().optional().default(null),
  status: z3.enum(["success", "error"]),
  outcome: ToolInvocationOutcomeSchema,
  summary: TrimmedStringSchema.nullable().optional().default(null),
  output: JsonValueSchema2.nullable().optional().default(null),
  artifacts: ArtifactPayloadListSchema.default([]),
  duration_ms: z3.number().int().min(0).nullable().optional().default(null),
  display: ToolDisplayPayloadSchema.nullable().optional().default(null),
  execution_group: ToolExecutionGroupSchema.nullable().optional().default(null)
});
var EvidenceFrontierUpdatedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("evidence_frontier_updated"),
  frontier_version: z3.number().int().min(0),
  frontier_size: z3.number().int().min(0),
  cause_call_id: NonBlankStringSchema,
  frontier: JsonObjectSchema.optional(),
  // Persisted pre-claim-check events remain readable; new writers omit this field.
  added: z3.array(MaterializedToolEvidenceSchema).optional(),
  proof_status: z3.enum(["pending", "available", "missing"]),
  proof_attempts: z3.number().int().min(0).default(0),
  proof_error_type: NonBlankStringSchema.nullable().optional().default(null)
});
var FinancialMissionUpdatedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("financial_mission_updated"),
  mission: runtimeObject({
    mission: JsonObjectSchema,
    nodes: z3.array(JsonObjectSchema),
    edges: z3.array(JsonObjectSchema),
    resources: z3.array(JsonObjectSchema)
  }),
  cause_call_id: NonBlankStringSchema.nullable().optional().default(null)
});
var VerificationEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("verification"),
  verifier: NonBlankStringSchema.default("guardian"),
  status: z3.enum(["passed", "flagged", "failed"]),
  summary: NonBlankStringSchema,
  graph_hash: TrimmedStringSchema.regex(/^[a-f0-9]{64}$/),
  issues: z3.array(AttributionIssueSchema).default([]),
  checked_claim_count: z3.number().int().min(0),
  checked_mention_count: z3.number().int().min(0),
  checked_formula_count: z3.number().int().min(0),
  checked_citation_group_count: z3.number().int().min(0).default(0)
});
var ReasoningWindowStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("reasoning_window_started"),
  window_id: NonBlankStringSchema,
  provider_turn: z3.number().int().min(0),
  provider_response_id: NonBlankStringSchema.nullable().optional().default(null),
  requested_effort: NonBlankStringSchema.nullable().optional().default(null),
  effective_effort: NonBlankStringSchema.nullable().optional().default(null)
});
var ReasoningDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("reasoning_delta"),
  window_id: NonBlankStringSchema,
  provider_turn: z3.number().int().min(0),
  provider_response_id: NonBlankStringSchema.nullable().optional().default(null),
  chunk_seq: z3.number().int().min(0),
  delta: PreservedStringSchema,
  elapsed_ms: z3.number().int().min(0).nullable().optional().default(null)
});
var ReasoningWindowCompletedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("reasoning_window_completed"),
  window_id: NonBlankStringSchema,
  provider_turn: z3.number().int().min(0),
  provider_response_id: NonBlankStringSchema.nullable().optional().default(null),
  duration_ms: z3.number().int().min(0),
  reasoning_tokens: z3.number().int().min(0).default(0),
  finish_reason: NonBlankStringSchema.nullable().optional().default(null),
  status: z3.enum(["completed", "truncated", "error", "cancelled"])
});
var AssistantMessageStartedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("assistant_message_started"),
  item_id: NonBlankStringSchema,
  phase: z3.enum(["commentary", "final_answer"]).nullable(),
  output_index: z3.number().int().min(0)
});
var AssistantMessageDeltaEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("assistant_message_delta"),
  item_id: NonBlankStringSchema,
  phase: z3.enum(["commentary", "final_answer"]).nullable(),
  output_index: z3.number().int().min(0),
  delta: PreservedStringSchema
});
var MemoryCitationSchema = runtimeObject({
  entries: z3.array(
    runtimeObject({
      path: PreservedStringSchema,
      line_start: z3.number().int(),
      line_end: z3.number().int(),
      note: PreservedStringSchema
    })
  ),
  rollout_ids: z3.array(PreservedStringSchema)
});
var AssistantMessageEventObjectSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("assistant_message"),
  item_id: NonBlankStringSchema,
  phase: z3.enum(["commentary", "final_answer"]).nullable(),
  status: z3.enum(["completed", "retracted"]).default("completed"),
  output_index: z3.number().int().min(0).default(0),
  text: PreservedStringSchema,
  memory_citation: MemoryCitationSchema.nullable().optional()
});
var validateAssistantMessagePhase = (event, context) => {
  if (event.status !== "retracted" && event.text.trim().length === 0) {
    context.addIssue({
      code: z3.ZodIssueCode.custom,
      path: ["text"],
      message: "Completed assistant messages require non-whitespace text"
    });
  }
  if (event.phase === null && event.status !== "retracted") {
    context.addIssue({
      code: z3.ZodIssueCode.custom,
      path: ["phase"],
      message: "Completed assistant messages require a resolved phase"
    });
  }
};
var AssistantMessageEventSchema = AssistantMessageEventObjectSchema.superRefine(validateAssistantMessagePhase);
var FinalResponseIdentitySchema = runtimeObject({
  memory_citation: MemoryCitationSchema.nullable().optional(),
  response_id: NonBlankStringSchema.nullable(),
  item_id: NonBlankStringSchema,
  output_index: z3.number().int().min(0),
  provider_turn: z3.number().int().min(0),
  phase: z3.literal("final_answer")
});
var AnswerDocumentEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("answer_document"),
  document: AnswerDocumentSchema,
  attribution: AttributionGraphSnapshotSchema,
  final_response_identity: FinalResponseIdentitySchema
});
var ArtifactEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("artifact"),
  artifact: ArtifactPayloadSchema
});
var RunCompletedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("run_completed"),
  output: RunOutputSchema,
  final_response_identity: FinalResponseIdentitySchema
});
var RunInterruptedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("run_interrupted"),
  reason: z3.enum(["interrupted", "server_restart"]),
  usage: TokenUsageSchema.nullable().optional().default(null),
  provider_model: TrimmedStringSchema.nullable().optional().default(null),
  provider_attempts: ProviderAttemptSummarySchema
});
var RunFailedEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("run_failed"),
  error: RunErrorSchema,
  usage: TokenUsageSchema.nullable().optional().default(null),
  provider_model: TrimmedStringSchema.nullable().optional().default(null),
  provider_attempts: ProviderAttemptSummarySchema
});
var StreamErrorEventSchema = RuntimeEventBaseSchema.extend({
  event: z3.literal("stream_error"),
  error: RunErrorSchema.refine((error) => error.retryable, {
    message: "Stream errors must be retryable",
    path: ["retryable"]
  }),
  attempt: z3.number().int().min(1),
  retry_after_ms: z3.number().int().min(0)
});
var RuntimeStreamEventSchema = z3.discriminatedUnion("event", [
  RunStartedEventSchema,
  WorkUpdateEventSchema,
  WorkActivityEventSchema,
  ContextWindowUsageEventSchema,
  RetrievalEventSchema,
  ToolCallEventSchema,
  ToolPermissionRequestEventSchema,
  ToolPermissionResolvedEventSchema,
  ToolResultEventSchema,
  EvidenceFrontierUpdatedEventSchema,
  FinancialMissionUpdatedEventSchema,
  VerificationEventSchema,
  ReasoningWindowStartedEventSchema,
  ReasoningDeltaEventSchema,
  ReasoningWindowCompletedEventSchema,
  AssistantMessageStartedEventSchema,
  AssistantMessageDeltaEventSchema,
  AssistantMessageEventObjectSchema,
  AnswerDocumentEventSchema,
  ArtifactEventSchema,
  StreamErrorEventSchema,
  RunCompletedEventSchema,
  RunInterruptedEventSchema,
  RunFailedEventSchema
]).superRefine((event, context) => {
  if (event.event === "assistant_message") validateAssistantMessagePhase(event, context);
});
var validateRuntimeEventLinkage = (event) => {
  let issues = [];
  switch (event.event) {
    case "work_activity": {
      if (event.activity_key === "web_search" && event.details === null) {
        issues.push({
          code: z3.ZodIssueCode.custom,
          message: "web_search work activity requires typed details",
          path: ["details"]
        });
      } else if (event.activity_key !== "web_search" && event.details !== null) {
        issues.push({
          code: z3.ZodIssueCode.custom,
          message: "typed search details belong only to web_search activity",
          path: ["details"]
        });
      }
      break;
    }
    case "tool_result": {
      if (event.outcome) {
        const expectedStatus = event.outcome.kind === "succeeded" ? "success" : "error";
        if (event.status !== expectedStatus) {
          issues.push({
            code: z3.ZodIssueCode.custom,
            message: "Tool result status must match its typed outcome",
            path: ["status"]
          });
        }
      }
      break;
    }
    case "answer_document": {
      const parsed = AttributedAnswerSchema.safeParse({
        document: event.document,
        attribution: event.attribution
      });
      if (!parsed.success) issues = parsed.error.issues;
      if (event.run_id !== event.attribution.run_id) {
        issues.push({
          code: z3.ZodIssueCode.custom,
          message: "Answer document run_id differs from attribution run_id",
          path: ["attribution", "run_id"]
        });
      }
      break;
    }
    case "run_completed": {
      if (event.run_id !== event.output.attribution.run_id) {
        issues.push({
          code: z3.ZodIssueCode.custom,
          message: "Run completion run_id differs from attribution run_id",
          path: ["output", "attribution", "run_id"]
        });
      }
      break;
    }
    default:
      break;
  }
  if (issues.length > 0) {
    throw new z3.ZodError(issues);
  }
  return event;
};
var safeParseRuntimeStreamEvent = (value) => {
  const parsed = RuntimeStreamEventSchema.safeParse(value);
  if (!parsed.success) return parsed;
  try {
    return { success: true, data: validateRuntimeEventLinkage(parsed.data) };
  } catch (error) {
    if (error instanceof z3.ZodError) return { success: false, error };
    throw error;
  }
};

// src/api/client.ts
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
var parseAnalysisSseFrame = (rawFrame) => {
  const parsedFrame = parseSseFrame(rawFrame);
  if (!parsedFrame) return null;
  let payload;
  try {
    payload = JSON.parse(parsedFrame.data);
  } catch {
    return null;
  }
  const parsed = safeParseRuntimeStreamEvent(payload);
  if (!parsed.success || parsedFrame.event !== parsed.data.event) {
    return null;
  }
  return {
    event: parsed.data.event,
    data: parsed.data
  };
};
function parseAnalysisSseFrames(buffer) {
  const { frames, remaining } = splitSseFrames(buffer);
  const events = frames.flatMap((frame) => {
    const parsed = parseAnalysisSseFrame(frame);
    return parsed ? [parsed] : [];
  });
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
    return new ApiClientError(
      0,
      "Network request failed. Verify API URL and server availability.",
      {
        detail
      }
    );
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
      const { data, error, response } = await this.client.GET(
        path2,
        {
          params: {
            query: options?.query ?? {},
            path: options?.path ?? {}
          }
        }
      );
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        );
      }
      return data;
    });
  }
  async post(path2, options) {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.POST(
        path2,
        {
          params: {
            query: options?.query ?? {},
            path: options?.path ?? {}
          },
          headers: this.buildHeaders(this.adminMutationHeaders(path2)),
          body: options?.body
        }
      );
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        );
      }
      return data;
    });
  }
  async put(path2, options) {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.PUT(
        path2,
        {
          params: {
            query: options?.query ?? {},
            path: options?.path ?? {}
          },
          headers: this.buildHeaders(this.adminMutationHeaders(path2)),
          body: options?.body
        }
      );
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        );
      }
      return data;
    });
  }
  async patch(path2, options) {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.PATCH(
        path2,
        {
          params: {
            query: options?.query ?? {},
            path: options?.path ?? {}
          },
          headers: this.buildHeaders(this.adminMutationHeaders(path2)),
          body: options?.body
        }
      );
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        );
      }
      return data;
    });
  }
  async delete(path2, options) {
    this.ensureAuth();
    return this.execute(async () => {
      const { data, error, response } = await this.client.DELETE(
        path2,
        {
          params: {
            query: options?.query ?? {},
            path: options?.path ?? {}
          },
          headers: this.buildHeaders(this.adminMutationHeaders(path2)),
          body: options?.body
        }
      );
      if (error || !response.ok) {
        const payload = error ?? await response.json().catch(() => void 0);
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        );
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
      const headers = this.buildHeaders(this.adminMutationHeaders(path2), {
        json: false
      });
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
        throw new ApiClientError(
          response.status,
          this.toErrorMessage(response.status, payload),
          payload
        );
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
    }).positional("resourceId", { type: "string", describe: "Account ID (for get/update/delete)" }).option("id", { type: "string", describe: "Account ID" }).option("ledger-id", { type: "string", describe: "Ledger ID" }).option("type", { type: "string", describe: "Account type filter" }).option("name", { type: "string", describe: "Account name" }).option("account-type", { type: "string", default: "asset", describe: "Account type for create" }).option("currency-code", { type: "string", default: "HKD", describe: "Currency code" }).option("opening-balance", { type: "number", default: 0, describe: "Opening balance" }).option("include-net-worth", { type: "boolean", describe: "Include in net worth" }).option("notes", { type: "string", describe: "Notes" }).option("display-order", { type: "number", default: 0, describe: "Display order" }).option("yes", { type: "boolean", default: false, describe: "Skip confirmation prompts" }),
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
          if (argv.name === void 0 && argv.currencyCode === void 0 && argv.includeNetWorth === void 0 && argv.notes === void 0) {
            throw new Error(
              "No update fields provided. Use one of --name --currency-code --include-net-worth --notes."
            );
          }
          const res2 = await api.put("/accounts/{account_id}", {
            path: { account_id: accountId2 },
            query: { ledger_id: argv.ledgerId },
            body: {
              name: argv.name,
              currency_code: argv.currencyCode,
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
    (cmd) => cmd.positional("action", { choices: ["list", "create", "pay", "delete"] }).positional("resourceId", { type: "string", describe: "Installment ID (for pay/delete)" }).option("id", { type: "string", describe: "Installment ID" }).option("active-only", { type: "boolean", default: false }).option("name", { type: "string" }).option("amount-basis", { type: "string" }).option("amount", { type: "string" }).option("fee-basis", { type: "string", default: "none" }).option("fee-amount", { type: "string" }).option("installments-total", { type: "number" }).option("frequency", { type: "string", default: "monthly" }).option("start-date", { type: "string" }).option("adjustment-date", { type: "string" }).option("first-payment-date", { type: "string" }).option("payment-date", { type: "string" }).option("expected-payment-number", { type: "number" }).option("idempotency-key", { type: "string" }).option("account-id", { type: "string" }).option("category-id", { type: "string" }).option("source-transaction-id", { type: "string" }).option("currency", { type: "string", default: "HKD" }).option("tags", { type: "array", string: true }).option("auto-post", { type: "boolean", default: false }).option("delete-generated-transactions", { type: "boolean", default: false }).option("yes", { type: "boolean", default: false }),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        if (action === "list") {
          const res2 = await api.get("/installments", { query: { active_only: argv.activeOnly } });
          output(argv, res2);
          return;
        }
        if (action === "create") {
          const body2 = {
            name: argv.name,
            amount_basis: argv.amountBasis,
            amount: argv.amount,
            fee_basis: argv.feeBasis,
            fee_amount: argv.feeAmount,
            installments_total: argv.installmentsTotal,
            installments_paid: 0,
            frequency: argv.frequency,
            start_date: argv.startDate,
            adjustment_date: argv.adjustmentDate,
            first_payment_date: argv.firstPaymentDate,
            account_id: argv.accountId,
            category_id: argv.categoryId,
            source_transaction_id: argv.sourceTransactionId,
            currency: argv.currency,
            tags: argv.tags,
            auto_post: argv.autoPost,
            exclude_from_budget: false,
            exclude_from_ei: false,
            idempotency_key: argv.idempotencyKey
          };
          const res2 = await api.post("/installments", {
            body: body2
          });
          output(argv, res2);
          return;
        }
        if (action === "pay") {
          const installmentId2 = requireValue(
            argv.resourceId ?? argv.id,
            "Missing required installment ID."
          );
          const body2 = {
            payment_date: argv.paymentDate,
            expected_payment_number: argv.expectedPaymentNumber,
            idempotency_key: argv.idempotencyKey
          };
          const res2 = await api.post("/installments/{installment_id}/pay", {
            path: { installment_id: installmentId2 },
            body: body2
          });
          output(argv, res2);
          return;
        }
        const installmentId = requireValue(
          argv.resourceId ?? argv.id,
          "Missing required installment ID."
        );
        const preview = await api.get("/installments/{installment_id}/delete-preview", {
          path: { installment_id: installmentId }
        });
        const deleteGenerated = argv.deleteGeneratedTransactions;
        await confirmOrFail(
          `Delete installment ${installmentId}${deleteGenerated ? ` and ${preview.transactions.length} generated transactions` : ""}`,
          argv.yes
        );
        const body = {
          expected_snapshot: preview.snapshot,
          delete_generated_transactions: deleteGenerated
        };
        const res = await api.delete("/installments/{installment_id}", {
          path: { installment_id: installmentId },
          body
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

// src/commands/subscription.ts
var VALID_FREQUENCIES = /* @__PURE__ */ new Set(["weekly", "monthly", "quarterly", "yearly"]);
function requiredOption(value, option) {
  return requireValue(value, `Missing required option: --${option}`);
}
function buildSchedule(argv) {
  const rawFrequency = requiredOption(argv.frequency, "frequency");
  const frequency = rawFrequency.trim().toLowerCase();
  if (!VALID_FREQUENCIES.has(frequency)) {
    throw new Error("Frequency must be one of: weekly, monthly, quarterly, yearly.");
  }
  return {
    frequency,
    subscription_date: requiredOption(argv.subscriptionDate ?? argv.asOf, "as-of"),
    timezone: requiredOption(argv.timezone, "timezone")
  };
}
function scheduleOptions(cmd) {
  return cmd.option("frequency", { type: "string" }).option("subscription-date", { type: "string", describe: "YYYY-MM-DD" }).option("timezone", { type: "string", describe: "IANA timezone" });
}
function registerSubscriptionCommands(yargs2) {
  return yargs2.command(
    "sub <action> [resourceId]",
    "Manage subscriptions",
    (command) => scheduleOptions(command.positional("action", { choices: ["list", "create", "update", "delete"] }).positional("resourceId", { type: "string", describe: "Subscription ID" }).option("id", { type: "string", describe: "Subscription ID" }).option("ledger-id", { type: "string", describe: "Ledger ID" }).option("active-only", { type: "boolean", default: true }).option("active", { type: "boolean", describe: "Resume with --active; pause with --no-active" }).option("name", { type: "string" }).option("amount", { type: "number" }).option("currency", { type: "string" }).option("category-id", { type: "string" }).option("account-id", { type: "string" }).option("tags", { type: "array", string: true }).option("auto-post", { type: "boolean" }).option("expected-version", { type: "number" }).option("as-of", { type: "string", describe: "YYYY-MM-DD" }).option("yes", { type: "boolean", default: false })),
    async (argv) => {
      const api = createApiFromArgv(argv);
      const action = String(argv.action);
      try {
        await resolveLedgerId(api, argv.ledgerId);
        const asOf = requiredOption(argv.asOf, "as-of");
        if (action === "list") {
          output(argv, await api.get("/subscriptions", { query: { as_of: asOf, active_only: argv.activeOnly } }));
          return;
        }
        if (action === "create") {
          const amount = Number(argv.amount);
          if (!Number.isFinite(amount) || amount <= 0) throw new Error("Amount must be greater than 0.");
          const body = {
            name: requireValue(argv.name, "Missing required option: --name"),
            amount,
            currency: requireValue(argv.currency, "Missing required option: --currency"),
            schedule: buildSchedule(argv),
            as_of: asOf,
            account_id: requireValue(argv.accountId, "Missing required option: --account-id"),
            category_id: argv.categoryId,
            tags: argv.tags ?? [],
            auto_post: argv.autoPost ?? false
          };
          output(argv, await api.post("/subscriptions", { body }));
          return;
        }
        const subscriptionId = requireValue(argv.resourceId ?? argv.id, "Missing required subscription ID.");
        const expectedVersion = Number(argv.expectedVersion);
        if (!Number.isInteger(expectedVersion) || expectedVersion < 1) throw new Error("--expected-version must be a positive integer.");
        if (action === "update") {
          const patch = Object.fromEntries(Object.entries({ name: argv.name, amount: argv.amount, currency: argv.currency, category_id: argv.categoryId, account_id: argv.accountId, tags: argv.tags, auto_post: argv.autoPost }).filter(([, value]) => value !== void 0));
          const hasSchedule = [argv.frequency, argv.subscriptionDate, argv.timezone].some((value) => value !== void 0);
          if (Object.keys(patch).length === 0 && !hasSchedule && argv.active === void 0) throw new Error("No update fields provided.");
          let schedule_change;
          if (hasSchedule) {
            const current = await api.get("/subscriptions/{subscription_id}", { path: { subscription_id: subscriptionId }, query: { as_of: asOf } });
            const saved = current.schedule_revisions.find((revision) => revision.effective_until === null);
            schedule_change = buildSchedule({
              ...argv,
              frequency: argv.frequency ?? saved.frequency,
              subscriptionDate: argv.subscriptionDate ?? (argv.active === true ? asOf : saved.subscription_date),
              timezone: argv.timezone ?? saved.timezone
            });
          }
          output(argv, await api.patch("/subscriptions/{subscription_id}", { path: { subscription_id: subscriptionId }, body: { expected_version: expectedVersion, as_of: asOf, patch: Object.keys(patch).length ? patch : void 0, schedule_change, active: argv.active } }));
          return;
        }
        await confirmOrFail(`Delete subscription ${subscriptionId}`, argv.yes);
        output(argv, await api.delete("/subscriptions/{subscription_id}", { path: { subscription_id: subscriptionId }, query: { expected_version: expectedVersion } }));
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
  registerDiagCommands(cli);
  await cli.parseAsync();
}
void main();
//# sourceMappingURL=vestry.js.map
