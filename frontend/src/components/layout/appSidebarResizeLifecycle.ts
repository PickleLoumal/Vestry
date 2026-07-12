export const APP_SIDEBAR_RESIZE_END_EVENT = 'vestry:app-sidebar-resize-end'

const RESIZING_ATTRIBUTE = 'data-app-sidebar-resizing'

export function isAppSidebarResizing(): boolean {
  return (
    typeof document !== 'undefined' && document.documentElement.hasAttribute(RESIZING_ATTRIBUTE)
  )
}

export function setAppSidebarResizing(resizing: boolean): void {
  if (typeof document === 'undefined') return
  if (resizing) {
    document.documentElement.setAttribute(RESIZING_ATTRIBUTE, 'true')
    return
  }
  const wasResizing = document.documentElement.hasAttribute(RESIZING_ATTRIBUTE)
  document.documentElement.removeAttribute(RESIZING_ATTRIBUTE)
  if (wasResizing) {
    window.dispatchEvent(new Event(APP_SIDEBAR_RESIZE_END_EVENT))
  }
}
