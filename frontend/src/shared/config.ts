/**
 * Shared Configuration
 * 
 * Central source of truth for application constants and environment variables.
 */

export const config = {
  api: {
    baseUrl: import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000',
    timeout: 30000,
  },
  app: {
    name: 'Vestry Brain',
    version: '0.3.1',
  },
}

