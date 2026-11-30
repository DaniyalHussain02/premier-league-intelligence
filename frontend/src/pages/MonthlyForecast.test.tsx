import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import { monthlyForecastExamples } from '../lib/monthlyForecastDemo'
import { parseMonthlyForecast, parsePrivateForecast } from '../lib/monthlyForecast'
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
  const input = screen.getByLabelText('Import F01 or F06 JSON snapshots')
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
  fireEvent.change(screen.getByLabelText('Import F01 or F06 JSON snapshots'), {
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
  const input = screen.getByLabelText('Import F01 or F06 JSON snapshots')
  const newest = localFile(JSON.stringify(fixture(0)))
  fireEvent.change(input, { target: { files: [localFile(JSON.stringify(fixture(1))), newest] } })
  expect(await screen.findByText('2 private snapshots loaded')).toBeTruthy()
  expect(screen.getByRole('columnheader', { name: 'Change in expected final points' })).toBeTruthy()
  fireEvent.change(input, { target: { files: [newest] } })
  expect((await screen.findByRole('alert')).textContent).toContain('already loaded')
  expect(screen.getAllByRole('rowheader')).toHaveLength(20)
})

function conditionalFixture(index: number) {
  const { clubs, matches_retrieved_at, standings_retrieved_at, schema_version, ...metadata } = fixture(index)
  return {
    ...metadata,
    schema: schema_version === 1 ? 'f06-conditional-ranking-v1' : '',
    matches_observed_at: matches_retrieved_at.replace('+00:00', 'Z'),
    standings_observed_at: standings_retrieved_at,
    assumptions: {
      points_adjustments: 0,
      ranking_criteria: ['earned_points', 'goal_difference', 'goals_scored'],
      shared_positions: 'Retained',
      event_bounds: 'All trials',
      top_four: 'Positions 1–4',
    },
    clubs: clubs.map(({ club_id, name }, i) => {
      const position = i + 1
      const tied = index === 0 && position <= 2
      const count = tied ? 7500 : 10000
      const position_distribution = [{ first: position, last: position, trials: count, probability: count / 10000 }]
      if (tied) position_distribution.push({ first: 1, last: 2, trials: 2500, probability: 0.25 })
      return {
        club_id, name, position_distribution,
        probability_bounds: {
          title: { lower: position === 1 ? count / 10000 : 0, upper: position === 1 ? 1 : tied ? 0.25 : 0 },
          top_four: { lower: Number(position <= 4), upper: Number(position <= 4) },
          relegation: { lower: Number(position >= 18), upper: Number(position >= 18) },
        },
      }
    }).reverse(),
  }
}

type ConditionalFixture = ReturnType<typeof conditionalFixture>

test.each([
  ['scheme', (value) => { value.schema = 'f06-conditional-ranking-v2' }],
  ['roster', (value) => { value.clubs.pop() }],
  ['duplicate club ID', (value) => { value.clubs[0].club_id = value.clubs[1].club_id }],
  ['trial count', (value) => { value.clubs[0].position_distribution[0].trials = 9999 }],
  ['position range', (value) => { value.clubs[0].position_distribution[0].last = 21 }],
  ['probability bounds', (value) => { value.clubs[0].probability_bounds.relegation.lower = 0.9 }],
] satisfies [string, (value: ConditionalFixture) => void][])('rejects invalid F06 %s', (_, change) => {
  const value = conditionalFixture(0)
  change(value)
  expect(() => parsePrivateForecast(JSON.stringify(value))).toThrow()
})

test.each([
  ['matches timestamp', (value) => { value.matches_observed_at = '2026-11-01T11:59:59.999999Z' }],
  ['standings timestamp', (value) => { value.standings_observed_at = '2026-11-01T12:00:00.000001Z' }],
  ['season', (value) => {
    value.season = '2027-2028'
    value.matches_observed_at = value.matches_observed_at.replace('2026', '2027')
    value.standings_observed_at = value.standings_observed_at.replace('2026', '2027')
  }],
  ['fixture counts', (value) => { value.completed_fixtures--; value.remaining_fixtures++ }],
  ['club IDs', (value) => { value.clubs[0].club_id = 'other-club' }],
  ['historical provenance', (value) => { value.history[0].sha256 = 'c'.repeat(64) }],
  ['model configuration', (value) => { value.poisson.baseline_goals = 1.4 }],
  ['simulation configuration', (value) => { value.simulation.seed++ }],
] satisfies [string, (value: ConditionalFixture) => void][])('does not pair different %s', (_, change) => {
  const points = parsePrivateForecast(JSON.stringify(fixture(0)))
  const value = conditionalFixture(0)
  const matching = parsePrivateForecast(JSON.stringify(value))
  expect(matching.snapshot.pairingKey).toBe(points.snapshot.pairingKey)
  change(value)
  const different = parsePrivateForecast(JSON.stringify(value))
  expect(different.snapshot.pairingKey).not.toBe(points.snapshot.pairingKey)
})

test('shows conditional bounds, shared positions and changes across matched forecasts', async () => {
  const { rerender } = render(<MonthlyForecast />)
  const input = screen.getByLabelText('Import F01 or F06 JSON snapshots')
  const add = (...values: unknown[]) => fireEvent.change(input, {
    target: { files: values.map((value) => localFile(JSON.stringify(value))) },
  })
  add(conditionalFixture(0))
  expect(await screen.findByText(/0 of 1 F06 snapshots matched/)).toBeTruthy()
  expect(screen.queryByRole('table')).toBeNull()
  add(fixture(0), fixture(1), conditionalFixture(1))
  expect(await screen.findByText(/2 of 2 F06 snapshots matched/)).toBeTruthy()
  const row = screen.getByRole('rowheader', { name: 'Amber FC' }).closest('tr')!
  expect(within(row).getByText('75.00%–100.00%')).toBeTruthy()
  expect(within(row).getByText('100.00%')).toBeTruthy()

  rerender(<MonthlyForecast view="clubs" />)
  const distribution = screen.getByRole('region', { name: 'Finishing-position distribution' })
  expect(within(distribution).getByRole('rowheader', { name: '1–2 (shared)' })).toBeTruthy()
  expect(within(distribution).getByText('25.00%')).toBeTruthy()

  rerender(<MonthlyForecast view="history" />)
  const comparison = screen.getByRole('region', { name: 'Probability comparison by club' })
  const amber = within(comparison).getByRole('rowheader', { name: 'Amber FC' }).closest('tr')!
  expect(within(amber).getByText('100.00% → 75.00%–100.00%')).toBeTruthy()
  expect(within(amber).getByText('-25 to 0 pp')).toBeTruthy()
})
