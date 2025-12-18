/**
 * DeepContextCard - Renders financial concept explanations with eligibility checks
 *
 * Design metaphor: Interactive encyclopedia with eligibility checker
 * Emphasizes: Education, personalized applicability
 *
 * Types are imported from OpenAPI codegen output.
 * Run `just codegen-offline` to regenerate types after backend changes.
 */

import React from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/common/Badge';
import type { DeepContextFramework } from '@/shared/api/types';

// Re-export the type for external use
export type DeepContextProps = DeepContextFramework;

const statusConfig = {
  MET: {
    icon: '✓',
    color: 'text-emerald-400',
    bgColor: 'bg-emerald-500/20',
    label: 'Met',
  },
  NOT_MET: {
    icon: '✗',
    color: 'text-red-400',
    bgColor: 'bg-red-500/20',
    label: 'Not Met',
  },
  UNKNOWN: {
    icon: '?',
    color: 'text-zinc-400',
    bgColor: 'bg-zinc-500/20',
    label: 'Unknown',
  },
  REQUIRES_VERIFICATION: {
    icon: '!',
    color: 'text-amber-400',
    bgColor: 'bg-amber-500/20',
    label: 'Verify',
  },
};

export const DeepContextCard: React.FC<DeepContextProps> = ({
  concept_id,
  concept_name,
  eli5_explanation,
  detailed_explanation,
  eligibility_checklist,
  guardian_warning,
  related_concepts,
  external_references,
}) => {
  const [showDetails, setShowDetails] = React.useState(false);

  // Calculate eligibility summary
  const eligibilityStats = React.useMemo(() => {
    if (!eligibility_checklist?.length) return null;
    const met = eligibility_checklist.filter((e) => e.status === 'MET').length;
    const total = eligibility_checklist.length;
    return { met, total, percentage: Math.round((met / total) * 100) };
  }, [eligibility_checklist]);

  return (
    <Card className="bg-zinc-900/80 border-zinc-700/50 overflow-hidden">
      {/* Header */}
      <CardHeader className="pb-3 border-b border-zinc-700/50">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <span className="text-2xl">📚</span>
            <CardTitle className="text-lg font-semibold text-zinc-100">
              {concept_name}
            </CardTitle>
          </div>
          <Badge className="bg-indigo-500/20 text-indigo-300 border-indigo-500/30 font-mono text-xs">
            {concept_id}
          </Badge>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-6">
        {/* ELI5 Explanation */}
        <div className="bg-gradient-to-br from-cyan-500/10 to-purple-500/10 rounded-lg p-4 border border-cyan-500/20">
          <div className="flex items-center gap-2 text-sm text-cyan-400 mb-2">
            <span>💡</span>
            <span className="font-medium">Simple Explanation</span>
          </div>
          <p className="text-zinc-200 leading-relaxed">{eli5_explanation}</p>
        </div>

        {/* Detailed Explanation (Collapsible) */}
        {detailed_explanation && (
          <div>
            <button
              onClick={() => setShowDetails(!showDetails)}
              className="flex items-center gap-2 text-sm text-zinc-400 hover:text-zinc-300 transition-colors"
            >
              <span className={`transform transition-transform ${showDetails ? 'rotate-90' : ''}`}>
                ▶
              </span>
              <span>{showDetails ? 'Hide Details' : 'Show Details'}</span>
            </button>
            {showDetails && (
              <div className="mt-3 p-4 bg-zinc-800/50 rounded-lg border border-zinc-700/30">
                <p className="text-sm text-zinc-300 leading-relaxed whitespace-pre-wrap">
                  {detailed_explanation}
                </p>
              </div>
            )}
          </div>
        )}

        {/* Eligibility Checklist */}
        {eligibility_checklist && eligibility_checklist.length > 0 && (
          <div>
            <div className="flex items-center justify-between mb-3">
              <h4 className="text-sm font-medium text-zinc-300 flex items-center gap-2">
                <span>✅</span> Your Eligibility
              </h4>
              {eligibilityStats && (
                <div className="flex items-center gap-2">
                  <div className="w-20 h-1.5 bg-zinc-700 rounded-full overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all ${
                        eligibilityStats.percentage >= 80
                          ? 'bg-emerald-500'
                          : eligibilityStats.percentage >= 50
                          ? 'bg-amber-500'
                          : 'bg-red-500'
                      }`}
                      style={{ width: `${eligibilityStats.percentage}%` }}
                    />
                  </div>
                  <span className="text-xs font-mono text-zinc-500">
                    {eligibilityStats.met}/{eligibilityStats.total}
                  </span>
                </div>
              )}
            </div>

            <div className="space-y-2">
              {eligibility_checklist.map((item, idx) => {
                const config = statusConfig[item.status];
                return (
                  <div
                    key={idx}
                    className={`flex items-start gap-3 p-3 rounded-lg border ${config.bgColor} border-zinc-700/30`}
                  >
                    <div
                      className={`flex-shrink-0 w-6 h-6 rounded-full flex items-center justify-center text-sm font-bold ${config.color} bg-zinc-800/50`}
                    >
                      {config.icon}
                    </div>
                    <div className="flex-1">
                      <div className="text-sm text-zinc-200">{item.requirement}</div>
                      {item.notes && (
                        <div className="text-xs text-zinc-400 mt-1">
                          → {item.notes}
                        </div>
                      )}
                    </div>
                    <Badge className={`text-xs ${config.bgColor} ${config.color}`}>
                      {config.label}
                    </Badge>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Guardian Warning */}
        {guardian_warning && (
          <div className="bg-amber-500/10 border border-amber-500/30 rounded-lg p-4">
            <div className="flex items-center gap-2 text-amber-400 mb-2">
              <span>⚠️</span>
              <span className="font-medium text-sm">Important Notice</span>
            </div>
            <p className="text-sm text-amber-200/90">{guardian_warning}</p>
          </div>
        )}

        {/* Related Concepts */}
        {related_concepts && related_concepts.length > 0 && (
          <div>
            <h4 className="text-sm font-medium text-zinc-300 mb-2">Related Concepts</h4>
            <div className="flex flex-wrap gap-2">
              {related_concepts.map((concept, idx) => (
                <Badge
                  key={idx}
                  className="bg-zinc-800 text-zinc-400 border-zinc-700 hover:bg-zinc-700 cursor-pointer transition-colors"
                >
                  {concept}
                </Badge>
              ))}
            </div>
          </div>
        )}

        {/* External References */}
        {external_references && external_references.length > 0 && (
          <div className="pt-3 border-t border-zinc-800">
            <h4 className="text-xs text-zinc-500 uppercase tracking-wide mb-2">
              📖 References
            </h4>
            <ul className="text-xs text-zinc-400 space-y-1">
              {external_references.map((ref, idx) => (
                <li key={idx} className="truncate">
                  • {ref}
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default DeepContextCard;

