import { ApiError, customFetch } from '@/shared/api'
import { type FinancialMission, FinancialMissionSchema } from './contracts'

const FINANCIAL_MISSIONS_BASE = '/financial-missions'

export async function getFinancialMissionBySession(
  sessionId: string,
  signal?: AbortSignal
): Promise<FinancialMission | null> {
  try {
    const raw = await customFetch<unknown>(
      `${FINANCIAL_MISSIONS_BASE}/by-session/${encodeURIComponent(sessionId)}`,
      { method: 'GET' },
      signal
    )
    return FinancialMissionSchema.parse(raw)
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
  }
}
