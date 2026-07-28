import type { Automation, AutomationAvatarDefinition } from './types'

const AUTOMATION_AVATAR_PALETTES = [
  ['#111827', '#312E81', '#7C3AED', '#F472B6'],
  ['#0F172A', '#075985', '#38BDF8', '#E0F2FE'],
  ['#18181B', '#78350F', '#D6D3D1', '#FED7AA'],
  ['#172554', '#155E75', '#2DD4BF', '#F0FDFA'],
  ['#1C1917', '#7F1D1D', '#FB7185', '#FDE68A'],
  ['#1E1B4B', '#3730A3', '#A78BFA', '#FBCFE8'],
  ['#052E16', '#115E59', '#5EEAD4', '#FEF3C7'],
  ['#292524', '#7C2D12', '#FB923C', '#E7E5E4'],
] as const

function paletteIndex(seed: string) {
  let hash = 0
  for (let index = 0; index < seed.length; index += 1) {
    hash = (hash * 31 + seed.charCodeAt(index)) >>> 0
  }
  return hash % AUTOMATION_AVATAR_PALETTES.length
}

export function createAutomationAvatarDefinition(seed: string): AutomationAvatarDefinition {
  const normalizedSeed = seed.trim() || 'vestry-expert'
  return {
    variant: 'marble',
    seed: normalizedSeed,
    colors: [...AUTOMATION_AVATAR_PALETTES[paletteIndex(normalizedSeed)]],
  }
}

export function automationExpertIdentity(automation: Automation) {
  return {
    name: automation.meta.expert_name?.trim() || automation.name,
    role: automation.meta.role?.trim() || null,
    avatar:
      automation.meta.avatar ?? createAutomationAvatarDefinition(automation.id || automation.name),
  }
}
