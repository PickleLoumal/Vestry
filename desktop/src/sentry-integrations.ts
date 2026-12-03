const disabledIntegrations = new Set([
  'ChildProcess',
  'Dedupe',
  'ElectronMinidump',
  'LocalVariables',
  'MainProcessSession',
  'PreloadInjection',
  'RendererEventLoopBlock',
  'Screenshots',
  'SentryMinidump',
])

export function desktopSentryIntegrations<T extends { name: string }>(integrations: T[]): T[] {
  return integrations.filter(integration => !disabledIntegrations.has(integration.name))
}
