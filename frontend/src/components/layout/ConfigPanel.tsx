import { Input } from '../ui'

export interface ConfigPanelProps {
  apiUrl: string
  apiToken: string
  provider: 'xai' | 'gemini'
  onUrlChange: (url: string) => void
  onTokenChange: (token: string) => void
  onProviderChange: (provider: 'xai' | 'gemini') => void
}

export function ConfigPanel({
  apiUrl,
  apiToken,
  provider,
  onUrlChange,
  onTokenChange,
  onProviderChange,
}: ConfigPanelProps) {
  return (
    <section className="mb-8 max-w-[90%] 2xl:max-w-[1800px] mx-auto">
      <details className="vestry-card rounded-sm" open>
        <summary className="cursor-pointer p-4 text-brown-600 text-xs font-mono uppercase tracking-widest hover:text-brown-900 flex items-center gap-2 select-none">
          <span className="opacity-50">&gt;&gt;&gt;</span> System Configuration
        </summary>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 p-6 pt-0 border-t border-brown-900/5 mt-2">
          <Input
            id="api-url"
            aria-label="API Endpoint"
            type="text"
            value={apiUrl}
            onChange={(e) => onUrlChange(e.target.value)}
          />
          <Input
            id="api-token"
            aria-label="Access Token"
            type="password"
            placeholder="vestry-brain-token…"
            value={apiToken}
            onChange={(e) => onTokenChange(e.target.value)}
          />
          <select
            id="llm-provider"
            value={provider}
            aria-label="LLM Provider"
            className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
            onChange={(event) => onProviderChange(event.target.value as 'xai' | 'gemini')}
          >
            <option value="xai">xAI / Grok</option>
            <option value="gemini">Google Gemini</option>
          </select>
        </div>
      </details>
    </section>
  )
}
