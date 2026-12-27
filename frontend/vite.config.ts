import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { configDefaults } from 'vitest/config'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    globals: false,
    // Playwright specs under e2e/ use @playwright/test's own test API, not
    // Vitest's — exclude them so Vitest doesn't try (and fail) to collect
    // them as unit tests.
    exclude: [...configDefaults.exclude, 'e2e/**'],
    env: {
      // Fixed and not UTC, so tests can tell local time from UTC on any machine.
      TZ: 'America/Mexico_City',
      // Absolute so `fetch()` resolves without a browser `document` base URL.
      VITE_API_BASE_URL: 'http://localhost',
    },
  },
})
