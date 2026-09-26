import { customFetch } from '@/shared/api'
import { type FinancialMission, FinancialMissionSchema } from './contracts'

const FINANCIAL_MISSIONS_BASE = '/financial-missions'

export async function getFinancialMissionBySession(
  sessionId: string,
  signal?: AbortSignal
): Promise<FinancialMission | null> {
  const raw = await customFetch<unknown>(
    `${FINANCIAL_MISSIONS_BASE}/by-session/${encodeURIComponent(sessionId)}`,
    { method: 'GET' },
    signal
  )
  return FinancialMissionSchema.nullable().parse(raw)
}
