import { useMemo } from 'react';
import { ShieldCheck } from 'lucide-react';
import { FinancialValue } from './utils';
import {
  Chart as ChartJS,
  ArcElement,
  Tooltip,
  Legend,
} from 'chart.js';
import { Doughnut } from 'react-chartjs-2';

// Register Chart.js components
ChartJS.register(
  ArcElement,
  Tooltip,
  Legend
);

/**
 * QuantMetrics shape from QuantReport (SSOT)
 * All data must come from Quant module - no calculations in frontend
 */
interface QuantMetricsData {
  net_worth?: {
    total_assets: number;
    total_liabilities: number;
    net_worth: number;
    mom_change?: number; // Month-over-month change in net worth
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
    status: string;
  } | null;
  avg_monthly_income?: number | null;
  avg_monthly_expense?: number | null;
  avg_monthly_net_flow?: number | null;
  savings_rate?: number | null;
  // Historical data for cumulative chart
  monthly_snapshots?: Array<{
    month: string;
    net_worth: number;
  }> | null;
}

interface WealthSidebarProps {
  quantMetrics: QuantMetricsData | null;
}

export const WealthSidebar = ({ quantMetrics }: WealthSidebarProps) => {
  // Extract values from SSOT (QuantMetrics)
  const netWorth = quantMetrics?.net_worth;
  const burnRate = quantMetrics?.burn_rate;
  const runway = quantMetrics?.survival_runway;
  
  const totalAssets = netWorth?.total_assets ?? null;
  const totalLiabilities = netWorth?.total_liabilities ?? null;
  const netWorthValue = netWorth?.net_worth ?? null;
  const momChange = netWorth?.mom_change ?? null;
  // Use actual monthly burn from runway (net loss) instead of historical mean
  const monthlyBurn = (runway as { monthly_burn?: number })?.monthly_burn ?? burnRate?.mean ?? null;
  const savingsRate = quantMetrics?.savings_rate ?? null;
  const runwayMonths = runway?.months ?? null;
  const riskStatus = runway?.status ?? null;
  
  // Calculate assets ratio for visualization bar
  const assetsRatio = totalAssets !== null && totalLiabilities !== null && (totalAssets + totalLiabilities) > 0
    ? Math.min(100, Math.max(0, (totalAssets / (totalAssets + totalLiabilities)) * 100))
    : 50;
  
  // Group assets by category for allocation display
  const assetsBreakdown = netWorth?.assets_breakdown ?? [];
  const totalAssetsForAlloc = assetsBreakdown.reduce((sum, item) => sum + item.value, 0);
  
  // Simple categorization based on account names
  const categorizeAsset = (name: string): 'cash' | 'invest' | 'fixed' => {
    const lower = name.toLowerCase();
    if (lower.includes('saving') || lower.includes('checking') || lower.includes('cash') || lower.includes('bank')) {
      return 'cash';
    }
    if (lower.includes('stock') || lower.includes('invest') || lower.includes('broker') || lower.includes('etf') || lower.includes('fund')) {
      return 'invest';
    }
    return 'fixed';
  };
  
  const allocationByCategory = assetsBreakdown.reduce((acc, item) => {
    const category = categorizeAsset(item.name);
    acc[category] = (acc[category] || 0) + item.value;
    return acc;
  }, {} as Record<string, number>);
  
  const cashPct = totalAssetsForAlloc > 0 ? (allocationByCategory.cash || 0) / totalAssetsForAlloc * 100 : 0;
  const investPct = totalAssetsForAlloc > 0 ? (allocationByCategory.invest || 0) / totalAssetsForAlloc * 100 : 0;
  const fixedPct = totalAssetsForAlloc > 0 ? (allocationByCategory.fixed || 0) / totalAssetsForAlloc * 100 : 0;

  // Group assets by category for detailed breakdown
  const assetsByCategory = assetsBreakdown.reduce((acc, item) => {
    const category = categorizeAsset(item.name);
    if (!acc[category]) acc[category] = [];
    acc[category].push(item);
    return acc;
  }, {} as Record<string, typeof assetsBreakdown>);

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
      default: return { text: '— —', color: 'text-zinc-400' };
    }
  };
  
  const riskDisplay = getRiskDisplay(riskStatus);

  // Doughnut chart data for Asset Allocation
  const doughnutData = useMemo(() => ({
    labels: ['Cash', 'Investments', 'Fixed Assets'],
    datasets: [{
      data: [
        allocationByCategory.cash || 0,
        allocationByCategory.invest || 0,
        allocationByCategory.fixed || 0
      ],
      backgroundColor: [
        '#18181b', // zinc-900
        '#71717a', // zinc-500
        '#d4d4d8', // zinc-300
      ],
      borderColor: '#ffffff',
      borderWidth: 2,
      cutout: '85%',
      borderRadius: 2,
      spacing: 0,
    }]
  }), [allocationByCategory]);

  const doughnutOptions = useMemo(() => ({
    responsive: true,
    maintainAspectRatio: true,
    plugins: {
      legend: { display: false },
        tooltip: {
        enabled: true,
        backgroundColor: 'rgba(24, 24, 27, 0.95)',
        titleFont: { size: 10, family: 'Inter', weight: 'bold' as const },
        bodyFont: { size: 10, family: 'Inter' },
        padding: 10,
        cornerRadius: 4,
        displayColors: false,
        callbacks: {
          label: (context: any) => {
            const value = context.raw;
            const total = context.dataset.data.reduce((a: number, b: number) => a + b, 0);
            const pct = total > 0 ? ((value / total) * 100).toFixed(1) : 0;
            return `$${value.toLocaleString()} (${pct}%)`;
          }
        }
      }
    },
    animation: { duration: 400 },
  }), []);


  return (
    <div className="w-full h-full bg-white">
      <div className="p-8 space-y-12">
    
        {/* Group 1: Capital Structure */}
        <div className="space-y-6">
          <div className="flex flex-col gap-2">
            <span className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400">Net Worth</span>
            <div className="flex items-baseline justify-between">
              <div className="text-4xl font-light tracking-tighter text-zinc-900">
                <FinancialValue value={netWorthValue} />
              </div>
              {momChange !== null && (
                <div className={`flex items-baseline gap-1.5 font-medium ${
                  momChange >= 0 ? 'text-emerald-600' : ''
                }`}>
                  <span className={`text-sm tabular-nums tracking-tight ${
                    momChange < 0 ? 'text-rose-600' : ''
                  }`}>
                    {momChange >= 0 ? '+' : '-'}{Math.abs(momChange).toFixed(1)}%
                  </span>
                  <span className="text-[9px] text-zinc-400 uppercase tracking-widest">MOM</span>
                </div>
              )}
            </div>
          </div>

          {/* Assets vs Debt Bar */}
          <div className="space-y-3">
            <div className="w-full h-1 flex rounded-full overflow-hidden bg-zinc-100">
              <div 
                className="h-full bg-zinc-900 transition-all duration-1000 ease-out" 
                style={{ width: `${assetsRatio}%` }}
              ></div>
            </div>
            <div className="flex justify-between items-start">
              <div className="flex flex-col gap-1">
                <span className="text-[9px] font-mono uppercase tracking-widest text-zinc-400">Assets</span>
                <span className="text-xs text-zinc-900 tabular-nums font-medium"><FinancialValue value={totalAssets} /></span>
              </div>
              <div className="flex flex-col items-end gap-1">
                <span className="text-[9px] font-mono uppercase tracking-widest text-zinc-400">Liabilities</span>
                <span className="text-xs text-zinc-400 tabular-nums"><FinancialValue value={totalLiabilities} /></span>
              </div>
            </div>
          </div>
        </div>

        {/* Group 2 & 3: Performance Metrics */}
        <div className="pt-8 border-t border-zinc-100 grid grid-cols-2 gap-x-8 gap-y-10">
          <div className="space-y-2">
            <span className="text-[9px] font-mono uppercase tracking-widest text-zinc-400">Monthly Burn</span>
            <div className="text-lg text-zinc-900 tabular-nums font-light tracking-tight">
              <FinancialValue value={monthlyBurn} />
            </div>
          </div>
          <div className="space-y-2">
            <span className="text-[9px] font-mono uppercase tracking-widest text-zinc-400">Savings Rate</span>
            <div className={`text-lg tabular-nums font-light tracking-tight ${savingsRate !== null && savingsRate < 0 ? 'text-rose-600' : 'text-zinc-900'}`}>
              {savingsRate !== null ? `${savingsRate.toFixed(1)}%` : '— —'}
            </div>
          </div>
          <div className="space-y-2">
            <span className="text-[9px] font-mono uppercase tracking-widest text-zinc-400">Runway</span>
            <div className="text-lg text-zinc-900 tabular-nums font-light tracking-tight">
              {formatRunway(runwayMonths)}<span className="text-[10px] text-zinc-400 ml-1 font-mono">MO</span>
            </div>
          </div>
          <div className="space-y-2">
            <span className="text-[9px] font-mono uppercase tracking-widest text-zinc-400">Risk Profile</span>
            <div className={`text-sm tabular-nums font-medium ${riskDisplay.color}`}>
              {riskDisplay.text}
            </div>
          </div>
        </div>

        {/* Asset Allocation with Doughnut Chart */}
        <div className="pt-8 border-t border-zinc-100 space-y-8">
          <span className="text-[10px] font-mono uppercase tracking-[0.2em] text-zinc-400 block">Allocation</span>
          
          <div className="flex items-center gap-8">
            {/* Doughnut Chart */}
            <div className="w-24 h-24 shrink-0">
              <Doughnut data={doughnutData} options={doughnutOptions} />
            </div>
            
            {/* Legend */}
            <div className="flex-1 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="w-1.5 h-1.5 rounded-full bg-zinc-900"></div>
                  <span className="text-[10px] font-medium text-zinc-500 uppercase tracking-wide">Cash</span>
                </div>
                <span className="text-[11px] text-zinc-900 tabular-nums font-medium">{cashPct.toFixed(0)}%</span>
              </div>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="w-1.5 h-1.5 rounded-full bg-zinc-500"></div>
                  <span className="text-[10px] font-medium text-zinc-500 uppercase tracking-wide">Invest</span>
                </div>
                <span className="text-[11px] text-zinc-900 tabular-nums font-medium">{investPct.toFixed(0)}%</span>
              </div>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className="w-1.5 h-1.5 rounded-full bg-zinc-300"></div>
                  <span className="text-[10px] font-medium text-zinc-500 uppercase tracking-wide">Fixed</span>
                </div>
                <span className="text-[11px] text-zinc-900 tabular-nums font-medium">{fixedPct.toFixed(0)}%</span>
              </div>
            </div>
          </div>

          {/* Detailed breakdown by category */}
          {assetsBreakdown.length > 0 && (
            <div className="space-y-6 pt-4 border-t border-zinc-50">
              {/* Cash */}
              {assetsByCategory.cash && assetsByCategory.cash.length > 0 && (
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <div className="w-1 h-1 rounded-full bg-zinc-900"></div>
                    <span className="text-[9px] text-zinc-400 uppercase tracking-[0.15em] font-mono">Cash</span>
                  </div>
                  <div className="space-y-2 pl-3">
                    {assetsByCategory.cash.map((item, idx) => (
                      <div key={idx} className="flex items-center justify-between text-[10px]">
                        <span className="text-zinc-500 truncate max-w-[140px]">{item.name}</span>
                        <span className="text-zinc-900 tabular-nums font-medium">${item.value.toLocaleString()}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Investments */}
              {assetsByCategory.invest && assetsByCategory.invest.length > 0 && (
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <div className="w-1 h-1 rounded-full bg-zinc-500"></div>
                    <span className="text-[9px] text-zinc-400 uppercase tracking-[0.15em] font-mono">Invest</span>
                  </div>
                  <div className="space-y-2 pl-3">
                    {assetsByCategory.invest.map((item, idx) => (
                      <div key={idx} className="flex items-center justify-between text-[10px]">
                        <span className="text-zinc-500 truncate max-w-[140px]">{item.name}</span>
                        <span className="text-zinc-900 tabular-nums font-medium">${item.value.toLocaleString()}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Fixed Assets */}
              {assetsByCategory.fixed && assetsByCategory.fixed.length > 0 && (
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <div className="w-1 h-1 rounded-full bg-zinc-300"></div>
                    <span className="text-[9px] text-zinc-400 uppercase tracking-[0.15em] font-mono">Fixed</span>
                  </div>
                  <div className="space-y-2 pl-3">
                    {assetsByCategory.fixed.map((item, idx) => (
                      <div key={idx} className="flex items-center justify-between text-[10px]">
                        <span className="text-zinc-500 truncate max-w-[140px]">{item.name}</span>
                        <span className="text-zinc-900 tabular-nums font-medium">${item.value.toLocaleString()}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Legal & Security Note */}
        <div className="pt-8 border-t border-zinc-100">
          <div className="flex items-center gap-2 mb-2 opacity-40">
            <ShieldCheck size={12} className="text-zinc-900" />
            <span className="text-[9px] font-mono uppercase tracking-[0.25em] text-zinc-900">Guardian V2.1</span>
          </div>
          <p className="text-[9px] leading-relaxed text-zinc-400">
            All metrics sourced from Quant SSOT. Deterministic local analysis engaged.
          </p>
        </div>
        
      </div>
    </div>
  );
};
