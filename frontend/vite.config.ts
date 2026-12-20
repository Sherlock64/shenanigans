import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const api = process.env.SHENANIGANS_URL ?? 'http://127.0.0.1:7717'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(import.meta.dirname, './src') } },
  build: { outDir: '../backend/src/shenanigans/static', emptyOutDir: true },
  server: { proxy: { '/api': { target: api, ws: true } } },
})
