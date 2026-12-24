import crypto from 'node:crypto'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

function createBuildVersionPlugin(buildId, isBuild) {
  return {
    name: 'nanolab-build-version',
    generateBundle() {
      if (!isBuild) return
      this.emitFile({
        type: 'asset',
        fileName: 'version.json',
        source: JSON.stringify(
          {
            build_id: buildId,
            built_at: new Date().toISOString(),
          },
          null,
          2,
        ),
      })
    },
  }
}

export default defineConfig(({ command }) => {
  const isBuild = command === 'build'
  const buildId = isBuild
    ? (process.env.APP_BUILD_ID || `${Date.now().toString(36)}-${crypto.randomBytes(4).toString('hex')}`)
    : 'dev'

  return {
    define: {
      __APP_BUILD_ID__: JSON.stringify(buildId),
    },
    plugins: [
      react({
        jsxImportSource: '/src/i18n',
      }),
      createBuildVersionPlugin(buildId, isBuild),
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
  }
})
