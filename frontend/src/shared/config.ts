/**
 * Shared Configuration
 *
 * Central source of truth for application constants and environment variables.
 */

export const config = {
  api: {
    // Default to the Vite same-origin proxy so HttpOnly user-session cookies
    // are sent with product API requests in development.
    baseUrl: import.meta.env.VITE_API_URL || '',
    timeout: 30000,
  },
  app: {
    name: 'Vestry Brain',
    version: '0.3.1',
  },
}
