import { defineConfig } from 'orval'

export default defineConfig({
  audit: {
    input: { target: '/tmp/vestry-goals-only-openapi.json' },
    output: {
      target: '/tmp/vestry-goal-codegen/endpoints',
      schemas: '/tmp/vestry-goal-codegen/model',
      mode: 'tags-split',
      client: 'react-query',
      httpClient: 'fetch',
      clean: true,
      override: {
        fetch: { includeHttpResponseReturnType: false, forceSuccessResponse: false, explode: true },
        query: { signal: false },
      },
    },
  },
})
