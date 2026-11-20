import { defineConfig, devices } from '@playwright/test'

// E2E click-through suite (Task E2). Everything the app talks to (REST +
// the job stream WebSocket) is mocked at the browser level in the spec
// itself via `page.route` / `page.routeWebSocket`, so this config only needs
// to boot the real Vite dev server and point the browser at it — no backend
// process required.
export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  retries: 0,
  reporter: 'html',
  use: {
    baseURL: 'http://localhost:5173',
    trace: 'on-first-retry',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: {
    command: 'npm run dev',
    url: 'http://localhost:5173',
    reuseExistingServer: true,
    timeout: 120_000,
  },
})
