import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  base: process.env.VITE_BASE_PATH || '/',
  plugins: [
    react({
      jsxImportSource: '/src/i18n',
    }),
  ],
  build: {
    rollupOptions: {
      output: {
        banner: '/*! Developer & Designer: Vioniqa */',
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
