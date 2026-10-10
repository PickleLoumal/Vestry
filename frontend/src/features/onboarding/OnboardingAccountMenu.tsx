import { LogoutSquare01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useRef, useState } from 'react'
import { toast } from 'sonner'

import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  vestrySelectionMenuOptionClassName,
} from '@/components/ui/vestry-selection-menu'

export function OnboardingAccountMenu({
  email,
  onLogout,
}: {
  email: string
  onLogout: () => void | Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [loggingOut, setLoggingOut] = useState(false)
  const logoutPending = useRef(false)

  const handleLogout = async () => {
    if (logoutPending.current) return
    logoutPending.current = true
    setLoggingOut(true)
    setOpen(false)
    try {
      await onLogout()
    } catch {
      toast.error('We could not log you out. Try again.')
    } finally {
      logoutPending.current = false
      setLoggingOut(false)
    }
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          title={email}
          disabled={loggingOut}
          className="electron-no-drag onboarding-detail max-w-56 truncate text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:rounded-md focus-visible:ring-2 focus-visible:ring-border-strong disabled:opacity-50"
        >
          {email}
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="end"
        aria-label="Account"
        className="electron-no-drag pt-1 pb-1"
      >
        <button
          type="button"
          disabled={loggingOut}
          onClick={() => void handleLogout()}
          className={`${vestrySelectionMenuOptionClassName} hover:bg-muted/90`}
        >
          <HugeiconsIcon icon={LogoutSquare01Icon} size={15} strokeWidth={1.6} aria-hidden />
          Log out
        </button>
      </VestrySelectionMenuContent>
    </Popover>
  )
}
