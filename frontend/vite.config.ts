import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import { staleThresholdHours } from './src/lib/format'

const base = process.env.VITE_BASE_PATH ?? '/'
if (base !== '/' && !/^\/[a-zA-Z0-9_-]+\/$/.test(base)) {
  throw new Error('VITE_BASE_PATH must be / or a GitHub Pages project path')
}

export default defineConfig(() => ({
  base,
  plugins: [react()],
  envPrefix: [],
  envDir: false as const,
  define: {
    __HISTORICAL_REPLAY__: JSON.stringify(process.env.SYNTHETIC_DEMO !== '1' || process.env.HISTORICAL_REPLAY === '1'),
    __SYNTHETIC_DEMO__: JSON.stringify(process.env.SYNTHETIC_DEMO === '1'),
    __FORECAST_STALE_HOURS__: JSON.stringify(staleThresholdHours(process.env.FORECAST_STALE_HOURS)),
  },
  test: {
    environment: 'jsdom',
  },
}))
