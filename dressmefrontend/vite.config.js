import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/p1': 'http://127.0.0.1:8000', '/m3': 'http://127.0.0.1:8000', '/m4': 'http://127.0.0.1:8000', '/m6a': 'http://127.0.0.1:8000', '/gaps': 'http://127.0.0.1:8000', '/health': 'http://127.0.0.1:8000', '/api/purchase': 'http://127.0.0.1:8000', '/api/chat': 'http://127.0.0.1:8000' } },
})
