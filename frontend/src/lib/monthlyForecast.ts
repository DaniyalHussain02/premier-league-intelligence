export interface MonthlyForecastClub {
  club_id: string
  name: string
  games_played: number
  remaining_games: number
  earned_points: number
  expected_final_earned_points: number
  points_p05: number
  points_p95: number
}

export interface MonthlyForecastSnapshot {
  schema_version: 1
  season: string
  matches_retrieved_at: string
  standings_retrieved_at: string
  completed_fixtures: number
  remaining_fixtures: number
  clubs: MonthlyForecastClub[]
}

function requireValid(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message)
}

function object(value: unknown): Record<string, unknown> {
  requireValid(!!value && typeof value === 'object' && !Array.isArray(value), 'Invalid F01 object.')
  return value as Record<string, unknown>
}

function number(value: unknown, min: number, max: number, integer = true): value is number {
  return typeof value === 'number' && Number.isFinite(value) &&
    (!integer || Number.isInteger(value)) && value >= min && value <= max
}

function utcTimestamp(value: unknown) {
  const match = typeof value === 'string' &&
    /^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,6}))?(?:Z|\+00:00)$/.exec(value)
  requireValid(match, 'Forecast dates must be UTC timestamps.')
  const millis = (match[2] ?? '').padEnd(3, '0').slice(0, 3)
  const timestamp = `${match[1]}.${millis}Z`
  const date = new Date(timestamp)
  requireValid(Number.isFinite(date.getTime()) && date.toISOString() === timestamp, 'Invalid forecast date.')
  return `${match[1]}.${(match[2] ?? '').padEnd(6, '0')}Z`
}

function parseClub(value: unknown): MonthlyForecastClub {
  const { club_id, name, games_played, remaining_games, earned_points,
    expected_final_earned_points, points_p05, points_p95 } = object(value)
  requireValid(typeof club_id === 'string' && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(club_id) &&
    club_id.length <= 64 && typeof name === 'string' && name.trim() === name &&
    name.length > 0 && name.length <= 150 && !/[\p{Cc}\p{Cf}]/u.test(name), 'Invalid club identity.')
  requireValid(number(games_played, 0, 38) && remaining_games === 38 - games_played &&
    number(earned_points, 0, 3 * games_played) && earned_points !== 3 * games_played - 1,
  'Invalid club fixture counts or current earned points.')
  const max = earned_points + 3 * remaining_games
  requireValid(number(expected_final_earned_points, earned_points, max, false), 'Invalid expected final points.')
  requireValid(number(points_p05, earned_points, max) && number(points_p95, points_p05, max),
    'Invalid 90% simulation interval.')
  return { club_id, name, games_played, remaining_games, earned_points,
    expected_final_earned_points, points_p05, points_p95 }
}

export function parseMonthlyForecast(text: string): MonthlyForecastSnapshot {
  let data: unknown
  try {
    data = JSON.parse(text)
  } catch {
    throw new Error('Invalid JSON.')
  }
  const { schema_version, season, source, scope, elo_order, model_version, history, elo, poisson,
    simulation, matches_retrieved_at, standings_retrieved_at, completed_fixtures, remaining_fixtures, clubs } = object(data)
  requireValid(schema_version === 1 && source === 'football-data.org' &&
    typeof scope === 'string' && scope.trim() && typeof elo_order === 'string' && elo_order.trim() &&
    model_version === 'poisson-elo-v1', 'Unsupported F01 snapshot schema.')
  requireValid(typeof season === 'string' && /^20\d{2}-20\d{2}$/.test(season) &&
    Number(season.slice(5)) === Number(season.slice(0, 4)) + 1, 'Invalid forecast season.')
  const matches = utcTimestamp(matches_retrieved_at)
  const standings = utcTimestamp(standings_retrieved_at)
  requireValid(matches >= `${season.slice(0, 4)}-07-01` &&
    standings < `${season.slice(5)}-07-01` && matches <= standings, 'Forecast dates are inconsistent with the season.')
  const { trials, batch_size, seed } = object(simulation)
  const { initial_rating, home_advantage, scale, k_factor } = object(elo)
  const { baseline_goals, strength_sensitivity } = object(poisson)
  requireValid(trials === 10_000 && number(batch_size, 1, 512) && number(seed, 0, Number.MAX_SAFE_INTEGER) &&
    number(initial_rating, 1, 10_000, false) && number(home_advantage, 0, 400, false) &&
    number(scale, 1, 2000, false) && number(k_factor, 1, 100, false) &&
    number(baseline_goals, 0.05, 8, false) && number(strength_sensitivity, 0, 1, false),
  'Invalid F01 model or simulation configuration.')
  requireValid(Array.isArray(history) && history.length === 4 && history.every((value, index) => {
    const entry = object(value)
    const year = 2021 + index
    return entry.season === `${year}-${String(year + 1).slice(2)}` &&
      typeof entry.revision === 'string' && /^[a-f0-9]{40}$/.test(entry.revision) &&
      typeof entry.sha256 === 'string' && /^[a-f0-9]{64}$/.test(entry.sha256)
  }), 'Invalid F01 historical metadata.')
  requireValid(number(completed_fixtures, 0, 380) && remaining_fixtures === 380 - completed_fixtures &&
    Array.isArray(clubs) && clubs.length === 20, 'Invalid league fixture or club count.')
  const rows = clubs.map(parseClub)
  requireValid(new Set(rows.map((club) => club.club_id)).size === 20 &&
    new Set(rows.map((club) => club.name.normalize('NFKC').toLowerCase())).size === 20, 'Duplicate club identity.')
  requireValid(rows.reduce((sum, club) => sum + club.games_played, 0) === 2 * completed_fixtures &&
    number(rows.reduce((sum, club) => sum + club.earned_points, 0), 2 * completed_fixtures, 3 * completed_fixtures),
  'Club totals do not reconcile with the fixture count.')
  return { schema_version, season, matches_retrieved_at: matches, standings_retrieved_at: standings,
    completed_fixtures, remaining_fixtures, clubs: rows }
}

export function combineMonthlyForecasts(snapshots: MonthlyForecastSnapshot[]) {
  const first = snapshots[0]
  const ids = new Set(first.clubs.map((club) => club.club_id))
  requireValid(snapshots.every((snapshot) => snapshot.season === first.season &&
    snapshot.clubs.every((club) => ids.has(club.club_id))), 'Import snapshots from the same season with the same club IDs.')
  requireValid(new Set(snapshots.map((snapshot) => snapshot.matches_retrieved_at)).size === snapshots.length,
    'A snapshot with that forecast timestamp is already loaded.')
  return [...snapshots].sort((a, b) => b.matches_retrieved_at.localeCompare(a.matches_retrieved_at))
}
