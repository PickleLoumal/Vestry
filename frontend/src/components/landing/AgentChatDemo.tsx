import GradualBlur from '@/components/ui/GradualBlur'
import { cn } from '@/lib/utils'
import type { LogChunk } from '@/shared/api/streaming'
import { AnimatePresence, motion } from 'framer-motion'
import { useEffect, useRef, useState } from 'react'
import { ChatInput } from '../../pages/ChatPage/ChatInput'
import { TranscriptRow } from '../../pages/ChatPage/TranscriptRow'
import { WealthSidebar } from '../../pages/ChatPage/WealthSidebar'
import type { ChatMessage } from '../../pages/ChatPage/types'

// ------------------------------------------------------------------
// MOCK DATA & TYPES
// ------------------------------------------------------------------

interface ThinkingStep {
  agent: string
  action: string
  phase?: 'init' | 'memory' | 'tools' | 'synthesis' | 'complete'
  metadata?: Record<string, unknown>
}

interface ScenarioAnswer {
  verdict: string
  summary: string
  details: string[]
}

interface DemoScenario {
  id: string
  category: string
  label: string
  question: string
  thinking: ThinkingStep[]
  answer: ScenarioAnswer
}

const CATEGORIES = [
  { id: 'survival', label: 'Survival Metrics' },
  { id: 'investment', label: 'Investment & FX' },
  { id: 'insights', label: 'Spending Insights' },
  { id: 'planning', label: 'Future Planning' },
]

const SCENARIOS: DemoScenario[] = [
  // ── Survival ──
  {
    id: 'runway',
    category: 'survival',
    label: 'Current Runway Check',
    question: 'What is my current survival runway?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 3 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 3 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: [
            'Runway Calculation Methodology',
            'Liquidity Hierarchy Rules',
            'Emergency Fund Thresholds',
          ],
          sources_total: 3,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 5 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'quant_deep_scan',
            'scout_ledger_data',
            'quant_burn_rate',
            'quant_stress_test',
            'scout_market_intel',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action: 'Planned 3 data tools: ledger_data, burn_rate_calc, stress_test',
        phase: 'tools',
        metadata: {
          tools: ['ledger_data', 'burn_rate_calc', 'stress_test'],
          reasoning:
            'User asks about runway — need ledger data, burn rate computation, and stress test...',
        },
      },
      {
        agent: 'Scout',
        action: 'Starting ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Connecting to Ledger DB',
        phase: 'tools',
        metadata: { provider: 'Ledger DB', duration_ms: 120 },
      },
      {
        agent: 'Scout',
        action: 'Completed ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB', duration_ms: 340 },
      },
      { agent: 'Quant', action: 'Starting burn_rate_calc', phase: 'tools' },
      {
        agent: 'Quant',
        action: 'Analyzing provided cash flow data',
        phase: 'tools',
        metadata: { duration_ms: 280 },
      },
      {
        agent: 'Quant',
        action: 'Completed burn_rate_calc',
        phase: 'tools',
        metadata: {
          duration_ms: 520,
          indicator_values: [
            { indicator: 'burn_rate_mean', value: 58000 },
            { indicator: 'burn_rate_median', value: 55000 },
            { indicator: 'volatility', value: 'Low' },
          ],
        },
      },
      {
        agent: 'Quant',
        action: 'Projecting financial runway',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'liquid_assets', value: 824000 },
            { indicator: 'runway_months', value: 14.2 },
          ],
        },
      },
      {
        agent: 'Guardian',
        action: 'Running stress test: income_loss',
        phase: 'tools',
        metadata: { shock_profile: 'income_loss', shock_income_drop_pct: 1.0, duration_ms: 410 },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: healthy',
        phase: 'complete',
        metadata: {
          reasoning: 'Runway exceeds 12-month threshold under base case',
          duration_ms: 180,
        },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
      { agent: 'Strategist', action: 'Generating advisory response', phase: 'synthesis' },
    ],
    answer: {
      verdict: '14.2 Months (Safe)',
      summary:
        '**I. Runway Assessment**\n\nYour current survival runway is **14.2 months**, based on a 6-month rolling average burn rate of HKD 58,000/mo against net liquid assets of HKD 824,000.\n\n- Excluding locked time deposits, immediate cash runway is **4.5 months**\n- Recommendation: Maintain current liquidity buffer\n\n**Tactical Options:**\n\n- Review fixed obligations to identify reduction opportunities\n- Consider breaking one time deposit for improved immediate liquidity',
      details: [],
    },
  },
  {
    id: 'travel',
    category: 'survival',
    label: 'Trip Liquidity Test',
    question: 'If I spend 30k on a Tokyo trip next month, is my cash flow safe?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 5 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 2 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: ['Spending Simulation Framework', 'FX Conversion Best Practices'],
          sources_total: 2,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 6 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'scout_ledger_data',
            'scout_fx_rate',
            'quant_spending_sim',
            'quant_deep_scan',
            'quant_stress_test',
            'scout_market_intel',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action: 'Planned 4 data tools: ledger_data, fx_rate_fetch, expense_sim, liquidity_check',
        phase: 'tools',
        metadata: {
          tools: ['ledger_data', 'fx_rate_fetch', 'expense_sim', 'liquidity_check'],
          reasoning:
            'Spending scenario requires ledger, FX rate for JPY, simulation, and liquidity verification...',
        },
      },
      {
        agent: 'Scout',
        action: 'Starting ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Completed ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB', duration_ms: 290 },
      },
      { agent: 'Scout', action: 'Starting fx_rate_fetch', phase: 'tools' },
      {
        agent: 'Scout',
        action: 'Fetching ticker prices',
        phase: 'tools',
        metadata: { tickers: ['JPY/HKD'] },
      },
      {
        agent: 'Scout',
        action: 'Fetched 1 ticker prices',
        phase: 'tools',
        metadata: {
          ticker_values: [
            { ticker: 'JPY/HKD', price: 0.0512, currency: 'HKD', change_percent: -0.3 },
          ],
          provider: 'Yahoo Finance',
          duration_ms: 180,
        },
      },
      {
        agent: 'Quant',
        action: 'Simulating HKD 30,000 expense',
        phase: 'tools',
        metadata: { duration_ms: 350 },
      },
      {
        agent: 'Quant',
        action: 'Projecting financial runway',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'free_cash_flow', value: '-5,000' },
            { indicator: 'post_trip_runway', value: '11.8 mo' },
          ],
        },
      },
      {
        agent: 'Strategist',
        action: 'Starting opportunity_cost_calc',
        phase: 'tools',
        metadata: { reasoning: 'Evaluating IBKR auto-invest pause vs trip cost' },
      },
      {
        agent: 'Strategist',
        action: 'Completed opportunity_cost_calc',
        phase: 'tools',
        metadata: { duration_ms: 220 },
      },
      {
        agent: 'Guardian',
        action: 'Running stress test: expense_shock',
        phase: 'tools',
        metadata: {
          shock_profile: 'expense_spike',
          shock_expense_increase_pct: 0.52,
          duration_ms: 310,
        },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: warning',
        phase: 'complete',
        metadata: {
          reasoning:
            'Free cash flow turns negative for 1 month; recoverable with auto-invest pause',
        },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
    ],
    answer: {
      verdict: 'Approved with Caution',
      summary:
        "**I. Cash Flow Impact**\n\nThe HKD 30,000 trip is affordable but will tighten next month's liquidity.\n\n- Projected free cash flow after trip: **-HKD 5,000** (negative)\n- No savings dip required\n\n**II. Recommendation**\n\nPause IBKR Auto-Invest for one month to rebalance cash flow. Resume the following month.\n\n**Tactical Options:**\n\n- Adjust monthly discretionary budget temporarily\n- Pause auto-invest for 1 cycle",
      details: [],
    },
  },

  // ── Investment & FX ──
  {
    id: 'fx_cny',
    category: 'investment',
    label: 'CNY/HKD Strategy',
    question: 'Should I convert my RMB holdings to HKD?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 2 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 3 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: [
            'FX Conversion Best Practices',
            'Cross-Border Liquidity Rules',
            'GBA Spending Allocation',
          ],
          sources_total: 3,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 5 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'scout_fx_rate',
            'scout_market_intel',
            'scout_web_search',
            'quant_deep_scan',
            'quant_stress_test',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action: 'Planned 3 data tools: fx_rate_fetch, web_search, liability_scan',
        phase: 'tools',
        metadata: {
          tools: ['fx_rate_fetch', 'web_search', 'liability_scan'],
          reasoning:
            'FX decision requires live rates, macro outlook, and upcoming HKD liability check...',
        },
      },
      { agent: 'Scout', action: 'Starting fx_rate_fetch', phase: 'tools' },
      {
        agent: 'Scout',
        action: 'Fetching ticker prices',
        phase: 'tools',
        metadata: { tickers: ['CNY/HKD', 'USD/CNY'] },
      },
      {
        agent: 'Scout',
        action: 'Fetched 2 ticker prices',
        phase: 'tools',
        metadata: {
          ticker_values: [
            { ticker: 'CNY/HKD', price: 1.08, currency: 'HKD', change_percent: -0.12 },
            { ticker: 'USD/CNY', price: 7.24, currency: 'CNY', change_percent: 0.05 },
          ],
          provider: 'Yahoo Finance',
          duration_ms: 210,
        },
      },
      { agent: 'Scout', action: 'Starting web_search', phase: 'tools' },
      {
        agent: 'Scout',
        action: 'Searching: CNY HKD forecast 2025 PBOC monetary policy',
        phase: 'tools',
      },
      {
        agent: 'Scout',
        action: 'Found 8 results from 4 sources',
        phase: 'tools',
        metadata: {
          sources: ['reuters.com', 'bloomberg.com', 'scmp.com', 'hkma.gov.hk'],
          sources_total: 4,
          duration_ms: 640,
        },
      },
      {
        agent: 'Quant',
        action: 'Analyzing historical drawdown: CNY/HKD 5Y',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: '12M_mean', value: 1.12 },
            { indicator: '5Y_low', value: 1.06 },
            { indicator: 'current_vs_mean', value: '-3.5%' },
          ],
          duration_ms: 380,
        },
      },
      {
        agent: 'Guardian',
        action: 'Starting correlation_check',
        phase: 'tools',
        metadata: { reasoning: 'Checking if income streams are CNY-denominated' },
      },
      {
        agent: 'Guardian',
        action: 'Completed correlation_check',
        phase: 'tools',
        metadata: { duration_ms: 150 },
      },
      {
        agent: 'Strategist',
        action: 'Starting liability_scan',
        phase: 'tools',
        metadata: { reasoning: 'Checking upcoming HKD-denominated obligations' },
      },
      {
        agent: 'Strategist',
        action: 'Completed liability_scan',
        phase: 'tools',
        metadata: { duration_ms: 190 },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
    ],
    answer: {
      verdict: 'Hold Recommended',
      summary:
        '**I. FX Analysis**\n\nConversion not advised. CNY/HKD rate is at a cyclical bottom of 1.08.\n\n- Converting now locks in ~3.5% FX loss vs 12-month mean\n- Retain CNY for Greater Bay Area spend unless immediate HKD liquidity is critical\n\n**II. Sensitivity**\n\nIf rate recovers to 1.12 (12M mean), holding saves approximately HKD 12,000 on your current CNY balance.',
      details: [],
    },
  },
  {
    id: 'rebalance',
    category: 'investment',
    label: 'Portfolio Rebalance',
    question: 'What is the most rational rebalance move right now?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 4 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 4 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: [
            'Portfolio Rebalance Framework',
            'Concentration Risk Thresholds',
            'Tax-Loss Harvesting Rules',
            'Asset Allocation Targets',
          ],
          sources_total: 4,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 6 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'scout_ledger_data',
            'scout_fx_rate',
            'scout_market_intel',
            'quant_deep_scan',
            'quant_concentration',
            'quant_stress_test',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action:
          'Planned 4 data tools: portfolio_scan, ticker_fetch, concentration_calc, tax_optimizer',
        phase: 'tools',
        metadata: {
          tools: ['portfolio_scan', 'ticker_fetch', 'concentration_calc', 'tax_optimizer'],
          reasoning:
            'Rebalance requires current holdings, live prices, concentration analysis, and tax impact...',
        },
      },
      {
        agent: 'Scout',
        action: 'Starting portfolio_scan',
        phase: 'tools',
        metadata: { provider: 'IBKR' },
      },
      {
        agent: 'Scout',
        action: 'Connecting to Ledger DB',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Completed portfolio_scan',
        phase: 'tools',
        metadata: { provider: 'IBKR', duration_ms: 450 },
      },
      {
        agent: 'Scout',
        action: 'Fetching ticker prices',
        phase: 'tools',
        metadata: { tickers: ['NVDA', 'TSLA', 'QQQ', 'VTI', 'BND'] },
      },
      {
        agent: 'Scout',
        action: 'Fetched 5 ticker prices',
        phase: 'tools',
        metadata: {
          ticker_values: [
            { ticker: 'NVDA', price: 142.5, currency: 'USD', change_percent: 2.3 },
            { ticker: 'TSLA', price: 248.4, currency: 'USD', change_percent: -1.1 },
            { ticker: 'QQQ', price: 518.2, currency: 'USD', change_percent: 0.8 },
            { ticker: 'VTI', price: 285.1, currency: 'USD', change_percent: 0.4 },
            { ticker: 'BND', price: 71.3, currency: 'USD', change_percent: -0.1 },
          ],
          provider: 'Yahoo Finance',
          duration_ms: 320,
        },
      },
      { agent: 'Quant', action: 'Starting concentration_calc', phase: 'tools' },
      {
        agent: 'Quant',
        action: 'Completed concentration_calc',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'tech_exposure', value: '68%' },
            { indicator: 'target_allocation', value: '50%' },
            { indicator: 'portfolio_beta', value: 1.42 },
          ],
          duration_ms: 280,
        },
      },
      {
        agent: 'Guardian',
        action: 'Starting compliance_check',
        phase: 'tools',
        metadata: { reasoning: 'Checking single-stock concentration against risk policy' },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: warning',
        phase: 'complete',
        metadata: { reasoning: 'NVDA alone at 34% — exceeds 15% single-stock threshold' },
      },
      { agent: 'Strategist', action: 'Starting tax_optimizer', phase: 'tools' },
      {
        agent: 'Strategist',
        action: 'Completed tax_optimizer',
        phase: 'tools',
        metadata: { duration_ms: 260 },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
    ],
    answer: {
      verdict: 'Sell Tech, Buy Income',
      summary:
        '**I. Portfolio Status**\n\nUS Tech exposure (NVDA, TSLA) has reached 68% of portfolio. Target allocation is 50%.\n\n**II. Recommended Action**\n\n- Trim USD 15,000 from Tech ETFs\n- Reallocate to HSBC Time Deposit (4.2% APY) or short-duration bonds\n- This reduces portfolio volatility from High to Medium\n\n**Tactical Options:**\n\n- Execute sell order via IBKR\n- Review updated allocation after rebalance',
      details: [],
    },
  },
  {
    id: 'rsu_vest',
    category: 'investment',
    label: 'RSU Vesting Strategy',
    question: 'Should I sell my RSUs from Google?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 3 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 3 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: [
            'RSU Tax Treatment (HK)',
            'Concentration Risk Thresholds',
            'Sell-to-Cover vs Hold Analysis',
          ],
          sources_total: 3,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 5 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'scout_fx_rate',
            'scout_web_search',
            'quant_deep_scan',
            'quant_concentration',
            'quant_stress_test',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action:
          'Planned 5 data tools: ticker_fetch, web_search, concentration_calc, tax_sim, compliance_check',
        phase: 'tools',
        metadata: {
          tools: [
            'ticker_fetch',
            'web_search',
            'concentration_calc',
            'tax_sim',
            'compliance_check',
          ],
          reasoning:
            'RSU decision needs live GOOGL price, tax research, concentration analysis, and compliance verification...',
        },
      },
      {
        agent: 'Scout',
        action: 'Fetching ticker prices',
        phase: 'tools',
        metadata: { tickers: ['GOOGL'] },
      },
      {
        agent: 'Scout',
        action: 'Fetched 1 ticker prices',
        phase: 'tools',
        metadata: {
          ticker_values: [{ ticker: 'GOOGL', price: 178.3, currency: 'USD', change_percent: 1.2 }],
          provider: 'Yahoo Finance',
          duration_ms: 160,
        },
      },
      { agent: 'Scout', action: 'Starting web_search', phase: 'tools' },
      {
        agent: 'Scout',
        action: 'Searching: GOOGL RSU tax treatment Hong Kong 2025',
        phase: 'tools',
      },
      {
        agent: 'Scout',
        action: 'Found 6 results from 3 sources',
        phase: 'tools',
        metadata: {
          sources: ['ird.gov.hk', 'kpmg.com', 'pwc.com'],
          sources_total: 3,
          duration_ms: 520,
        },
      },
      { agent: 'Quant', action: 'Starting concentration_calc', phase: 'tools' },
      {
        agent: 'Quant',
        action: 'Completed concentration_calc',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'GOOGL_weight', value: '45%' },
            { indicator: 'threshold', value: '15%' },
            { indicator: 'risk_score', value: 'Critical' },
          ],
          duration_ms: 240,
        },
      },
      {
        agent: 'Quant',
        action: 'Simulating sell-to-cover vs hold-all',
        phase: 'tools',
        metadata: { duration_ms: 380 },
      },
      { agent: 'Guardian', action: 'Starting compliance_check', phase: 'tools' },
      {
        agent: 'Guardian',
        action: 'Querying ird.gov.hk',
        phase: 'tools',
        metadata: { provider: 'IRD Hong Kong', sources: ['ird.gov.hk'], duration_ms: 290 },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: healthy',
        phase: 'complete',
        metadata: {
          reasoning: 'No wash sale violations. SEC Rule 144 not applicable (non-insider).',
        },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
      { agent: 'Strategist', action: 'Generating advisory response', phase: 'synthesis' },
    ],
    answer: {
      verdict: 'Sell-to-Cover Recommended',
      summary:
        "**I. Concentration Risk**\n\nGOOGL represents 45% of your portfolio — well above the 15% concentration threshold.\n\n**II. Tax Impact**\n\nSell-to-cover yields HKD 42,500 after tax. No wash sale violations detected. SEC Rule 144 compliance verified.\n\n**III. Execution Plan**\n\n1. Confirm shares vesting on Dec 15\n2. Select 'Sell-to-Cover' in broker portal\n3. Log transaction for annual filing\n\n**Tactical Options:**\n\n- Execute sale immediately\n- Set price alert and sell on uptick",
      details: [],
    },
  },

  // ── Spending Insights ──
  {
    id: 'risk_struct',
    category: 'insights',
    label: 'Structural Risk',
    question: 'Is my spending structure risky?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 6 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 2 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: ['Fixed vs Discretionary Ratio Benchmarks', 'Solvency Stress Standards'],
          sources_total: 2,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 4 relevant tools',
        phase: 'tools',
        metadata: {
          tools: ['scout_ledger_data', 'quant_deep_scan', 'quant_burn_rate', 'quant_stress_test'],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action: 'Planned 3 data tools: ledger_data, spending_structure, stress_test',
        phase: 'tools',
        metadata: {
          tools: ['ledger_data', 'spending_structure', 'stress_test'],
          reasoning:
            'Structural risk needs full ledger, fixed/discretionary breakdown, and inflation stress test...',
        },
      },
      {
        agent: 'Scout',
        action: 'Starting ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Connecting to Ledger DB',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Completed ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB', duration_ms: 380 },
      },
      { agent: 'Quant', action: 'Starting spending_structure', phase: 'tools' },
      {
        agent: 'Quant',
        action: 'Analyzing provided cash flow data',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'fixed_ratio', value: '45%' },
            { indicator: 'discretionary_ratio', value: '32%' },
            { indicator: 'savings_ratio', value: '23%' },
          ],
          duration_ms: 340,
        },
      },
      {
        agent: 'Quant',
        action: 'Completed spending_structure',
        phase: 'tools',
        metadata: { duration_ms: 520 },
      },
      {
        agent: 'Guardian',
        action: 'Starting solvency_benchmark',
        phase: 'tools',
        metadata: { reasoning: 'Benchmarking against 30% fixed-cost ceiling' },
      },
      {
        agent: 'Guardian',
        action: 'Completed solvency_benchmark',
        phase: 'tools',
        metadata: { duration_ms: 210 },
      },
      {
        agent: 'Guardian',
        action: 'Running stress test: inflation_spike',
        phase: 'tools',
        metadata: {
          shock_profile: 'inflation',
          shock_expense_increase_pct: 0.15,
          duration_ms: 350,
        },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: critical',
        phase: 'complete',
        metadata: {
          reasoning: 'Fixed costs at 45% — well above 30% limit. Low resilience to income shock.',
        },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
    ],
    answer: {
      verdict: 'High Fixed Costs',
      summary:
        '**I. Structural Analysis**\n\nFixed obligations (Rent + Loan) consume 45% of income. Recommended limit is <30%.\n\n- Resilience to income shock is **low**\n- A 20% income drop would exhaust free cash flow within 2 months\n\n**II. Recommendation**\n\nStrictly cap discretionary spend (Luxury, Dining) until income scales or fixed costs are renegotiated.\n\n**Tactical Options:**\n\n- View fixed cost breakdown\n- Set spending caps on discretionary categories',
      details: [],
    },
  },
  {
    id: 'anomalies',
    category: 'insights',
    label: 'Anomaly Detection',
    question: 'Any abnormal expenses this month?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 4 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 2 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: ['Anomaly Detection Z-Score Method', 'Subscription Billing Cycle Patterns'],
          sources_total: 2,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 4 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'scout_ledger_data',
            'quant_deep_scan',
            'quant_anomaly_detect',
            'quant_burn_rate',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action: 'Planned 3 data tools: ledger_data, anomaly_detect, merchant_verify',
        phase: 'tools',
        metadata: {
          tools: ['ledger_data', 'anomaly_detect', 'merchant_verify'],
          reasoning:
            'Anomaly detection needs current ledger, Z-score computation, and merchant cross-reference...',
        },
      },
      {
        agent: 'Scout',
        action: 'Starting ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Completed ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB', duration_ms: 310 },
      },
      { agent: 'Quant', action: 'Starting anomaly_detect', phase: 'tools' },
      {
        agent: 'Quant',
        action: 'Analyzing provided cash flow data',
        phase: 'tools',
        metadata: {
          reasoning: 'Computing Z-scores across 8 spending categories',
          duration_ms: 440,
        },
      },
      {
        agent: 'Quant',
        action: 'Completed anomaly_detect',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'dining_zscore', value: 3.1 },
            { indicator: 'subscription_flag', value: 'duplicate' },
          ],
          duration_ms: 620,
        },
      },
      {
        agent: 'Guardian',
        action: 'Starting merchant_verify',
        phase: 'tools',
        metadata: { reasoning: 'Cross-referencing Adobe Creative Cloud billing cycle' },
      },
      {
        agent: 'Guardian',
        action: 'Completed merchant_verify',
        phase: 'tools',
        metadata: { sources: ['adobe.com'], duration_ms: 280 },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: warning',
        phase: 'complete',
        metadata: {
          reasoning: 'Adobe duplicate charge confirmed — 2 debits in same billing period',
        },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
    ],
    answer: {
      verdict: '2 Anomalies Detected',
      summary:
        '**I. Anomaly Report**\n\nTwo unusual spending activities identified this month:\n\n1. **Dining**: HKD 4,500 @ Sushi Saito — Z-Score: 3.1, significantly above your dining average\n2. **Subscription**: Adobe Creative Cloud HKD 228 — duplicate charge detected (2nd this month)\n\n**II. Actions Required**\n\nThe Adobe charge appears to be an error. Recommend verifying with your card issuer.\n\n**Tactical Options:**\n\n- Flag Adobe charge as potential fraud\n- Dismiss Sushi Saito as intentional splurge',
      details: [],
    },
  },
  {
    id: 'trend_creep',
    category: 'insights',
    label: '12-Month Trend',
    question: 'What is my spending trend over the last year?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 5 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 3 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: [
            'Lifestyle Creep Detection Model',
            'Income vs Expense Growth Benchmarks',
            'CPI Adjustment Methodology',
          ],
          sources_total: 3,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 5 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'scout_ledger_data',
            'scout_market_intel',
            'quant_deep_scan',
            'quant_burn_rate',
            'quant_trend',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action: 'Planned 3 data tools: ledger_data, trend_analysis, inflation_adjust',
        phase: 'tools',
        metadata: {
          tools: ['ledger_data', 'trend_analysis', 'inflation_adjust'],
          reasoning:
            'Trend analysis needs 12-month ledger, YoY comparison, and CPI-adjusted real growth rates...',
        },
      },
      {
        agent: 'Scout',
        action: 'Starting ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Connecting to Ledger DB',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Completed ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB', duration_ms: 420 },
      },
      { agent: 'Quant', action: 'Starting trend_analysis', phase: 'tools' },
      {
        agent: 'Quant',
        action: 'Analyzing provided cash flow data',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'income_growth_yoy', value: '+15%' },
            { indicator: 'expense_growth_yoy', value: '+22%' },
            { indicator: 'savings_rate_trend', value: 'declining' },
          ],
          duration_ms: 580,
        },
      },
      {
        agent: 'Quant',
        action: 'Completed trend_analysis',
        phase: 'tools',
        metadata: { duration_ms: 720 },
      },
      { agent: 'Guardian', action: 'Starting inflation_adjust', phase: 'tools' },
      {
        agent: 'Guardian',
        action: 'Fetching macro indicators',
        phase: 'tools',
        metadata: { indicators: ['HK_CPI', 'HK_Rent_Index'] },
      },
      {
        agent: 'Guardian',
        action: 'Fetched 2 macro indicators',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'HK CPI', value: '2.1%' },
            { indicator: 'HK Rent Index', value: '+3.4%' },
          ],
          provider: 'Census & Statistics HK',
          duration_ms: 340,
        },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: warning',
        phase: 'complete',
        metadata: {
          reasoning:
            'Real expense growth (+22%) outpaces CPI (+2.1%) — lifestyle inflation confirmed',
        },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
    ],
    answer: {
      verdict: 'Lifestyle Inflation Confirmed',
      summary:
        '**I. Trend Analysis**\n\nIncome grew +15% YoY, but expenses grew +22% YoY. Net savings rate has stagnated despite higher earnings.\n\n**II. Key Drivers**\n\n- Shopping (Luxury) and Travel categories are absorbing your raise\n- Fixed costs remained stable — the problem is purely discretionary\n\n**III. Conclusion**\n\nWithout intervention, savings rate will continue declining despite income growth.\n\n**Tactical Options:**\n\n- Reset monthly budget with updated caps\n- View category-level trend charts',
      details: [],
    },
  },

  // ── Future Planning ──
  {
    id: 'save_proj',
    category: 'planning',
    label: 'Savings Projection',
    question: 'How much will I save next year at this rate?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 7 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 3 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: [
            'Monte Carlo Simulation Parameters',
            'Tail Risk Factor Catalogue',
            'Savings Rate Projection Model',
          ],
          sources_total: 3,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 5 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'scout_ledger_data',
            'quant_deep_scan',
            'quant_monte_carlo',
            'quant_stress_test',
            'quant_burn_rate',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action: 'Planned 3 data tools: ledger_data, monte_carlo_sim, stress_test',
        phase: 'tools',
        metadata: {
          tools: ['ledger_data', 'monte_carlo_sim', 'stress_test'],
          reasoning:
            'Projection needs current baselines, 10k-iteration simulation, and tail risk stress tests...',
        },
      },
      {
        agent: 'Scout',
        action: 'Starting ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Completed ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB', duration_ms: 350 },
      },
      { agent: 'Quant', action: 'Starting monte_carlo_sim', phase: 'tools' },
      {
        agent: 'Quant',
        action: 'Running Monte Carlo simulation (10k iterations)',
        phase: 'tools',
        metadata: { duration_ms: 1200 },
      },
      {
        agent: 'Quant',
        action: 'Completed monte_carlo_sim',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'median_savings', value: 'HKD 240,000' },
            { indicator: 'P25_optimistic', value: 'HKD 350,000' },
            { indicator: 'P75_pessimistic', value: 'HKD 100,000' },
          ],
          duration_ms: 1840,
        },
      },
      {
        agent: 'Guardian',
        action: 'Running stress test: health_shock',
        phase: 'tools',
        metadata: {
          shock_profile: 'health_emergency',
          shock_expense_increase_pct: 0.4,
          duration_ms: 420,
        },
      },
      {
        agent: 'Guardian',
        action: 'Running stress test: job_loss',
        phase: 'tools',
        metadata: { shock_profile: 'job_loss', shock_income_drop_pct: 1.0, duration_ms: 380 },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: healthy',
        phase: 'complete',
        metadata: {
          reasoning: 'Median projection sustainable; tail risk from health events is manageable',
        },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
      { agent: 'Strategist', action: 'Generating advisory response', phase: 'synthesis' },
    ],
    answer: {
      verdict: 'HKD 240,000 (Median)',
      summary:
        '**I. Projection Summary**\n\nBased on current spending patterns, Monte Carlo simulation (10,000 iterations) projects:\n\n- **Median**: HKD 240,000 saved\n- **Optimistic** (P25): HKD 350,000 — if discretionary spend cut by 20%\n- **Pessimistic** (P75): HKD 100,000 — if recurring medical shocks occur\n\n**II. Key Assumption**\n\nIncome remains stable. No major life events.\n\n**Tactical Options:**\n\n- Adjust simulation parameters\n- View full probability distribution',
      details: [],
    },
  },
  {
    id: 'rent_hike',
    category: 'planning',
    label: 'Rent Increase Sim',
    question: 'Can I afford a more expensive apartment (+5k)?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 5 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 2 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: ['Fixed Cost Ceiling Guidelines', 'Housing Affordability Ratios'],
          sources_total: 2,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 5 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'scout_ledger_data',
            'quant_spending_sim',
            'quant_deep_scan',
            'quant_stress_test',
            'quant_burn_rate',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action: 'Planned 4 data tools: ledger_data, expense_sim, runway_recalc, stress_test',
        phase: 'tools',
        metadata: {
          tools: ['ledger_data', 'expense_sim', 'runway_recalc', 'stress_test'],
          reasoning:
            'Rent increase simulation needs baseline, +5k fixed cost model, runway recalc, and job loss stress test...',
        },
      },
      {
        agent: 'Scout',
        action: 'Starting ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Completed ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB', duration_ms: 310 },
      },
      {
        agent: 'Quant',
        action: 'Simulating HKD 5,000 fixed cost increase',
        phase: 'tools',
        metadata: { duration_ms: 380 },
      },
      {
        agent: 'Quant',
        action: 'Projecting financial runway',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'new_savings_rate', value: '8%' },
            { indicator: 'current_savings_rate', value: '23%' },
            { indicator: 'runway_drop', value: '14mo → 9mo' },
          ],
          duration_ms: 450,
        },
      },
      {
        agent: 'Guardian',
        action: 'Running stress test: job_loss',
        phase: 'tools',
        metadata: {
          shock_profile: 'job_loss_with_rent_hike',
          shock_income_drop_pct: 1.0,
          duration_ms: 520,
        },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: critical',
        phase: 'complete',
        metadata: {
          reasoning: 'Savings rate crashes to 8%. Runway drops below 12-month safety threshold.',
        },
      },
      {
        agent: 'Strategist',
        action: 'Starting compounding_impact',
        phase: 'tools',
        metadata: { reasoning: 'Calculating 5-year wealth impact of reduced savings rate' },
      },
      {
        agent: 'Strategist',
        action: 'Completed compounding_impact',
        phase: 'tools',
        metadata: {
          indicator_values: [{ indicator: '5Y_wealth_loss', value: '-HKD 180,000' }],
          duration_ms: 280,
        },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
    ],
    answer: {
      verdict: 'High Risk Warning',
      summary:
        '**I. Impact Analysis**\n\nA +HKD 5,000/mo rent increase would crash your savings rate to 8%.\n\n- Survival runway drops from **14 months to 9 months** in job-loss scenario\n- Long-term wealth compounding impact: -HKD 180,000 over 5 years\n\n**II. Verdict**\n\nStrongly recommend maintaining current housing costs. The marginal lifestyle gain does not justify the structural risk.\n\n**Tactical Options:**\n\n- Compare current vs proposed scenario side-by-side\n- View detailed runway impact chart',
      details: [],
    },
  },
  {
    id: 'save_boost',
    category: 'planning',
    label: 'Boost Savings',
    question: 'How can I increase my savings rate to 30%?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 8 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 3 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: [
            'Expense Elasticity Framework',
            'Savings Rate Optimization Playbook',
            'Compound Interest Benchmarks',
          ],
          sources_total: 3,
        },
      },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 4 relevant tools',
        phase: 'tools',
        metadata: {
          tools: ['scout_ledger_data', 'quant_deep_scan', 'quant_burn_rate', 'quant_monte_carlo'],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action: 'Planned 3 data tools: ledger_data, elasticity_analysis, compounding_calc',
        phase: 'tools',
        metadata: {
          tools: ['ledger_data', 'elasticity_analysis', 'compounding_calc'],
          reasoning:
            'Savings boost needs category audit, elasticity ranking, and compound wealth projection...',
        },
      },
      {
        agent: 'Scout',
        action: 'Starting ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Connecting to Ledger DB',
        phase: 'tools',
        metadata: { provider: 'Ledger DB' },
      },
      {
        agent: 'Scout',
        action: 'Completed ledger_data',
        phase: 'tools',
        metadata: { provider: 'Ledger DB', duration_ms: 360 },
      },
      {
        agent: 'Strategist',
        action: 'Starting elasticity_analysis',
        phase: 'tools',
        metadata: { reasoning: 'Ranking discretionary categories by cut feasibility' },
      },
      {
        agent: 'Strategist',
        action: 'Completed elasticity_analysis',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'current_savings_rate', value: '15%' },
            { indicator: 'target_savings_rate', value: '30%' },
            { indicator: 'monthly_gap', value: 'HKD 9,000' },
          ],
          duration_ms: 420,
        },
      },
      { agent: 'Quant', action: 'Starting compounding_calc', phase: 'tools' },
      {
        agent: 'Quant',
        action: 'Completed compounding_calc',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: '5Y_extra_wealth', value: 'HKD 450,000' },
            { indicator: 'assumed_return', value: '7% p.a.' },
          ],
          duration_ms: 310,
        },
      },
      {
        agent: 'Guardian',
        action: 'Starting sustainability_check',
        phase: 'tools',
        metadata: { reasoning: 'Verifying proposed cuts are maintainable long-term' },
      },
      {
        agent: 'Guardian',
        action: 'Analysis complete: healthy',
        phase: 'complete',
        metadata: {
          reasoning:
            'Proposed cuts target elastic categories only — sustainable without lifestyle degradation',
        },
      },
      {
        agent: 'Strategist',
        action: 'Synthesizing response via deep_analysis',
        phase: 'synthesis',
      },
    ],
    answer: {
      verdict: 'Target: 15% → 30%',
      summary:
        '**I. Current State**\n\nSavings rate is 15%. Target: 30%. Gap: HKD 9,000/mo in spending reductions needed.\n\n**II. Tactical Cuts**\n\n1. Cancel Amex subscriptions — save ~HKD 800/mo\n2. Hard limit on Dining/Delivery to HKD 6,000 (current: HKD 9,500)\n3. Auto-transfer 20% of income to investment account on payday\n\n**III. Compound Impact**\n\nAt 30% savings rate, additional capital deployed at 7% annual return yields ~HKD 450,000 extra over 5 years.\n\n**Tactical Options:**\n\n- Apply recommended cuts\n- Setup auto-transfer rule',
      details: [],
    },
  },
  {
    id: 'buy_rent',
    category: 'planning',
    label: 'Buy vs Rent Analysis',
    question: 'Should I buy an apartment or continue renting?',
    thinking: [
      { agent: 'Orchestrator', action: 'Starting analysis pipeline', phase: 'init' },
      { agent: 'Orchestrator', action: 'Loaded 6 past interactions', phase: 'memory' },
      { agent: 'Orchestrator', action: 'Retrieving CFO knowledge for planning', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Found 4 CFO knowledge entries',
        phase: 'init',
        metadata: {
          sources: [
            'Buy vs Rent Decision Matrix',
            'HK Mortgage Rate History',
            'Liquidity Score Methodology',
            'Property Appreciation Assumptions',
          ],
          sources_total: 4,
        },
      },
      { agent: 'Orchestrator', action: 'Starting agentic research (max 4 turns)', phase: 'init' },
      {
        agent: 'Orchestrator',
        action: 'Retrieving relevant tools from knowledge base',
        phase: 'tools',
      },
      {
        agent: 'Orchestrator',
        action: 'Found 7 relevant tools',
        phase: 'tools',
        metadata: {
          tools: [
            'scout_web_search',
            'scout_fx_rate',
            'scout_market_intel',
            'quant_deep_scan',
            'quant_monte_carlo',
            'quant_stress_test',
            'quant_spending_sim',
          ],
        },
      },
      { agent: 'Orchestrator', action: 'Planning data collection strategy', phase: 'tools' },
      {
        agent: 'Orchestrator',
        action:
          'Planned 5 data tools: web_search, ticker_fetch, monte_carlo_sim, flexibility_score, tax_comparison',
        phase: 'tools',
        metadata: {
          tools: [
            'web_search',
            'ticker_fetch',
            'monte_carlo_sim',
            'flexibility_score',
            'tax_comparison',
          ],
          reasoning:
            'Complex buy-vs-rent needs mortgage data, property index, Monte Carlo, mobility scoring, and tax comparison...',
        },
      },
      { agent: 'Scout', action: 'Starting web_search', phase: 'tools' },
      {
        agent: 'Scout',
        action: 'Searching: Hong Kong mortgage rate 30-year fixed 2025',
        phase: 'tools',
      },
      {
        agent: 'Scout',
        action: 'Found 12 results from 5 sources',
        phase: 'tools',
        metadata: {
          sources: ['hkma.gov.hk', 'hsbc.com.hk', 'boc.cn', 'centaline.com', 'midland.com.hk'],
          sources_total: 5,
          duration_ms: 680,
        },
      },
      { agent: 'Scout', action: 'Starting web_search', phase: 'tools' },
      {
        agent: 'Scout',
        action: 'Searching: Hong Kong property price-to-rent ratio 2025 outlook',
        phase: 'tools',
      },
      {
        agent: 'Scout',
        action: 'Found 9 results from 4 sources',
        phase: 'tools',
        metadata: {
          sources: ['rvd.gov.hk', 'jll.com.hk', 'knightfrank.com', 'scmp.com'],
          sources_total: 4,
          duration_ms: 590,
        },
      },
      {
        agent: 'Scout',
        action: 'Fetching macro indicators',
        phase: 'tools',
        metadata: { indicators: ['HIBOR_1M', 'HK_Property_Index'] },
      },
      {
        agent: 'Scout',
        action: 'Fetched 2 macro indicators',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'HIBOR 1M', value: '4.1%' },
            { indicator: 'HK Property Index', value: '-8.2% YoY' },
          ],
          provider: 'HKMA',
          duration_ms: 240,
        },
      },
      { agent: 'Quant', action: 'Starting monte_carlo_sim', phase: 'tools' },
      {
        agent: 'Quant',
        action: 'Running Monte Carlo simulation (1k iterations)',
        phase: 'tools',
        metadata: { duration_ms: 980 },
      },
      {
        agent: 'Quant',
        action: 'Completed monte_carlo_sim',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'buy_NW_10Y', value: 'HKD 2,800,000' },
            { indicator: 'rent_invest_NW_10Y', value: 'HKD 2,950,000' },
            { indicator: 'breakeven_year', value: 'Year 8' },
          ],
          duration_ms: 1420,
        },
      },
      {
        agent: 'Strategist',
        action: 'Starting flexibility_score',
        phase: 'tools',
        metadata: { reasoning: 'Scoring job mobility and lifestyle optionality' },
      },
      {
        agent: 'Strategist',
        action: 'Completed flexibility_score',
        phase: 'tools',
        metadata: {
          indicator_values: [
            { indicator: 'buy_liquidity_score', value: 35 },
            { indicator: 'rent_liquidity_score', value: 85 },
          ],
          duration_ms: 320,
        },
      },
      { agent: 'Strategist', action: 'Synthesizing 21 sources', phase: 'synthesis' },
      { agent: 'Strategist', action: 'Generating advisory response', phase: 'synthesis' },
    ],
    answer: {
      verdict: 'Rent Recommended',
      summary:
        '**I. Simulation Summary**\n\nBased on a 10-year Monte Carlo simulation (1,000 iterations), renting + investing outperforms buying in 65% of scenarios.\n\n- **Buy**: Net worth at Year 10 = HKD 2,800,000 (liquidity score: 35)\n- **Rent + Invest**: Net worth at Year 10 = HKD 2,950,000 (liquidity score: 85)\n- Breakeven: Buying starts outperforming at Year 8\n\n**II. Key Factor**\n\nRenting preserves job mobility and lifestyle flexibility. The HKD 150,000 net worth advantage at the 10-year mark favors renting.\n\n**III. Sensitivity**\n\nIf property appreciation exceeds 5% (vs 3% base), buying wins by Year 4.\n\n**Tactical Options:**\n\n- View full simulation chart\n- Adjust property appreciation assumptions',
      details: [],
    },
  },
]

// Mock Wealth Metrics
const MOCK_METRICS = {
  net_worth: {
    total_assets: 2450320,
    total_liabilities: 0,
    net_worth: 2450320,
    mom_change: 1.2,
    assets_breakdown: [
      { name: 'HSBC Savings', value: 450000, allocation: 18 },
      { name: 'IBKR Portfolio', value: 1200000, allocation: 49 },
      { name: 'Time Deposits', value: 800320, allocation: 33 },
    ],
  },
  burn_rate: {
    mean: 58000,
    median: 55000,
    std: 5000,
    volatility: 'Low',
  },
  survival_runway: {
    months: 14.2,
    status: 'Safe',
  },
  savings_rate: 32.5,
}

// ------------------------------------------------------------------
// SUB-COMPONENTS (Mocked for Demo)
// ------------------------------------------------------------------

const MockSessionSidebar = ({
  currentScenarioId,
  onSelect,
}: {
  currentScenarioId: string | null
  onSelect: (id: string) => void
}) => {
  return (
    <div className="h-full flex flex-col bg-white">
      {/* Header */}
      <div className="pt-8 pb-4 px-6 space-y-6">
        <button className="w-full flex items-center justify-center px-4 py-2 bg-white border border-zinc-200 text-zinc-900 text-[13px] font-normal hover:bg-zinc-50 transition-all rounded-sm tracking-[-0.01em]">
          New Chat
        </button>
        <div className="relative group">
          <input
            type="text"
            placeholder="Search"
            disabled
            className="w-full bg-transparent px-0 py-2 text-[13px] outline-none text-zinc-900 placeholder:text-zinc-400 transition-all font-normal tracking-[-0.01em] border-b border-zinc-100"
          />
        </div>
      </div>

      {/* Session List — grouped by category */}
      <div className="flex-1 overflow-y-auto scrollbar-hide">
        {CATEGORIES.map((cat) => {
          const items = SCENARIOS.filter((s) => s.category === cat.id)
          if (!items.length) return null
          return (
            <div key={cat.id} className="mt-2">
              <div className="px-6 py-2 text-[10px] font-normal text-zinc-400 flex items-center justify-between">
                <span>{cat.label}</span>
                <span className="tabular-nums">{items.length}</span>
              </div>

              <div className="flex flex-col">
                {items.map((scenario) => (
                  <button
                    key={scenario.id}
                    onClick={() => onSelect(scenario.id)}
                    className={cn(
                      'w-full text-left px-6 py-3 transition-all duration-200 group relative',
                      scenario.id === currentScenarioId ? 'bg-zinc-50' : 'hover:bg-zinc-50/50'
                    )}
                  >
                    <div className="w-full flex items-baseline justify-between gap-3">
                      <p
                        className={cn(
                          'text-[13px] leading-snug truncate tracking-[-0.01em] font-normal transition-colors flex-1',
                          scenario.id === currentScenarioId
                            ? 'text-zinc-900'
                            : 'text-zinc-500 group-hover:text-zinc-700'
                        )}
                      >
                        {scenario.label}
                      </p>
                      <span
                        className={cn(
                          'text-[10px] tracking-tight transition-colors shrink-0',
                          scenario.id === currentScenarioId
                            ? 'text-zinc-400'
                            : 'text-zinc-300 group-hover:text-zinc-400'
                        )}
                      >
                        Just now
                      </span>
                    </div>

                    {scenario.id === currentScenarioId && (
                      <motion.div
                        layoutId="active-indicator-demo"
                        className="absolute left-0 top-0 bottom-0 w-[2px] bg-zinc-900"
                      />
                    )}
                  </button>
                ))}
              </div>
            </div>
          )
        })}
      </div>

      {/* Footer */}
      <div className="px-6 py-6 border-t border-zinc-50/50 mt-auto">
        <div className="flex items-center justify-between text-[10px] text-zinc-300 tracking-tight">
          <div className="flex items-center gap-2">
            <div className="w-1.5 h-1.5 rounded-full bg-emerald-500/20 ring-1 ring-emerald-500/40" />
            <span>System Online</span>
          </div>
          <span className="opacity-50">v4.2</span>
        </div>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------
// MAIN COMPONENT
// ------------------------------------------------------------------

export function AgentChatDemo() {
  const [activeScenarioId, setActiveScenarioId] = useState<string | null>(null)
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [isProcessing, setIsProcessing] = useState(false)
  const scrollContainerRef = useRef<HTMLDivElement>(null)

  // Auto-scroll — constrained to chat container, never bubbles to page
  useEffect(() => {
    const el = scrollContainerRef.current
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [chatHistory])

  // Scenario Playback Logic
  useEffect(() => {
    if (!activeScenarioId) {
      setChatHistory([])
      return
    }

    const scenario = SCENARIOS.find((s) => s.id === activeScenarioId)
    if (!scenario) return

    let isCancelled = false
    setIsProcessing(true)

    // 1. Set User Message
    const userMsg: ChatMessage = {
      id: Date.now(),
      role: 'user',
      content: scenario.question,
      timestamp: new Date().toLocaleTimeString(),
    }
    setChatHistory([userMsg])

    // 2. Start Thinking (Loading State)
    const thinkingStartTime = Date.now()
    const loadingMsgId = Date.now() + 1

    // Pre-seed first thinking step so placeholder never shows
    const firstStep = scenario.thinking[0]
    const firstChunk: LogChunk = {
      type: 'log',
      agent: firstStep.agent.toLowerCase() as LogChunk['agent'],
      action: firstStep.action,
      timestamp: Date.now(),
      elapsed_ms: 800,
      phase: firstStep.phase,
      metadata: firstStep.metadata,
    }

    const loadingMsg: ChatMessage = {
      id: loadingMsgId,
      role: 'strategist',
      content: '',
      timestamp: new Date().toLocaleTimeString(),
      isLoading: true,
      thinkingSteps: [firstChunk],
      thinkingStartTime,
    }

    setChatHistory((prev) => [...prev, loadingMsg])

    // 3. Simulate remaining Thinking Steps
    let stepIndex = 1

    const processStep = () => {
      if (isCancelled) return

      if (stepIndex < scenario.thinking.length) {
        const step = scenario.thinking[stepIndex]
        const logChunk: LogChunk = {
          type: 'log',
          agent: step.agent.toLowerCase() as LogChunk['agent'],
          action: step.action,
          timestamp: Date.now(),
          elapsed_ms: (stepIndex + 1) * 800,
          phase: step.phase,
          metadata: step.metadata,
        }

        setChatHistory((prev) =>
          prev.map((msg) => {
            if (msg.id === loadingMsgId) {
              return {
                ...msg,
                thinkingSteps: [...(msg.thinkingSteps || []), logChunk],
              }
            }
            return msg
          })
        )

        stepIndex++
        // Variable delay — faster for init/memory phases, slower for tool calls
        const delay =
          step.phase === 'init' || step.phase === 'memory'
            ? 300 + Math.random() * 200
            : 500 + Math.random() * 400
        setTimeout(processStep, delay)
      } else {
        // 4. Finish Thinking -> Show Result
        finishProcessing()
      }
    }

    const finishProcessing = () => {
      if (isCancelled) return

      const { answer } = scenario
      const md = answer.summary

      // Replace loading message with final response
      setChatHistory((prev) => {
        const loading = prev.find((m) => m.id === loadingMsgId)
        if (!loading) return prev

        const responseMsg: ChatMessage = {
          id: loadingMsgId,
          role: 'strategist',
          content: md,
          markdown: md,
          timestamp: new Date().toLocaleTimeString(),
          verified: true,
          ref: `DEMO-${scenario.id.toUpperCase()}`,
          thinkingSteps: loading.thinkingSteps,
          thinkingStartTime: loading.thinkingStartTime,
        }

        return prev.map((m) => (m.id === loadingMsgId ? responseMsg : m))
      })

      setIsProcessing(false)
    }

    // Start the loop (first step already shown, begin from step 2)
    setTimeout(processStep, 400 + Math.random() * 300)

    return () => {
      isCancelled = true
    }
  }, [activeScenarioId])

  // Handle manual input (just reset to a scenario for demo)
  const handleSend = () => {
    if (!input.trim()) return
    // For demo, just pick a random scenario if user types something
    const randomScenario = SCENARIOS[Math.floor(Math.random() * SCENARIOS.length)]
    setActiveScenarioId(randomScenario.id)
    setInput('')
  }

  const isEmptySession = chatHistory.length === 0

  return (
    <div className="h-[800px] w-full bg-white text-zinc-900 font-sans text-[16px] font-normal tracking-[-0.01em] selection:bg-zinc-900 selection:text-white overflow-hidden flex flex-col border border-zinc-200 shadow-2xl rounded-xl">
      {/* TRIPTYCH LAYOUT */}
      <div className="flex flex-1 min-h-0">
        {/* LEFT COLUMN: Sessions */}
        <aside className="w-[280px] flex-shrink-0 border-r border-zinc-100 overflow-y-auto scrollbar-hide bg-zinc-50/50 hidden md:block">
          <MockSessionSidebar currentScenarioId={activeScenarioId} onSelect={setActiveScenarioId} />
        </aside>

        {/* CENTER COLUMN: Chat */}
        <main className="flex-1 flex flex-col min-w-0 min-h-0 relative overflow-hidden bg-white">
          {isEmptySession ? (
            /* EMPTY SESSION */
            <div className="flex-1 flex flex-col items-center justify-center px-8 md:px-16 pb-24">
              <div className="w-full max-w-2xl flex flex-col items-center">
                <motion.div
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.6 }}
                  className="mb-10 text-center"
                >
                  <h1 className="text-[32px] font-normal text-zinc-900 tracking-tight leading-[1.1] mb-3">
                    What would you like to know?
                  </h1>
                  <p className="text-[15px] text-zinc-400 font-normal">
                    Select a scenario from the sidebar to see Vestry in action.
                  </p>
                </motion.div>

                <motion.div layoutId="chat-input-container-demo" className="w-full max-w-2xl">
                  <ChatInput
                    input={input}
                    setInput={setInput}
                    isProcessing={isProcessing}
                    handleSend={handleSend}
                  />
                </motion.div>
              </div>
            </div>
          ) : (
            /* ACTIVE SESSION */
            <>
              <GradualBlur
                position="top"
                height="4rem"
                exponential={true}
                strength={0}
                divCount={4}
                opacity={0.8}
                zIndex={10}
                className="pointer-events-none"
              />

              <div
                ref={scrollContainerRef}
                className="absolute inset-0 overflow-y-auto scrollbar-hide"
              >
                <div className="max-w-4xl mx-auto px-8 pt-12 pb-48">
                  <div className="space-y-16">
                    <AnimatePresence initial={false}>
                      {chatHistory.map((msg, index) => (
                        <motion.div
                          key={msg.id}
                          initial={{ opacity: 0, y: 20 }}
                          animate={{ opacity: 1, y: 0 }}
                          transition={{
                            duration: 0.5,
                            ease: [0.23, 1, 0.32, 1],
                            delay: index === chatHistory.length - 1 ? 0 : 0.1,
                          }}
                        >
                          <TranscriptRow msg={msg} />
                        </motion.div>
                      ))}
                    </AnimatePresence>
                  </div>
                </div>
              </div>

              <div className="absolute bottom-0 left-0 right-0 z-20 pointer-events-none px-8 pb-10 pt-32 bg-gradient-to-t from-white via-white/95 to-transparent flex justify-center">
                <motion.div
                  layoutId="chat-input-container-demo"
                  className="w-full max-w-2xl pointer-events-auto"
                >
                  <ChatInput
                    input={input}
                    setInput={setInput}
                    isProcessing={isProcessing}
                    handleSend={handleSend}
                  />
                </motion.div>
              </div>
            </>
          )}
        </main>

        {/* RIGHT COLUMN: Wealth Sidebar */}
        <aside className="w-[320px] hidden xl:flex flex-col flex-shrink-0 border-l border-zinc-100 bg-white min-h-0">
          <div className="flex-1 overflow-y-auto scrollbar-hide">
            <WealthSidebar quantMetrics={MOCK_METRICS as any} />
          </div>
        </aside>
      </div>
    </div>
  )
}
