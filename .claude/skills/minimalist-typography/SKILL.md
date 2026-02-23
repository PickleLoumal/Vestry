---
name: minimalist-typography
description: Apply Swiss-style minimalist typography rules for UI text rendering. Use when styling action logs, status messages, tool names, market data, or any text that needs hierarchical emphasis. Grayscale primary with red/green exceptions for market trends.
---

# Minimalist Typography Rules

Swiss International Typographic Style principles for text hierarchy. Grayscale primary, with semantic color exceptions for financial data.

## Core Principles

1. **No colors** - grayscale only (zinc palette), with exceptions below
2. **No icons** - pure text and whitespace
3. **Monospace for static identifiers** - tool names, ticker symbols, status values
4. **Sans-serif for dynamic numbers** - use `tabular-nums` for alignment, NOT monospace
5. **Muted verbs** - action prefixes are de-emphasized
6. **Whitespace over borders** - use spacing instead of cards/containers
7. **No uppercase** - never use `uppercase` or ALL CAPS text; `capitalize` (first letter only) is allowed for UI elements
8. **Tight tracking only** - use `tracking-tight` or default, never `tracking-wider`

### Color Exceptions

Market/financial data may use semantic colors for trend indicators:
- **Up trend**: `#059669` (emerald-600)
- **Down trend**: `#dc2626` (red-600)

These are the ONLY allowed non-grayscale colors.

## Typography Hierarchy

| Element | Style | Tailwind Classes |
|---------|-------|------------------|
| Verb prefix | Muted gray | `text-zinc-400 font-normal` |
| Static numbers | Emphasized | `text-zinc-700` |
| Dynamic numbers | Tabular, no mono | `text-zinc-700 tabular-nums` |
| Tool/identifier | Monospace | `font-mono text-[12px] text-zinc-700 tracking-tight` |
| Description | Medium gray | `text-zinc-500` |
| Labels | Small, medium weight | `text-[11px] font-medium text-zinc-500` |
| Market up | Green | `text-emerald-600 tabular-nums` |
| Market down | Red | `text-red-600 tabular-nums` |

## Pattern Examples

### Action with Tool Name

```
Completed quant_deep_scan
Starting scout_web_search
```

```tsx
<span className="inline-flex items-baseline gap-2">
  <span className="text-zinc-400 font-normal">Completed</span>
  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
    quant_deep_scan
  </span>
</span>
```

### Action with Count

```
Found 10 results from web + X
Fetched 8 ticker prices
Planned 7 tools
```

```tsx
<span className="inline-flex items-baseline gap-2">
  <span className="text-zinc-400 font-normal">Found</span>
  <span className="text-zinc-700">10</span>
  <span className="text-zinc-500">results from web + X</span>
</span>
```

### Status Completion

```
Analysis complete: healthy
Intelligence synthesis complete
```

```tsx
<span className="inline-flex items-baseline gap-2">
  <span className="text-zinc-500">Analysis</span>
  <span className="text-zinc-400 font-normal">complete</span>
  <span className="font-mono text-[12px] text-zinc-700 tracking-tight">
    healthy
  </span>
</span>
```

### Tool List (Inline)

```
Planned 7 tools
quant_deep_scan · scout_market_snapshot · market_historical_returns
```

```tsx
<span className="font-mono text-[11px] text-zinc-500 tracking-tight">
  {tools.join(' · ')}
</span>
```

### Market Data (Exception: Colors Allowed)

```
S&P 500 +0.43% ↑
BTC/USD -2.15% ↓
```

```tsx
<div className="flex items-baseline gap-1.5">
  <span className="text-[12px] text-zinc-700">S&P 500</span>
  <span className={cn(
    "text-[12px] tabular-nums",
    trend === 'up' ? 'text-emerald-600' : 'text-red-600'
  )}>
    {change} {trend === 'up' ? '↑' : '↓'}
  </span>
</div>
```

**Market Data Rules:**
- Label: `text-zinc-700` (NOT monospace - these are display names)
- Numbers: `tabular-nums` for alignment (NOT `font-mono`)
- Trend colors: emerald-600 / red-600
- Arrows: Unicode `↑` `↓` (NOT icon components)

## Verb Categories

### Lifecycle Verbs (muted)
- Starting, Completed, Failed
- Running, Connecting, Analyzing
- Fetching, Searching, Querying
- Synthesizing, Generating, Projecting

### Result Verbs (muted)
- Found, Fetched, Loaded
- Planned, Retrieved

### Completion States (muted suffix)
- `xxx complete` - "complete" is muted
- `xxx ready` - "ready" is muted
- `xxx fallback` - "fallback" is muted

## Timeline Component

For step-by-step logs with agent nodes:

```tsx
{/* Timeline container */}
<div className="flex gap-0">
  {/* Timeline column */}
  <div className="w-4 shrink-0 flex flex-col items-center relative">
    {/* Node dot with gap effect */}
    <div className="h-1 w-1 rounded-full bg-zinc-300 z-10 mt-1.5 ring-8 ring-white" />
    {/* Connecting line */}
    <div className="w-px bg-zinc-200 absolute left-1/2 -translate-x-1/2 top-0 bottom-0" />
  </div>
  {/* Content column */}
  <div className="flex-1 pl-4 pb-6">
    <div className="text-[11px] font-medium text-zinc-500 select-none mb-3">
      {agentName}
    </div>
    {/* Steps */}
  </div>
</div>
```

### Timeline Rules
- Dot: `h-1 w-1` (4px), `bg-zinc-300`
- Line: `w-px` (1px), `bg-zinc-200`
- Gap effect: `ring-8 ring-white` creates visual break around dot
- Agent label: `text-[11px] font-medium text-zinc-500`

## Anti-Patterns

### Don't Use
- Colored badges or pills
- Icons before text (use Unicode arrows ↑↓ instead)
- Bold for emphasis (use grayscale instead)
- Card containers with borders
- Background colors for grouping
- Monospace for dynamic/changing numbers
- Uppercase text (`uppercase`, `ALLCAPS`)
- Wide letter-spacing (`tracking-wider`, `tracking-widest`)

### Do Use
- Whitespace for grouping
- Typography weight/size for hierarchy
- Grayscale for emphasis levels
- Monospace for static identifiers only (tool names, ticker symbols)
- `tabular-nums` for number alignment
- Inline separators (`·`) for lists
- Red/green ONLY for market trend indicators
- `capitalize` for UI elements (tabs, buttons, navigation) - first letter uppercase only

## Capitalization Rules

| Context | Style | Example |
|---------|-------|---------|
| UI tabs/buttons | `capitalize` | Expense, Income, Transfer |
| Action verbs | lowercase | retry, save, cancel |
| Labels | lowercase | expense, income, balance |
| Navigation | `capitalize` | Dashboard, Settings |
| Status text | lowercase | loading journal... |
| Pagination | lowercase | page 1 of 5, previous, next |

```tsx
{/* Tab selector - use capitalize */}
<button className="text-sm font-medium capitalize">
  {type} {/* renders as "Expense" */}
</button>

{/* Action button - lowercase text */}
<button className="text-[11px] font-medium">
  save
</button>

{/* Label - lowercase */}
<div className="text-[11px] font-medium text-zinc-500">
  balance
</div>
```
