import { expect, it } from 'vitest'
import { initializeWorkspaceTabs, workspaceTabsReducer } from './workspaceTabs'

it('opens a source in a new workspace tab and preserves the inbox tab', () => {
  const inbox = initializeWorkspaceTabs('inbox', '/notifications?unread=true')
  const opened = workspaceTabsReducer(inbox, { type: 'locationChanged', href: '/transactions?transaction_id=123', tabId: 'source' })
  expect(opened.tabs).toHaveLength(2)
  expect(opened.tabs[0]).toBe(inbox.tabs[0])
  expect(opened.activeTabId).toBe('source')
  const refreshed = workspaceTabsReducer(opened, { type: 'locationChanged', href: '/transactions?transaction_id=123', tabId: 'source' })
  expect(refreshed.tabs).toHaveLength(2)
})
