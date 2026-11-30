import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import HistoricalDashboard from './HistoricalDashboard'
import { loadHistoricalReplay } from '../lib/dataClient'
import type { HistoricalReplay } from '../lib/types'

function document(): HistoricalReplay {
  const revision = '9ee7a0c351805c99cc334478a9bf04b7d0432fec'
  const root = `https://github.com/openfootball/england/blob/${revision}`
  return {
    schema_version: 1,
    season: '2024-25',
    label: 'Conditional retrospective replay using assumed result availability and eventual fixture pairings.',
    limitations: ['Archive dates', 'Eventual pairings', 'Earned points only'],
    source: {
      name: 'OpenFootball England', revision, data_url: `${root}/2024-25/1-premierleague.txt`,
      license: 'CC0-1.0', license_url: `${root}/LICENSE.md`,
      r04_scientific_sha256: 'e89eba7b1fc1495433962fe5cd013dabe04456507628c6748d39d8584443d3a6',
    },
    checkpoints: ['2024-10-01', '2025-01-01', '2025-04-01'].flatMap((date, i) =>
      ([2, 7] as const).map((buffer_days) => ({
        date, buffer_days, clubs: Array.from({ length: 20 }, (_, club) => ({
          club_id: `club-${club}`, name: `Test club ${club}`, played: 10 + i,
          checkpoint_earned_points: 20, expected_final_earned_points: 58 + i + buffer_days,
          points_p05: 50 + club, points_p95: 80, final_archive_earned_points: 65,
        })),
      }))),
  }
}

function respond(value: unknown) {
  const fetch = vi.fn(async () => new Response(JSON.stringify(value), {
    headers: { 'content-type': 'application/json' },
  }))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('orders all six season tables by expected points without assigning ranks', async () => {
  const fixture = document()
  for (const run of fixture.checkpoints) run.clubs[5].expected_final_earned_points += 4
  const fetch = respond(fixture)
  render(<HistoricalDashboard />)
  await screen.findByRole('table')
  expect(fetch).toHaveBeenCalledWith('/data/research/replay-2024-25.json',
    expect.objectContaining({ mode: 'same-origin', credentials: 'omit', redirect: 'error' }))
  expect(screen.getByText(/not predicted ranks/i)).toBeTruthy()
  expect(screen.queryByRole('img')).toBeNull()
  for (const run of fixture.checkpoints) {
    fireEvent.change(screen.getByLabelText('Checkpoint'), { target: { value: run.date } })
    fireEvent.change(screen.getByLabelText('Assumed result delay'), { target: { value: run.buffer_days } })
    const rows = within(screen.getByRole('table')).getAllByRole('row')
    expect(rows).toHaveLength(21)
    expect(within(rows[1]).getByRole('rowheader').textContent).toBe('Test club 5')
    const club = run.clubs[5]
    expect(within(rows[1]).getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
      club.expected_final_earned_points.toFixed(1), '55–80', String(club.played), '20', '65',
    ])
  }
})

test('club history compares both assumptions across all three checkpoints', async () => {
  const fixture = document()
  respond(fixture)
  render(<HistoricalDashboard view="clubs" />)
  await screen.findByRole('table')
  fireEvent.change(screen.getByLabelText('Club'), { target: { value: 'club-5' } })
  const history = screen.getByRole('img', { name: /over three checkpoints for Test club 5/ })
  expect(history.querySelectorAll('polyline')).toHaveLength(2)
  expect(history.querySelectorAll('circle')).toHaveLength(6)
  const rows = within(screen.getByRole('table')).getAllByRole('row').slice(1)
  expect(rows.map((row) => within(row).getAllByRole('cell')[3].textContent))
    .toEqual(fixture.checkpoints.map((run) => run.clubs[5].expected_final_earned_points.toFixed(1)))
  const interval = screen.getByRole('img', { name: /Test club 5, 5th to 95th percentile/ })
  expect(Number(interval.querySelector('.replay-band')?.getAttribute('x1')))
    .toBeCloseTo(35 + 55 / 114 * 250)
  expect(Number(interval.querySelector('.replay-final')?.getAttribute('x1')))
    .toBeCloseTo(35 + 65 / 114 * 250)
})

test('model performance compares MAE for each delay and plots the selected checkpoint', async () => {
  const fixture = document()
  respond(fixture)
  render(<HistoricalDashboard view="performance" />)
  await screen.findByRole('table')
  const rows = within(screen.getByRole('table')).getAllByRole('row').slice(1)
  expect(rows.flatMap((row) => within(row).getAllByRole('cell').map((cell) => cell.textContent)))
    .toEqual(fixture.checkpoints.map((run) => Math.abs(run.clubs[0].expected_final_earned_points - 65).toFixed(1)))
  fireEvent.change(screen.getByLabelText('Assumed result delay'), { target: { value: 7 } })
  const scatter = screen.getByRole('img', { name: /Expected versus final earned points/ })
  expect(scatter.querySelectorAll('circle')).toHaveLength(20)
  expect(Number(scatter.querySelector('.selected')?.getAttribute('cy')))
    .toBeCloseTo(260 - fixture.checkpoints[1].clubs[0].expected_final_earned_points / 114 * 250)
})

test.each([
  { change: (d: HistoricalReplay) => { d.checkpoints.pop() }, name: 'missing checkpoint' },
  { change: (d: HistoricalReplay) => { d.source.data_url = 'https://elsewhere.invalid/' }, name: 'unexpected attribution URL' },
  { change: (d: HistoricalReplay) => { d.checkpoints[2].clubs[0].name = 'Changed club' }, name: 'inconsistent roster' },
  { change: (d: HistoricalReplay) => { d.checkpoints[0].clubs[0].points_p05 = 81 }, name: 'reversed interval' },
  { change: (d: HistoricalReplay) => { Object.assign(d.checkpoints[0].clubs[0], { predicted_rank: 1 }) }, name: 'unapproved fields' },
])('rejects $name', async ({ change }) => {
  const fixture = document()
  change(fixture)
  respond(fixture)
  expect(await loadHistoricalReplay()).toEqual({ status: 'unavailable' })
})
