import { mountRecoveredChatGPTMigrationAnnouncement } from './app-initial-migration-announcement.js?revision=vestry-blue-aura-4'
import { applyRecoveredCodexLightTheme } from './codex-theme.js'

const MESSAGE_SOURCE = 'vestry-codex-migration-announcement'
const parameters = new URLSearchParams(window.location.search)
const preview = document.querySelector('#preview')
const mount = document.querySelector('#mount')

const vestryBenefits = [
  {
    sourceTitle: 'Keep coding with Codex',
    title: 'All your finances in one place',
    detail:
      'Bring your accounts, transactions, recurring payments, goals, and budgeting into one controlled financial workspace.',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 7.5h17v11h-17z"/><path d="M6 7.5V5.8c0-.7.6-1.3 1.3-1.3h9.4c.7 0 1.3.6 1.3 1.3v1.7"/><path d="M15.5 12.2h5"/><circle cx="16.7" cy="12.2" r=".6" fill="currentColor" stroke="none"/></svg>',
  },
  {
    sourceTitle: 'Work beyond code',
    title: 'Academic-grade foundations',
    detail:
      'Advanced financial economics and decision science bring professional-grade rigor to every plan.',
    icon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5.2c2.8-.7 5.4-.2 8 1.5v12c-2.6-1.7-5.2-2.2-8-1.5z"/><path d="M20 5.2c-2.8-.7-5.4-.2-8 1.5v12c2.6-1.7 5.2-2.2 8-1.5z"/></svg>',
  },
]

function replaceText(root, from, to) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  let node = walker.nextNode()
  while (node) {
    if (node.nodeValue?.trim() === from) {
      node.nodeValue = node.nodeValue.replace(from, to)
      return node.parentElement
    }
    node = walker.nextNode()
  }
  return null
}

function applyVestryCopy() {
  replaceText(preview, 'Codex is now the ChatGPT app', 'Welcome to Vestry')

  const list = [...preview.querySelectorAll('ul')].find((candidate) =>
    candidate.textContent?.includes('Keep coding with Codex')
  )
  if (!list || list.dataset.vestryCopyApplied === 'true') return false

  const sourceItems = [...list.querySelectorAll(':scope > li')]
  for (const [index, benefit] of vestryBenefits.entries()) {
    const item = sourceItems[index]
    if (!item) continue
    replaceText(item, benefit.sourceTitle, benefit.title)
    const paragraphs = item.querySelectorAll('p')
    if (paragraphs[0]) paragraphs[0].textContent = benefit.detail
    const icon = item.firstElementChild
    if (icon) icon.outerHTML = benefit.icon
  }

  for (const icon of list.querySelectorAll(':scope > li > svg')) {
    icon.classList.add('icon-sm', 'mt-px', 'text-token-foreground')
  }
  list.dataset.vestryCopyApplied = 'true'
  return true
}

document.documentElement.classList.add('electron-light', 'app-theme')
document.documentElement.dataset.codexWindowType = 'electron'
applyRecoveredCodexLightTheme(document.documentElement)

mountRecoveredChatGPTMigrationAnnouncement(mount, {
  meshUrl: new URL('./vestry-logo-3d-mesh.bin', import.meta.url).href,
  platform: 'windows',
  portalContainer: preview,
  reduceMotion: parameters.get('reduceMotion') === 'true',
  onDismissed: () => {
    window.parent.postMessage({ source: MESSAGE_SOURCE, type: 'dismissed' }, window.origin)
  },
})

if (!applyVestryCopy()) {
  const copyObserver = new MutationObserver(() => {
    if (applyVestryCopy()) copyObserver.disconnect()
  })
  copyObserver.observe(preview, { childList: true, subtree: true })
}
