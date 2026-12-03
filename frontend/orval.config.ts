/**
 * Orval Configuration
 *
 * Generates TypeScript types, Zod schemas, and React Query hooks
 * from the FastAPI OpenAPI specification.
 *
 * Usage:
 *   npm run codegen        # Generate all code
 *   npm run codegen:watch  # Watch mode (dev)
 *
 * Output:
 *   src/shared/api/generated/
 *   ├── endpoints/           # React Query hooks by tag
 *   ├── model/               # TypeScript types
 *   └── zod/                 # Zod schemas for runtime validation
 */

import { defineConfig } from 'orval'

const OPENAPI_TARGET = process.env.OPENAPI_TARGET || 'http://localhost:8000/openapi.json'

export default defineConfig({
  // =========================================================================
  // React Query Hooks + TypeScript Types
  // =========================================================================
  vestry: {
    input: {
      target: OPENAPI_TARGET,
    },
    output: {
      // Output to generated folder (don't mix with hand-written code)
      target: 'src/shared/api/generated/endpoints',
      schemas: 'src/shared/api/generated/model',
      mode: 'tags-split', // Split by OpenAPI tags (Health, Agents, Financial, etc.)
      client: 'react-query',
      httpClient: 'fetch',
      clean: true,

      // Use custom fetch wrapper for auth and baseUrl
      override: {
        fetch: {
          // customFetch throws for non-2xx responses and returns the decoded body.
          // Generate that real transport contract instead of an unreachable
          // status/header response union that forces consumers to hand-roll clients.
          includeHttpResponseReturnType: false,
          forceSuccessResponse: false,
          // FastAPI list query parameters use form+explode semantics. Emitting
          // repeated keys keeps goal_ids, factor_keys, and lifecycle_states
          // round-trippable instead of collapsing them into one comma string.
          explode: true,
        },
        mutator: {
          path: './src/shared/api/fetcher.ts',
          name: 'customFetch',
        },

        // Query options
        query: {
          useInfinite: false,
          useSuspenseQuery: false,
          // Orval's fetch client currently passes the signal into the RequestInit
          // slot without attaching it. Do not advertise cancellation that the
          // generated transport cannot perform.
          signal: false,
        },

        // Operation-specific overrides
        operations: {
          pairing_qr_sync_pairing_qr_post: {
            mutator: {
              path: './src/shared/api/fetcher.ts',
              name: 'customFetchBinary',
            },
          },
          profile_avatar_sync_avatar_get: {
            mutator: {
              path: './src/shared/api/fetcher.ts',
              name: 'customFetchBinary',
            },
          },
          // Skip streaming endpoints - we handle these manually
          chat_stream_agents_chat_stream_post: {
            query: {
              useQuery: false,
              useMutation: false,
            },
          },
          chat_analyze_agents_chat_analyze_post: {
            query: {
              useQuery: false,
              useMutation: false,
            },
          },
          chat_stream_v3_agents_chat_v3_stream_post: {
            query: {
              useQuery: false,
              useMutation: false,
            },
          },
        },
      },
    },

    // Hooks configuration
    hooks: {
      afterAllFilesWrite: 'biome format --write',
    },
  },

  // =========================================================================
  // Zod Schemas for Runtime Validation
  // =========================================================================
  vestryZod: {
    input: {
      target: OPENAPI_TARGET,
    },
    output: {
      target: 'src/shared/api/generated/zod/index.ts',
      mode: 'single', // All Zod schemas in one file
      client: 'zod',
      // Match the installed Zod runtime; do not infer from generator dependencies.
      override: { zod: { version: 4 } },
    },
    hooks: {
      afterAllFilesWrite: ['node scripts/order-zod-constants.mjs', 'biome format --write'],
    },
  },
})
