/**
 * ContractRenderer - Dynamic renderer for financial contract outputs
 *
 * Routes to the appropriate widget based on response_type.
 * Handles fallback for unknown response types.
 *
 * Type Strategy:
 * - Types are imported from @/shared/api/types (OpenAPI codegen)
 * - Runtime validation via type guards ensures data shape
 * - After `just codegen-offline`, types are automatically synced with backend
 */

import React from 'react';
import { TacticalActionCard } from './TacticalActionCard';
import { SimulationMatrixCard } from './SimulationMatrixCard';
import { DeepContextCard } from './DeepContextCard';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card';
import type {
  TacticalActionProtocol,
  StrategicSimulationMatrix,
  DeepContextFramework,
  GeneralAdviceResponse,
} from '@/shared/api/types';

type ResponseType = 'tactical_action' | 'simulation_matrix' | 'deep_context' | 'general_advice';

interface ContractRendererProps {
  responseType: ResponseType | string;
  data: TacticalActionProtocol | StrategicSimulationMatrix | DeepContextFramework | GeneralAdviceResponse | Record<string, unknown>;
}

/**
 * GeneralAdviceCard - Fallback for general advice responses
 */
const GeneralAdviceCard: React.FC<{ data: Record<string, unknown> }> = ({ data }) => {
  const status = data.status as string | undefined;
  const advice = data.advice as string | undefined;
  const assessment = data.assessment as Record<string, unknown> | undefined;
  const tacticalOptions = data.tactical_options as string[] | undefined;

  const statusColors = {
    ok: 'bg-emerald-500/20 text-emerald-300',
    warning: 'bg-amber-500/20 text-amber-300',
    critical: 'bg-red-500/20 text-red-300',
  };

  return (
    <Card className="bg-zinc-900/80 border-zinc-700/50">
      <CardHeader className="pb-3 border-b border-zinc-700/50">
        <div className="flex items-center justify-between">
          <CardTitle className="text-lg font-semibold text-zinc-100">
            Financial Analysis
          </CardTitle>
          {status && (
            <span
              className={`px-2 py-0.5 rounded text-xs font-medium ${
                statusColors[status as keyof typeof statusColors] || 'bg-zinc-700 text-zinc-300'
              }`}
            >
              {status.toUpperCase()}
            </span>
          )}
        </div>
      </CardHeader>
      <CardContent className="pt-4 space-y-4">
        {advice && (
          <div className="text-zinc-200 leading-relaxed whitespace-pre-wrap">
            {advice}
          </div>
        )}

        {assessment && Object.keys(assessment).length > 0 && (
          <div className="bg-zinc-800/50 rounded-lg p-4 border border-zinc-700/30">
            <h4 className="text-sm font-medium text-zinc-300 mb-3">Assessment</h4>
            <dl className="grid grid-cols-2 gap-3 text-sm">
              {Object.entries(assessment).map(([key, value]) => (
                <div key={key}>
                  <dt className="text-zinc-500 text-xs">{key.replace(/_/g, ' ')}</dt>
                  <dd className="text-zinc-200 font-mono">
                    {typeof value === 'object' ? JSON.stringify(value) : String(value ?? '—')}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        )}

        {tacticalOptions && tacticalOptions.length > 0 && (
          <div>
            <h4 className="text-sm font-medium text-zinc-300 mb-2">Tactical Options</h4>
            <ul className="space-y-2">
              {tacticalOptions.map((option, idx) => (
                <li
                  key={idx}
                  className="flex items-start gap-2 p-2 bg-zinc-800/30 rounded border border-zinc-700/20"
                >
                  <span className="text-cyan-400">•</span>
                  <span className="text-sm text-zinc-300">{option}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

/**
 * UnknownTypeCard - Fallback for unrecognized response types
 */
const UnknownTypeCard: React.FC<{ responseType: string; data: Record<string, unknown> }> = ({
  responseType,
  data,
}) => (
  <Card className="bg-zinc-900/80 border-zinc-700/50">
    <CardHeader className="pb-3 border-b border-zinc-700/50">
      <CardTitle className="text-lg font-semibold text-zinc-100">
        Response
        <span className="ml-2 text-xs font-mono text-zinc-500">({responseType})</span>
      </CardTitle>
    </CardHeader>
    <CardContent className="pt-4">
      <pre className="text-xs text-zinc-400 overflow-auto max-h-96 p-3 bg-zinc-800 rounded">
        {JSON.stringify(data, null, 2)}
      </pre>
    </CardContent>
  </Card>
);

// Type guards for runtime validation
function isTacticalAction(data: unknown): data is TacticalActionProtocol {
  return (
    typeof data === 'object' &&
    data !== null &&
    'decision_id' in data &&
    'intent' in data &&
    'summary_card' in data
  );
}

function isSimulationMatrix(data: unknown): data is StrategicSimulationMatrix {
  return (
    typeof data === 'object' &&
    data !== null &&
    'simulation_id' in data &&
    'simulation_title' in data &&
    'scenarios' in data
  );
}

function isDeepContext(data: unknown): data is DeepContextFramework {
  return (
    typeof data === 'object' &&
    data !== null &&
    'concept_id' in data &&
    'concept_name' in data &&
    'eli5_explanation' in data
  );
}

/**
 * ContractRenderer - Main component
 *
 * Uses type guards for safe runtime type narrowing.
 * Types are synced with backend via OpenAPI codegen.
 */
export const ContractRenderer: React.FC<ContractRendererProps> = ({ responseType, data }) => {
  switch (responseType) {
    case 'tactical_action':
      if (isTacticalAction(data)) {
        return <TacticalActionCard {...data} />;
      }
      return <UnknownTypeCard responseType={responseType} data={data as Record<string, unknown>} />;

    case 'simulation_matrix':
      if (isSimulationMatrix(data)) {
        return <SimulationMatrixCard {...data} />;
      }
      return <UnknownTypeCard responseType={responseType} data={data as Record<string, unknown>} />;

    case 'deep_context':
      if (isDeepContext(data)) {
        return <DeepContextCard {...data} />;
      }
      return <UnknownTypeCard responseType={responseType} data={data as Record<string, unknown>} />;

    case 'general_advice':
      return <GeneralAdviceCard data={data as Record<string, unknown>} />;

    default:
      return <UnknownTypeCard responseType={responseType} data={data as Record<string, unknown>} />;
  }
};

export default ContractRenderer;

