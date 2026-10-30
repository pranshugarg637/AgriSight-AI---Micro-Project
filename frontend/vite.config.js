import react from '@vitejs/plugin-react'
import basicSsl from '@vitejs/plugin-basic-ssl'
import { defineConfig, loadEnv } from 'vite'

// Dev server notes (see docs/PHONE_TESTING.md):
// - /api is proxied to the backend, so the browser only ever talks to this
//   server (same origin). This is what lets a phone use the app.
// - DEV_HTTPS=1 serves the app over HTTPS with a self-signed certificate.
//   Phones only allow the camera and location on HTTPS pages (or localhost).
// - DEV_HOST=localhost keeps the server private to this computer; by default it
//   listens on the local network so a phone on the same Wi-Fi can open it.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const backend = env.DEV_BACKEND_URL || 'http://localhost:5000'
  const https = ['1', 'true', 'yes'].includes(String(env.DEV_HTTPS || '').toLowerCase())
  const proxy = {
    '/api': { target: backend, changeOrigin: true, xfwd: true },
  }
  return {
    plugins: [react(), ...(https ? [basicSsl({ name: 'agrisight-dev' })] : [])],
    server: {
      host: env.DEV_HOST || true,
      proxy,
    },
    preview: {
      host: env.DEV_HOST || true,
      proxy,
    },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: './src/test-setup.js',
    },
  }
})
