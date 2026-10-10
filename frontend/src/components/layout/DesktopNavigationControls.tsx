import { Button } from '@/components/ui/Button'
import { ArrowLeft02Icon, ArrowRight02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useState } from 'react'

const INITIAL_NAVIGATION_STATE = {
  canGoBack: false,
  canGoForward: false,
}

export function DesktopNavigationControls() {
  const [navigationState, setNavigationState] = useState(INITIAL_NAVIGATION_STATE)

  useEffect(() => {
    const desktop = window.vestryDesktop
    if (!desktop) return

    let active = true
    let receivedStateVersion = 0
    const initialStateVersion = receivedStateVersion
    const unsubscribe = desktop.onNavigationStateChanged((state) => {
      receivedStateVersion += 1
      if (active) setNavigationState(state)
    })

    void desktop
      .getNavigationState()
      .then((state) => {
        if (active && receivedStateVersion === initialStateVersion) {
          setNavigationState(state)
        }
      })
      .catch(() => {
        // The controls remain disabled if the desktop bridge becomes unavailable.
      })

    return () => {
      active = false
      unsubscribe()
    }
  }, [])

  const goBack = () => {
    void window.vestryDesktop?.goBack().catch(() => {
      // A concurrent navigation can invalidate the command; the next native
      // state event reconciles the controls.
    })
  }

  const goForward = () => {
    void window.vestryDesktop?.goForward().catch(() => {
      // See goBack: native navigation state remains the source of truth.
    })
  }

  return (
    <nav
      aria-label="Page history"
      className="flex h-8 items-center gap-0.5"
      data-desktop-navigation-controls
    >
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label="Go back"
        title="Go back"
        disabled={!navigationState.canGoBack}
        onClick={goBack}
        className="electron-no-drag size-8 rounded-[9px] supports-[corner-shape:squircle]:rounded-[calc(9px*1.8)] bg-transparent text-muted-foreground hover:bg-surface-pressed/50 hover:text-foreground disabled:opacity-30"
      >
        <HugeiconsIcon icon={ArrowLeft02Icon} size={17} strokeWidth={1.5} aria-hidden />
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label="Go forward"
        title="Go forward"
        disabled={!navigationState.canGoForward}
        onClick={goForward}
        className="electron-no-drag size-8 rounded-[9px] supports-[corner-shape:squircle]:rounded-[calc(9px*1.8)] bg-transparent text-muted-foreground hover:bg-surface-pressed/50 hover:text-foreground disabled:opacity-30"
      >
        <HugeiconsIcon icon={ArrowRight02Icon} size={17} strokeWidth={1.5} aria-hidden />
      </Button>
    </nav>
  )
}
