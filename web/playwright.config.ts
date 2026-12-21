import { defineConfig } from '@playwright/test'

const port = Number(process.env.AIARENA_PORT || 8000)

export default defineConfig({
  testDir: 'e2e',
  workers: 1,
  timeout: 45000,
  expect: { timeout: 12000 },
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    browserName: 'chromium',
    viewport: { width: 1366, height: 850 },
  },
})
