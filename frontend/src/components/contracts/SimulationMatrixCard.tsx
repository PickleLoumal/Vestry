/**
 * SimulationMatrixCard - Renders Buy vs Rent / FIRE planning comparisons
 *
 * Design metaphor: Parallel universe comparison view
 * Emphasizes: Long-term outcome differences, sensitivity analysis
 *
 * Types are imported from OpenAPI codegen output.
 * Run `just codegen-offline` to regenerate types after backend changes.
 */

import React from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/common/Badge';
import type {
  StrategicSimulationMatrix,
  MonetaryAmount,
} from '@/shared/api/types';

// Re-export the type for external use
export type SimulationMatrixProps = StrategicSimulationMatrix;

const riskColors = {
  low: 'bg-emerald-500/20 text-emerald-300',
  medium: 'bg-amber-500/20 text-amber-300',
  high: 'bg-red-500/20 text-red-300',
};

const formatAmount = (amount: MonetaryAmount | null | undefined): string => {
  if (!amount || amount.amount === null || amount.amount === undefined) return '—';
  const numericAmount = typeof amount.amount === 'string' ? parseFloat(amount.amount) : amount.amount;
  if (isNaN(numericAmount)) return '—';
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: amount.currency || 'HKD',
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  }).format(numericAmount);
};

export const SimulationMatrixCard: React.FC<SimulationMatrixProps> = ({
  simulation_title,
  simulation_horizon,
  scenarios,
  decision_metrics,
  sensitivity_analysis,
  monte_carlo_iterations,
}) => {
  // Reserved for future use (highlighting recommended scenario)
  const _recommendedScenario = scenarios.find(
    (s) => s.scenario_id === decision_metrics.recommended_scenario
  );

  return (
    <Card className="bg-zinc-900/80 border-zinc-700/50 overflow-hidden">
      {/* Header */}
      <CardHeader className="pb-3 border-b border-zinc-700/50">
        <div className="flex items-center justify-between">
          <CardTitle className="text-lg font-semibold text-zinc-100">
            {simulation_title}
          </CardTitle>
          <Badge className="bg-purple-500/20 text-purple-300 border-purple-500/30">
            {simulation_horizon}
          </Badge>
        </div>
        {monte_carlo_iterations && (
          <p className="text-xs text-zinc-500 mt-1">
            Based on {monte_carlo_iterations.toLocaleString()} Monte Carlo simulations
          </p>
        )}
      </CardHeader>

      <CardContent className="pt-4 space-y-6">
        {/* Scenario Comparison */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {scenarios.map((scenario) => {
            const isRecommended = scenario.scenario_id === decision_metrics.recommended_scenario;
            return (
              <div
                key={scenario.scenario_id}
                className={`relative rounded-lg p-4 border transition-all ${
                  isRecommended
                    ? 'bg-cyan-500/10 border-cyan-500/40'
                    : 'bg-zinc-800/50 border-zinc-700/30'
                }`}
              >
                {isRecommended && (
                  <div className="absolute -top-2 -right-2">
                    <span className="bg-cyan-500 text-zinc-900 text-xs font-bold px-2 py-0.5 rounded">
                      RECOMMENDED
                    </span>
                  </div>
                )}

                <div className="flex items-center gap-2 mb-3">
                  <span className="text-2xl">
                    {scenario.scenario_id === 'A' ? '🏠' : '📈'}
                  </span>
                  <h4 className="font-medium text-zinc-200">{scenario.scenario_name}</h4>
                </div>

                <p className="text-sm text-zinc-400 mb-4">{scenario.description}</p>

                {/* Outcome Metrics */}
                <div className="space-y-3">
                  <div>
                    <div className="text-xs text-zinc-500 uppercase tracking-wide">
                      Projected Net Worth
                    </div>
                    <div className="text-xl font-mono text-zinc-200 mt-0.5">
                      {formatAmount(scenario.outcome.net_worth_outcome)}
                    </div>
                  </div>

                  <div className="flex gap-3">
                    <div className="flex-1">
                      <div className="text-xs text-zinc-500">Liquidity</div>
                      <div className="flex items-center gap-2 mt-1">
                        <div className="flex-1 h-2 bg-zinc-700 rounded-full overflow-hidden">
                          <div
                            className="h-full bg-cyan-500 rounded-full transition-all"
                            style={{ width: `${scenario.outcome.liquidity_score}%` }}
                          />
                        </div>
                        <span className="text-xs font-mono text-zinc-400">
                          {scenario.outcome.liquidity_score}
                        </span>
                      </div>
                    </div>
                    <div>
                      <div className="text-xs text-zinc-500">Risk</div>
                      <Badge className={`mt-1 ${riskColors[scenario.outcome.risk_level]}`}>
                        {scenario.outcome.risk_level}
                      </Badge>
                    </div>
                  </div>
                </div>

                {/* Assumptions */}
                {scenario.outcome?.key_assumptions && scenario.outcome.key_assumptions.length > 0 && (
                  <div className="mt-4 pt-3 border-t border-zinc-700/50">
                    <div className="text-xs text-zinc-500 mb-1">Key Assumptions</div>
                    <ul className="text-xs text-zinc-400 space-y-0.5">
                      {scenario.outcome.key_assumptions.map((assumption, idx) => (
                        <li key={idx}>• {assumption}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {/* Decision Metrics */}
        <div className="bg-zinc-800/50 rounded-lg p-4 border border-zinc-700/30">
          <h4 className="text-sm font-medium text-zinc-300 mb-3">📊 Decision Metrics</h4>
          <div className="grid grid-cols-2 gap-4">
            {decision_metrics.crossover_point && (
              <div>
                <div className="text-xs text-zinc-500">Crossover Point</div>
                <div className="text-sm text-zinc-200 mt-0.5">
                  {decision_metrics.crossover_point}
                </div>
              </div>
            )}
            {decision_metrics.break_even_horizon && (
              <div>
                <div className="text-xs text-zinc-500">Break-even Rate</div>
                <div className="text-sm text-zinc-200 mt-0.5">
                  {decision_metrics.break_even_horizon}
                </div>
              </div>
            )}
            <div>
              <div className="text-xs text-zinc-500">Confidence</div>
              <div className="flex items-center gap-2 mt-0.5">
                <div className="flex-1 h-1.5 bg-zinc-700 rounded-full overflow-hidden">
                  <div
                    className="h-full bg-purple-500 rounded-full"
                    style={{ width: `${decision_metrics.confidence_level}%` }}
                  />
                </div>
                <span className="text-xs font-mono text-zinc-400">
                  {decision_metrics.confidence_level}%
                </span>
              </div>
            </div>
          </div>
        </div>

        {/* Sensitivity Analysis */}
        {sensitivity_analysis && sensitivity_analysis.length > 0 && (
          <div>
            <h4 className="text-sm font-medium text-zinc-300 mb-3">🎯 Sensitivity Analysis</h4>
            <div className="space-y-2">
              {sensitivity_analysis.map((analysis, idx) => (
                <div
                  key={idx}
                  className="bg-zinc-800/30 rounded-lg p-3 border border-zinc-700/20"
                >
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-sm text-zinc-300">{analysis.variable}</span>
                    <span className="text-xs font-mono text-zinc-500">
                      Base: {analysis.base_value}
                    </span>
                  </div>
                  <p className="text-xs text-zinc-400">{analysis.impact_statement}</p>
                </div>
              ))}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default SimulationMatrixCard;

