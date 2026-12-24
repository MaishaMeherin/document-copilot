import { defineConfig } from '@playwright/test'

const APP = 'http://localhost:4173'
const BACKEND = 'http://localhost:8100'
// Outside dist/, so that a test build is never deployed.
const BUILD = 'node_modules/.e2e'

export default defineConfig({
  testDir: 'e2e',
  fullyParallel: true,
  reporter: 'list',
  use: {
    baseURL: APP,
    // The Chrome that is installed, so that no other browser has to be downloaded.
    channel: 'chrome',
    viewport: { width: 1280, height: 800 },
  },
  webServer: [
    { command: 'node e2e/fake-backend.ts', url: `${BACKEND}/health` },
    {
      command: `pnpm vite build --outDir ${BUILD} --logLevel warn && pnpm vite preview --outDir ${BUILD} --port 4173 --strictPort`,
      url: APP,
      // These win over .env. Supabase is the fake backend too, so nothing leaves this computer.
      env: {
        VITE_API_BASE_URL: BACKEND,
        VITE_SUPABASE_URL: BACKEND,
        VITE_SUPABASE_ANON_KEY: 'made-up',
      },
    },
  ],
})
