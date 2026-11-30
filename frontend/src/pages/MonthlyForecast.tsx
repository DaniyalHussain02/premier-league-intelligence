import { useState, type ChangeEvent } from 'react'
import { StatusBanner } from '../components/StatusBanner'
import { monthlyForecastExamples } from '../lib/monthlyForecastDemo'
import { combineMonthlyForecasts, parseMonthlyForecast, type MonthlyForecastClub,
  type MonthlyForecastSnapshot } from '../lib/monthlyForecast'
import '../styles/replay.css'

const signedPoints = new Intl.NumberFormat('en', {
  signDisplay: 'exceptZero', minimumFractionDigits: 1, maximumFractionDigits: 1,
})

function points(club: MonthlyForecastClub) {
  return [
    <td key="current">{club.earned_points}</td>,
    <td key="expected">{club.expected_final_earned_points.toFixed(1)}</td>,
    <td key="interval">{club.points_p05}–{club.points_p95}</td>,
  ]
}

export default function MonthlyForecast() {
  const [imported, setImported] = useState<MonthlyForecastSnapshot[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const privateMode = imported.length > 0
  const snapshots = privateMode ? imported : __SYNTHETIC_DEMO__ ? monthlyForecastExamples : []

  async function importFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.currentTarget.files ?? [])
    event.currentTarget.value = ''
    if (files.length === 0) return

    setLoading(true)
    setError('')
    try {
      if (files.length + imported.length > 48) throw new Error('Load up to 48 snapshots at a time.')
      const batch: MonthlyForecastSnapshot[] = []
      for (const [index, file] of files.entries()) {
        if (file.size > 256 * 1024) throw new Error(`File ${index + 1} exceeds 256 KiB.`)
        const text = await file.text().catch(() => { throw new Error(`File ${index + 1} could not be read.`) })
        try {
          batch.push(parseMonthlyForecast(text))
        } catch (reason) {
          throw new Error(`File ${index + 1}: ${reason instanceof Error ? reason.message : 'Invalid snapshot.'}`)
        }
      }
      setImported(combineMonthlyForecasts([...imported, ...batch]))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Import failed.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="historical-replay" aria-labelledby="monthly-heading">
      <div className="replay-heading">
        <h2 id="monthly-heading">Monthly earned-points forecasts</h2>
        <p>Intervals span the 5th to 95th simulation percentile. Points exclude official adjustments.</p>
      </div>
      <div className="replay-controls replay-table-section">
        <label>Import F01 JSON snapshots
          <input type="file" accept=".json,application/json" multiple disabled={loading} onChange={importFiles} />
        </label>
        {privateMode && <button type="button" disabled={loading} onClick={() => {
          setImported([])
          setError('')
        }}>Clear private snapshots</button>}
      </div>
      {loading && <StatusBanner>Reading local snapshots…</StatusBanner>}
      {error && <p role="alert">{error}</p>}
      {privateMode
        ? <StatusBanner>Imported private forecasts · {imported[0].season}. Files stay in this page’s memory.</StatusBanner>
        : __SYNTHETIC_DEMO__ && <StatusBanner>Synthetic snapshots with fictional clubs and results.</StatusBanner>}
      {snapshots.length > 0 && <ForecastComparison key={privateMode ? imported.length : 'demo'}
        snapshots={snapshots} privateMode={privateMode} />}
    </section>
  )
}

function ForecastComparison({ snapshots, privateMode }: { snapshots: MonthlyForecastSnapshot[], privateMode: boolean }) {
  const [selected, setSelected] = useState(0)
  const [comparison, setComparison] = useState<number | null>(snapshots.length > 1 ? 1 : null)
  const primary = snapshots[selected]
  const previous = comparison === null ? undefined : snapshots[comparison]
  const previousById = new Map(previous?.clubs.map((club) => [club.club_id, club]))
  const clubs = [...primary.clubs].sort((a, b) =>
    b.expected_final_earned_points - a.expected_final_earned_points || a.name.localeCompare(b.name),
  )
  const label = (timestamp: string) => privateMode
    ? timestamp.replace('T', ' ').replace(/\.0+Z$/, 'Z').replace('Z', ' UTC')
    : timestamp.slice(0, 10)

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
              <option key={snapshot.matches_retrieved_at} value={index}>{label(snapshot.matches_retrieved_at)}</option>,
            )}
          </select>
        </label>
        <label>Compare with
          <select value={comparison ?? ''} onChange={(event) =>
            setComparison(event.target.value === '' ? null : Number(event.target.value))
          }>
            <option value="">No comparison</option>
            {snapshots.map((snapshot, index) => index !== selected &&
              <option key={snapshot.matches_retrieved_at} value={index}>{label(snapshot.matches_retrieved_at)}</option>,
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
                <th key={`${snapshot.matches_retrieved_at}-current`} scope="col">Current points ({label(snapshot.matches_retrieved_at)})</th>,
                <th key={`${snapshot.matches_retrieved_at}-expected`} scope="col">Expected final points ({label(snapshot.matches_retrieved_at)})</th>,
                <th key={`${snapshot.matches_retrieved_at}-interval`} scope="col">90% interval ({label(snapshot.matches_retrieved_at)})</th>,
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
    </>
  )
}
