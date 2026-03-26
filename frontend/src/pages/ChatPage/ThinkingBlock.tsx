import { useState, useEffect, useMemo, useId } from 'react';
import type { ReactNode } from 'react';
import { motion, AnimatePresence, useReducedMotion } from 'framer-motion';
import { ChevronRightIcon } from '@/components/ui/Icons';
import type { LogChunk } from '@/shared/api/streaming';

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

  // ── Scout tools: extracted_price + market_data → ticker_values ──
  if (prefix.startsWith('scout_')) {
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

interface ThinkingBlockProps {
  steps: LogChunk[];
  startTime: number;
  isComplete: boolean;
  placeholderText?: string;
  reasoningText?: string;
}

export const ThinkingBlock = ({
  steps,
  startTime,
  isComplete,
  placeholderText = 'Thinking...',
  reasoningText,
}: ThinkingBlockProps) => {
  const [isExpanded, setIsExpanded] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const panelId = useId();
  const shouldReduceMotion = useReducedMotion();
  useEffect(() => {
    if (isComplete) {
      const lastStep = steps[steps.length - 1];
      if (lastStep?.elapsed_ms) {
        setElapsed(lastStep.elapsed_ms);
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
  
  // Group steps by agent, then deduplicate: drop "Calling X" when "Completed X" exists;
  // collapse consecutive identical (action, tool) to avoid redundant display
  const groupedSteps = useMemo(() => {
    const groups: { agent: string; steps: LogChunk[] }[] = [];
    steps.forEach((step) => {
      const lastGroup = groups[groups.length - 1];
      if (lastGroup && lastGroup.agent === step.agent) {
        lastGroup.steps.push(step);
      } else {
        groups.push({ agent: step.agent, steps: [step] });
      }
    });

    const getTool = (s: LogChunk) =>
      typeof (s.metadata as Record<string, unknown>)?.tool === 'string'
        ? (s.metadata as Record<string, string>).tool
        : null;

    return groups.map((g) => {
      const steps = g.steps;
      const completedTools = new Set(
        steps
          .filter((s) => s.action.startsWith('Completed ') && getTool(s))
          .map((s) => getTool(s) as string)
      );
      // Drop "Calling X" when "Completed X" exists for same tool
      let filtered = steps.filter((s) => {
        if (!s.action.startsWith('Calling ')) return true;
        const tool = getTool(s);
        return !tool || !completedTools.has(tool);
      });
      // Dedupe consecutive identical (action, tool)
      filtered = filtered.filter((s, i) => {
        if (i === 0) return true;
        const prev = filtered[i - 1];
        return s.action !== prev?.action || getTool(s) !== getTool(prev);
      });
      return { ...g, steps: filtered };
    });
  }, [steps]);

  const hasTimelineSteps = groupedSteps.some((group) => group.steps.length > 0);
  const elapsedSeconds = formatNumber(elapsed / 1000, { maximumFractionDigits: 1 });
  
  if (steps.length === 0 && !isComplete && !reasoningText) {
    return (
      <div className="flex items-center gap-2 py-2">
        <div className="h-1.5 w-1.5 rounded-full bg-zinc-400 animate-pulse" />
        <span className="text-sm text-zinc-500">
          {placeholderText}
        </span>
      </div>
    );
  }

  if (!hasTimelineSteps && reasoningText) {
    return (
      <div className="my-4">
        <div className="text-sm text-zinc-500">
          {isComplete ? `Thought for ${elapsedSeconds}s` : (
            <>Thinking <span className="text-zinc-400 ml-1 font-normal">{elapsedSeconds}s</span></>
          )}
        </div>
        <div className="pt-3 text-[13px] leading-[1.7] text-zinc-500 whitespace-pre-wrap">
          {reasoningText}
          {!isComplete && <span className="inline-block w-1 h-3.5 bg-zinc-400 animate-pulse ml-0.5 align-text-bottom" />}
        </div>
      </div>
    );
  }
  
  return (
    <div className="my-4">
      {/* Header */}
      <button
        type="button"
        onClick={() => setIsExpanded(!isExpanded)}
        aria-expanded={isExpanded}
        aria-controls={panelId}
        className="group flex items-center gap-2 text-left transition-colors focus-visible:outline-none cursor-pointer"
      >
        <div className="flex items-center gap-2">
          {isComplete ? (
            <span className="text-sm text-zinc-500 group-hover:text-zinc-800 transition-colors">
              Thought for {elapsedSeconds}s
            </span>
          ) : (
            <span className="text-sm text-zinc-800">
              Thinking <span className="text-zinc-400 ml-1 font-normal">{elapsedSeconds}s</span>
            </span>
          )}
        </div>
        
        <motion.span
          aria-hidden="true"
          animate={{ rotate: isExpanded ? 90 : 0 }}
          transition={shouldReduceMotion ? { duration: 0 } : { duration: 0.15 }}
          className="text-zinc-400 opacity-0 group-hover:opacity-100 transition-opacity"
        >
          <ChevronRightIcon className="h-3.5 w-3.5" strokeWidth={1.5} />
        </motion.span>
      </button>
      
      {/* Steps Content */}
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
            {reasoningText && (
              <div className="pt-6 pb-4 px-1">
                <div className="text-[13px] leading-[1.7] text-zinc-500 whitespace-pre-wrap">
                  {reasoningText}
                  {!isComplete && <span className="inline-block w-1 h-3.5 bg-zinc-400 animate-pulse ml-0.5 align-text-bottom" />}
                </div>
              </div>
            )}
            <div className={reasoningText ? 'pb-2' : 'pt-10 pb-2'}>
              <div className="">
                {groupedSteps.map((group, groupIndex) => {
                  const agentName = group.agent.charAt(0).toUpperCase() + group.agent.slice(1);

                  return (
                    <div key={`${group.agent}-${groupIndex}`} className="flex gap-0 group">
                      {/* Timeline column: dot + line */}
                      <div className="w-4 shrink-0 flex flex-col items-center relative">
                        {/* Dot - aligned with text baseline */}
                        <div className="h-1 w-1 rounded-full bg-zinc-300 z-10 mt-1.5 ring-8 ring-white" />
                        
                        {/* Line - connects dots */}
                        <div className={`w-px bg-zinc-200 absolute left-1/2 -translate-x-1/2 bottom-0 ${
                          groupIndex === 0 ? 'top-1.5' : 'top-0'
                        }`} />
                      </div>

                      {/* Content column */}
                      <div className="flex-1 pl-4 pb-6">
                        <div className="text-[11px] font-medium text-zinc-500 select-none mb-3">
                          {agentName}
                        </div>

                      <div className="space-y-4">
                        {group.steps.map((step, stepIndex) => {
                          const metadata = (step.metadata ?? {}) as MetadataValue;
                          const toolDisplay = extractToolDisplayData(
                            toStringValue(metadata.tool),
                            metadata,
                          );
                          const provider = toStringValue(metadata.provider);
                          const sources = uniqueStrings(toStringArray(metadata.sources));
                          const sourceUrls = uniqueStrings(toStringArray(metadata.source_urls));
                          const sourcesTotal = toNumberValue(metadata.sources_total) || 0;
                          const sourceUrlsTotal = toNumberValue(metadata.source_urls_total) || 0;
                          const tickers = uniqueStrings(toStringArray(metadata.tickers));
                          const indicators = uniqueStrings(toStringArray(metadata.indicators));
                          const directTickers = toTickerValues(metadata.ticker_values);
                          const tickerValues = directTickers.length > 0
                            ? directTickers
                            : toolDisplay.tickerValues;
                          // Prefer direct indicator_values from metadata; fallback to extracted
                          const directIndicators = toIndicatorValues(metadata.indicator_values);
                          const indicatorValues = directIndicators.length > 0
                            ? directIndicators
                            : toolDisplay.indicatorValues;
                          const durationMs = toNumberValue(metadata.duration_ms);
                          const reasoning = toStringValue(metadata.reasoning) ?? toolDisplay.reasoning;
                          const shockProfile = toStringValue(metadata.shock_profile);
                          const shockIncomeDropPct = toNumberValue(metadata.shock_income_drop_pct);
                          const shockExpenseIncreasePct = toNumberValue(metadata.shock_expense_increase_pct);
                          const shockIncomeDisplay = shockIncomeDropPct != null
                            ? formatPercentValue(-shockIncomeDropPct * 100)
                            : null;
                          const shockExpenseDisplay = shockExpenseIncreasePct != null
                            ? formatPercentValue(shockExpenseIncreasePct * 100)
                            : null;
                          const hasShockParams = Boolean(
                            shockProfile || shockIncomeDisplay || shockExpenseDisplay
                          );
                          
                          const headerMeta = [
                            provider,
                            durationMs ? formatDuration(durationMs) : null
                          ].filter(Boolean).join(' • ');
                          
                          // Use sourceUrls (with links) as primary, sources (domains only) as fallback
                          // Don't merge both - they overlap (same domains appear in both)
                          const sourceItems = sourceUrls.length > 0
                            ? sourceUrls.map(url => ({ label: toSourceLabel(url), href: toSourceHref(url) }))
                            : sources.map(s => ({ label: s, href: undefined }));
                          // Extract SOURCE count from action string for overflow calculation
                          // "Found N results from M sources" → extract M (sources count)
                          // "Synthesizing N sources" → extract N (sources count)
                          const foundSourcesMatch = step.action.match(/Found\s+\d+\s+results\s+from\s+(\d+)\s+sources/);
                          const synthesizingMatch = step.action.match(/Synthesizing\s+(\d+)\s+sources/);
                          const actionCount = foundSourcesMatch 
                            ? parseInt(foundSourcesMatch[1], 10) 
                            : synthesizingMatch 
                              ? parseInt(synthesizingMatch[1], 10) 
                              : 0;
                          
                          // Prefer action count (accurate), fallback to metadata totals
                          const metadataTotal = Math.max(sourceUrlsTotal, sourcesTotal);
                          const totalSourceCount = actionCount > 0 ? actionCount : metadataTotal;
                          const sourceOverflowCount = totalSourceCount > sourceItems.length ? totalSourceCount - sourceItems.length : 0;


                          const showTickers = tickers.length > 0 && tickerValues.length === 0;
                          const showIndicators = indicators.length > 0 && indicatorValues.length === 0;
                          
                          const hasMetadata = Boolean(
                            sourceItems.length
                            || showTickers
                            || showIndicators
                            || tickerValues.length
                            || indicatorValues.length
                            || reasoning
                            || hasShockParams
                          );

                          /**
                           * Renders step actions with minimalist typography.
                           * Tool names and technical terms use monospace font.
                           * Verb prefixes (Completed, Starting, etc.) are muted.
                           */
                          const renderStepAction = (action: string) => {
                            // Pattern: "Completed tool_name"
                            const completedMatch = action.match(/^Completed\s+(.+)$/);
                            if (completedMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Completed</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                    {completedMatch[1]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Calling tool_name" — lifecycle verb muted, tool monospace
                            const callingMatch = action.match(/^Calling\s+(.+)$/);
                            if (callingMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Calling</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                    {callingMatch[1]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Starting tool_name" or "Starting agentic research (max N turns)"
                            const startingMatch = action.match(/^Starting\s+(.+)$/);
                            if (startingMatch) {
                              const content = startingMatch[1];
                              // Check for agentic research pattern
                              const agenticMatch = content.match(/^agentic research\s*\((.+)\)$/);
                              if (agenticMatch) {
                                return (
                                  <span className="inline-flex items-baseline gap-2">
                                    <span className="text-zinc-400 font-normal">Starting</span>
                                    <span className="text-zinc-700">agentic research</span>
                                    <span className="text-zinc-400 text-[11px]">({agenticMatch[1]})</span>
                                  </span>
                                );
                              }
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Starting</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                    {content}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Planned N tools: tool1, tool2, ..." or "Planned N data tools: ..."
                            const plannedMatch = action.match(/^Planned\s+(\d+)\s+(?:data\s+)?tools?:\s*(.*)$/);
                            if (plannedMatch) {
                              const count = plannedMatch[1];
                              const toolsRaw = plannedMatch[2];
                              const tools = toolsRaw && toolsRaw !== 'none' 
                                ? toolsRaw.split(',').map(t => t.trim()).filter(Boolean) 
                                : [];
                              return (
                                <span className="inline-flex items-baseline gap-2 flex-wrap">
                                  <span className="text-zinc-400 font-normal">Planned</span>
                                  <span className="text-zinc-700">{count}</span>
                                  <span className="text-zinc-500">tools</span>
                                  {tools.length > 0 && (
                                    <span className="font-mono text-[11px] text-zinc-500 tracking-tight">
                                      {tools.join(' · ')}
                                    </span>
                                  )}
                                </span>
                              );
                            }

                            // Pattern: "Failed tool_name: error message"
                            const failedMatch = action.match(/^Failed\s+([^:]+):\s*(.+)$/);
                            if (failedMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Failed</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                    {failedMatch[1]}
                                  </span>
                                  <span className="text-zinc-400 text-[11px] truncate max-w-[200px]">
                                    {failedMatch[2]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Loaded N past interactions"
                            const loadedMatch = action.match(/^Loaded\s+(\d+)\s+(.+)$/);
                            if (loadedMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Loaded</span>
                                  <span className="text-zinc-700">{loadedMatch[1]}</span>
                                  <span className="text-zinc-500">{loadedMatch[2]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Turn N: M tool calls"
                            const turnMatch = action.match(/^Turn\s+(\d+):\s*(.+)$/);
                            if (turnMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Turn {turnMatch[1]}</span>
                                  <span className="text-zinc-500">{turnMatch[2]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Synthesizing response via method"
                            const synthMatch = action.match(/^Synthesizing\s+response\s+via\s+(.+)$/);
                            if (synthMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Synthesizing via</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                    {synthMatch[1]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Generating response_type response"
                            const genMatch = action.match(/^Generating\s+(.+)\s+response$/);
                            if (genMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Generating</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                    {genMatch[1]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Intelligence synthesis complete" or "Response synthesis complete"
                            const synthCompleteMatch = action.match(/^(.+)\s+synthesis\s+complete$/i);
                            if (synthCompleteMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">{synthCompleteMatch[1]} synthesis</span>
                                  <span className="text-zinc-400 font-normal">complete</span>
                                </span>
                              );
                            }

                            // Pattern: "Found N results from M sources"
                            const foundSourcesMatch = action.match(/^Found\s+(\d+)\s+results\s+from\s+(\d+)\s+sources$/);
                            if (foundSourcesMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Found</span>
                                  <span className="text-zinc-700">{foundSourcesMatch[1]}</span>
                                  <span className="text-zinc-500">results from</span>
                                  <span className="text-zinc-700">{foundSourcesMatch[2]}</span>
                                  <span className="text-zinc-500">sources</span>
                                </span>
                              );
                            }

                            // Pattern: "Found N results" (fallback for other found patterns)
                            const foundMatch = action.match(/^Found\s+(\d+)\s+(.+)$/);
                            if (foundMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Found</span>
                                  <span className="text-zinc-700">{foundMatch[1]}</span>
                                  <span className="text-zinc-500">{foundMatch[2]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Fetched N ticker prices" or "Fetched N macro indicators"
                            const fetchedMatch = action.match(/^Fetched\s+(\d+)\s+(.+)$/);
                            if (fetchedMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Fetched</span>
                                  <span className="text-zinc-700">{fetchedMatch[1]}</span>
                                  <span className="text-zinc-500">{fetchedMatch[2]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Fetching ticker prices" or "Fetching macro indicators"
                            const fetchingMatch = action.match(/^Fetching\s+(.+)$/);
                            if (fetchingMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Fetching</span>
                                  <span className="text-zinc-500">{fetchingMatch[1]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Searching: query..." (with colon = query content)
                            const searchingQueryMatch = action.match(/^Searching:\s+(.+)$/);
                            if (searchingQueryMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Searching</span>
                                  <span className="text-zinc-500 truncate max-w-[300px]">
                                    {searchingQueryMatch[1]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Searching X/Twitter: query..." (with colon = query content)
                            const searchingXQueryMatch = action.match(/^Searching X\/Twitter:\s+(.+)$/);
                            if (searchingXQueryMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Searching</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">X</span>
                                  <span className="text-zinc-500 truncate max-w-[300px]">
                                    {searchingXQueryMatch[1]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Searching web + X", "Searching the web", "Searching X/Twitter" (mode without query)
                            const searchingModeMatch = action.match(/^Searching\s+(web \+ X|the web|X\/Twitter)$/);
                            if (searchingModeMatch) {
                              const mode = searchingModeMatch[1];
                              const modeDisplay = mode === 'X/Twitter' ? 'X' : mode;
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Searching</span>
                                  <span className="text-zinc-500">{modeDisplay}</span>
                                </span>
                              );
                            }

                            // Pattern: "Querying provider_name"
                            const queryingMatch = action.match(/^Querying\s+(.+)$/);
                            if (queryingMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Querying</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                    {queryingMatch[1]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Trying DuckDuckGo fallback" or similar fallback messages
                            const fallbackMatch = action.match(/^(.+)\s+fallback$/i);
                            if (fallbackMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">{fallbackMatch[1]}</span>
                                  <span className="text-zinc-400 font-normal">fallback</span>
                                </span>
                              );
                            }

                            // Pattern: "X search failed, falling back to web only"
                            const failedFallbackMatch = action.match(/^(.+)\s+failed,\s+(.+)$/);
                            if (failedFallbackMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">{failedFallbackMatch[1]}</span>
                                  <span className="text-zinc-400 font-normal">failed</span>
                                  <span className="text-zinc-400 text-[11px]">{failedFallbackMatch[2]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Starting analysis pipeline"
                            if (action === 'Starting analysis pipeline') {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Starting</span>
                                  <span className="text-zinc-700">analysis pipeline</span>
                                </span>
                              );
                            }

                            // Pattern: "Starting full intelligence gathering"
                            if (action === 'Starting full intelligence gathering') {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Starting</span>
                                  <span className="text-zinc-700">full intelligence gathering</span>
                                </span>
                              );
                            }

                            // Pattern: "Running deep financial scan" or "Running Monte Carlo..." or "Running stress test: scenario"
                            const runningMatch = action.match(/^Running\s+(.+)$/);
                            if (runningMatch) {
                              const content = runningMatch[1];
                              // Check for stress test pattern
                              const stressTestMatch = content.match(/^stress test:\s+(.+)$/);
                              if (stressTestMatch) {
                                return (
                                  <span className="inline-flex items-baseline gap-2">
                                    <span className="text-zinc-400 font-normal">Running</span>
                                    <span className="text-zinc-500">stress test</span>
                                    <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                      {stressTestMatch[1]}
                                    </span>
                                  </span>
                                );
                              }
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Running</span>
                                  <span className="text-zinc-500">{content}</span>
                                </span>
                              );
                            }

                            // Pattern: "Connecting to Ledger DB" or "Connecting to ..."
                            const connectingMatch = action.match(/^Connecting to\s+(.+)$/);
                            if (connectingMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Connecting to</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                    {connectingMatch[1]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Analyzing provided cash flow data" or "Analyzing historical drawdown: scenario"
                            const analyzingMatch = action.match(/^Analyzing\s+(.+)$/);
                            if (analyzingMatch) {
                              const content = analyzingMatch[1];
                              const drawdownMatch = content.match(/^historical drawdown:\s+(.+)$/);
                              if (drawdownMatch) {
                                return (
                                  <span className="inline-flex items-baseline gap-2">
                                    <span className="text-zinc-400 font-normal">Analyzing</span>
                                    <span className="text-zinc-500">historical drawdown</span>
                                    <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                      {drawdownMatch[1]}
                                    </span>
                                  </span>
                                );
                              }
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Analyzing</span>
                                  <span className="text-zinc-500">{content}</span>
                                </span>
                              );
                            }

                            // Pattern: "Analysis complete: healthy/warning/critical" or "Simulation complete: approved"
                            const completeStatusMatch = action.match(/^(.+)\s+complete:\s+(.+)$/);
                            if (completeStatusMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">{completeStatusMatch[1]}</span>
                                  <span className="text-zinc-400 font-normal">complete</span>
                                  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
                                    {completeStatusMatch[2]}
                                  </span>
                                </span>
                              );
                            }

                            // Pattern: "Analysis complete" (final, no status)
                            if (action === 'Analysis complete') {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">Analysis</span>
                                  <span className="text-zinc-400 font-normal">complete</span>
                                </span>
                              );
                            }

                            // Pattern: "Tool collection complete" / "Tool execution complete"
                            if (action === 'Tool collection complete') {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">Tool collection</span>
                                  <span className="text-zinc-400 font-normal">complete</span>
                                </span>
                              );
                            }
                            if (action === 'Tool execution complete') {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">Tool execution</span>
                                  <span className="text-zinc-400 font-normal">complete</span>
                                </span>
                              );
                            }

                            // Pattern: "Synthesizing response" or "Synthesizing N sources"
                            const synthesizingMatch = action.match(/^Synthesizing\s+(.+)$/);
                            if (synthesizingMatch) {
                              const content = synthesizingMatch[1];
                              // Check for "N sources" pattern
                              const sourcesMatch = content.match(/^(\d+)\s+sources$/);
                              if (sourcesMatch) {
                                return (
                                  <span className="inline-flex items-baseline gap-2">
                                    <span className="text-zinc-400 font-normal">Synthesizing</span>
                                    <span className="text-zinc-700">{sourcesMatch[1]}</span>
                                    <span className="text-zinc-500">sources</span>
                                  </span>
                                );
                              }
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Synthesizing</span>
                                  <span className="text-zinc-500">{content}</span>
                                </span>
                              );
                            }

                            // Pattern: "Response ready"
                            if (action === 'Response ready') {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">Response</span>
                                  <span className="text-zinc-400 font-normal">ready</span>
                                </span>
                              );
                            }

                            // Pattern: "Simulating HKD 10,000 expense"
                            const simulatingMatch = action.match(/^Simulating\s+(.+)$/);
                            if (simulatingMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Simulating</span>
                                  <span className="text-zinc-500">{simulatingMatch[1]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Projecting financial runway"
                            const projectingMatch = action.match(/^Projecting\s+(.+)$/);
                            if (projectingMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Projecting</span>
                                  <span className="text-zinc-500">{projectingMatch[1]}</span>
                                </span>
                              );
                            }

                            // Pattern: "New user detected - rendering onboarding" or "Data unavailable - rendering error state"
                            const dashStatusMatch = action.match(/^(.+)\s+-\s+(.+)$/);
                            if (dashStatusMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">{dashStatusMatch[1]}</span>
                                  <span className="text-zinc-300">—</span>
                                  <span className="text-zinc-400">{dashStatusMatch[2]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Retrieving relevant tools from knowledge base"
                            const retrievingMatch = action.match(/^Retrieving\s+(.+)$/);
                            if (retrievingMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Retrieving</span>
                                  <span className="text-zinc-500">{retrievingMatch[1]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Planning data collection strategy"
                            const planningMatch = action.match(/^Planning\s+(.+)$/);
                            if (planningMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Planning</span>
                                  <span className="text-zinc-500">{planningMatch[1]}</span>
                                </span>
                              );
                            }

                            // Pattern: "Streaming CFO synthesis" or "Streaming synthesis complete"
                            if (action === 'Streaming synthesis complete') {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-500">Streaming synthesis</span>
                                  <span className="text-zinc-400 font-normal">complete</span>
                                </span>
                              );
                            }
                            const streamingMatch = action.match(/^Streaming\s+(.+)$/);
                            if (streamingMatch) {
                              return (
                                <span className="inline-flex items-baseline gap-2">
                                  <span className="text-zinc-400 font-normal">Streaming</span>
                                  <span className="text-zinc-500">{streamingMatch[1]}</span>
                                </span>
                              );
                            }

                            // Default: return as-is
                            return <span>{action}</span>;
                          };

                          return (
                            <div
                              key={`${step.agent}-${stepIndex}`}
                              className="group/step"
                            >
                              <div className="flex items-baseline justify-between gap-4 text-[13px] text-zinc-700 leading-relaxed">
                                {renderStepAction(step.action)}
                                {headerMeta && (
                                  <span className="text-[11px] text-zinc-400 select-none whitespace-nowrap">
                                    {headerMeta}
                                  </span>
                                )}
                              </div>
                              
                              {hasMetadata && (
                                <div className="mt-3 space-y-3">
                                  {sourceItems.length > 0 && renderMetaRow('Sources', (
                                    <div className="flex flex-wrap gap-2 items-center">
                                      {sourceItems.map((item, i) => (
                                        item.href ? (
                                          <a 
                                            key={i} 
                                            href={item.href}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="bg-zinc-100 hover:bg-zinc-200 text-zinc-600 px-2 py-0.5 rounded text-[11px] transition-colors truncate max-w-[200px]"
                                          >
                                            {item.label}
                                          </a>
                                        ) : (
                                          <span key={i} className="bg-zinc-100 text-zinc-600 px-2 py-0.5 rounded text-[11px]">
                                            {item.label}
                                          </span>
                                        )
                                      ))}
                                      {sourceOverflowCount > 0 && (
                                        <span className="text-zinc-400 text-[11px]">
                                          +{sourceOverflowCount}
                                        </span>
                                      )}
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
                                      {shockProfile && (
                                        <span>
                                          <span className="text-zinc-500">Profile</span>
                                          <span className="ml-2 font-mono text-[12px] text-zinc-700 tracking-tight">
                                            {shockProfile}
                                          </span>
                                        </span>
                                      )}
                                      {shockIncomeDisplay && (
                                        <span>
                                          <span className="text-zinc-500">Income</span>
                                          <span className="ml-2 text-zinc-700 tabular-nums">
                                            {shockIncomeDisplay}
                                          </span>
                                        </span>
                                      )}
                                      {shockExpenseDisplay && (
                                        <span>
                                          <span className="text-zinc-500">Expense</span>
                                          <span className="ml-2 text-zinc-700 tabular-nums">
                                            {shockExpenseDisplay}
                                          </span>
                                        </span>
                                      )}
                                    </div>
                                  ))}
                                  
                                  {reasoning && renderMetaRow('Reason', (
                                    <span className="text-zinc-500 text-[12px]">
                                      {reasoning}
                                    </span>
                                  ))}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
};
