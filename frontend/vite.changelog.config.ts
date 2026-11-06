import path from 'node:path'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { getChangelogFeed } from './src/pages/ChangelogPage/feed'

export default defineConfig({
  publicDir: false,
  plugins: [
    react(),
    {
      name: 'changelog-feed',
      configureServer(server) {
        server.middlewares.use('/feed.json', (_request, response) => {
          response.setHeader('Content-Type', 'application/feed+json; charset=utf-8')
          response.setHeader('Access-Control-Allow-Origin', '*')
          response.setHeader('Cache-Control', 'no-cache')
          response.end(JSON.stringify(getChangelogFeed()))
        })
      },
      generateBundle() {
        this.emitFile({
          type: 'asset',
          fileName: 'feed.json',
          source: JSON.stringify(getChangelogFeed()),
        })
      },
    },
  ],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      react: path.resolve(__dirname, './node_modules/react'),
      'react-dom': path.resolve(__dirname, './node_modules/react-dom'),
    },
  },
  build: {
    outDir: 'dist-changelog',
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      input: path.resolve(__dirname, 'changelog-preview.html'),
    },
  },
})
