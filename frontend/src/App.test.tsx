import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'
import { loadBacktestIndex, loadHistoricalReplay } from './lib/dataClient'

vi.mock('./lib/dataClient', () => ({
  loadHistoricalReplay: vi.fn(() => Promise.resolve({ status: 'unavailable' })),
  loadBacktestIndex: vi.fn(() => Promise.resolve({ status: 'unavailable' })),
}))

afterEach(() => {
  cleanup()
  history.replaceState(null, '', '/')
  vi.clearAllMocks()
})

function navigate(hash: string) {
  act(() => {
    history.replaceState(null, '', hash)
    window.dispatchEvent(new HashChangeEvent('hashchange'))
  })
}

test('lands on the private import screen with the product navigation', () => {
  render(<App />)
  expect(screen.getByRole('heading', { level: 1, name: 'Football Intelligence' })).toBeTruthy()
  expect(screen.getByRole('heading', { level: 2, name: 'Season Forecast' })).toBeTruthy()
  expect(screen.getByLabelText('Import F01 or F06 JSON snapshots')).toBeTruthy()
  expect(screen.getAllByRole('link').map((link) => link.textContent)).toEqual([
    'Skip to content', 'Season Forecast', 'Club Analytics', 'Forecast History', 'Model Performance', 'Methodology',
  ])
})

test('opens private history without fetching data and keeps the replay under Model Performance', async () => {
  render(<App />)
  navigate('#history')
  expect(screen.getByText(/comparisons need two snapshots/i)).toBeTruthy()
  expect(loadHistoricalReplay).not.toHaveBeenCalled()
  expect(loadBacktestIndex).not.toHaveBeenCalled()

  navigate('#performance')
  expect(await screen.findByText(/verified replay data is unavailable/i)).toBeTruthy()
  navigate('#replay')
  expect(screen.getByRole('link', { name: 'Model Performance' }).getAttribute('aria-current')).toBe('page')
  expect(screen.getByRole('heading', { name: '2024/25 season predictions' })).toBeTruthy()

  navigate('#methodology')
  expect(await screen.findByRole('heading', { name: 'Retrospective evaluation' })).toBeTruthy()
  expect(await screen.findByText('Retrospective reports could not be loaded.')).toBeTruthy()
})
