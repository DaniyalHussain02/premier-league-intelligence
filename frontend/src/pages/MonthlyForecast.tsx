import { useState, type ChangeEvent } from 'react'
import { StatusBanner } from '../components/StatusBanner'
import { combineMonthlyForecasts, parsePrivateForecast, rankingEvents,
  type ConditionalClub, type ConditionalSnapshot, type ParsedMonthlyForecast,
  type MonthlyForecastClub, type MonthlyForecastSnapshot, type ProbabilityBounds } from '../lib/monthlyForecast'
import '../styles/replay.css'

const dateFormat = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
})

function snapshotLabel(snapshot: MonthlyForecastSnapshot, snapshots: MonthlyForecastSnapshot[]) {
  const timestamp = snapshot.matches_retrieved_at
  const day = timestamp.slice(0, 10)
  const date = dateFormat.format(new Date(timestamp))
  const sameDay = snapshots.filter((item) => item.matches_retrieved_at.startsWith(day))
  return sameDay.length > 1 ? `${date} · ${timestamp.slice(11, -1).replace(/\.0+$/, '')} UTC` : date
}

const signedPoints = new Intl.NumberFormat('en', {
  signDisplay: 'exceptZero', minimumFractionDigits: 1, maximumFractionDigits: 1,
})

function points(club: MonthlyForecastClub) {
  return [
    <td key="current">{club.earned_points}</td>,
    <td key="expected" className="expected-value">{club.expected_final_earned_points.toFixed(1)}</td>,
    <td key="interval">{club.points_p05}–{club.points_p95}</td>,
  ]
}

function percent(value: number) {
  return `${(value * 100).toFixed(2)}%`
}

function probabilityText({ lower, upper }: ProbabilityBounds) {
  return lower === upper ? percent(lower) : `${percent(lower)}–${percent(upper)}`
}

const signedPercentagePoints = new Intl.NumberFormat('en', {
  signDisplay: 'exceptZero', maximumFractionDigits: 2,
})

function probabilityChange(current: ProbabilityBounds, previous: ProbabilityBounds) {
  const lower = Math.round((current.lower - previous.upper) * 10000) / 100
  const upper = Math.round((current.upper - previous.lower) * 10000) / 100
  return lower === upper
    ? `${signedPercentagePoints.format(lower)} pp`
    : `${signedPercentagePoints.format(lower)} to ${signedPercentagePoints.format(upper)} pp`
}

const headings = { forecast: 'Season Forecast', clubs: 'Club Analytics', history: 'Forecast History' }
type PrivateView = keyof typeof headings

export default function MonthlyForecast({ view = 'forecast' }: { view?: PrivateView | null }) {
  const [library, setLibrary] = useState<{
    imported: ParsedMonthlyForecast[]; conditional: ConditionalSnapshot[]
  }>({ imported: [], conditional: [] })
  const { imported, conditional } = library
  const rankings = new Map(conditional.map((snapshot) => [snapshot.pairingKey, snapshot]))
  const matchedCount = imported.filter((snapshot) => rankings.has(snapshot.pairingKey)).length
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const latest = imported[0]

  async function importFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.currentTarget.files ?? [])
    event.currentTarget.value = ''
    if (files.length === 0) return

    setLoading(true)
    setError('')
    try {
      if (files.length + imported.length + conditional.length > 96) throw new Error('Load up to 96 forecast files at a time.')
      const points = [...imported]
      const probabilities = [...conditional]
      for (const [index, file] of files.entries()) {
        if (file.size > 512 * 1024) throw new Error(`File ${index + 1} exceeds 512 KiB.`)
        const text = await file.text().catch(() => { throw new Error(`File ${index + 1} could not be read.`) })
        try {
          const item = parsePrivateForecast(text)
          if (item.kind === 'points') points.push(item.snapshot)
          else probabilities.push(item.snapshot)
        } catch (reason) {
          throw new Error(`File ${index + 1}: ${reason instanceof Error ? reason.message : 'Invalid snapshot.'}`)
        }
      }
      const snapshots = combineMonthlyForecasts(points)
      if (snapshots.length > 48 || probabilities.length > 48) throw new Error('Load up to 48 snapshots of each type.')
      if (new Set(probabilities.map((snapshot) => snapshot.pairingKey)).size !== probabilities.length) {
        throw new Error('An F06 snapshot with that observation and model is already loaded.')
      }
      setLibrary({ imported: snapshots, conditional: probabilities })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Import failed.')
    } finally {
      setLoading(false)
    }
  }

  if (!view) return null

  return (
    <section className="historical-replay private-forecast" aria-labelledby="monthly-heading">
      <header className="replay-heading">
        <h2 id="monthly-heading">{headings[view]}</h2>
        {latest && <p>Private forecast · {latest.season.replace('-', '/')} · {snapshotLabel(latest, imported)}</p>}
      </header>
      <div className="panel forecast-import">
        {!latest && <>
          <h3>Open a private forecast</h3>
          <p>Choose an F01 forecast JSON file to see projected points and simulation intervals.
            Add a matching F06 file for conditional probabilities, or a second forecast from the same season to compare dates.</p>
          <p>Files stay in this tab’s memory and clear on reload.</p>
        </>}
        <div className="replay-controls">
          <label>Import F01 or F06 JSON snapshots
            <input type="file" accept=".json,application/json" multiple disabled={loading} onChange={importFiles} />
          </label>
          {(latest || conditional.length > 0) && <button type="button" disabled={loading} onClick={() => {
            setLibrary({ imported: [], conditional: [] })
            setError('')
          }}>Clear private snapshots</button>}
        </div>
        {latest && <p role="status">{imported.length} private {imported.length === 1 ? 'snapshot' : 'snapshots'} loaded</p>}
        {conditional.length > 0 && <p role="status">{matchedCount} of {conditional.length} F06 snapshots matched.
          {matchedCount < conditional.length && ' Unmatched F06 files need an F01 snapshot with identical observation and model metadata.'}</p>}
        {loading && <StatusBanner>Reading local snapshots…</StatusBanner>}
        {error && <p role="alert">{error}</p>}
      </div>
      {matchedCount > 0 && <p>Conditional estimates assume zero points adjustments. Top four means positions 1–4.</p>}
      {view === 'forecast' && latest && <SeasonForecast snapshot={latest} ranking={rankings.get(latest.pairingKey)} />}
      {view === 'clubs' && (latest
        ? <ClubForecast snapshots={imported} rankings={rankings} />
        : <StatusBanner>Import a snapshot to explore a club’s points forecast.</StatusBanner>)}
      {view === 'history' && (imported.length >= 2
        ? <ForecastComparison key={imported.length} snapshots={imported} rankings={rankings} />
        : <StatusBanner>Forecast comparisons need two snapshots from the same season. Import {latest ? 'one more snapshot' : 'two snapshots'} to get started.</StatusBanner>)}
    </section>
  )
}

function orderByProjection(a: MonthlyForecastClub, b: MonthlyForecastClub) {
  return b.expected_final_earned_points - a.expected_final_earned_points || a.name.localeCompare(b.name)
}

function PointsTable({ label, firstColumn, rows, ranking }: {
  label: string
  firstColumn: string
  rows: { key: string; label: string; club: MonthlyForecastClub }[]
  ranking?: ConditionalSnapshot
}) {
  return (
    <div className="replay-table table-scroll points-table" role="region" aria-label={label} tabIndex={0}>
      <table>
        <thead><tr><th scope="col">{firstColumn}</th><th scope="col">Current pts</th>
          <th scope="col">Projected pts</th><th scope="col">90% interval</th>
          {ranking && rankingEvents.map(({ id, label }) => <th key={id} scope="col">{label}</th>)}</tr></thead>
        <tbody>{rows.map(({ key, label, club }) => (
          <tr key={key}><th scope="row">{label}</th>{points(club)}
            {ranking && rankingEvents.map(({ id }) => (
              <td key={id}>{probabilityText(ranking.clubs.get(club.club_id)!.probability_bounds[id])}</td>
            ))}
          </tr>
        ))}</tbody>
      </table>
    </div>
  )
}

function SeasonForecast({ snapshot, ranking }: { snapshot: MonthlyForecastSnapshot; ranking?: ConditionalSnapshot }) {
  const clubs = [...snapshot.clubs].sort(orderByProjection)
  const top = clubs[0].expected_final_earned_points
  const leaders = clubs.filter((club) => club.expected_final_earned_points === top)
  const total = snapshot.completed_fixtures + snapshot.remaining_fixtures
  return (
    <>
      <dl className="forecast-metadata private-forecast-summary">
        <div><dt>Season progress</dt><dd>{snapshot.completed_fixtures} of {total} fixtures played</dd>
          <progress aria-label="Completed fixtures" value={snapshot.completed_fixtures} max={total} /></div>
        <div><dt>Projected points {leaders.length > 1 ? 'leaders' : 'leader'}</dt>
          <dd>{leaders.map((club) => club.name).join(', ')} · {top.toFixed(1)} pts</dd></div>
      </dl>
      <section className="replay-table-section">
        <h3>Projected final earned points</h3>
        <p>Sorted by projected points. Points exclude official adjustments. Intervals span the 5th to 95th simulation percentile.</p>
        <PointsTable label="Season forecast by club" firstColumn="Club" ranking={ranking}
          rows={clubs.map((club) => ({ key: club.club_id, label: club.name, club }))} />
      </section>
    </>
  )
}

type Rankings = ReadonlyMap<string, ConditionalSnapshot>

function ClubForecast({ snapshots, rankings }: { snapshots: ParsedMonthlyForecast[]; rankings: Rankings }) {
  const clubs = [...snapshots[0].clubs].sort((a, b) => a.name.localeCompare(b.name))
  const [clubId, setClubId] = useState('')
  const selected = clubs.find((club) => club.club_id === clubId) ?? clubs[0]
  const rankedSnapshot = snapshots.find((snapshot) => rankings.has(snapshot.pairingKey))
  const ranking = rankedSnapshot && rankings.get(rankedSnapshot.pairingKey)
  const rows = snapshots.flatMap((snapshot) => {
    const club = snapshot.clubs.find((club) => club.club_id === selected.club_id)
    return club ? [{ key: snapshot.matches_retrieved_at, label: snapshotLabel(snapshot, snapshots), club }] : []
  })
  return (
    <>
      <div className="replay-controls">
        <label>Club
          <select value={selected.club_id} onChange={(event) => setClubId(event.target.value)}>
            {clubs.map((club) => <option key={club.club_id} value={club.club_id}>{club.name}</option>)}
          </select>
        </label>
      </div>
      <dl className="forecast-metadata private-forecast-summary">
        <div><dt>Current earned points</dt><dd>{selected.earned_points}</dd></div>
        <div><dt>Projected final earned points</dt><dd>{selected.expected_final_earned_points.toFixed(1)}</dd></div>
        <div><dt>90% simulation interval</dt><dd>{selected.points_p05}–{selected.points_p95}</dd></div>
      </dl>
      {rankedSnapshot && ranking && <ClubPositions
        club={ranking.clubs.get(selected.club_id)!} trials={ranking.trials}
        date={snapshotLabel(rankedSnapshot, snapshots)} />}
      <section className="replay-table-section">
        <h3>{selected.name} forecast history</h3>
        <PointsTable label={`${selected.name} forecast history`} firstColumn="Forecast date" rows={rows} />
      </section>
    </>
  )
}

function ClubPositions({ club, trials, date }: { club: ConditionalClub; trials: number; date: string }) {
  return (
    <section className="replay-table-section">
      <h3>Conditional finishing positions</h3>
      <p>{date}. A shared range shows positions occupied by tied clubs.</p>
      <dl className="forecast-metadata private-forecast-summary">
        {rankingEvents.map(({ id, label }) => (
          <div key={id}><dt>{label}</dt><dd>{probabilityText(club.probability_bounds[id])}</dd></div>
        ))}
      </dl>
      <div className="replay-table table-scroll points-table" role="region" aria-label="Finishing-position distribution" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Position</th><th scope="col">Trials</th><th scope="col">Probability</th></tr></thead>
          <tbody>{club.position_distribution.map(({ first, last, trials: count }) => (
            <tr key={`${first}-${last}`}>
              <th scope="row">{first === last ? first : `${first}–${last} (shared)`}</th>
              <td>{count.toLocaleString('en-GB')}</td><td>{percent(count / trials)}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  )
}

function ForecastComparison({ snapshots, rankings }: { snapshots: ParsedMonthlyForecast[]; rankings: Rankings }) {
  const [selected, setSelected] = useState(0)
  const [comparison, setComparison] = useState<number | null>(snapshots.length > 1 ? 1 : null)
  const primary = snapshots[selected]
  const previous = comparison === null ? undefined : snapshots[comparison]
  const currentRanking = rankings.get(primary.pairingKey)
  const previousRanking = previous && rankings.get(previous.pairingKey)
  const previousById = new Map(previous?.clubs.map((club) => [club.club_id, club]))
  const clubs = [...primary.clubs].sort(orderByProjection)
  const label = (snapshot: MonthlyForecastSnapshot) => snapshotLabel(snapshot, snapshots)

  return (
    <>
      <div className="replay-controls replay-table-section">
        <label>Forecast date
          <select value={selected} onChange={(event) => {
            const next = Number(event.target.value)
            setSelected(next)
            if (next === comparison) setComparison(selected)
          }}>
            {snapshots.map((snapshot, index) =>
              <option key={snapshot.matches_retrieved_at} value={index}>{label(snapshot)}</option>,
            )}
          </select>
        </label>
        <label>Compare with
          <select value={comparison ?? ''} onChange={(event) =>
            setComparison(event.target.value === '' ? null : Number(event.target.value))
          }>
            <option value="">No comparison</option>
            {snapshots.map((snapshot, index) => index !== selected &&
              <option key={snapshot.matches_retrieved_at} value={index}>{label(snapshot)}</option>,
            )}
          </select>
        </label>
      </div>
      {previous && <p>Change is the selected forecast minus the comparison forecast.</p>}
      <div className="replay-table table-scroll" role="region" aria-label="Monthly forecast table" tabIndex={0}>
        <table>
          <thead>
            <tr>
              <th scope="col">Club</th>
              {[primary, previous].map((snapshot) => snapshot && [
                <th key={`${snapshot.matches_retrieved_at}-current`} scope="col">Current points ({label(snapshot)})</th>,
                <th key={`${snapshot.matches_retrieved_at}-expected`} scope="col">Expected final points ({label(snapshot)})</th>,
                <th key={`${snapshot.matches_retrieved_at}-interval`} scope="col">90% interval ({label(snapshot)})</th>,
              ])}
              {previous && <th scope="col">Change in expected final points</th>}
            </tr>
          </thead>
          <tbody>
            {clubs.map((club) => {
              const prior = previousById.get(club.club_id)
              const change = prior && club.expected_final_earned_points - prior.expected_final_earned_points
              return (
                <tr key={club.club_id}>
                  <th scope="row">{club.name}</th>
                  {points(club)}
                  {previous && (prior ? points(prior) : <td colSpan={3}>Unavailable</td>)}
                  {previous && <td>{change === undefined ? '—' : signedPoints.format(change)}</td>}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {currentRanking && previousRanking && <ProbabilityComparison
        clubs={clubs} current={currentRanking} previous={previousRanking} />}
      {previous && (currentRanking || previousRanking) && !(currentRanking && previousRanking) &&
        <StatusBanner>Import a matching F06 snapshot for both selected dates to compare probabilities.</StatusBanner>}
    </>
  )
}


function ProbabilityComparison({ clubs, current, previous }: {
  clubs: MonthlyForecastClub[]; current: ConditionalSnapshot; previous: ConditionalSnapshot
}) {
  return (
    <section className="replay-table-section">
      <h3>Conditional probability changes</h3>
      <p>Each cell shows comparison → selected. Changes are in percentage points (pp) and allow for unresolved ties in either forecast.</p>
      <div className="replay-table table-scroll" role="region" aria-label="Probability comparison by club" tabIndex={0}>
        <table>
          <thead><tr><th scope="col">Club</th>
            {rankingEvents.map(({ id, label }) => <th key={id} scope="col">{label}</th>)}
          </tr></thead>
          <tbody>{clubs.map(({ club_id, name }) => (
            <tr key={club_id}><th scope="row">{name}</th>
              {rankingEvents.map(({ id }) => {
                const before = previous.clubs.get(club_id)!.probability_bounds[id]
                const after = current.clubs.get(club_id)!.probability_bounds[id]
                return <td key={id}>
                  {probabilityText(before)} → {probabilityText(after)}<br />
                  <strong>{probabilityChange(after, before)}</strong>
                </td>
              })}
            </tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  )
}
