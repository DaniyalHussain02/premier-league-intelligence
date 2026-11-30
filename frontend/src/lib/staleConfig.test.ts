// @vitest-environment node
import { resolveConfig } from 'vite'
import { afterEach, expect, test, vi } from 'vitest'

afterEach(() => vi.unstubAllEnvs())

test.each([
  ['12.5', '12.5'],
  [undefined, '168'],
  ['invalid-config-marker', '168'],
  ['0', '168'],
])('embeds only the validated stale threshold for %s', async (value, expected) => {
  vi.stubEnv('FORECAST_STALE_HOURS', value)
  vi.stubEnv('SYNTHETIC_DEMO', undefined)
  vi.stubEnv('VITE_FORECAST_STALE_HOURS', '99')
  vi.stubEnv('UNRELATED_BUILD_SETTING', 'unrelated-test-marker')

  const config = await resolveConfig({ logLevel: 'silent' }, 'build', 'production', 'production')
  expect(config.define).toEqual({ __FORECAST_STALE_HOURS__: expected, __SYNTHETIC_DEMO__: 'false', __HISTORICAL_REPLAY__: 'true' })
  expect(config.env).not.toHaveProperty('UNRELATED_BUILD_SETTING')
  expect(config.env).not.toHaveProperty('VITE_FORECAST_STALE_HOURS')
})

test('keeps the existing Pages demo build synthetic-only unless replay is explicitly enabled', async () => {
  vi.stubEnv('SYNTHETIC_DEMO', '1')
  vi.stubEnv('HISTORICAL_REPLAY', undefined)
  const config = await resolveConfig({ logLevel: 'silent' }, 'build', 'production', 'production')
  expect(config.define?.__HISTORICAL_REPLAY__).toBe('false')
})

test('can enable replay while retaining the synthetic demo label on the separate views', async () => {
  vi.stubEnv('SYNTHETIC_DEMO', '1')
  vi.stubEnv('HISTORICAL_REPLAY', '1')
  const config = await resolveConfig({ logLevel: 'silent' }, 'build', 'production', 'production')
  expect(config.define?.__HISTORICAL_REPLAY__).toBe('true')
  expect(config.define?.__SYNTHETIC_DEMO__).toBe('true')
})
