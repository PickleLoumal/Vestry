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
      'From everyday money management to long-term planning, in one clear and connected workspace.',
  },
  {
    sourceTitle: 'Work beyond code',
    title: 'Institutional wealth expertise',
    detail:
      'Proven financial frameworks bring institutional discipline to everyday wealth decisions.',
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
  const title = replaceText(preview, 'Codex is now the ChatGPT app', 'Welcome to Vestry')
  title?.classList.add('vestry-welcome-title')

  const list = [...preview.querySelectorAll('ul')].find((candidate) =>
    candidate.textContent?.includes('Keep coding with Codex')
  )
  if (!list || list.dataset.vestryCopyApplied === 'true') return false

  const sourceItems = [...list.querySelectorAll(':scope > li')]
  const separator = list.previousElementSibling
  separator?.classList.add('vestry-welcome-separator')
  separator?.parentElement?.classList.add('vestry-welcome-separator-region')
  for (const [index, benefit] of vestryBenefits.entries()) {
    const item = sourceItems[index]
    if (!item) continue
    const benefitTitle = replaceText(item, benefit.sourceTitle, benefit.title)
    benefitTitle?.classList.add('vestry-welcome-benefit-title')
    const paragraphs = item.querySelectorAll('p')
    if (paragraphs[0]) {
      paragraphs[0].textContent = benefit.detail
      paragraphs[0].classList.add('vestry-welcome-benefit-detail')
    }
    const icon = item.firstElementChild
    if (icon) {
      const iconSlot = document.createElement('span')
      iconSlot.classList.add('vestry-welcome-benefit-icon-slot', 'text-token-foreground')
      iconSlot.dataset.vestryBenefitIconIndex = String(index)
      icon.replaceWith(iconSlot)
    }
  }
  const primaryAction = [...preview.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === 'Get started'
  )
  if (primaryAction) {
    primaryAction.classList.remove(
      'bg-token-foreground',
      'enabled:hover:bg-token-foreground/80',
      'data-[state=open]:bg-token-foreground/80',
      'text-token-dropdown-background',
      'border-token-border',
      'border'
    )
    primaryAction.classList.add('vestry-welcome-action', 'vestry-action-button')
    primaryAction.dataset.actionTone = 'dark'
  }
  list.dataset.vestryCopyApplied = 'true'
  window.parent.postMessage({ source: MESSAGE_SOURCE, type: 'ready' }, window.origin)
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
