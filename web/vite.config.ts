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
  // testTimeout: a whole test under a busy machine (several gates at once) can pass 5 s, the default, while each of its
  // waits is fine; 15 s stays well above the 5 s wait in src/test/setup.ts, so a stuck wait fails on its own message.
  test: { environment: 'jsdom', setupFiles: ['./src/test/setup.ts'], testTimeout: 15000, css: { include: [/index\.css/, /taskDetail\.css/, /projectStatus\.css/] } },
})
