import type { MonthlyForecastSnapshot } from './monthlyForecast'

// The examples are wholly fictional.
const names = [
  'Amber', 'Birch', 'Cedar', 'Dale', 'Elm', 'Fern', 'Glade', 'Hazel', 'Ivy', 'Juniper',
  'Kestrel', 'Larch', 'Maple', 'Nettle', 'Oak', 'Pine', 'Quarry', 'Rowan', 'Spruce', 'Thorn',
]

function example(month: '10' | '11', played: number): MonthlyForecastSnapshot {
  const date = `2026-${month}-01T12:00:00+00:00`
  const completed = played * 10

  return {
    schema_version: 1,
    season: '2026-2027',
    matches_retrieved_at: date,
    standings_retrieved_at: date,
    completed_fixtures: completed,
    remaining_fixtures: 380 - completed,
    clubs: names.map((name, index) => {
      const change = month === '11' ? 2 - index % 5 : 0
      const expected = 82 - 2.5 * index + change
      return {
        club_id: name.toLowerCase(),
        name: `${name} FC`,
        games_played: played,
        remaining_games: 38 - played,
        earned_points: 2 * played - 1 - Math.floor(index / 2) + change,
        expected_final_earned_points: expected,
        points_p05: Math.floor(expected - 9),
        points_p95: Math.ceil(expected + 9),
      }
    }),
  }
}

export const monthlyForecastExamples = [example('11', 10), example('10', 6)]
