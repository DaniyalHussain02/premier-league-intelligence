import { useState } from 'react'
import { StatusBanner } from '../components/StatusBanner'
import { monthlyForecastExamples, type MonthlyForecastClub } from '../lib/monthlyForecastDemo'
import '../styles/replay.css'

function dateLabel(timestamp: string) {
  return timestamp.slice(0, 10)
}

function points(club: MonthlyForecastClub) {
  return [
    <td key="current">{club.earned_points}</td>,
    <td key="expected">{club.expected_final_earned_points.toFixed(1)}</td>,
    <td key="interval">{club.points_p05}–{club.points_p95}</td>,
  ]
}

export default function MonthlyForecast() {
  const [selected, setSelected] = useState(0)
  const [comparison, setComparison] = useState<number | null>(1)
  const primary = monthlyForecastExamples[selected]
  const previous = comparison === null ? undefined : monthlyForecastExamples[comparison]
  const previousById = new Map(previous?.clubs.map((club) => [club.club_id, club]))
  const clubs = [...primary.clubs].sort((a, b) =>
    b.expected_final_earned_points - a.expected_final_earned_points || a.name.localeCompare(b.name),
  )

  return (
    <section className="historical-replay" aria-labelledby="monthly-heading">
      <div className="replay-heading">
        <h2 id="monthly-heading">Monthly earned-points forecasts</h2>
        <p>Intervals span the 5th to 95th simulation percentile. Points exclude official adjustments.</p>
      </div>
      <StatusBanner>Synthetic snapshots with fictional clubs and results.</StatusBanner>
      <div className="replay-controls replay-table-section">
        <label>Forecast date
          <select value={selected} onChange={(event) => {
            const next = Number(event.target.value)
            setSelected(next)
            if (next === comparison) setComparison(selected)
          }}>
            {monthlyForecastExamples.map((snapshot, index) =>
              <option key={snapshot.matches_retrieved_at} value={index}>{dateLabel(snapshot.matches_retrieved_at)}</option>,
            )}
          </select>
        </label>
        <label>Compare with
          <select value={comparison ?? ''} onChange={(event) =>
            setComparison(event.target.value === '' ? null : Number(event.target.value))
          }>
            <option value="">No comparison</option>
            {monthlyForecastExamples.map((snapshot, index) => index !== selected &&
              <option key={snapshot.matches_retrieved_at} value={index}>{dateLabel(snapshot.matches_retrieved_at)}</option>,
            )}
          </select>
        </label>
      </div>
      <div className="replay-table table-scroll" role="region" aria-label="Monthly forecast table" tabIndex={0}>
        <table>
          <thead>
            <tr>
              <th scope="col">Club</th>
              {[primary, previous].map((snapshot) => snapshot && [
                <th key={`${snapshot.matches_retrieved_at}-current`} scope="col">Current points ({dateLabel(snapshot.matches_retrieved_at)})</th>,
                <th key={`${snapshot.matches_retrieved_at}-expected`} scope="col">Expected final points ({dateLabel(snapshot.matches_retrieved_at)})</th>,
                <th key={`${snapshot.matches_retrieved_at}-interval`} scope="col">90% interval ({dateLabel(snapshot.matches_retrieved_at)})</th>,
              ])}
            </tr>
          </thead>
          <tbody>
            {clubs.map((club) => {
              const prior = previousById.get(club.club_id)
              return (
                <tr key={club.club_id}>
                  <th scope="row">{club.name}</th>
                  {points(club)}
                  {previous && (prior ? points(prior) : <td colSpan={3}>Unavailable</td>)}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}
