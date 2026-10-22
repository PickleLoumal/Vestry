import { cloudflareTest } from '@cloudflare/vitest-plugin'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [cloudflareTest({
    wrangler: { configPath: './wrangler.jsonc' },
    miniflare: { bindings: { LANGFUSE_PUBLIC_KEY: 'pk-test', LANGFUSE_SECRET_KEY: 'sk-test', LANGFUSE_WEBHOOK_SECRET: 'webhook-test', SUPABASE_SECRET_KEY: 'supabase-test', PROMPT_ADMIN_TOKEN: 'admin-test' } },
  })],
})
