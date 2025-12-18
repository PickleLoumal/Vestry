/**
 * Financial Contract Widgets
 *
 * React components for rendering structured output from Vestry agents.
 * Each widget corresponds to a specific output schema type.
 *
 * @module contracts
 *
 * Types are synced with backend via OpenAPI codegen.
 * Run `just codegen-offline` to regenerate types after backend changes.
 */

// Components
export { TacticalActionCard } from './TacticalActionCard';
export { SimulationMatrixCard } from './SimulationMatrixCard';
export { DeepContextCard } from './DeepContextCard';
export { ContractRenderer } from './ContractRenderer';

// Types (re-exported from codegen for convenience)
export type { TacticalActionProps } from './TacticalActionCard';
export type { SimulationMatrixProps } from './SimulationMatrixCard';
export type { DeepContextProps } from './DeepContextCard';

