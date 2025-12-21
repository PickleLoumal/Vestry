import { ShieldCheck } from 'lucide-react';
import { THEME } from './constants';

/**
 * QuantMetrics shape from QuantReport (SSOT)
 * All data must come from Quant module - no calculations in frontend
 */
interface QuantMetricsData {
  net_worth?: {
    total_assets: number;
    total_liabilities: number;
    net_worth: number;
    assets_breakdown: Array<{
      name: string;
      value: number;
      allocation: number;
    }>;
  } | null;
  burn_rate?: {
    mean: number;
    median: number;
    std: number;
    volatility: string;
  } | null;
  survival_runway?: {
    months: number | string;
    status: string;  // "Safe" | "Warning" | "Critical"
  } | null;
  avg_monthly_income?: number | null;
  avg_monthly_expense?: number | null;
  avg_monthly_net_flow?: number | null;
  savings_rate?: number | null;  // Calculated in Quant: (avg_net_flow / avg_income) * 100
}

interface WealthSidebarProps {
  quantMetrics: QuantMetricsData | null;
}

export const WealthSidebar = ({ quantMetrics }: WealthSidebarProps) => {
  // Format large numbers (e.g., 5350000 -> "5.35M")
  const formatLargeNumber = (value: number | null | undefined): string => {
    if (value === null || value === undefined) return '— —';
    const absValue = Math.abs(value);
    if (absValue >= 1_000_000) {
      return `HK$ ${(value / 1_000_000).toFixed(2)}M`;
    }
    return `HK$ ${value.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
  };
  
  // Extract values from SSOT (QuantMetrics)
  const netWorth = quantMetrics?.net_worth;
  const burnRate = quantMetrics?.burn_rate;
  const runway = quantMetrics?.survival_runway;
  
  const totalAssets = netWorth?.total_assets ?? null;
  const totalLiabilities = netWorth?.total_liabilities ?? null;
  const netWorthValue = netWorth?.net_worth ?? null;
  const monthlyBurn = burnRate?.mean ?? null;
  const savingsRate = quantMetrics?.savings_rate ?? null;
  const runwayMonths = runway?.months ?? null;
  const riskStatus = runway?.status ?? null;
  
  // Calculate assets ratio for visualization bar (display only, not business logic)
  const assetsRatio = totalAssets !== null && totalLiabilities !== null && (totalAssets + totalLiabilities) > 0
    ? Math.min(100, Math.max(0, (totalAssets / (totalAssets + totalLiabilities)) * 100))
    : 50;
  
  // Group assets by category for allocation display
  // Uses assets_breakdown from SSOT - just groups for display
  const assetsBreakdown = netWorth?.assets_breakdown ?? [];
  const totalAssetsForAlloc = assetsBreakdown.reduce((sum, item) => sum + item.value, 0);
  
  // Simple categorization based on account names (display grouping only)
  const categorizeAsset = (name: string): 'cash' | 'invest' | 'fixed' => {
    const lower = name.toLowerCase();
    if (lower.includes('saving') || lower.includes('checking') || lower.includes('cash') || lower.includes('bank')) {
      return 'cash';
    }
    if (lower.includes('stock') || lower.includes('invest') || lower.includes('broker') || lower.includes('etf') || lower.includes('fund')) {
      return 'invest';
    }
    return 'fixed'; // Property, fixed deposits, etc.
  };
  
  const allocationByCategory = assetsBreakdown.reduce((acc, item) => {
    const category = categorizeAsset(item.name);
    acc[category] = (acc[category] || 0) + item.value;
    return acc;
  }, {} as Record<string, number>);
  
  const cashPct = totalAssetsForAlloc > 0 ? (allocationByCategory.cash || 0) / totalAssetsForAlloc * 100 : 0;
  const investPct = totalAssetsForAlloc > 0 ? (allocationByCategory.invest || 0) / totalAssetsForAlloc * 100 : 0;
  const fixedPct = totalAssetsForAlloc > 0 ? (allocationByCategory.fixed || 0) / totalAssetsForAlloc * 100 : 0;

  // Format runway display
  const formatRunway = (months: number | string | null): string => {
    if (months === null) return '— —';
    if (months === 'Infinity' || months === Infinity || (typeof months === 'number' && months >= 999)) {
      return '∞';
    }
    return typeof months === 'number' ? months.toFixed(1) : String(months);
  };
  
  // Map status to risk display
  const getRiskDisplay = (status: string | null): { text: string; color: string } => {
    switch (status) {
      case 'Safe': return { text: 'Low Risk', color: 'text-emerald-600' };
      case 'Warning': return { text: 'Medium Risk', color: 'text-amber-600' };
      case 'Critical': return { text: 'High Risk', color: 'text-red-600' };
      default: return { text: '— —', color: 'text-[#28374A]/40' };
    }
  };
  
  const riskDisplay = getRiskDisplay(riskStatus);

  return (
    <div className={`w-[320px] border-l ${THEME.line} bg-white flex flex-col overflow-y-auto custom-scrollbar z-10`}>
      
      {/* A. Profile Header - Minimalist & Elite */}
      <div className="p-8 border-b border-[#F0EBE0]">
        <div className="flex items-center gap-4">
          <div className="relative">
            <div className="w-12 h-12 bg-[#28374A] rounded-full flex items-center justify-center text-white font-serif text-xl">H</div>
            <div className="absolute -bottom-1 -right-1 w-4 h-4 bg-white rounded-full flex items-center justify-center shadow-sm border border-[#D3C7AD]/30">
              <ShieldCheck size={10} className="text-emerald-600" />
            </div>
          </div>
          <div className="flex flex-col">
            <div className="flex items-center gap-2">
              <span className="text-lg font-serif font-medium text-[#28374A]">Henry</span>
              <span className="text-[8px] font-mono bg-[#F0EBE0] px-1.5 py-0.5 rounded text-[#28374A]/60 tracking-tighter uppercase">Tier 1</span>
            </div>
            <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.15em] uppercase">Principal Counsel</span>
          </div>
        </div>
      </div>

      {/* B. Financial Pulse - Data from SSOT (QuantReport) */}
      <div className="p-8 space-y-12">
        
        {/* Group 1: Capital Structure (Assets & Liabilities) */}
        <div className="space-y-6">
          <div className="flex flex-col gap-1">
            <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.2em] uppercase">Net Worth</span>
            <div className={`text-3xl font-serif tracking-tighter tabular-nums leading-tight ${netWorthValue !== null && netWorthValue < 0 ? 'text-red-600' : 'text-[#28374A]'}`}>
              {netWorthValue !== null ? formatLargeNumber(netWorthValue) : '— —'}
            </div>
          </div>

          {/* VISUALIZATION: Assets vs Debt Ratio */}
          <div className="space-y-3">
            <div className="w-full h-2 flex rounded-full overflow-hidden bg-[#F0EBE0]">
              <div className="h-full bg-[#28374A]" style={{ width: `${assetsRatio}%` }}></div>
              <div className="h-full bg-red-500/20 border-l border-white/50" style={{ width: `${100 - assetsRatio}%` }}></div>
            </div>
            <div className="flex justify-between items-start">
              <div className="flex flex-col">
                <div className="flex items-center gap-1.5 mb-1 h-3">
                  <div className="w-1.5 h-1.5 rounded-full bg-[#28374A] shrink-0"></div>
                  <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase leading-none">Total Assets</span>
                </div>
                <span className="text-base font-serif text-[#28374A] tabular-nums">
                  {formatLargeNumber(totalAssets)}
                </span>
              </div>
              <div className="flex flex-col items-end text-right">
                <div className="flex items-center gap-1.5 mb-1 h-3">
                  <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase leading-none">Liabilities</span>
                  <div className="w-1.5 h-1.5 rounded-full bg-red-500/20 shrink-0"></div>
                </div>
                <span className="text-base font-serif text-[#28374A]/40 tabular-nums">
                  {formatLargeNumber(totalLiabilities)}
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Group 2: Cash Flow Efficiency (Velocity) */}
        <div className="pt-8 border-t border-[#F0EBE0] space-y-6">
          <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.2em] uppercase block">Cash Flow Velocity</span>
          <div className="grid grid-cols-2 gap-8 relative">
            {/* Vertical separator */}
            <div className="absolute left-1/2 top-0 bottom-0 w-px bg-[#F0EBE0]"></div>
            
            <div className="space-y-1">
              <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase">Monthly Burn</span>
              <div className="text-lg font-serif text-[#28374A] tabular-nums">
                {monthlyBurn !== null ? `HK$ ${monthlyBurn.toLocaleString(undefined, { maximumFractionDigits: 0 })}` : '— —'}
              </div>
            </div>
            <div className="space-y-1 pl-4">
              <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase">Savings Rate</span>
              <div className={`text-lg font-serif tabular-nums ${savingsRate !== null && savingsRate < 0 ? 'text-red-600' : 'text-[#28374A]'}`}>
                {savingsRate !== null ? `${savingsRate.toFixed(1)}%` : '— —'}
              </div>
            </div>
          </div>
        </div>

        {/* Group 3: Financial Resilience (Sustainability) */}
        <div className="pt-8 border-t border-[#F0EBE0] space-y-6">
          <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.2em] uppercase block">Resilience Index</span>
          <div className="grid grid-cols-2 gap-8 relative">
            <div className="absolute left-1/2 top-0 bottom-0 w-px bg-[#F0EBE0]"></div>
            
            <div className="space-y-1">
              <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase">Runway</span>
              <div className="text-lg font-serif text-[#28374A] tabular-nums">
                {formatRunway(runwayMonths)}<span className="text-xs text-[#28374A]/40 ml-1">mo</span>
              </div>
            </div>
            <div className="space-y-1 pl-4">
              <span className="text-[8px] font-mono text-[#28374A]/30 tracking-widest uppercase">Risk Score</span>
              <div className={`text-lg font-serif tabular-nums ${riskDisplay.color}`}>
                {riskDisplay.text}
              </div>
            </div>
          </div>
        </div>

        {/* Allocation Visualization - Unitary Bar Style */}
        <div className="pt-8 border-t border-[#F0EBE0] space-y-6">
          <span className="text-[9px] font-mono text-[#28374A]/30 tracking-[0.2em] uppercase block">Asset Allocation</span>
          <div className="space-y-4">
            <div className="w-full h-1.5 flex rounded-full overflow-hidden bg-[#F0EBE0]">
              <div className="h-full bg-[#28374A]" style={{ width: `${cashPct}%` }}></div>
              <div className="h-full bg-[#D3C7AD]" style={{ width: `${investPct}%` }}></div>
              <div className="h-full bg-[#D3C7AD]/50" style={{ width: `${fixedPct}%` }}></div>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div className="flex flex-col">
                <span className="text-[8px] font-mono text-[#28374A] font-bold">{cashPct.toFixed(0)}%</span>
                <span className="text-[7px] font-mono text-[#28374A]/30 uppercase">Cash</span>
              </div>
              <div className="flex flex-col">
                <span className="text-[8px] font-mono text-[#28374A] font-bold">{investPct.toFixed(0)}%</span>
                <span className="text-[7px] font-mono text-[#28374A]/30 uppercase">Invest</span>
              </div>
              <div className="flex flex-col">
                <span className="text-[8px] font-mono text-[#28374A] font-bold">{fixedPct.toFixed(0)}%</span>
                <span className="text-[7px] font-mono text-[#28374A]/30 uppercase">Fixed</span>
              </div>
            </div>
          </div>
        </div>

        {/* Legal & Security Note */}
        <div className="pt-8 border-t border-[#F0EBE0]">
          <div className="flex items-center gap-2 mb-2 opacity-30">
            <ShieldCheck size={12} className="text-[#28374A]" />
            <span className="text-[8px] font-mono font-bold uppercase tracking-[0.2em]">Guardian V2.1</span>
          </div>
          <p className="text-[9px] leading-relaxed text-[#D3C7AD] font-sans italic">
            All metrics sourced from Quant SSOT. Deterministic local analysis engaged.
          </p>
        </div>

      </div>
    </div>
  );
};
