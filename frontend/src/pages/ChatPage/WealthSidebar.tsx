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

const SIDEBAR_WIDTH = 320;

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
      default: return { text: '— —', color: 'text-[#28374A]/40' };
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
        '#28374A',
        '#6B7B8C',
        '#D3C7AD',
      ],
      borderColor: '#ffffff',
      borderWidth: 2,
      cutout: '82%',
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
        backgroundColor: 'rgba(40, 55, 74, 0.95)',
        titleFont: { size: 10, family: 'Inter', weight: 'bold' as const },
        bodyFont: { size: 10, family: 'Inter' },
        padding: 10,
        cornerRadius: 8,
        displayColors: false,
        callbacks: {
          label: (context: any) => {
            const value = context.raw;
            const total = context.dataset.data.reduce((a: number, b: number) => a + b, 0);
            const pct = total > 0 ? ((value / total) * 100).toFixed(1) : 0;
            return `¥${value.toLocaleString()} (${pct}%)`;
          }
        }
      }
    },
    animation: { duration: 400 },
  }), []);


  return (
    <div 
      className="fixed right-6 top-[72px] bottom-6 z-40 bg-white/90 backdrop-blur-md rounded-[32px] shadow-[0_20px_50px_rgba(0,0,0,0.1)] border border-black/[0.03] overflow-hidden transition-all duration-500"
      style={{ width: `${SIDEBAR_WIDTH}px` }}
    >
      <div className="w-full h-full flex flex-col overflow-y-auto custom-scrollbar">
        <div className="p-8 space-y-10">
      
          {/* Group 1: Capital Structure */}
          <div className="space-y-4">
            <div className="flex flex-col gap-1.5">
              <span className="text-[10px] font-bold uppercase tracking-[0.15em] text-[#28374A]/40 py-[13px]">Current Net Worth</span>
              <div className="flex items-baseline justify-between">
                <div className="tracking-tight tabular-nums font-medium leading-none" style={{ fontSize: '32px', color: '#28374A', letterSpacing: '-0.03em' }}>
                  <FinancialValue value={netWorthValue} />
                </div>
                {momChange !== null && (
                  <div className={`flex items-baseline gap-1.5 font-bold ${
                    momChange >= 0 ? 'text-emerald-600' : ''
                  }`}>
                    <span className={`text-[16px] tabular-nums tracking-tighter leading-none ${
                      momChange < 0 ? 'text-[#D11019]' : ''
                    }`}>
                      {momChange >= 0 ? '+' : '-'}{Math.abs(momChange).toFixed(1)}%
                    </span>
                    <span className="text-[8px] text-[#28374A]/25 uppercase tracking-[0.2em] leading-none">MOM</span>
                  </div>
                )}
              </div>
            </div>

            {/* Assets vs Debt Bar */}
            <div className="space-y-3 pt-2">
              <div className="w-full h-1.5 flex rounded-full overflow-hidden bg-[#28374A]/[0.03]">
                <div 
                  className="h-full bg-[#28374A] transition-all duration-1000 ease-out" 
                  style={{ width: `${assetsRatio}%` }}
                ></div>
                <div 
                  className="h-full bg-[#D3C7AD]/40 transition-all duration-1000 ease-out" 
                  style={{ width: `${100 - assetsRatio}%` }}
                ></div>
              </div>
              <div className="flex justify-between items-start">
                <div className="flex flex-col gap-1">
                  <span className="text-[9px] font-bold uppercase tracking-wider text-[#28374A]/30">Assets</span>
                  <span className="text-[13px] text-[#28374A] tabular-nums font-medium"><FinancialValue value={totalAssets} /></span>
                </div>
                <div className="flex flex-col items-end gap-1">
                  <span className="text-[9px] font-bold uppercase tracking-wider text-[#28374A]/30">Liabilities</span>
                  <span className="text-[13px] text-[#28374A]/40 tabular-nums"><FinancialValue value={totalLiabilities} /></span>
                </div>
              </div>
            </div>
          </div>

          {/* Group 2 & 3: Performance Metrics */}
          <div className="pt-8 border-t border-[#F0EBE0]/60 grid grid-cols-2 gap-x-8 gap-y-8">
            <div className="space-y-1.5">
              <span className="text-[9px] font-bold uppercase tracking-wider text-[#28374A]/30">Monthly Burn</span>
              <div className="text-[15px] text-[#28374A] tabular-nums font-medium">
                <FinancialValue value={monthlyBurn} />
              </div>
            </div>
            <div className="space-y-1.5">
              <span className="text-[9px] font-bold uppercase tracking-wider text-[#28374A]/30">Savings Rate</span>
              <div className={`text-[15px] tabular-nums font-medium ${savingsRate !== null && savingsRate < 0 ? 'text-red-600' : 'text-[#28374A]'}`}>
                {savingsRate !== null ? `${savingsRate.toFixed(1)}%` : '— —'}
              </div>
            </div>
            <div className="space-y-1.5">
              <span className="text-[9px] font-bold uppercase tracking-wider text-[#28374A]/30">Runway</span>
              <div className="text-[15px] text-[#28374A] tabular-nums font-medium">
                {formatRunway(runwayMonths)}<span className="text-[10px] text-[#28374A]/30 ml-1 font-bold">MO</span>
              </div>
            </div>
            <div className="space-y-1.5">
              <span className="text-[9px] font-bold uppercase tracking-wider text-[#28374A]/30">Risk Profile</span>
              <div className={`text-[15px] tabular-nums font-semibold ${riskDisplay.color}`}>
                {riskDisplay.text}
              </div>
            </div>
          </div>

          {/* Asset Allocation with Doughnut Chart */}
          <div className="pt-8 border-t border-[#F0EBE0]/60 space-y-6">
            <span className="text-[10px] font-bold uppercase tracking-[0.15em] text-[#28374A]/40 block">Asset Allocation</span>
            
            <div className="flex items-center gap-8">
              {/* Doughnut Chart */}
              <div className="w-24 h-24 shrink-0">
                <Doughnut data={doughnutData} options={doughnutOptions} />
              </div>
              
              {/* Legend */}
              <div className="flex-1 space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <div className="w-1.5 h-1.5 rounded-full bg-[#28374A]"></div>
                    <span className="text-[11px] font-medium text-[#28374A]/60">Cash</span>
                  </div>
                  <span className="text-[12px] text-[#28374A] tabular-nums font-bold">{cashPct.toFixed(0)}%</span>
                </div>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <div className="w-1.5 h-1.5 rounded-full bg-[#6B7B8C]"></div>
                    <span className="text-[11px] font-medium text-[#28374A]/60">Invest</span>
                  </div>
                  <span className="text-[12px] text-[#28374A] tabular-nums font-bold">{investPct.toFixed(0)}%</span>
                </div>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2.5">
                    <div className="w-1.5 h-1.5 rounded-full bg-[#D3C7AD]"></div>
                    <span className="text-[11px] font-medium text-[#28374A]/60">Fixed</span>
                  </div>
                  <span className="text-[12px] text-[#28374A] tabular-nums font-bold">{fixedPct.toFixed(0)}%</span>
                </div>
              </div>
            </div>

            {/* Detailed breakdown by category */}
            {assetsBreakdown.length > 0 && (
              <div className="space-y-5 pt-4 border-t border-[#F0EBE0]/40">
                {/* Cash */}
                {assetsByCategory.cash && assetsByCategory.cash.length > 0 && (
                  <div className="space-y-2">
                    <div className="flex items-center gap-2">
                      <div className="w-1.5 h-1.5 rounded-full bg-[#28374A]"></div>
                      <span className="text-[9px] text-[#28374A]/50 uppercase tracking-[0.1em] font-bold">Cash</span>
                    </div>
                    <div className="space-y-2 pl-4">
                      {assetsByCategory.cash.map((item, idx) => (
                        <div key={idx} className="flex items-center justify-between text-[11px]">
                          <span className="text-[#28374A]/60 truncate max-w-[140px] font-medium">{item.name}</span>
                          <span className="text-[#28374A]/80 tabular-nums font-medium">¥{item.value.toLocaleString()}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Investments */}
                {assetsByCategory.invest && assetsByCategory.invest.length > 0 && (
                  <div className="space-y-2">
                    <div className="flex items-center gap-2">
                      <div className="w-1.5 h-1.5 rounded-full bg-[#6B7B8C]"></div>
                      <span className="text-[9px] text-[#28374A]/50 uppercase tracking-[0.1em] font-bold">Invest</span>
                    </div>
                    <div className="space-y-2 pl-4">
                      {assetsByCategory.invest.map((item, idx) => (
                        <div key={idx} className="flex items-center justify-between text-[11px]">
                          <span className="text-[#28374A]/60 truncate max-w-[140px] font-medium">{item.name}</span>
                          <span className="text-[#28374A]/80 tabular-nums font-medium">¥{item.value.toLocaleString()}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Fixed Assets */}
                {assetsByCategory.fixed && assetsByCategory.fixed.length > 0 && (
                  <div className="space-y-2">
                    <div className="flex items-center gap-2">
                      <div className="w-1.5 h-1.5 rounded-full bg-[#D3C7AD]"></div>
                      <span className="text-[9px] text-[#28374A]/50 uppercase tracking-[0.1em] font-bold">Fixed</span>
                    </div>
                    <div className="space-y-2 pl-4">
                      {assetsByCategory.fixed.map((item, idx) => (
                        <div key={idx} className="flex items-center justify-between text-[11px]">
                          <span className="text-[#28374A]/60 truncate max-w-[140px] font-medium">{item.name}</span>
                          <span className="text-[#28374A]/80 tabular-nums font-medium">¥{item.value.toLocaleString()}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Legal & Security Note */}
          <div className="pt-8 border-t border-[#F0EBE0]/60">
            <div className="flex items-center gap-2 mb-2.5 opacity-30">
              <ShieldCheck size={12} className="text-[#28374A]" />
              <span className="text-[9px] font-bold uppercase tracking-[0.25em] text-[#28374A]">Guardian V2.1</span>
            </div>
            <p className="text-[10px] leading-relaxed text-[#D3C7AD] font-medium italic opacity-80">
              All metrics sourced from Quant SSOT. Deterministic local analysis engaged.
            </p>
          </div>
          
        </div>
      </div>
    </div>

  );
};
