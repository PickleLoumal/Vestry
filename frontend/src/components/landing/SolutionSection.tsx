import { useState } from 'react'
import { Icon, Icons } from '../common'

const agents = [
  { id: 'scout', label: 'The Scout', role: 'intelligence', icon: Icons.Terminal },
  { id: 'guardian', label: 'The Guardian', role: 'verification', icon: Icons.Lock },
  { id: 'quant', label: 'The Quant', role: 'computation', icon: Icons.Chart },
  { id: 'strategist', label: 'The Strategist', role: 'synthesis', icon: Icons.Brain },
]

export function SolutionSection() {
  const [activeTab, setActiveTab] = useState('scout')

  return (
    <section id="solution" className="py-32 px-6 border-t border-zinc-900/5 bg-zinc-50/30">
      <div className="max-w-[1600px] mx-auto grid lg:grid-cols-12 gap-24">
        {/* Left: Navigation */}
        <div className="lg:col-span-4 sticky top-32 h-fit pl-6">
          <span className="inline-flex items-center gap-2 text-[11px] text-zinc-900/40 tracking-tight">
            <span className="w-1 h-1 rounded-full bg-zinc-600" />
            the solution
          </span>
          <h2 className="text-5xl md:text-6xl font-sans mt-8 mb-8 text-zinc-900 tracking-tighter">
            The LLM Family
          </h2>
          <p className="text-zinc-900/50 leading-relaxed mb-16 font-sans text-xl font-light">
            A team of specialized autonomous agents. They don't just chat — they work.
          </p>

          <div className="flex flex-col gap-2">
            {agents.map((item) => (
              <button
                key={item.id}
                onClick={() => setActiveTab(item.id)}
                className={`group w-full text-left p-4 rounded transition-all duration-300 flex items-center gap-4 border ${
                  activeTab === item.id
                    ? 'bg-white border-zinc-900/10 shadow-sm translate-x-2'
                    : 'border-transparent hover:bg-white/40'
                }`}
              >
                <div
                  className={`p-3 rounded-sm transition-colors ${
                    activeTab === item.id
                      ? 'bg-zinc-900 text-zinc-50'
                      : 'bg-zinc-900/5 text-zinc-900/40 group-hover:text-zinc-900/60'
                  }`}
                >
                  <Icon size={20}>{item.icon}</Icon>
                </div>
                <div>
                  <div
                    className={`text-xl font-sans mb-1 ${
                      activeTab === item.id ? 'text-zinc-900' : 'text-zinc-900/50'
                    }`}
                  >
                    {item.label}
                  </div>
                  <div className="text-[11px] tracking-tight text-zinc-900/40">{item.role}</div>
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* Right: Dynamic Panel */}
        <div className="lg:col-span-8 bg-zinc-50 border border-white/50 rounded-sm shadow-2xl shadow-zinc-900/5 min-h-[600px] relative overflow-hidden flex flex-col">
          <div className="absolute inset-0 bg-noise opacity-20" />
          <div className="border-b border-zinc-900/5 p-4 flex justify-between items-center bg-white/30 backdrop-blur-sm">
            <div className="flex gap-2">
              <div className="w-3 h-3 rounded-full bg-zinc-900/10" />
              <div className="w-3 h-3 rounded-full bg-zinc-900/10" />
            </div>
            <div className="text-[11px] text-zinc-900/25 tracking-tight">agent workspace</div>
          </div>

          <div className="flex-1 p-12 flex flex-col justify-center items-center transition-all duration-500">
            {activeTab === 'scout' && (
              <div className="w-full max-w-lg animate-fade-in-up">
                <div className="font-mono text-xs text-zinc-700 bg-white border border-zinc-900/10 p-6 rounded shadow-sm space-y-4">
                  <div className="border-b border-zinc-900/5 pb-2 mb-4 text-zinc-900/40 tracking-tight text-[11px]">
                    terminal output
                  </div>
                  <div>
                    <span className="text-zinc-400">$</span> scout --source=SEC_EDGAR --ticker=NVDA
                  </div>
                  <div className="text-zinc-600">
                    &gt; Initiating connection to EDGAR database...
                  </div>
                  <div>&gt; Retrieving 10-Q filed 2024-11-20... [SUCCESS]</div>
                  <div>&gt; Extracting textual data...</div>
                  <div>&gt; Filtering for "supply chain constraints"...</div>
                  <div className="p-3 bg-zinc-900/5 border-l-2 border-zinc-900 mt-4 text-zinc-900/70">
                    "found 12 references to supply chain risks in forward-looking statements."
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'guardian' && (
              <div className="w-full max-w-lg animate-fade-in-up">
                <div className="bg-white border border-zinc-900/10 p-8 rounded shadow-sm text-center">
                  <div className="w-12 h-12 bg-zinc-900/5 rounded-full flex items-center justify-center mx-auto mb-6 text-zinc-900">
                    <Icon size={20}>{Icons.Lock}</Icon>
                  </div>
                  <h3 className="text-xl font-sans mb-2 text-zinc-900">
                    Fact verification protocol
                  </h3>
                  <p className="text-sm text-zinc-700/60 mb-8 font-sans">
                    Cross-referencing claims against trusted data sources.
                  </p>

                  <div className="flex items-center justify-between bg-zinc-50 p-4 rounded border border-zinc-900/5 text-left">
                    <div>
                      <div className="text-[11px] tracking-tight text-zinc-900/40 mb-1">claim</div>
                      <div className="text-sm text-zinc-900">"Inflation is down to 2%."</div>
                    </div>
                    <div className="h-8 w-px bg-zinc-900/10" />
                    <div className="text-right">
                      <div className="text-[11px] tracking-tight text-zinc-900/40 mb-1">
                        verdict
                      </div>
                      <div className="text-sm text-red-700 font-mono">false (3.2%)</div>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {activeTab === 'quant' && (
              <div className="w-full max-w-lg animate-fade-in-up">
                <div className="bg-[#2C1810] p-6 rounded shadow-lg text-zinc-50 font-mono text-xs leading-loose">
                  <div className="flex gap-2 mb-4 opacity-30">
                    <div className="w-2 h-2 rounded-full bg-white" />
                    <div className="w-2 h-2 rounded-full bg-white" />
                  </div>
                  <div className="text-green-400/80 mb-2"># Monte Carlo Simulation</div>
                  <div>def run_simulation(portfolio, iterations=10000):</div>
                  <div className="pl-4 text-white/60">risk_factors = load_macro_data()</div>
                  <div className="pl-4 text-white/60">outcomes = []</div>
                  <div className="pl-4 text-white/60">for i in range(iterations):</div>
                  <div className="pl-8 text-white/60">shock = np.random.normal(0, 1)</div>
                  <div className="pl-8 text-white/60">nav = portfolio.stress_test(shock)</div>
                  <div className="pl-8 text-white/60">outcomes.append(nav)</div>
                  <div className="pl-4 text-white/60">return confidence_interval(outcomes)</div>
                  <div className="mt-4 text-green-400 animate-pulse">&gt; Executing sandbox...</div>
                </div>
              </div>
            )}

            {activeTab === 'strategist' && (
              <div className="w-full max-w-lg animate-fade-in-up text-center px-8">
                <div className="font-sans text-2xl leading-relaxed text-zinc-900/30">
                  Given your plan to purchase property <span className="text-zinc-900">in Q3</span>,
                  we should{' '}
                  <span className="text-zinc-900">reduce exposure to high-beta equities</span>{' '}
                  <span className="text-zinc-900">despite the current bull run</span>. The
                  risk-adjusted return does not align with your liquidity needs.
                </div>
                <div className="inline-flex items-center gap-3 px-4 py-2 bg-white rounded-full border border-zinc-900/10 shadow-sm mt-8">
                  <div className="w-8 h-8 bg-zinc-900 rounded-full flex items-center justify-center text-white text-xs">
                    V
                  </div>
                  <div className="text-[11px] tracking-tight text-zinc-900/50">
                    monday morning memo
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </section>
  )
}
