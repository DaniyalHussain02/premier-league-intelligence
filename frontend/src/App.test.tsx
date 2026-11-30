import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'
import { loadBacktestIndex, loadHistory } from './lib/dataClient'

vi.mock('./lib/dataClient', () => ({
  loadHistoricalReplay: vi.fn(() => Promise.resolve({ status: "unavailable" })),
  loadSeasonIndex: vi.fn(() => Promise.resolve({ status: 'unavailable' })),
  loadLatestManifest: vi.fn(),
  loadLatestSnapshot: vi.fn(),
  loadHistory: vi.fn(),
  loadBacktestIndex: vi.fn(() => Promise.resolve({ status: 'unavailable' })),
}))

afterEach(() => {
  cleanup()
  history.replaceState(null, '', '/')
  vi.clearAllMocks()
})

test('renders the dashboard heading', async () => {
  render(<App />)
  expect(screen.getByRole('heading', {
    level: 1,
    name: 'Football Intelligence',
  })).toBeTruthy()
  expect(await screen.findByText(/verified replay data is unavailable/i)).toBeTruthy()
})

test('loads forecast history and retrospective evaluation only when their views open', async () => {
  render(<App />)
  expect(loadHistory).not.toHaveBeenCalled()
  expect(loadBacktestIndex).not.toHaveBeenCalled()
  const navigate = (hash: string) => act(() => {
    history.replaceState(null, '', hash)
    window.dispatchEvent(new HashChangeEvent('hashchange'))
  })
  navigate('#demo-history')
  expect(await screen.findByRole('heading', { name: 'Forecast history' })).toBeTruthy()
  expect(loadBacktestIndex).not.toHaveBeenCalled()
  navigate('#methodology')
  expect(await screen.findByRole('heading', { name: 'Retrospective evaluation' })).toBeTruthy()
  expect(await screen.findByText('Retrospective reports could not be loaded.')).toBeTruthy()
  expect(screen.queryByRole('heading', { name: 'Forecast history' })).toBeNull()
})

test('opens the local import view alongside the historical dashboard', async () => {
  history.replaceState(null, '', '#monthly')
  render(<App />)
  expect(screen.getByRole('link', { name: 'Monthly forecasts' }).getAttribute('aria-current')).toBe('page')
  expect(await screen.findByLabelText('Import F01 JSON snapshots')).toBeTruthy()
  expect(screen.getByRole('link', { name: 'Season predictions' })).toBeTruthy()
})
