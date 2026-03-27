import { Input } from '../ui'
import { Select } from '../ui'

export interface ConfigPanelProps {
  apiUrl: string
  apiToken: string
  provider: 'xai' | 'gemini' | 'deepseek'
  onUrlChange: (url: string) => void
  onTokenChange: (token: string) => void
  onProviderChange: (provider: 'xai' | 'gemini' | 'deepseek') => void
}

export function ConfigPanel({ 
  apiUrl, 
  apiToken, 
  provider,
  onUrlChange, 
  onTokenChange,
  onProviderChange 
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
            label="API Endpoint"
            type="text"
            value={apiUrl}
            onChange={(e) => onUrlChange(e.target.value)}
          />
          <Input
            id="api-token"
            label="Access Token"
            type="password"
            placeholder="vestry-brain-token…"
            value={apiToken}
            onChange={(e) => onTokenChange(e.target.value)}
          />
          <Select
            id="llm-provider"
            label="LLM Provider"
            value={provider}
            onChange={(value) => onProviderChange(value as 'xai' | 'gemini' | 'deepseek')}
            options={[
              { id: 'xai', name: 'xAI / Grok' },
              { id: 'gemini', name: 'Google Gemini' },
              { id: 'deepseek', name: 'DeepSeek' },
            ]}
          />
        </div>
      </details>
    </section>
  )
}

