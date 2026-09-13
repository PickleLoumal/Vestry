import { Button } from '@/components/ui/Button'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { userClient } from '@/lib/userClient'
import { isLocalAppMode } from '@/shared/api/runtime'
import {
  acknowledgeOnboardingCompletion,
  clearCompletedOnboardingStorage,
} from '@/shared/userStorage'
import { useRef, useState } from 'react'
import { toast } from 'sonner'

// Temporary: the API independently restricts the same fixed local test account.
export function OnboardingDebugResetButton() {
  const { me } = useUserAuth()
  const [resetting, setResetting] = useState(false)
  const inFlight = useRef(false)
  if (
    !import.meta.env.DEV ||
    !isLocalAppMode() ||
    me?.id !== 'c119c043-2f16-45a2-886c-4d8d6cf48f6d'
  ) {
    return null
  }

  async function reset() {
    if (inFlight.current || !me) return
    inFlight.current = true
    setResetting(true)
    try {
      await userClient.post('/onboarding/debug/reset')
      clearCompletedOnboardingStorage(me.id)
      acknowledgeOnboardingCompletion(me.id)
      // Reload also clears resident chat stores, query caches, and workspace tabs.
      window.location.assign('/onboarding')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Could not reset onboarding')
      inFlight.current = false
      setResetting(false)
    }
  }

  return (
    <Button
      variant="outline"
      size="sm"
      className="electron-no-drag mx-2 shrink-0"
      disabled={resetting}
      title="清空此测试账号的全部本地数据并重新开始 onboarding，保留登录账号"
      onClick={() => void reset()}
    >
      {resetting ? 'Resetting…' : 'Reset onboarding · 清空测试数据'}
    </Button>
  )
}
