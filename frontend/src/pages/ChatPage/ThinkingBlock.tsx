import { memo, useState, useEffect, useMemo, useId, useRef } from 'react';
import type { ReactNode } from 'react';
import { motion, AnimatePresence, useReducedMotion } from 'framer-motion';
import { ChevronRightIcon } from '@/components/ui/Icons';
import type { LogChunk } from '@/shared/api/streaming';
import type { ThinkingTimelineEvent, ReasoningDeltaEvent } from './types';

type MetadataValue = Record<string, unknown>;

type TickerValueItem = {
  ticker: string;
  price?: number | null;
  currency?: string | null;
  change_percent?: number | null;
  source?: string | null;
};

type IndicatorValueItem = {
  indicator: string;
  value?: number | string | null;
};

const toStringValue = (value: unknown): string | null => (
  typeof value === 'string' && value.trim() ? value : null
);

const toNumberValue = (value: unknown): number | null => (
  typeof value === 'number' && Number.isFinite(value) ? value : null
);

const toStringArray = (value: unknown): string[] => {
  if (!Array.isArray(value)) {
    return [];
  }
  return value
    .filter((item): item is string => typeof item === 'string')
    .map((item) => item.trim())
    .filter((item) => item.length > 0);
};

const uniqueStrings = (items: string[]): string[] => {
  const seen = new Set<string>();
  const unique: string[] = [];
  items.forEach((item) => {
    if (!seen.has(item)) {
      unique.push(item);
      seen.add(item);
    }
  });
  return unique;
};

const toRecordArray = (value: unknown): Record<string, unknown>[] => {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.filter((item): item is Record<string, unknown> => (
    typeof item === 'object' && item !== null && !Array.isArray(item)
  ));
};

const toTickerValues = (value: unknown): TickerValueItem[] => (
  toRecordArray(value)
    .map((entry) => ({
      ticker: toStringValue(entry.ticker) ?? '',
      price: toNumberValue(entry.price),
      currency: toStringValue(entry.currency),
      change_percent: toNumberValue(entry.change_percent),
      source: toStringValue(entry.source),
    }))
    .filter((entry) => entry.ticker.length > 0)
);

const toIndicatorValues = (value: unknown): IndicatorValueItem[] => (
  toRecordArray(value)
    .map((entry) => ({
      indicator: toStringValue(entry.indicator) ?? '',
      value: typeof entry.value === 'number' || typeof entry.value === 'string'
        ? entry.value
        : null,
    }))
    .filter((entry) => entry.indicator.length > 0)
);

const formatNumber = (value: number, options: Intl.NumberFormatOptions = {}) => (
  new Intl.NumberFormat('en-US', options).format(value)
);

const formatDuration = (durationMs: number): string => {
  if (!Number.isFinite(durationMs)) {
    return '';
  }
  if (durationMs >= 1000) {
    return `${formatNumber(durationMs / 1000, { maximumFractionDigits: 1 })}s`;
  }
  return `${formatNumber(durationMs, { maximumFractionDigits: 0 })}ms`;
};

const formatCurrencyValue = (value: number, currency?: string | null): string => {
  if (!Number.isFinite(value)) {
    return '—';
  }
  const decimals = Math.abs(value) < 1 ? 4 : 2;
  if (currency) {
    try {
      return new Intl.NumberFormat('en-US', {
        style: 'currency',
        currency,
        maximumFractionDigits: decimals,
      }).format(value);
    } catch {
      // Fall through to number-only format
    }
  }
  return formatNumber(value, { maximumFractionDigits: decimals });
};

const formatPercentValue = (value: number): string => {
  if (!Number.isFinite(value)) {
    return '—';
  }
  return new Intl.NumberFormat('en-US', {
    style: 'percent',
    maximumFractionDigits: 2,
    signDisplay: 'exceptZero',
  }).format(value / 100);
};

const INDICATOR_ABBREVIATIONS: Record<string, string> = {
  cpi: 'CPI',
  gdp: 'GDP',
  yoy: 'YoY',
  mom: 'MoM',
  qoq: 'QoQ',
};

const formatIndicatorLabel = (value: string): string => (
  value
    .split('_')
    .map((part) => {
      const lower = part.toLowerCase();
      if (INDICATOR_ABBREVIATIONS[lower]) {
        return INDICATOR_ABBREVIATIONS[lower];
      }
      return `${part.charAt(0).toUpperCase()}${part.slice(1)}`;
    })
    .join(' ')
);

const toSourceLabel = (value: string): string => {
  if (!value) {
    return value;
  }
  try {
    const url = new URL(value.startsWith('http') ? value : `https://${value}`);
    return url.hostname.replace('www.', '');
  } catch {
    return value;
  }
};

const toSourceHref = (value: string): string | undefined => {
  if (!value) {
    return undefined;
  }
  if (value.startsWith('http://') || value.startsWith('https://')) {
    return value;
  }
  if (value.includes('.') && !value.includes(' ')) {
    return `https://${value}`;
  }
  return undefined;
};

// ── Tool-specific metadata → display data extraction (presentation layer) ──
type ToolDisplayData = {
  indicatorValues: IndicatorValueItem[];
  tickerValues: TickerValueItem[];
  reasoning: string | null;
};

const asRecord = (v: unknown): Record<string, unknown> | null =>
  v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null;

const extractToolDisplayData = (toolName: string | null, meta: MetadataValue): ToolDisplayData => {
  const out: ToolDisplayData = { indicatorValues: [], tickerValues: [], reasoning: null };
  if (!toolName) return out;
  const prefix = toolName.split('.').pop() ?? toolName;

  const pushNum = (
    obj: Record<string, unknown>,
    key: string,
    label: string,
    fmt: (v: number) => string,
  ) => {
    const v = obj[key];
    if (typeof v === 'number' && Number.isFinite(v)) {
      out.indicatorValues.push({ indicator: label, value: fmt(v) });
    }
  };

  const fmtCur = (currency: string) => (v: number) =>
    `${currency} ${formatNumber(v, { maximumFractionDigits: 0 })}`;

  // ── quant_get_balance ──
  if (prefix === 'quant_get_balance') {
    const b = asRecord(meta.balance);
    if (b) {
      const cur = typeof b.currency === 'string' ? b.currency : 'HKD';
      const f = fmtCur(cur);
      pushNum(b, 'net_worth', 'Net Worth', f);
      pushNum(b, 'liquid_assets', 'Liquid Assets', f);
      pushNum(b, 'total_assets', 'Total Assets', f);
      pushNum(b, 'total_liabilities', 'Liabilities', f);
    }
  }

  // ── quant_get_income ──
  if (prefix === 'quant_get_income') {
    const b = asRecord(meta.income_breakdown);
    if (b) {
      const cur = typeof b.currency === 'string' ? b.currency : 'HKD';
      const period = typeof b.period === 'string' ? b.period : '';
      const f = fmtCur(cur);
      pushNum(b, 'total_income', `Total Income${period ? ` (${period})` : ''}`, f);
      const sources = Array.isArray(b.sources) ? b.sources : [];
      for (const src of sources.slice(0, 5)) {
        const s = asRecord(src);
        if (s && typeof s.name === 'string' && typeof s.amount === 'number') {
          out.indicatorValues.push({ indicator: s.name, value: f(s.amount) });
        }
      }
    }
  }

  // ── quant_get_expenses ──
  if (prefix === 'quant_get_expenses') {
    const b = asRecord(meta.expense_breakdown);
    if (b) {
      const cur = typeof b.currency === 'string' ? b.currency : 'HKD';
      const period = typeof b.period === 'string' ? b.period : '';
      const f = fmtCur(cur);
      pushNum(b, 'total_expense', `Total Expense${period ? ` (${period})` : ''}`, f);
      const cats = Array.isArray(b.categories) ? b.categories : [];
      for (const cat of cats.slice(0, 5)) {
        const c = asRecord(cat);
        if (c && typeof c.name === 'string' && typeof c.amount === 'number') {
          out.indicatorValues.push({ indicator: c.name, value: f(c.amount) });
        }
      }
    }
  }

  // ── quant_get_cashflow ──
  if (prefix === 'quant_get_cashflow') {
    const cf = Array.isArray(meta.cash_flow) ? meta.cash_flow : [];
    for (const item of (cf as unknown[]).slice(-3)) {
      const e = asRecord(item);
      if (e) {
        const p = typeof e.period === 'string' ? e.period.slice(0, 7) : '';
        const net = e.net;
        if (p && typeof net === 'number' && Number.isFinite(net)) {
          out.indicatorValues.push({ indicator: p, value: `Net ${formatNumber(net, { maximumFractionDigits: 0 })}` });
        }
      }
    }
  }

  // ── quant_deep_scan — summary metrics + health status ──
  if (prefix === 'quant_deep_scan') {
    // `summary` is a lightweight extract that survives _HEAVY_KEYS stripping
    const s = asRecord(meta.summary);
    if (s) {
      const f = fmtCur('HKD');
      pushNum(s, 'net_worth', 'Net Worth', f);
      pushNum(s, 'total_assets', 'Total Assets', f);
      pushNum(s, 'total_liabilities', 'Liabilities', f);
      pushNum(s, 'avg_burn', 'Avg Burn', f);
      if (typeof s.volatility === 'string') {
        out.indicatorValues.push({ indicator: 'Volatility', value: s.volatility });
      }
      const mo = typeof s.runway_months === 'number' ? s.runway_months : null;
      if (mo != null && Number.isFinite(mo)) {
        out.indicatorValues.push({
          indicator: 'Runway',
          value: `${formatNumber(mo, { maximumFractionDigits: 0 })} months`,
        });
      }
      if (typeof s.runway_status === 'string') {
        out.indicatorValues.push({ indicator: 'Status', value: s.runway_status });
      }
      if (typeof s.savings_rate === 'number' && Number.isFinite(s.savings_rate as number)) {
        out.indicatorValues.push({
          indicator: 'Savings Rate',
          value: `${formatNumber(s.savings_rate as number, { maximumFractionDigits: 1 })}%`,
        });
      }
      pushNum(s, 'shock_net', 'Shock Net', f);
      if (typeof s.recovery_months === 'number' && (s.recovery_months as number) > 0) {
        out.indicatorValues.push({
          indicator: 'Recovery',
          value: `${s.recovery_months} months`,
        });
      }
    }
    const h = asRecord(meta.health);
    if (h && typeof h.status === 'string') {
      out.reasoning = `Health: ${h.status}`;
    }
  }

  // ── quant_get_accounts — category list ──
  if (prefix === 'quant_get_accounts') {
    const categories = Array.isArray(meta.categories) ? meta.categories as string[] : [];
    const count = typeof meta.count === 'number' ? meta.count : categories.length;
    if (count > 0) {
      out.indicatorValues.push({ indicator: 'Categories', value: String(count) });
    }
    if (categories.length > 0) {
      out.reasoning = categories.slice(0, 8).join(' · ') + (categories.length > 8 ? ` +${categories.length - 8}` : '');
    }
  }

  // ── quant_simulate_spending — health status ──
  if (prefix === 'quant_simulate_spending') {
    const h = asRecord(meta.health);
    if (h && typeof h.status === 'string') {
      out.reasoning = `Health: ${h.status}`;
    }
  }

  // ── cashflow_project_runway ──
  if (prefix === 'cashflow_project_runway') {
    const fmtMo = (v: number) => `${formatNumber(v, { maximumFractionDigits: 0 })} months`;
    pushNum(meta, 'base_scenario_months', 'Base Runway', fmtMo);
    pushNum(meta, 'optimistic_scenario_months', 'Optimistic', fmtMo);
    pushNum(meta, 'pessimistic_scenario_months', 'Pessimistic', fmtMo);
    const bp = meta.bankruptcy_probability;
    if (typeof bp === 'number' && Number.isFinite(bp)) {
      out.indicatorValues.push({ indicator: 'Bankruptcy Prob', value: formatPercentValue(bp * 100) });
    }
  }

  // ── market_fx_rates ──
  if (prefix === 'market_fx_rates') {
    const r = asRecord(meta.rates);
    if (r) {
      for (const pair of Object.keys(r).sort().slice(0, 6)) {
        const rate = r[pair];
        if (typeof rate === 'number' && Number.isFinite(rate)) {
          out.indicatorValues.push({ indicator: pair, value: formatNumber(rate, { maximumFractionDigits: 4 }) });
        }
      }
    }
  }

  // ── market_macro_indicators ──
  if (prefix === 'market_macro_indicators') {
    const fmtPct = (v: number) => formatPercentValue(v * 100);
    pushNum(meta, 'gdp_growth', 'GDP Growth', fmtPct);
    pushNum(meta, 'inflation_rate', 'Inflation', fmtPct);
    pushNum(meta, 'risk_free_rate', 'Risk-Free Rate', fmtPct);
    const fxr = asRecord(meta.fx_rates);
    if (fxr) {
      for (const pair of Object.keys(fxr).sort().slice(0, 4)) {
        const rate = fxr[pair];
        if (typeof rate === 'number' && Number.isFinite(rate)) {
          out.indicatorValues.push({ indicator: pair, value: formatNumber(rate, { maximumFractionDigits: 4 }) });
        }
      }
    }
  }

  // ── Scout tools + market_snapshot: extracted_price + market_data → ticker_values ──
  if (prefix === 'market_snapshot' || prefix.startsWith('scout_')) {
    // extracted_price → single indicator
    const ep = meta.extracted_price;
    if (typeof ep === 'number' && Number.isFinite(ep)) {
      out.indicatorValues.push({ indicator: 'Extracted Price', value: `HKD ${formatNumber(ep, { maximumFractionDigits: 0 })}` });
    }
    // price_breakdown → indicators
    const pb = asRecord(meta.price_breakdown);
    if (pb) {
      for (const [label, amount] of Object.entries(pb)) {
        if (typeof amount === 'number' && Number.isFinite(amount)) {
          out.indicatorValues.push({ indicator: label, value: `HKD ${formatNumber(amount, { maximumFractionDigits: 0 })}` });
        }
      }
    }
    // market_data: {ticker: {price, currency, change_percent, source}} → tickerValues
    const md = asRecord(meta.market_data);
    if (md) {
      for (const ticker of Object.keys(md).slice(0, 10)) {
        const entry = asRecord(md[ticker]);
        if (!entry) continue;
        const price = typeof entry.price === 'number' ? entry.price : null;
        const currency = typeof entry.currency === 'string' ? entry.currency : null;
        const changePercent = typeof entry.change_percent === 'number' ? entry.change_percent : null;
        const source = typeof entry.source === 'string' ? entry.source : null;
        if (price != null) {
          out.tickerValues.push({ ticker, price, currency, change_percent: changePercent, source });
        }
      }
    }
  }

  return out;
};

const renderMetaRow = (label: string, content: ReactNode) => (
  <div className="flex items-start gap-4 leading-relaxed">
    <span className="w-12 shrink-0 text-[11px] font-medium text-zinc-500 select-none pt-[4px]">{label}</span>
    <div className="min-w-0 flex-1 text-[13px] text-zinc-700 font-sans">{content}</div>
  </div>
);

type InterleavedSegment =
  | { kind: 'reasoning'; text: string }
  | { kind: 'tool'; step: LogChunk };

const renderStepAction = (action: string) => {
  const patterns: [RegExp, (m: RegExpMatchArray) => React.ReactNode][] = [
    [/^Completed\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Completed</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span></>
    )],
    [/^Calling\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Calling</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span></>
    )],
    [/^Starting\s+agentic research\s*\((.+)\)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Starting</span>{' '}<span className="text-zinc-700">agentic research</span>{' '}<span className="text-zinc-400 text-[11px]">({m[1]})</span></>
    )],
    [/^Starting\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Starting</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span></>
    )],
    [/^Planned\s+(\d+)\s+(?:data\s+)?tools?:\s*(.*)$/, (m) => {
      const tools = m[2] && m[2] !== 'none' ? m[2].split(',').map(t => t.trim()).filter(Boolean) : [];
      return (
        <><span className="text-zinc-400 font-normal">Planned</span>{' '}<span className="text-zinc-700">{m[1]}</span>{' '}<span className="text-zinc-500">tools</span>
          {tools.length > 0 && <>{' '}<span className="font-mono text-[11px] text-zinc-500 tracking-tight">{tools.join(' · ')}</span></>}
        </>
      );
    }],
    [/^Failed\s+([^:]+):\s*(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Failed</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span>{' '}<span className="text-zinc-400 text-[11px] truncate max-w-[200px]">{m[2]}</span></>
    )],
    [/^Loaded\s+(\d+)\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Loaded</span>{' '}<span className="text-zinc-700">{m[1]}</span>{' '}<span className="text-zinc-500">{m[2]}</span></>
    )],
    [/^Turn\s+(\d+):\s*(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Turn {m[1]}</span>{' '}<span className="text-zinc-500">{m[2]}</span></>
    )],
    [/^Found\s+(\d+)\s+results\s+from\s+(\d+)\s+sources$/, (m) => (
      <><span className="text-zinc-400 font-normal">Found</span>{' '}<span className="text-zinc-700">{m[1]}</span>{' '}<span className="text-zinc-500">results from</span>{' '}<span className="text-zinc-700">{m[2]}</span>{' '}<span className="text-zinc-500">sources</span></>
    )],
    [/^Found\s+(\d+)\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Found</span>{' '}<span className="text-zinc-700">{m[1]}</span>{' '}<span className="text-zinc-500">{m[2]}</span></>
    )],
    [/^Fetched\s+(\d+)\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Fetched</span>{' '}<span className="text-zinc-700">{m[1]}</span>{' '}<span className="text-zinc-500">{m[2]}</span></>
    )],
    [/^Fetching\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Fetching</span>{' '}<span className="text-zinc-500">{m[1]}</span></>
    )],
    [/^Searching:\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Searching</span>{' '}<span className="text-zinc-500 truncate max-w-[300px]">{m[1]}</span></>
    )],
    [/^Searching X\/Twitter:\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Searching</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">X</span>{' '}<span className="text-zinc-500 truncate max-w-[300px]">{m[1]}</span></>
    )],
    [/^Searching\s+(web \+ X|the web|X\/Twitter)$/, (m) => {
      const d = m[1] === 'X/Twitter' ? 'X' : m[1];
      return <><span className="text-zinc-400 font-normal">Searching</span>{' '}<span className="text-zinc-500">{d}</span></>;
    }],
    [/^Querying\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Querying</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span></>
    )],
    [/^Synthesizing\s+response\s+via\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Synthesizing via</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span></>
    )],
    [/^Synthesizing\s+(\d+)\s+sources$/, (m) => (
      <><span className="text-zinc-400 font-normal">Synthesizing</span>{' '}<span className="text-zinc-700">{m[1]}</span>{' '}<span className="text-zinc-500">sources</span></>
    )],
    [/^Synthesizing\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Synthesizing</span>{' '}<span className="text-zinc-500">{m[1]}</span></>
    )],
    [/^Generating\s+(.+)\s+response$/, (m) => (
      <><span className="text-zinc-400 font-normal">Generating</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span></>
    )],
    [/^Running\s+stress test:\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Running</span>{' '}<span className="text-zinc-500">stress test</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span></>
    )],
    [/^Running\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Running</span>{' '}<span className="text-zinc-500">{m[1]}</span></>
    )],
    [/^Connecting to\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Connecting to</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span></>
    )],
    [/^Analyzing\s+historical drawdown:\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Analyzing</span>{' '}<span className="text-zinc-500">historical drawdown</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[1]}</span></>
    )],
    [/^Analyzing\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Analyzing</span>{' '}<span className="text-zinc-500">{m[1]}</span></>
    )],
    [/^(.+)\s+synthesis\s+complete$/i, (m) => (
      <><span className="text-zinc-500">{m[1]} synthesis</span>{' '}<span className="text-zinc-400 font-normal">complete</span></>
    )],
    [/^(.+)\s+complete:\s+(.+)$/, (m) => (
      <><span className="text-zinc-500">{m[1]}</span>{' '}<span className="text-zinc-400 font-normal">complete</span>{' '}<span className="font-mono text-[12px] text-zinc-700 tracking-tight">{m[2]}</span></>
    )],
    [/^(.+)\s+failed,\s+(.+)$/, (m) => (
      <><span className="text-zinc-500">{m[1]}</span>{' '}<span className="text-zinc-400 font-normal">failed</span>{' '}<span className="text-zinc-400 text-[11px]">{m[2]}</span></>
    )],
    [/^(.+)\s+fallback$/i, (m) => (
      <><span className="text-zinc-500">{m[1]}</span>{' '}<span className="text-zinc-400 font-normal">fallback</span></>
    )],
    [/^Simulating\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Simulating</span>{' '}<span className="text-zinc-500">{m[1]}</span></>
    )],
    [/^Projecting\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Projecting</span>{' '}<span className="text-zinc-500">{m[1]}</span></>
    )],
    [/^Retrieving\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Retrieving</span>{' '}<span className="text-zinc-500">{m[1]}</span></>
    )],
    [/^Planning\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Planning</span>{' '}<span className="text-zinc-500">{m[1]}</span></>
    )],
    [/^Streaming\s+(.+)$/, (m) => (
      <><span className="text-zinc-400 font-normal">Streaming</span>{' '}<span className="text-zinc-500">{m[1]}</span></>
    )],
    [/^(.+)\s+-\s+(.+)$/, (m) => (
      <><span className="text-zinc-500">{m[1]}</span>{' '}<span className="text-zinc-300">—</span>{' '}<span className="text-zinc-400">{m[2]}</span></>
    )],
  ];

  const statics: Record<string, React.ReactNode> = {
    'Analysis complete': <><span className="text-zinc-500">Analysis</span>{' '}<span className="text-zinc-400 font-normal">complete</span></>,
    'Tool collection complete': <><span className="text-zinc-500">Tool collection</span>{' '}<span className="text-zinc-400 font-normal">complete</span></>,
    'Tool execution complete': <><span className="text-zinc-500">Tool execution</span>{' '}<span className="text-zinc-400 font-normal">complete</span></>,
    'Response ready': <><span className="text-zinc-500">Response</span>{' '}<span className="text-zinc-400 font-normal">ready</span></>,
    'Streaming synthesis complete': <><span className="text-zinc-500">Streaming synthesis</span>{' '}<span className="text-zinc-400 font-normal">complete</span></>,
    'Starting analysis pipeline': <><span className="text-zinc-400 font-normal">Starting</span>{' '}<span className="text-zinc-700">analysis pipeline</span></>,
    'Starting full intelligence gathering': <><span className="text-zinc-400 font-normal">Starting</span>{' '}<span className="text-zinc-700">full intelligence gathering</span></>,
  };

  if (statics[action]) return <span className="inline-flex items-baseline gap-1 flex-wrap">{statics[action]}</span>;
  for (const [re, render] of patterns) {
    const m = action.match(re);
    if (m) return <span className="inline-flex items-baseline gap-1 flex-wrap">{render(m)}</span>;
  }
  return <span>{action}</span>;
};

const ToolStepRow = ({ step }: { step: LogChunk }) => {
  const metadata = (step.metadata ?? {}) as MetadataValue;
  const toolDisplay = extractToolDisplayData(toStringValue(metadata.tool), metadata);
  const provider = toStringValue(metadata.provider);
  const sources = uniqueStrings(toStringArray(metadata.sources));
  const sourceUrls = uniqueStrings(toStringArray(metadata.source_urls));
  const sourcesTotal = toNumberValue(metadata.sources_total) || 0;
  const sourceUrlsTotal = toNumberValue(metadata.source_urls_total) || 0;
  const tickers = uniqueStrings(toStringArray(metadata.tickers));
  const indicators = uniqueStrings(toStringArray(metadata.indicators));
  const directTickers = toTickerValues(metadata.ticker_values);
  const tickerValues = directTickers.length > 0 ? directTickers : toolDisplay.tickerValues;
  const directIndicators = toIndicatorValues(metadata.indicator_values);
  const indicatorValues = directIndicators.length > 0 ? directIndicators : toolDisplay.indicatorValues;
  const durationMs = toNumberValue(metadata.duration_ms);
  const summaryLine = toStringValue(metadata.summary);
  const reasoning = toStringValue(metadata.reasoning) ?? toolDisplay.reasoning;
  const shockProfile = toStringValue(metadata.shock_profile);
  const shockIncomeDropPct = toNumberValue(metadata.shock_income_drop_pct);
  const shockExpenseIncreasePct = toNumberValue(metadata.shock_expense_increase_pct);
  const shockIncomeDisplay = shockIncomeDropPct != null ? formatPercentValue(-shockIncomeDropPct * 100) : null;
  const shockExpenseDisplay = shockExpenseIncreasePct != null ? formatPercentValue(shockExpenseIncreasePct * 100) : null;
  const hasShockParams = Boolean(shockProfile || shockIncomeDisplay || shockExpenseDisplay);

  const headerMeta = [provider, durationMs ? formatDuration(durationMs) : null].filter(Boolean).join(' · ');

  const sourceItems = sourceUrls.length > 0
    ? sourceUrls.map((url: string) => ({ label: toSourceLabel(url), href: toSourceHref(url) }))
    : sources.map((s: string) => ({ label: s, href: undefined as string | undefined }));
  const foundSourcesMatch = step.action.match(/Found\s+\d+\s+results\s+from\s+(\d+)\s+sources/);
  const synthesizingMatch = step.action.match(/Synthesizing\s+(\d+)\s+sources/);
  const actionCount = foundSourcesMatch ? parseInt(foundSourcesMatch[1], 10) : synthesizingMatch ? parseInt(synthesizingMatch[1], 10) : 0;
  const metadataTotal = Math.max(sourceUrlsTotal, sourcesTotal);
  const totalSourceCount = actionCount > 0 ? actionCount : metadataTotal;
  const sourceOverflowCount = totalSourceCount > sourceItems.length ? totalSourceCount - sourceItems.length : 0;

  const showTickers = tickers.length > 0 && tickerValues.length === 0;
  const showIndicators = indicators.length > 0 && indicatorValues.length === 0;
  const hasMetadata = Boolean(
    summaryLine
    || sourceItems.length
    || showTickers
    || showIndicators
    || tickerValues.length
    || indicatorValues.length
    || reasoning
    || hasShockParams
  );

  return (
    <div className="py-1.5">
      <div className="flex items-baseline justify-between gap-4 text-[13px] text-zinc-700 leading-relaxed">
        {renderStepAction(step.action)}
        {headerMeta && <span className="text-[11px] text-zinc-400 select-none whitespace-nowrap">{headerMeta}</span>}
      </div>
      {hasMetadata && (
        <div className="mt-2 space-y-2">
          {summaryLine && renderMetaRow(
            'Summary',
            <span className="text-zinc-700 text-[12px] leading-snug">{summaryLine}</span>,
          )}
          {sourceItems.length > 0 && renderMetaRow('Sources', (
            <div className="flex flex-wrap gap-2 items-center">
              {sourceItems.map((item, i) => (
                item.href
                  ? <a key={i} href={item.href} target="_blank" rel="noopener noreferrer" className="bg-zinc-100 hover:bg-zinc-200 text-zinc-600 px-2 py-0.5 rounded text-[11px] transition-colors truncate max-w-[200px]">{item.label}</a>
                  : <span key={i} className="bg-zinc-100 text-zinc-600 px-2 py-0.5 rounded text-[11px]">{item.label}</span>
              ))}
              {sourceOverflowCount > 0 && <span className="text-zinc-400 text-[11px]">+{sourceOverflowCount}</span>}
            </div>
          ))}
          {tickerValues.length > 0 && renderMetaRow('Prices', (
            <div className="flex flex-wrap gap-x-5 gap-y-1">
              {tickerValues.map((item, i) => (
                <span key={i}>
                  <span className="text-zinc-500">{item.ticker}</span>
                  <span className="ml-2 text-zinc-900">{formatCurrencyValue(item.price ?? 0, item.currency)}</span>
                  {item.change_percent != null && (
                    <span className={`ml-1.5 text-[11px] ${item.change_percent >= 0 ? 'text-emerald-500/60' : 'text-rose-500/60'}`}>
                      {formatPercentValue(item.change_percent)}
                    </span>
                  )}
                </span>
              ))}
            </div>
          ))}
          {showTickers && renderMetaRow('Tickers', tickers.join(', '))}
          {indicatorValues.length > 0 && renderMetaRow('Data', (
            <div className="flex flex-wrap gap-x-5 gap-y-1">
              {indicatorValues.map((item, i) => (
                <span key={i}>
                  <span className="text-zinc-500">{formatIndicatorLabel(item.indicator)}</span>
                  <span className="ml-2 text-zinc-900">{item.value}</span>
                </span>
              ))}
            </div>
          ))}
          {showIndicators && renderMetaRow('Data', indicators.map(formatIndicatorLabel).join(', '))}
          {hasShockParams && renderMetaRow('Shock', (
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {shockProfile && <span><span className="text-zinc-500">Profile</span><span className="ml-2 font-mono text-[12px] text-zinc-700 tracking-tight">{shockProfile}</span></span>}
              {shockIncomeDisplay && <span><span className="text-zinc-500">Income</span><span className="ml-2 text-zinc-700 tabular-nums">{shockIncomeDisplay}</span></span>}
              {shockExpenseDisplay && <span><span className="text-zinc-500">Expense</span><span className="ml-2 text-zinc-700 tabular-nums">{shockExpenseDisplay}</span></span>}
            </div>
          ))}
          {reasoning && renderMetaRow('Reason', <span className="text-zinc-500 text-[12px]">{reasoning}</span>)}
        </div>
      )}
    </div>
  );
};

const isReasoningDelta = (e: ThinkingTimelineEvent): e is ReasoningDeltaEvent =>
  'type' in e && e.type === 'reasoning_delta';

const isLogChunk = (e: ThinkingTimelineEvent): e is LogChunk =>
  'type' in e && e.type === 'log';

const BOLD_RE = /\*\*([^*]+)\*\*/g;
const REF_RE = /\[ref:[^\]]+\]/g;

/**
 * Strip newlines after **heading** — heading is `display:block`, so extra `\n` before the body
 * only blows up line height. Do not insert a literal space: it would sit at column 0 of the next
 * line and look like a paragraph indent under `pre-wrap`.
 */
const tightenAfterBoldHeadings = (text: string): string =>
  text
    .replace(/\*\*([^*]+)\*\*(?:\r?\n)+[ \t]*(?=\S)/g, '**$1**')
    .replace(/\*\*([^*]+)\*\*(?:\r?\n)+[ \t]*$/g, '**$1**');

const renderReasoningInline = (text: string): ReactNode[] => {
  const cleaned = tightenAfterBoldHeadings(text.replace(REF_RE, ''));
  const parts: ReactNode[] = [];
  let lastIndex = 0;
  let boldOrdinal = 0;
  let trimStartAfterHeading = false;
  let match: RegExpExecArray | null;
  const re = new RegExp(BOLD_RE.source, 'g');
  while ((match = re.exec(cleaned)) !== null) {
    if (match.index > lastIndex) {
      let chunk = cleaned.slice(lastIndex, match.index);
      if (trimStartAfterHeading) {
        chunk = chunk.replace(/^[ \t]+/, '');
        trimStartAfterHeading = false;
      }
      parts.push(chunk);
    }
    const headingMt =
      boldOrdinal === 0 && match.index === 0 ? 'mt-0' : 'mt-1';
    boldOrdinal += 1;
    parts.push(
      <span
        key={match.index}
        className={`block font-medium text-zinc-700 leading-snug ${headingMt} mb-1`}
      >
        {match[1]}
      </span>
    );
    lastIndex = re.lastIndex;
    trimStartAfterHeading = true;
  }
  if (lastIndex < cleaned.length) {
    let tail = cleaned.slice(lastIndex);
    if (trimStartAfterHeading) {
      tail = tail.replace(/^[ \t]+/, '');
    }
    parts.push(tail);
  }
  return parts;
};

// ---------------------------------------------------------------------------
// Lightweight SSE simulation for reasoning text.
// Progressively reveals newly arriving text so large Gemini thought-summary
// chunks don't flash in all at once. Already-revealed chars stay instantly.
// ---------------------------------------------------------------------------
const CHARS_PER_FRAME = 3;
const FRAME_INTERVAL_MS = 12;

const StreamingReasoningText = memo(({
  text,
  isStreaming,
}: {
  text: string;
  isStreaming: boolean;
}) => {
  const revealedRef = useRef(0);
  const [revealed, setRevealed] = useState(text.length);

  useEffect(() => {
    if (!isStreaming) {
      revealedRef.current = text.length;
      setRevealed(text.length);
      return;
    }
    if (revealedRef.current >= text.length) return;

    let rafId: number;
    let lastTime = 0;
    const step = (now: number) => {
      if (now - lastTime >= FRAME_INTERVAL_MS) {
        lastTime = now;
        revealedRef.current = Math.min(revealedRef.current + CHARS_PER_FRAME, text.length);
        setRevealed(revealedRef.current);
      }
      if (revealedRef.current < text.length) {
        rafId = requestAnimationFrame(step);
      }
    };
    rafId = requestAnimationFrame(step);
    return () => cancelAnimationFrame(rafId);
  }, [text, isStreaming]);

  const visibleText = text.slice(0, revealed);
  return <>{renderReasoningInline(visibleText)}</>;
});
StreamingReasoningText.displayName = 'StreamingReasoningText';

interface ThinkingBlockProps {
  steps: ThinkingTimelineEvent[];
  startTime: number;
  isComplete: boolean;
  reasoningText?: string;
}

const ThinkingBlockComponent = ({
  steps,
  startTime,
  isComplete,
  reasoningText,
}: ThinkingBlockProps) => {
  const [isExpanded, setIsExpanded] = useState(!isComplete);
  const [elapsed, setElapsed] = useState(0);
  const panelId = useId();
  const shouldReduceMotion = useReducedMotion();
  useEffect(() => {
    if (isComplete) {
      setIsExpanded(false);
      const lastStep = steps[steps.length - 1];
      const lastElapsed = lastStep && 'elapsed_ms' in lastStep ? lastStep.elapsed_ms : undefined;
      if (lastElapsed) {
        setElapsed(lastElapsed);
      } else {
        setElapsed(Date.now() - startTime);
      }
      return;
    }
    
    const interval = setInterval(() => {
      setElapsed(Date.now() - startTime);
    }, 100);
    
    return () => clearInterval(interval);
  }, [isComplete, startTime, steps]);

  const interleaved = useMemo(() => {
    const logSteps = steps.filter(isLogChunk);
    const getTool = (s: LogChunk) =>
      typeof (s.metadata as Record<string, unknown>)?.tool === 'string'
        ? (s.metadata as Record<string, string>).tool
        : null;
    const completedTools = new Set(
      logSteps
        .filter((s) => s.action.startsWith('Completed ') && getTool(s))
        .map((s) => getTool(s) as string)
    );

    const segments: InterleavedSegment[] = [];
    for (const event of steps) {
      if (isReasoningDelta(event)) {
        const last = segments[segments.length - 1];
        if (last?.kind === 'reasoning') {
          last.text += event.text;
        } else {
          segments.push({ kind: 'reasoning', text: event.text });
        }
      } else if (isLogChunk(event)) {
        if (event.action === 'Model reasoning') continue;
        if (event.action.startsWith('Calling ')) {
          const tool = getTool(event);
          if (tool && completedTools.has(tool)) continue;
        }
        const prev = segments[segments.length - 1];
        if (prev?.kind === 'tool') {
          const prevTool = getTool(prev.step);
          if (prev.step.action === event.action && prevTool === getTool(event)) continue;
        }
        segments.push({ kind: 'tool', step: event });
      }
    }

    const hasReasoningDeltas = steps.some(isReasoningDelta);
    if (!hasReasoningDeltas && reasoningText) {
      segments.unshift({ kind: 'reasoning', text: reasoningText });
    }
    return segments;
  }, [steps, reasoningText]);

  const currentStageLabel = useMemo((): string | null => {
    let result: string | null = null;
    for (let i = interleaved.length - 1; i >= 0; i--) {
      const seg = interleaved[i];
      if (seg.kind === 'tool') {
        result = seg.step.action;
        break;
      }
      if (seg.kind === 'reasoning') {
        const re = /\*\*([^*]+)\*\*/g;
        let last: string | null = null;
        let m: RegExpExecArray | null;
        while ((m = re.exec(seg.text)) !== null) {
          last = m[1].trim();
        }
        if (last) { result = last; break; }
      }
    }
    return result;
  }, [interleaved]);

  const hasContent = interleaved.length > 0;
  const elapsedSeconds = formatNumber(elapsed / 1000, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });

  const lastReasoningIdx = (() => {
    for (let i = interleaved.length - 1; i >= 0; i--) {
      if (interleaved[i].kind === 'reasoning') return i;
    }
    return -1;
  })();

  const timeline = (
    <div className="pt-3 space-y-0">
      {interleaved.map((seg, i) => {
        if (seg.kind === 'reasoning') {
          const isLastReasoning = i === lastReasoningIdx;
          return (
            <div key={`r-${i}`} className="text-[13px] leading-[1.55] text-zinc-500 whitespace-pre-wrap py-1">
              {!isComplete && isLastReasoning ? (
                <StreamingReasoningText text={seg.text} isStreaming />
              ) : (
                renderReasoningInline(seg.text)
              )}
            </div>
          );
        }
        const step = seg.step;
        return (<ToolStepRow key={`t-${i}`} step={step} />);
      })}
    </div>
  );

  if (!hasContent && !isComplete) {
    return (
      <div className="my-4">
        <span className="text-sm text-zinc-800">
          Thinking <span className="text-zinc-400 ml-1 font-normal">{elapsedSeconds}s</span>
        </span>
      </div>
    );
  }

  return (
    <div className="my-4">
      {isComplete ? (
        <>
          <button
            type="button"
            onClick={() => setIsExpanded(!isExpanded)}
            aria-expanded={isExpanded}
            aria-controls={panelId}
            className="group flex items-center gap-2 text-left transition-colors focus-visible:outline-none cursor-pointer"
          >
            <span className="text-sm text-zinc-500 group-hover:text-zinc-800 transition-colors">
              Thought for {elapsedSeconds}s
            </span>
            <motion.span
              aria-hidden="true"
              animate={{ rotate: isExpanded ? 90 : 0 }}
              transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.15 }}
              className="text-zinc-400 opacity-0 group-hover:opacity-100 transition-opacity"
            >
              <ChevronRightIcon className="h-3.5 w-3.5" strokeWidth={1.5} />
            </motion.span>
          </button>
          <AnimatePresence initial={false}>
            {isExpanded && (
              <motion.div
                id={panelId}
                initial={shouldReduceMotion ? false : { opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={shouldReduceMotion ? { opacity: 0 } : { opacity: 0, height: 0 }}
                transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
                className="overflow-hidden"
              >
                {timeline}
              </motion.div>
            )}
          </AnimatePresence>
        </>
      ) : (
        <>
          <button
            type="button"
            onClick={() => setIsExpanded((v) => !v)}
            className="group flex items-center gap-2 text-left transition-colors focus-visible:outline-none cursor-pointer"
          >
            <span className="text-sm text-zinc-800 inline-flex items-baseline gap-1">
              <AnimatePresence mode="wait" initial={false}>
                <motion.span
                  key={currentStageLabel || '_thinking'}
                  initial={shouldReduceMotion ? false : { opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.15 }}
                >
                  {currentStageLabel || 'Thinking'}
                </motion.span>
              </AnimatePresence>
              <span className="text-zinc-400 font-normal">{elapsedSeconds}s</span>
            </span>
            <motion.span
              aria-hidden="true"
              animate={{ rotate: isExpanded ? 90 : 0 }}
              transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.15 }}
              className="text-zinc-400 opacity-0 group-hover:opacity-100 transition-opacity"
            >
              <ChevronRightIcon className="h-3.5 w-3.5" strokeWidth={1.5} />
            </motion.span>
          </button>
          <AnimatePresence initial={false}>
            {isExpanded && (
              <motion.div
                initial={shouldReduceMotion ? false : { opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={shouldReduceMotion ? { opacity: 0 } : { opacity: 0, height: 0 }}
                transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
                className="overflow-hidden"
              >
                {timeline}
              </motion.div>
            )}
          </AnimatePresence>
        </>
      )}
    </div>
  );
};

const areThinkingBlockPropsEqual = (
  prev: ThinkingBlockProps,
  next: ThinkingBlockProps,
): boolean => (
  prev.steps === next.steps
  && prev.startTime === next.startTime
  && prev.isComplete === next.isComplete
  && prev.reasoningText === next.reasoningText
);

export const ThinkingBlock = memo(ThinkingBlockComponent, areThinkingBlockPropsEqual);
ThinkingBlock.displayName = 'ThinkingBlock';
