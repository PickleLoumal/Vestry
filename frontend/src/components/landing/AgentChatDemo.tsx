import { useState, useEffect, useRef } from 'react'
import { Icon, Icons } from '../common'
import { ContractRenderer } from '../contracts'

// ------------------------------------------------------------------
// TYPES
// ------------------------------------------------------------------

interface ThinkingStep {
  agent: string
  action: string
}

/**
 * Contract output for rendering via ContractRenderer
 * The data is spread directly on the object (not nested under 'data')
 */
interface ContractOutput extends Record<string, unknown> {
  response_type: 'tactical_action' | 'simulation_matrix' | 'deep_context' | 'general_advice'
}

interface ScenarioAnswer {
  verdict: string
  summary: string
  details: string[]
  sources?: string[]
  actions?: string[]
  response_type?: 'tactical_action' | 'simulation_matrix' | 'deep_context' | 'general_advice'
  contract_data?: Record<string, unknown>
  contractOutput?: ContractOutput
}

interface DemoScenario {
  id: string
  category: string
  label: string
  question: string
  thinking: ThinkingStep[]
  answer: ScenarioAnswer
  contractOutput?: ContractOutput
}

// ------------------------------------------------------------------
// DATA: AGENTS & SCENARIOS
// ------------------------------------------------------------------

const AGENTS = [
  { id: 'Scout', label: 'Scout', color: 'bg-blue-500', shadow: 'shadow-blue-500/50', desc: 'Data Ingestion' },
  { id: 'Quant', label: 'Quant', color: 'bg-purple-500', shadow: 'shadow-purple-500/50', desc: 'Computation' },
  { id: 'Guardian', label: 'Guardian', color: 'bg-red-500', shadow: 'shadow-red-500/50', desc: 'Risk Control' },
  { id: 'Strategist', label: 'Strategist', color: 'bg-amber-500', shadow: 'shadow-amber-500/50', desc: 'Synthesis' },
]

const CATEGORIES = [
  { id: 'survival', label: 'Survival Metrics' },
  { id: 'investment', label: 'Investment & FX' },
  { id: 'insights', label: 'Spending Insights' },
  { id: 'planning', label: 'Future Planning' },
]

const SCENARIOS: DemoScenario[] = [
  // 1. Survival
  {
    id: 'runway',
    category: 'survival',
    label: 'Current Runway Check',
    question: "What is my current survival runway?",
    thinking: [
      { agent: "Scout", action: "Aggregating liquidity across all accounts..." },
      { agent: "Scout", action: "Syncing real-time credit card liabilities..." },
      { agent: "Quant", action: "Calculating 6-month rolling burn rate..." },
      { agent: "Quant", action: "Identifying recurring fixed obligations..." },
      { agent: "Quant", action: "Adjusting for locked time deposits..." },
      { agent: "Guardian", action: "Stress-testing against income loss scenario..." }
    ],
    answer: {
      verdict: "14.2 Months (Safe)",
      summary: "Based on 6-month avg burn (HK$58k) and net liquid assets (HK$824k).",
      details: [
        "Note: Excluding locked deposits, immediate cash runway is 4.5 months.",
        "Recommendation: Maintain current liquidity buffer."
      ],
      sources: ["FIREFLY_LEDGER", "QUANT_ENGINE_V2", "HSBC_API"],
      actions: ["View Cash Flow", "Simulate Shock"]
    }
  },
  {
    id: 'travel',
    category: 'survival',
    label: 'Trip Liquidity Test',
    question: "If I spend 30k on a Tokyo trip next month, is my cash flow safe?",
    thinking: [
      { agent: "Scout", action: "Checking projected inflow vs outflow..." },
      { agent: "Scout", action: "Fetching real-time JPY/HKD rates..." },
      { agent: "Quant", action: "Simulating -30k expense shock..." },
      { agent: "Quant", action: "Forecasting next month's free cash flow..." },
      { agent: "Strategist", action: "Evaluating opportunity cost of capital..." },
      { agent: "Guardian", action: "Checking minimum liquidity thresholds..." }
    ],
    answer: {
      verdict: "Approved with Caution",
      summary: "Sufficient, but tightens liquidity.",
      details: [
        "Impact: Projecting negative free cash flow (-HK$5,000) next month.",
        "Action: No need to dip into savings, but pause 'IBKR Auto-Invest' for one month to balance cash flow."
      ],
      sources: ["BUDGET_MODULE", "PROJECTION_ENGINE"],
      actions: ["Adjust Budget", "Pause Auto-Invest"]
    }
  },

  // 2. Investment & FX
  {
    id: 'fx_cny',
    category: 'investment',
    label: 'CNY/HKD Strategy',
    question: "Should I convert my RMB holdings to HKD?",
    thinking: [
      { agent: "Scout", action: "Fetching real-time CNY/HKD rates..." },
      { agent: "Scout", action: "Retrieving 5-year historical FX data..." },
      { agent: "Quant", action: "Analyzing historical volatility & support levels..." },
      { agent: "Guardian", action: "Assessing correlation with income streams..." },
      { agent: "Strategist", action: "Checking for upcoming HKD liabilities..." },
      { agent: "Strategist", action: "Evaluating Greater Bay Area spending needs..." }
    ],
    answer: {
      verdict: "Hold Recommended",
      summary: "Conversion not advised. Rate is at cyclical bottom (1.08).",
      details: [
        "Quant Sim: Converting now locks in ~3.5% FX loss vs 12M mean.",
        "Advice: Retain CNY for Greater Bay Area spend unless immediate liquidity is critical."
      ],
      sources: ["SCOUT_MARKET_FEED", "HISTORICAL_FX_DB"],
      actions: ["Set Rate Alert", "Simulate Conversion"]
    }
  },
  {
    id: 'rebalance',
    category: 'investment',
    label: 'Portfolio Rebalance',
    question: "What is the most rational rebalance move right now?",
    thinking: [
      { agent: "Scout", action: "Scanning portfolio allocation..." },
      { agent: "Scout", action: "Fetching real-time asset prices..." },
      { agent: "Quant", action: "Calculating portfolio beta & sector exposure..." },
      { agent: "Guardian", action: "Checking single-stock concentration risk..." },
      { agent: "Strategist", action: "Comparing against target allocation..." },
      { agent: "Strategist", action: "Optimizing for tax efficiency..." }
    ],
    answer: {
      verdict: "Sell Tech, Buy Income",
      summary: "US Tech exposure (NVDA, TSLA) has reached 68% (Target: 50%).",
      details: [
        "Action: Trim USD$15k from Tech ETFs.",
        "Reallocate: Move funds to HSBC Time Deposit (4.2% APY) or Bonds to reduce portfolio volatility (Current: High)."
      ],
      sources: ["IBKR_PORTFOLIO", "MARKET_DATA_V3"],
      actions: ["Execute Sell Order", "View Allocation"]
    }
  },

  // 3. Insights
  {
    id: 'risk_struct',
    category: 'insights',
    label: 'Structural Risk',
    question: "Is my spending structure risky?",
    thinking: [
      { agent: "Scout", action: "Categorizing last 12 months of transactions..." },
      { agent: "Quant", action: "Analyzing fixed vs discretionary ratios..." },
      { agent: "Guardian", action: "Benchmarking against solvency standards..." },
      { agent: "Guardian", action: "Simulating inflation impact on fixed costs..." },
      { agent: "Strategist", action: "Evaluating structural solvency..." }
    ],
    answer: {
      verdict: "High Fixed Costs",
      summary: "Warning: Fixed obligations (Rent + Loan) consume 45% of income.",
      details: [
        "Benchmark: Recommended limit is <30%. Resilience to income shock is low.",
        "Advice: Strictly cap discretionary spend (Luxury, Dining) until income scales."
      ],
      sources: ["LEDGER_ANALYSIS", "RISK_MODEL_V1"],
      actions: ["View Fixed Costs", "Set Spending Cap"]
    }
  },
  {
    id: 'anomalies',
    category: 'insights',
    label: 'Anomaly Detection',
    question: "Any abnormal expenses this month?",
    thinking: [
      { agent: "Guardian", action: "Scanning transaction patterns..." },
      { agent: "Scout", action: "Cross-referencing merchant IDs..." },
      { agent: "Quant", action: "Calculating Z-Scores for categories..." },
      { agent: "Guardian", action: "Verifying subscription recurrence intervals..." },
      { agent: "Strategist", action: "Filtering out false positives..." }
    ],
    answer: {
      verdict: "2 Anomalies Detected",
      summary: "Unusual spending activity identified.",
      details: [
        "Dining: HK$4,500 @ Sushi Saito (Z-Score: 3.1). Significantly above average.",
        "Subscription: Adobe Creative Cloud HK$228 (Duplicate charge, 2nd this month). Please verify."
      ],
      sources: ["GUARDIAN_WATCHDOG", "TX_HISTORY"],
      actions: ["Flag as Fraud", "Ignore"]
    }
  },
  {
    id: 'trend_creep',
    category: 'insights',
    label: '12-Month Trend',
    question: "What is my spending trend over the last year?",
    thinking: [
      { agent: "Scout", action: "Fetching 12-month historical ledger..." },
      { agent: "Quant", action: "Correlating income growth vs expense growth..." },
      { agent: "Quant", action: "Calculating lifestyle creep index..." },
      { agent: "Guardian", action: "Adjusting for CPI inflation..." },
      { agent: "Strategist", action: "Identifying lifestyle inflation drivers..." }
    ],
    answer: {
      verdict: "Lifestyle Inflation Confirmed",
      summary: "Income +15% YoY, but Expenses +22% YoY.",
      details: [
        "Drivers: 'Shopping (Luxury)' and 'Travel' are absorbing your raise.",
        "Conclusion: Net savings rate has stagnated despite higher earnings."
      ],
      sources: ["YEARLY_REPORT", "CATEGORY_ANALYSIS"],
      actions: ["Reset Budget", "View Trends"]
    }
  },

  // 4. Planning
  {
    id: 'save_proj',
    category: 'planning',
    label: 'Savings Projection',
    question: "How much will I save next year at this rate?",
    thinking: [
      { agent: "Scout", action: "Retrieving current asset baselines..." },
      { agent: "Quant", action: "Running Monte Carlo simulation (10k iterations)..." },
      { agent: "Quant", action: "Modeling optimistic/pessimistic scenarios..." },
      { agent: "Guardian", action: "Applying tail risk factors (Health, Job)..." },
      { agent: "Strategist", action: "Synthesizing probability-weighted outcome..." }
    ],
    answer: {
      verdict: "HK$240,000 (Median)",
      summary: "Based on current spending patterns.",
      details: [
        "Optimistic: HK$350k (if discretionary spend cut by 20%).",
        "Pessimistic: HK$100k (if recurring medical shocks occur)."
      ],
      sources: ["MONTE_CARLO_SIM", "HISTORICAL_DATA"],
      actions: ["Adjust Parameters", "View Simulation"]
    }
  },
  {
    id: 'rent_hike',
    category: 'planning',
    label: 'Rent Increase Sim',
    question: "Can I afford a more expensive apartment (+5k)?",
    thinking: [
      { agent: "Scout", action: "Projecting future fixed cost schedule..." },
      { agent: "Quant", action: "Simulating +5k fixed cost increase..." },
      { agent: "Quant", action: "Recalculating savings rate & runway..." },
      { agent: "Guardian", action: "Stress-testing liquidity against job loss..." },
      { agent: "Strategist", action: "Evaluating impact on long-term wealth compounding..." }
    ],
    answer: {
      verdict: "High Risk Warning",
      summary: "Rent hike would crash savings rate to 8%.",
      details: [
        "Runway Impact: In case of job loss, runway drops from 14mo to 9mo.",
        "Advice: Strongly recommend maintaining current housing costs."
      ],
      sources: ["SCENARIO_ENGINE", "RISK_MODEL"],
      actions: ["Compare Scenarios", "View Impact"]
    }
  },
  {
    id: 'save_boost',
    category: 'planning',
    label: 'Boost Savings',
    question: "How can I increase my savings rate to 30%?",
    thinking: [
      { agent: "Scout", action: "Auditing discretionary spending categories..." },
      { agent: "Strategist", action: "Analyzing expense elasticity..." },
      { agent: "Strategist", action: "Formulating tactical cuts..." },
      { agent: "Quant", action: "Calculating potential yield on saved capital..." },
      { agent: "Guardian", action: "Verifying sustainability of proposed cuts..." }
    ],
    answer: {
      verdict: "Target: 15% -> 30%",
      summary: "Tactical adjustments required.",
      details: [
        "Cut: Cancel Amex subscriptions (Save ~HK$800/mo).",
        "Cap: Hard limit on Dining/Delivery to HK$6k (Current: HK$9.5k).",
        "Automate: Set auto-transfer of 20% income to investment account on payday."
      ],
      sources: ["STRATEGIST_ENGINE", "EXPENSE_ELASTICITY"],
      actions: ["Apply Cuts", "Setup Auto-Transfer"]
    }
  },
  // NEW v3.0 Scenarios with Contract Outputs
  {
    id: 'rsu_vest',
    category: 'investment',
    label: 'RSU Vesting Strategy',
    question: "Should I sell my RSUs from Google?",
    thinking: [
      { agent: "Scout", action: "Fetching real-time GOOGL price and volatility..." },
      { agent: "Scout", action: "Retrieving vesting schedule from portfolio..." },
      { agent: "Quant", action: "Calculating concentration risk score..." },
      { agent: "Quant", action: "Simulating sell-to-cover vs hold-all tax impact..." },
      { agent: "Guardian", action: "Checking wash sale rule compliance..." },
      { agent: "Guardian", action: "Verifying SEC Rule 144 applicability..." },
      { agent: "Strategist", action: "Synthesizing recommendation..." }
    ],
    answer: {
      verdict: "Sell-to-Cover Recommended",
      summary: "Concentration risk exceeds threshold. Tax-efficient diversification advised.",
      details: [
        "Concentration: GOOGL represents 45% of portfolio (threshold: 15%).",
        "Tax Impact: Sell-to-cover yields HK$42,500 after tax.",
        "Compliance: No wash sale violations detected."
      ],
      sources: ["MARKET_DATA", "PORTFOLIO_TRACKER", "GUARDIAN_RULES"],
      actions: ["Execute Sale", "View Details"]
    },
    // NEW: Contract output for v3 rendering
    contractOutput: {
      response_type: "tactical_action",
      decision_id: "demo-rsu-001",
      intent: "RSU_VESTING",
      summary_card: {
        headline: "建议：卖出以覆盖税费 (Sell-to-Cover)",
        urgency_level: "high",
        primary_rationale: "当前科技股持仓集中度已超过 45%，且未来 3 个月有大额现金流需求。"
      },
      quantitative_impact: {
        cash_inflow_estimate: { amount: 42500, currency: "HKD", confidence_interval: "±2%" },
        tax_liability_reserved: { amount: 12000, currency: "HKD" },
        opportunity_cost: "持有至年底的潜在波动风险约为 $5,000"
      },
      execution_plan: [
        { step_number: 1, action: "审查归属日期和股数", details: "确认即将归属的RSU数量和日期" },
        { step_number: 2, action: "选择处置策略", details: "在经纪账户中选择'卖出以覆盖税费'选项" },
        { step_number: 3, action: "记录税务影响", details: "保留交易记录用于年度报税" }
      ],
      compliance_audit: {
        guardian_verified: true,
        verification_timestamp: "2025-12-18T10:00:00Z",
        disclaimer_codes: ["SEC_RULE_144"],
        warnings: [],
        blocked: false
      }
    }
  },
  {
    id: 'buy_rent',
    category: 'planning',
    label: 'Buy vs Rent Analysis',
    question: "Should I buy an apartment or continue renting?",
    thinking: [
      { agent: "Scout", action: "Fetching current mortgage rates (30-year fixed)..." },
      { agent: "Scout", action: "Retrieving local property price-to-rent ratios..." },
      { agent: "Quant", action: "Running Monte Carlo simulation (1000 iterations)..." },
      { agent: "Quant", action: "Calculating breakeven horizon..." },
      { agent: "Strategist", action: "Analyzing lifestyle flexibility factors..." },
      { agent: "Strategist", action: "Synthesizing value-aligned recommendation..." }
    ],
    answer: {
      verdict: "Rent Recommended",
      summary: "Based on 10-year simulation, renting + investing outperforms buying in 65% of scenarios.",
      details: [
        "Breakeven: Buying starts outperforming at Year 8.",
        "Flexibility: Renting preserves job mobility and lifestyle options.",
        "Net Worth: Rent scenario projects HK$150k higher at 10-year mark."
      ],
      sources: ["MORTGAGE_RATES", "PROPERTY_DATA", "MONTE_CARLO_SIM"],
      actions: ["View Simulation", "Adjust Parameters"]
    },
    contractOutput: {
      response_type: "simulation_matrix",
      simulation_title: "10年期居住方案财富模拟 (Buy vs Rent)",
      simulation_horizon: "10 years",
      scenarios: [
        {
          scenario_id: "A",
          scenario_name: "购房方案",
          description: "购买房产并长期持有",
          outcome: {
            net_worth_outcome: { amount: 2800000, currency: "HKD" },
            liquidity_score: 35,
            risk_level: "medium",
            key_assumptions: ["30年固定利率贷款", "房屋年增值率3%", "维护成本占房价1%/年"]
          }
        },
        {
          scenario_id: "B",
          scenario_name: "租房+投资方案",
          description: "继续租房，将首付资金投资于市场",
          outcome: {
            net_worth_outcome: { amount: 2950000, currency: "HKD" },
            liquidity_score: 85,
            risk_level: "medium",
            key_assumptions: ["首付资金投资S&P 500", "股市年化收益7%", "租金年增长2%"]
          }
        }
      ],
      decision_metrics: {
        crossover_point: "Year 8 (第8年起买房开始跑赢)",
        break_even_horizon: "3.8%",
        recommended_scenario: "B",
        confidence_level: 65
      },
      sensitivity_analysis: [
        {
          variable: "房屋年增值率",
          base_value: "3%",
          impact_statement: "若房屋年增值率从3%上升至5%，买房方案将在第4年反超。"
        }
      ],
      monte_carlo_iterations: 1000
    }
  }
]

// ------------------------------------------------------------------
// HELPERS
// ------------------------------------------------------------------

export const formatTextWithHighlights = (text: string) => {
  const regex = /((?:HK\$|USD\$|¥|CNY|€|£)[0-9,.]+(?:k|K)?|[0-9,.]+(?:%|mo|months?|k|K)|[0-9]+(?:\.[0-9]+)?)/g;
  const parts = text.split(regex);
  return parts.map((part, i) => {
    if (regex.test(part) && part.length > 1 && !part.startsWith('0')) {
      return <span key={i} className="font-bold underline decoration-[#EAE0D5]/40 underline-offset-4 decoration-1">{part}</span>
    }
    return part;
  });
}

// ------------------------------------------------------------------
// COMPONENTS
// ------------------------------------------------------------------

// 0. External Nav (The Dots) - Keeping this outside
interface ScenarioNavProps {
  activeScenarioId: string | null | undefined
  setScenarioId: (id: string) => void
}
const ScenarioNav = ({ activeScenarioId, setScenarioId }: ScenarioNavProps) => (
  <div className="hidden xl:flex flex-col gap-6 pr-8 py-12 justify-center min-w-[200px]">
    {CATEGORIES.map(cat => (
      <div key={cat.id} className="relative pl-4">
        <div className="text-[10px] uppercase tracking-widest text-brown-900/40 mb-3 font-mono">{cat.label}</div>
        <div className="space-y-3 border-l border-brown-900/10 pl-4">
          {SCENARIOS.filter(s => s.category === cat.id).map(s => {
            const isActive = activeScenarioId === s.id
            return (
              <button
                key={s.id}
                onClick={() => setScenarioId(s.id)}
                className="flex items-center gap-3 group w-full text-left"
              >
                <div className={`w-1.5 h-1.5 rounded-full transition-all duration-300 ${
                  isActive 
                    ? 'bg-brown-900 scale-125 shadow-sm ring-2 ring-brown-900/20' 
                    : 'bg-brown-900/20 group-hover:bg-brown-900/40'
                }`}></div>
                <span className={`text-xs font-sans transition-all duration-300 ${
                  isActive 
                    ? 'text-brown-900 font-medium translate-x-0 opacity-100' 
                    : 'text-brown-900/40 -translate-x-1 opacity-60 group-hover:translate-x-0 group-hover:opacity-100'
                }`}>
                  {s.label}
                </span>
              </button>
            )
          })}
        </div>
      </div>
    ))}
  </div>
)

// 1. Left Rail: Agents + System Logs + Status
const LeftRail = ({ activeAgent, logs }: { activeAgent: string | null, logs: ThinkingStep[] }) => {
  const scrollRef = useRef<HTMLDivElement>(null)
  
  // Auto-scroll logs
  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight
    }
  }, [logs])

  return (
    <div className="w-20 lg:w-64 bg-[#13100e] border-r border-[#3a322e] flex flex-col py-6 relative z-20 shrink-0 hidden lg:flex">
      
      {/* Agents List */}
      <div className="px-6 mb-8">
        <div className="opacity-40 text-[9px] font-mono tracking-widest uppercase mb-6">Active Protocol</div>
        <div className="flex flex-col gap-4">
          {AGENTS.map(agent => {
            const isActive = activeAgent === agent.id
            return (
              <div key={agent.id} className={`flex items-center gap-4 transition-all duration-300 ${isActive ? 'opacity-100 translate-x-1' : 'opacity-30'}`}>
                {/* Status Dot */}
                <div className={`w-1.5 h-1.5 rounded-full ${agent.color} ${isActive ? `animate-pulse shadow-[0_0_10px] ${agent.shadow} scale-125` : ''}`}></div>
                
                <div>
                  <div className="text-[11px] font-medium text-[#EAE0D5] tracking-wide">{agent.label}</div>
                  <div className="text-[9px] font-mono text-[#a89f91]">{agent.desc}</div>
                </div>
              </div>
            )
          })}
        </div>
      </div>

      {/* Real-time System Logs (Fills the empty space) */}
      <div className="flex-1 overflow-hidden flex flex-col border-t border-[#3a322e]/50 bg-[#0f0d0c]">
        <div className="px-6 py-3 text-[9px] font-mono uppercase tracking-widest text-[#8C6B50]/40 bg-[#13100e] sticky top-0 flex justify-between items-center">
          <span>System Logs</span>
          {activeAgent && (
            <div className={`w-1.5 h-1.5 rounded-full animate-pulse ${AGENTS.find(a => a.id === activeAgent)?.color}`}></div>
          )}
        </div>
        <div ref={scrollRef} className="flex-1 overflow-y-auto p-6 custom-scrollbar font-mono text-[10px] leading-relaxed text-[#a89f91]/70">
          {logs.length === 0 && (
            <div className="opacity-30 italic">System Idle. Waiting for input...</div>
          )}
          <div className="flex flex-col gap-6">
            {logs.map((log, i) => (
              <div key={i} className="flex flex-col gap-2 animate-fade-in-up">
                <span className={`font-bold tracking-widest ${AGENTS.find(a => a.id === log.agent)?.color.replace('bg-', 'text-') || 'text-[#8C6B50]'}`}>
                  [{log.agent.toUpperCase()}]
                </span>
                <span className="opacity-90 text-[#EAE0D5] leading-relaxed">
                  {log.action}
                </span>
              </div>
            ))}
          </div>
          {logs.length > 0 && activeAgent && (
             <div className="mt-8 flex flex-col gap-2 animate-pulse opacity-50">
               <span className={`font-bold tracking-widest ${AGENTS.find(a => a.id === activeAgent)?.color.replace('bg-', 'text-') || 'text-[#8C6B50]'}`}>
                  [{activeAgent.toUpperCase()}]
               </span>
               <span className={`w-2 h-3 ${AGENTS.find(a => a.id === activeAgent)?.color}`}></span>
             </div>
          )}
        </div>
      </div>

      {/* System Status */}
      <div className="mt-auto px-6 pt-4 border-t border-[#3a322e]/50 opacity-30 text-[9px] font-mono space-y-1">
        <div className="flex justify-between"><span>CPU LOAD</span> <span>14%</span></div>
        <div className="flex justify-between"><span>MEMORY</span> <span>4.2GB</span></div>
        <div className="flex justify-between"><span>LATENCY</span> <span>12ms</span></div>
      </div>
    </div>
  )
}

// 2. Right Rail: Live Ledger (Fact Truth)
const LiveLedger = () => (
  <div className="w-80 bg-[#1c1917] border-l border-[#3a322e] flex-col hidden xl:flex relative z-20 shrink-0">
    <div className="px-6 py-4 border-b border-[#3a322e] bg-[#13100e]">
      <div className="text-[10px] font-mono uppercase tracking-widest text-[#8C6B50]">Live Ledger State</div>
    </div>
    <div className="p-6 space-y-8">
      {/* Net Worth */}
      <div>
        <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-1">Net Worth</div>
        <div className="text-2xl font-serif text-[#EAE0D5]">HK$ 2,450,320</div>
        <div className="text-xs font-mono text-[#28C840] mt-1">▲ 1.2% (Last 24h)</div>
      </div>

      {/* Runway */}
      <div>
        <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-1">Survival Runway</div>
        <div className="flex items-end gap-2">
          <div className="text-2xl font-serif text-[#EAE0D5]">14.2</div>
          <div className="text-xs text-[#8C6B50]/60 mb-1">Months</div>
        </div>
        <div className="w-full h-1 bg-[#3a322e] mt-3 rounded-full overflow-hidden">
          <div className="h-full bg-[#28C840] w-[60%]"></div>
        </div>
      </div>

      {/* Budget */}
      <div>
        <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-1">Nov Budget Left</div>
        <div className="text-xl font-serif text-[#EAE0D5]">HK$ 12,400</div>
        <div className="text-xs text-[#8C6B50]/60 mt-1">Day 24 / 30</div>
      </div>

      {/* Market Snippet */}
      <div className="pt-8 border-t border-[#3a322e]">
        <div className="text-[10px] text-[#8C6B50]/60 uppercase tracking-widest mb-3">Macro Signals</div>
        <div className="space-y-2">
          <div className="flex justify-between text-xs text-[#a89f91]">
            <span>USD/HKD</span>
            <span className="font-mono">7.82</span>
          </div>
          <div className="flex justify-between text-xs text-[#a89f91]">
            <span>S&P 500</span>
            <span className="font-mono text-[#28C840]">+0.4%</span>
          </div>
          <div className="flex justify-between text-xs text-[#a89f91]">
            <span>BTC</span>
            <span className="font-mono text-[#28C840]">+2.1%</span>
          </div>
        </div>
      </div>
    </div>
  </div>
)

// 3. Main Area: Dashboard or Reasoning (Now Cleaner)
interface MainAreaProps {
  scenario: DemoScenario | null
  step: number
  setScenario: (scenario: DemoScenario | null) => void
  currentThinkingText: string
}
const MainArea = ({ scenario, step, setScenario, currentThinkingText }: MainAreaProps) => {
  return (
    <div className="flex-1 flex flex-col relative bg-[#1a1614] min-h-0">
      
      {/* Header / Breadcrumb */}
      <div className="px-8 py-2 border-b border-[#3a322e] flex justify-between items-center bg-[#1a1614]/50 backdrop-blur z-10 shrink-0 h-12">
        {scenario ? (
          <button onClick={() => setScenario(null)} className="text-[#8C6B50] hover:text-[#EAE0D5] text-[10px] uppercase tracking-widest flex items-center gap-2 transition-colors">
            <span>←</span> Dashboard
          </button>
        ) : (
          <div className="text-[#8C6B50]/40 text-[10px] uppercase tracking-widest">Dashboard</div>
        )}
        <div className="text-[#8C6B50]/40 text-[10px] font-mono">
          {scenario ? `SESSION: ${scenario.id.toUpperCase()}` : 'SYSTEM IDLE'}
        </div>
      </div>

      {/* Scrollable Content Area */}
      <div className="flex-1 overflow-y-auto custom-scrollbar scroll-smooth pb-24">
        {!scenario ? (
          // Dashboard View
          <div className="p-8 lg:p-12 flex flex-col justify-center h-full">
            <div className="animate-fade-in-up">
              <div className="w-12 h-12 bg-[#8C6B50] rounded-full flex items-center justify-center text-[#1a1614] font-serif italic text-2xl mb-6">V</div>
              <h2 className="text-2xl lg:text-3xl font-serif text-[#EAE0D5] mb-2">Good Morning, Henry.</h2>
              <p className="text-[#a89f91] font-light text-sm">Your ledger is synced. Markets are open.</p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 animate-fade-in-up delay-100 mt-12">
              {SCENARIOS.slice(0, 4).map(s => (
                <button
                  key={s.id}
                  onClick={() => setScenario(s)}
                  className="group text-left p-5 rounded-sm border border-[#3a322e] hover:bg-[#2a2420] hover:border-[#8C6B50]/30 transition-all duration-300 bg-[#1e1a18]"
                >
                  <div className="text-[9px] uppercase tracking-widest text-[#8C6B50]/60 mb-2 font-mono">{s.label}</div>
                  <div className="text-[#a89f91] font-serif text-sm lg:text-base group-hover:text-[#EAE0D5] transition-colors leading-tight">"{s.question}"</div>
                </button>
              ))}
            </div>
          </div>
        ) : (
          // Reasoning View (Focused on Conversation)
          <div className="p-8 lg:p-12 space-y-12">
            <div className="animate-fade-in-up flex justify-end">
              <div className="bg-[#2a2420] text-[#eaddcf] px-6 py-4 rounded-2xl rounded-tr-sm max-w-[80%] text-base lg:text-lg font-light leading-relaxed shadow-lg border border-[#3a322e]">
                 {scenario.question}
              </div>
            </div>

            {/* Thinking Indicator (Enhanced with streaming text) */}
            {step > 0 && step <= scenario.thinking.length && (
              <div className="flex flex-col gap-2 animate-pulse text-[#8C6B50]/80 text-xs font-mono pl-4 border-l border-[#8C6B50]/20 py-2">
                 <div className="flex items-center gap-2">
                   <div className="w-1.5 h-1.5 bg-[#8C6B50] rounded-full animate-ping"></div>
                   <span className="opacity-60 uppercase tracking-widest text-[10px]">Deep Reasoning</span>
                 </div>
                 {/* Display streamed thought if available, otherwise generic loading */}
                 <div className="text-[#EAE0D5] opacity-90 h-4 overflow-hidden">
                   {currentThinkingText ? (
                     <span className="animate-pulse">{currentThinkingText}</span>
                   ) : (
                     "Processing..."
                   )}
                   <span className="animate-blink">_</span>
                 </div>
              </div>
            )}

            {step > scenario.thinking.length && (
              <div className="flex gap-6 animate-fade-in-up">
                 <div className="w-10 h-10 rounded-full bg-[#8C6B50] flex items-center justify-center text-[#1a1614] font-serif italic text-xl shrink-0 shadow-glow">V</div>
                 
                 {/* NEW: Render Contract Output if available (v3.0) */}
                 {scenario.contractOutput ? (
                   <div className="flex-1">
                     <ContractRenderer 
                       responseType={scenario.contractOutput.response_type}
                       data={scenario.contractOutput}
                     />
                   </div>
                 ) : (
                   /* Legacy Answer Format */
                   <div className="flex-1 bg-[#221e1c] rounded-sm border border-[#3a322e] overflow-hidden shadow-2xl">
                      <div className="px-6 py-4 border-b border-[#3a322e] flex justify-between items-center bg-[#2a2420]">
                        <div className="flex items-center gap-3">
                          <div className={`w-2 h-2 rounded-full ${
                            scenario.answer.verdict.includes('Warning') ? 'bg-red-500 shadow-[0_0_8px_rgba(239,68,68,0.5)]' : 
                            scenario.answer.verdict.includes('Caution') ? 'bg-yellow-500' : 
                            'bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.5)]'
                          }`}></div>
                          <span className="font-bold text-[#EAE0D5] tracking-wide uppercase text-xs">{scenario.answer.verdict}</span>
                        </div>
                        <div className="text-[#8C6B50] text-[10px] font-mono">CONFIDENCE 99.2%</div>
                      </div>
                      <div className="p-6 lg:p-8 space-y-6">
                        <div className="font-serif text-lg lg:text-xl text-[#EAE0D5] leading-relaxed italic border-l-2 border-[#8C6B50] pl-4">
                          "{formatTextWithHighlights(scenario.answer.summary)}"
                        </div>
                        <div className="grid gap-4 text-[#a89f91] font-light leading-relaxed text-xs lg:text-sm">
                          {scenario.answer.details.map((detail: string, i: number) => (
                            <div key={i} className="flex gap-4 items-start">
                              <span className="font-mono text-[#8C6B50] text-xs pt-1">0{i+1}</span>
                              <span>{formatTextWithHighlights(detail)}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                      
                      {/* Citations */}
                      <div className="px-6 pt-4 pb-2 border-t border-[#3a322e]/50 bg-[#1e1a18]">
                        <div className="text-[9px] text-[#8C6B50]/40 uppercase tracking-widest flex flex-wrap gap-4 font-mono">
                           <span>SOURCES:</span>
                           {scenario.answer.sources?.map((s: string, i: number) => (
                              <span key={i} className="text-[#8C6B50]/60">{s}</span>
                           ))}
                        </div>
                      </div>

                      {/* Actions */}
                      <div className="bg-[#13100e] px-6 py-4 flex gap-4">
                        {scenario.answer.actions?.map((action: string, i: number) => (
                           <button key={i} className="px-4 py-2 border border-[#3a322e] rounded-sm text-[9px] uppercase tracking-widest text-[#8C6B50] hover:bg-[#EAE0D5] hover:text-[#1a1614] hover:border-[#EAE0D5] transition-all duration-300">
                              {action}
                           </button>
                        ))}
                      </div>
                   </div>
                 )}
              </div>
            )}
          </div>
        )}
      </div>

      {/* FIXED INPUT BAR */}
      <div className="absolute bottom-0 left-0 right-0 p-6 bg-gradient-to-t from-[#1a1614] via-[#1a1614] to-transparent z-20">
        <div className="relative flex items-center max-w-3xl mx-auto">
          <div className="absolute left-4 top-1/2 -translate-y-1/2 text-[#8C6B50]">
            <Icon size={16}>{Icons.Terminal}</Icon>
          </div>
          <input 
            type="text" 
            readOnly
            placeholder={scenario ? "Ask a follow-up question..." : "Ask Vestry about your wealth..."}
            className="w-full bg-[#13100e] border border-[#3a322e] rounded-lg py-4 pl-12 pr-12 text-[#EAE0D5] placeholder-[#8C6B50]/30 focus:outline-none focus:border-[#8C6B50]/50 transition-colors font-mono text-xs shadow-lg"
          />
          <div className="absolute right-4 top-1/2 -translate-y-1/2">
             <button className="p-1.5 bg-[#8C6B50] rounded-md text-[#13100e] hover:bg-[#EAE0D5] transition-colors">
               <Icon size={14}>{Icons.ArrowRight}</Icon>
             </button>
          </div>
        </div>
      </div>
    </div>
  )
}

// --- MAIN COMPONENT ---

export function AgentChatDemo() {
  const [activeScenario, setActiveScenario] = useState<DemoScenario | null>(null) // Default to Dashboard
  const [step, setStep] = useState(0)
  // Add a new state to track reasoning text
  const [reasoningText, setReasoningText] = useState<string>("")
  
  // Determine active agent for the rail highlight
  let activeAgent = null
  if (activeScenario && step > 0 && step <= activeScenario.thinking.length) {
    activeAgent = activeScenario.thinking[step - 1].agent
  }

  const logs = activeScenario ? activeScenario.thinking.slice(0, step) : []

  // Auto-play logic reset on scenario change
  useEffect(() => {
    if (!activeScenario) {
      setStep(0)
      setReasoningText("")
      return
    }
    
    setStep(0)
    setReasoningText("")
    
    // 1. Step Progress Interval
    const stepTimer = setInterval(() => {
      setStep(prev => {
        if (prev < activeScenario.thinking.length + 2) {
          return prev + 1
        }
        return prev 
      })
    }, 1200) // Slower rhythm to allow reading

    return () => {
      clearInterval(stepTimer)
    }
  }, [activeScenario])

  // 2. Separate Effect for Reasoning Text Streaming
  useEffect(() => {
    if (!activeScenario || step === 0 || step > activeScenario.thinking.length) return;

    const currentThought = activeScenario.thinking[step - 1];
    if (!currentThought || !currentThought.agent || !currentThought.action) return;

    // Simulate streaming text for the current step
    const agentName = (currentThought.agent || 'SYSTEM').toUpperCase();
    const fullText = `[${agentName}] ${currentThought.action}`;
    
    // Reset and start typing from scratch
    setReasoningText("");
    let charIndex = 0;

    const typeWriter = setInterval(() => {
      if (charIndex < fullText.length) {
        setReasoningText(fullText.substring(0, charIndex + 1));
        charIndex++;
      } else {
        clearInterval(typeWriter);
      }
    }, 15); // Typing speed

    return () => clearInterval(typeWriter);
  }, [step, activeScenario]);

  // Handle scenario change from External Nav
  const handleScenarioChange = (id: string) => {
    const s = SCENARIOS.find(x => x.id === id)
    if(s) setActiveScenario(s)
  }

  return (
    <div className="w-full max-w-[1600px] mx-auto flex justify-center items-start gap-6">
      
      {/* 0. External Nav (Left of the box) */}
      <ScenarioNav 
        activeScenarioId={activeScenario?.id} 
        setScenarioId={handleScenarioChange} 
      />

      {/* The Black Box (Taller and Larger) */}
      <div className="flex-1 max-w-[1400px] h-[800px] flex rounded-sm shadow-2xl overflow-hidden border border-[#3a322e] bg-[#1a1614] relative">
        
        {/* 1. Left Rail: Context & Agents & Logs */}
        <LeftRail activeAgent={activeAgent} logs={logs} />

        {/* 2. Center Stream: Conversation */}
        <MainArea 
          scenario={activeScenario} 
          step={step} 
          setScenario={setActiveScenario} 
          // Pass current streaming text to MainArea if you want to display it there too
          currentThinkingText={reasoningText}
        />

        {/* 3. Right Rail: Live Ledger */}
        <LiveLedger />

      </div>
    </div>
  )
}
