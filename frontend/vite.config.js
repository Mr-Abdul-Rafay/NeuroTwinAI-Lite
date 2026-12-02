import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        // Use 127.0.0.1 (not localhost) — Windows resolves localhost
        // to IPv6 ::1 first, but uvicorn binds IPv4 only.
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
