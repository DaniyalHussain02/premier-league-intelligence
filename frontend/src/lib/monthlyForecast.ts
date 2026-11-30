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
  requireValid(!!value && typeof value === 'object' && !Array.isArray(value), 'Invalid forecast object.')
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

function parseClubIdentity({ club_id, name }: Record<string, unknown>) {
  requireValid(typeof club_id === 'string' && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(club_id) &&
    club_id.length <= 64 && typeof name === 'string' && name.trim() === name &&
    name.length > 0 && name.length <= 150 && !/[\p{Cc}\p{Cf}]/u.test(name), 'Invalid club identity.')
  return { club_id, name }
}

function parseClub(value: unknown): MonthlyForecastClub {
  const row = object(value)
  const { club_id, name } = parseClubIdentity(row)
  const { games_played, remaining_games, earned_points, expected_final_earned_points, points_p05, points_p95 } = row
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

function parseObservation(data: Record<string, unknown>, matchesAt: unknown, standingsAt: unknown) {
  const { season, model_version, history, elo, poisson, simulation, completed_fixtures, remaining_fixtures, clubs } = data
  requireValid(model_version === 'poisson-elo-v1', 'Unsupported forecast model.')
  requireValid(typeof season === 'string' && /^20\d{2}-20\d{2}$/.test(season) &&
    Number(season.slice(5)) === Number(season.slice(0, 4)) + 1, 'Invalid forecast season.')
  const matches = utcTimestamp(matchesAt)
  const standings = utcTimestamp(standingsAt)
  requireValid(matches >= `${season.slice(0, 4)}-07-01` &&
    standings < `${season.slice(5)}-07-01` && matches <= standings, 'Forecast dates are inconsistent with the season.')
  const { trials, batch_size, seed } = object(simulation)
  const { initial_rating, home_advantage, scale, k_factor } = object(elo)
  const { baseline_goals, strength_sensitivity } = object(poisson)
  requireValid(trials === 10_000 && number(batch_size, 1, 512) && number(seed, 0, Number.MAX_SAFE_INTEGER) &&
    number(initial_rating, 1, 10_000, false) && number(home_advantage, 0, 400, false) &&
    number(scale, 1, 2000, false) && number(k_factor, 1, 100, false) &&
    number(baseline_goals, 0.05, 8, false) && number(strength_sensitivity, 0, 1, false),
  'Invalid model or simulation configuration.')
  requireValid(Array.isArray(history) && history.length === 4 && history.every((value, index) => {
    const entry = object(value)
    const year = 2021 + index
    return entry.season === `${year}-${String(year + 1).slice(2)}` &&
      typeof entry.revision === 'string' && /^[a-f0-9]{40}$/.test(entry.revision) &&
      typeof entry.sha256 === 'string' && /^[a-f0-9]{64}$/.test(entry.sha256)
  }), 'Invalid historical metadata.')
  requireValid(number(completed_fixtures, 0, 380) && remaining_fixtures === 380 - completed_fixtures &&
    Array.isArray(clubs) && clubs.length === 20, 'Invalid league fixture or club count.')
  const provenance = history.map((value) => {
    const { season, revision, sha256 } = object(value)
    return { season, revision, sha256 }
  })
  const metadata = { season, matches, standings, completed_fixtures, remaining_fixtures, model_version,
    history: provenance, elo: { initial_rating, home_advantage, scale, k_factor },
    poisson: { baseline_goals, strength_sensitivity }, simulation: { trials, batch_size, seed } }
  return { metadata, clubs }
}

export type ParsedMonthlyForecast = MonthlyForecastSnapshot & { pairingKey: string }

function pairingKey(metadata: ReturnType<typeof parseObservation>['metadata'], clubs: { club_id: string }[]) {
  return JSON.stringify([metadata, clubs.map((club) => club.club_id).sort()])
}

function parseJson(text: string) {
  let data: unknown
  try {
    data = JSON.parse(text)
  } catch {
    throw new Error('Invalid JSON.')
  }
  return object(data)
}

function parsePoints(data: Record<string, unknown>): ParsedMonthlyForecast {
  const { schema_version, source, scope, elo_order, matches_retrieved_at, standings_retrieved_at } = data
  requireValid(schema_version === 1 && source === 'football-data.org' &&
    typeof scope === 'string' && scope.trim() && typeof elo_order === 'string' && elo_order.trim(),
  'Unsupported F01 snapshot schema.')
  const { metadata, clubs } = parseObservation(data, matches_retrieved_at, standings_retrieved_at)
  const { season, matches, standings, completed_fixtures, remaining_fixtures } = metadata
  const rows = clubs.map(parseClub)
  requireValid(new Set(rows.map((club) => club.club_id)).size === 20 &&
    new Set(rows.map((club) => club.name.normalize('NFKC').toLowerCase())).size === 20, 'Duplicate club identity.')
  requireValid(rows.reduce((sum, club) => sum + club.games_played, 0) === 2 * completed_fixtures &&
    number(rows.reduce((sum, club) => sum + club.earned_points, 0), 2 * completed_fixtures, 3 * completed_fixtures),
  'Club totals do not reconcile with the fixture count.')
  return { schema_version, season, matches_retrieved_at: matches, standings_retrieved_at: standings,
    completed_fixtures, remaining_fixtures, clubs: rows, pairingKey: pairingKey(metadata, rows) }
}

export function parseMonthlyForecast(text: string) {
  return parsePoints(parseJson(text))
}

export function combineMonthlyForecasts<T extends MonthlyForecastSnapshot>(snapshots: T[]) {
  if (snapshots.length === 0) return []
  const first = snapshots[0]
  const ids = new Set(first.clubs.map((club) => club.club_id))
  requireValid(snapshots.every((snapshot) => snapshot.season === first.season &&
    snapshot.clubs.every((club) => ids.has(club.club_id))), 'Import snapshots from the same season with the same club IDs.')
  requireValid(new Set(snapshots.map((snapshot) => snapshot.matches_retrieved_at)).size === snapshots.length,
    'A snapshot with that forecast timestamp is already loaded.')
  return [...snapshots].sort((a, b) => b.matches_retrieved_at.localeCompare(a.matches_retrieved_at))
}

export const rankingEvents = [
  { id: 'title', label: 'Title', first: 1, last: 1 },
  { id: 'top_four', label: 'Top four', first: 1, last: 4 },
  { id: 'relegation', label: 'Relegation', first: 18, last: 20 },
] as const

export interface ProbabilityBounds { lower: number; upper: number }
interface PositionRange { first: number; last: number; trials: number }

export interface ConditionalClub {
  position_distribution: PositionRange[]
  probability_bounds: Record<(typeof rankingEvents)[number]['id'], ProbabilityBounds>
}

export interface ConditionalSnapshot {
  pairingKey: string
  trials: number
  clubs: Map<string, ConditionalClub>
}

function parseConditional(data: Record<string, unknown>): ConditionalSnapshot {
  const assumptions = object(data.assumptions)
  const criteria = assumptions.ranking_criteria
  requireValid(data.schema === 'f06-conditional-ranking-v1' &&
    typeof data.scope === 'string' && data.scope.trim() &&
    assumptions.points_adjustments === 0 && Array.isArray(criteria) &&
    criteria.length === 3 && criteria[0] === 'earned_points' && criteria[1] === 'goal_difference' &&
    criteria[2] === 'goals_scored' && [assumptions.shared_positions, assumptions.event_bounds, assumptions.top_four]
      .every((value) => typeof value === 'string' && value.trim()),
  'Unsupported F06 schema or assumptions.')
  const { metadata, clubs } = parseObservation(data, data.matches_observed_at, data.standings_observed_at)
  const { trials } = metadata.simulation
  const roster = new Map<string, ConditionalClub>()
  const rangeCounts = new Map<number, number>()

  for (const value of clubs) {
    const club = object(value)
    const { club_id } = parseClubIdentity(club)
    requireValid(!roster.has(club_id), 'Duplicate F06 club ID.')
    const entries = club.position_distribution
    requireValid(Array.isArray(entries) && entries.length > 0 && entries.length <= 210, 'Invalid F06 position distribution.')
    const seen = new Set<number>()
    const position_distribution = entries.map((entry) => {
      const { first, last, trials: count, probability } = object(entry)
      requireValid(number(first, 1, 20) && number(last, first, 20) && number(count, 1, trials) &&
        probability === count / trials, 'Invalid F06 position range or trial probability.')
      const key = first * 21 + last
      requireValid(!seen.has(key), 'Duplicate F06 position range.')
      seen.add(key)
      rangeCounts.set(key, (rangeCounts.get(key) ?? 0) + count)
      return { first, last, trials: count }
    }).sort((a, b) => a.first - b.first || a.last - b.last)
    requireValid(position_distribution.reduce((sum, span) => sum + span.trials, 0) === trials,
      'F06 position counts must cover every trial.')
    const reported = object(club.probability_bounds)
    const probability_bounds = {} as ConditionalClub['probability_bounds']
    for (const { id, first, last } of rankingEvents) {
      const { lower, upper } = object(reported[id])
      const definite = position_distribution.reduce((sum, span) =>
        sum + (first <= span.first && span.last <= last ? span.trials : 0), 0)
      const possible = position_distribution.reduce((sum, span) =>
        sum + (span.first <= last && span.last >= first ? span.trials : 0), 0)
      requireValid(lower === definite / trials && upper === possible / trials, 'F06 probability bounds disagree with trial counts.')
      probability_bounds[id] = { lower, upper }
    }
    roster.set(club_id, { position_distribution, probability_bounds })
  }

  const slots = Array<number>(20).fill(0)
  for (const [key, count] of rangeCounts) {
    const first = Math.floor(key / 21)
    const last = key % 21
    const size = last - first + 1
    requireValid(count % size === 0, 'F06 shared position counts do not reconcile.')
    for (let slot = first - 1; slot < last; slot++) slots[slot] += count / size
  }
  requireValid(slots.every((count) => count === trials), 'F06 league position counts do not cover every trial.')

  return { pairingKey: pairingKey(metadata, [...roster.keys()].map((club_id) => ({ club_id }))),
    trials, clubs: roster }
}

export function parsePrivateForecast(text: string) {
  const data = parseJson(text)
  return 'schema' in data
    ? { kind: 'conditional' as const, snapshot: parseConditional(data) }
    : { kind: 'points' as const, snapshot: parsePoints(data) }
}
