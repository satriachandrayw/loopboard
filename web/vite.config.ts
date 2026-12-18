/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: { outDir: '../worker/public', emptyOutDir: true },
  // css.include: let the board-card test read index.css via ?raw (vitest stubs CSS otherwise).
  test: { environment: 'jsdom', setupFiles: ['./src/test/setup.ts'], css: { include: [/index\.css/, /taskDetail\.css/, /projectStatus\.css/] } },
})
