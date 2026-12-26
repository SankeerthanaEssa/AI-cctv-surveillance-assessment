import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  // The browser asks this server for /api, which passes it on to FastAPI.
  // To use another address, set API_URL in dashboard/.env (see .env.example).
  const target = loadEnv(mode, '.', '').API_URL || 'http://127.0.0.1:8001'
  const proxy = { '/api': { target, changeOrigin: true } }
  return {
    plugins: [react()],
    server: { host: '127.0.0.1', port: 5173, strictPort: true, proxy },
    preview: { host: '127.0.0.1', port: 5173, strictPort: true, proxy },
  }
})
