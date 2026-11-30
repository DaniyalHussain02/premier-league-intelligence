import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import { monthlyForecastExamples } from '../lib/monthlyForecastDemo'
import { parseMonthlyForecast } from '../lib/monthlyForecast'
import MonthlyForecast from './MonthlyForecast'

afterEach(cleanup)

function fixture(index: number) {
  return {
    ...monthlyForecastExamples[index],
    source: 'football-data.org',
    scope: 'Fictional test fixture',
    elo_order: 'Archive date then kickoff',
    history: ['2021-22', '2022-23', '2023-24', '2024-25'].map((season) => ({
      season, revision: 'a'.repeat(40), sha256: 'b'.repeat(64),
    })),
    model_version: 'poisson-elo-v1',
    elo: { initial_rating: 1500, scale: 400, home_advantage: 60, k_factor: 20 },
    poisson: { baseline_goals: 1.35, strength_sensitivity: 0.5 },
    simulation: { trials: 10000, batch_size: 250, seed: 1 },
    clubs: monthlyForecastExamples[index].clubs.map((club) => ({ ...club })),
  }
}

function localFile(contents: string) {
  const file = new File([contents], 'forecast.json', { type: 'application/json' })
  Object.defineProperty(file, 'text', { value: async () => contents })
  return file
}

test('compares imported snapshots by club and clears private data', async () => {
  const earlier = fixture(1)
  earlier.clubs.reverse()
  const { rerender } = render(<MonthlyForecast />)
  const input = screen.getByLabelText('Import F01 JSON snapshots')
  fireEvent.change(input, { target: { files: [localFile(JSON.stringify(earlier))] } })
  expect(await screen.findByText('1 private snapshot loaded')).toBeTruthy()
  expect(screen.getByRole('rowheader', { name: 'Amber FC' })).toBeTruthy()
  expect(screen.queryByText(/synthetic snapshots/i)).toBeNull()
  expect(screen.queryByRole('columnheader', { name: 'Change in expected final points' })).toBeNull()

  rerender(<MonthlyForecast view="history" />)
  expect(screen.getByText(/import one more snapshot/i)).toBeTruthy()
  fireEvent.change(input, { target: { files: [localFile(JSON.stringify(fixture(0)))] } })
  await screen.findByRole('columnheader', { name: 'Change in expected final points' })
  expect(screen.getAllByRole('rowheader')).toHaveLength(20)
  const row = screen.getByRole('rowheader', { name: 'Amber FC' }).closest('tr')!
  const cells = () => within(row).getAllByRole('cell').map((cell) => cell.textContent)
  expect(cells()).toEqual(['21', '84.0', '75–93', '11', '82.0', '73–91', '+2.0'])
  fireEvent.change(screen.getByLabelText('Forecast date'), { target: { value: '1' } })
  expect(cells()).toEqual(['11', '82.0', '73–91', '21', '84.0', '75–93', '-2.0'])
  fireEvent.change(screen.getByLabelText('Compare with'), { target: { value: '' } })
  expect(cells()).toEqual(['11', '82.0', '73–91'])

  rerender(<MonthlyForecast view={null} />)
  rerender(<MonthlyForecast view="forecast" />)
  expect(screen.getByText('100 of 380 fixtures played')).toBeTruthy()
  expect(screen.getByText('Amber FC · 84.0 pts')).toBeTruthy()

  rerender(<MonthlyForecast view="clubs" />)
  expect(screen.getByRole('heading', { name: 'Amber FC forecast history' })).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Club'), { target: { value: 'birch' } })
  expect(screen.getByRole('heading', { name: 'Birch FC forecast history' })).toBeTruthy()
  expect(screen.getByRole('rowheader', { name: '1 Oct 2026' })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Clear private snapshots' }))
  expect(screen.queryByRole('table')).toBeNull()
})

test('rejects a batch containing a malformed file before displaying any imported data', async () => {
  render(<MonthlyForecast />)
  fireEvent.change(screen.getByLabelText('Import F01 JSON snapshots'), {
    target: { files: [localFile(JSON.stringify(fixture(0))), localFile('{')] },
  })
  expect((await screen.findByRole('alert')).textContent).toContain('File 2: Invalid JSON.')
  expect(screen.queryByText(/private snapshots? loaded/i)).toBeNull()
})

test.each([
  ['schema', (value) => { Object.assign(value, { schema_version: 2 }) }],
  ['date', (value) => { value.matches_retrieved_at = '2026-11-31T12:00:00Z' }],
  ['season', (value) => { value.season = '2027-2028' }],
  ['club identity', (value) => { value.clubs[1].club_id = value.clubs[0].club_id }],
  ['points', (value) => { value.clubs[0].earned_points = 31 }],
  ['interval', (value) => { value.clubs[0].points_p95 = value.clubs[0].points_p05 - 1 }],
] satisfies [string, (value: ReturnType<typeof fixture>) => void][])('rejects invalid %s', (_, change) => {
  const value = fixture(0)
  change(value)
  expect(() => parseMonthlyForecast(JSON.stringify(value))).toThrow()
})

test('imports multiple files together and rejects duplicate forecast timestamps', async () => {
  render(<MonthlyForecast view="history" />)
  const input = screen.getByLabelText('Import F01 JSON snapshots')
  const newest = localFile(JSON.stringify(fixture(0)))
  fireEvent.change(input, { target: { files: [localFile(JSON.stringify(fixture(1))), newest] } })
  expect(await screen.findByText('2 private snapshots loaded')).toBeTruthy()
  expect(screen.getByRole('columnheader', { name: 'Change in expected final points' })).toBeTruthy()
  fireEvent.change(input, { target: { files: [newest] } })
  expect((await screen.findByRole('alert')).textContent).toContain('already loaded')
  expect(screen.getAllByRole('rowheader')).toHaveLength(20)
})
