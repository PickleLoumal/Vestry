import path from 'path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
// Test options live in vitest.config.ts so `vite` / `vite build` do not resolve `vitest`.
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      // Ensure single React instance to prevent "Invalid hook call" errors
      // when using @assistant-ui/react with React 19
      'react': path.resolve(__dirname, './node_modules/react'),
      'react-dom': path.resolve(__dirname, './node_modules/react-dom'),
    },
  },
  optimizeDeps: {
    // Force Vite to pre-bundle these dependencies together
    include: ['react', 'react-dom', '@assistant-ui/react'],
  },
})
