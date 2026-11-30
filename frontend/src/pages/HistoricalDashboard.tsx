import { useEffect, useState } from 'react'
import { loadHistoricalReplay, type DataResult } from '../lib/dataClient'
import { formatProjectedPoints } from '../lib/format'
import type { HistoricalReplay, ReplayCheckpoint, ReplayClub } from '../lib/types'
import '../styles/replay.css'

const points = formatProjectedPoints
const dates = [
  { value: '2024-10-01', label: '1 Oct 2024' },
  { value: '2025-01-01', label: '1 Jan 2025' },
  { value: '2025-04-01', label: '1 Apr 2025' },
]
const error = (club: ReplayClub) => club.expected_final_earned_points - club.final_archive_earned_points
const mae = (checkpoint: ReplayCheckpoint) =>
  checkpoint.clubs.reduce((sum, club) => sum + Math.abs(error(club)), 0) / checkpoint.clubs.length
const ticks = [0, 30, 60, 90, 114]
const scale = (value: number) => (value / 114) * 250

function ForecastScatter({ clubs, selected }: { clubs: ReplayClub[]; selected: ReplayClub }) {
  return (
    <figure>
      <h3>Expected vs final archive points</h3>
      <svg viewBox="0 0 320 310" role="img" aria-labelledby="replay-scatter-title replay-scatter-desc">
        <title id="replay-scatter-title">Expected versus final earned points for 20 clubs</title>
        <desc id="replay-scatter-desc">The diagonal indicates agreement. Points above it were overestimated. Exact values appear in the table.</desc>
        {ticks.map((tick) => (
          <g key={tick}>
            <path className="replay-gridline" d={`M${44 + scale(tick)} 10v250 M44 ${260 - scale(tick)}h250`} />
            <text x={44 + scale(tick)} y="277" textAnchor="middle">{tick}</text>
            <text x="36" y={264 - scale(tick)} textAnchor="end">{tick}</text>
          </g>
        ))}
        <path className="replay-reference" d="M44 260L294 10" />
        {[...clubs.filter((club) => club.club_id !== selected.club_id), selected].map((club) => (
          <circle key={club.club_id} className={club === selected ? 'replay-point selected' : 'replay-point'}
            cx={44 + scale(club.final_archive_earned_points)} cy={260 - scale(club.expected_final_earned_points)}
            r={club === selected ? 6 : 3.5}>
            <title>{club.name}: expected {points(club.expected_final_earned_points)}, final {club.final_archive_earned_points}</title>
          </circle>
        ))}
        <text x="170" y="301" textAnchor="middle">Final archive earned points</text>
        <text transform="translate(10 135) rotate(-90)" textAnchor="middle">Expected final earned points</text>
      </svg>
      <figcaption>Each dot is a club. The dashed line marks an exact match.</figcaption>
    </figure>
  )
}

function ForecastInterval({ club }: { club: ReplayClub }) {
  return (
    <figure>
      <h3>90% simulation interval</h3>
      <p className="replay-interval-summary"><strong>{club.name}</strong><br />
        {club.points_p05}–{club.points_p95} points · Expected {points(club.expected_final_earned_points)} · Final {club.final_archive_earned_points}
      </p>
      <svg viewBox="0 0 320 100" role="img" aria-labelledby="replay-interval-title">
        <title id="replay-interval-title">{club.name}, 5th to 95th percentile: {club.points_p05} to {club.points_p95} earned points</title>
        <path className="replay-gridline" d="M35 55h250" />
        {ticks.map((tick) => (
          <g key={tick}>
            <path className="replay-gridline" d={`M${35 + scale(tick)} 55v6`} />
            <text x={35 + scale(tick)} y="78" textAnchor="middle">{tick}</text>
          </g>
        ))}
        <line className="replay-band" x1={35 + scale(club.points_p05)} x2={35 + scale(club.points_p95)} y1="40" y2="40" />
        <circle className="replay-point selected" cx={35 + scale(club.expected_final_earned_points)} cy="40" r="5" />
        <line className="replay-final" x1={35 + scale(club.final_archive_earned_points)} x2={35 + scale(club.final_archive_earned_points)} y1="25" y2="53" />
      </svg>
      <figcaption>Band: 5th–95th percentile · Dot: expected points · Line: final archive points</figcaption>
    </figure>
  )
}

function Replay({ data }: { data: HistoricalReplay }) {
  const [date, setDate] = useState(dates[0].value)
  const [buffer, setBuffer] = useState(2)
  const [clubId, setClubId] = useState('')
  // Validation guarantees each date/buffer pair and the same roster in all six runs.
  const selected = data.checkpoints.find((run) => run.date === date && run.buffer_days === buffer)!
  const clubs = [...selected.clubs].sort((a, b) => a.name.localeCompare(b.name, 'en-GB'))
  const highlighted = clubs.find((club) => club.club_id === clubId) ?? clubs[0]

  return (
    <>
      <div className="replay-controls">
        <label>Checkpoint
          <select value={date} onChange={(event) => setDate(event.target.value)}>
            {dates.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label>Assumed result delay
          <select value={buffer} onChange={(event) => setBuffer(Number(event.target.value))}>
            <option value={2}>2 calendar days</option><option value={7}>7 calendar days</option>
          </select>
        </label>
      </div>
      <section className="replay-summary" aria-labelledby="replay-errors">
        <h3 id="replay-errors">Mean absolute error by checkpoint <small>Earned points · {buffer}-day assumption</small></h3>
        <dl aria-live="polite">
          {dates.map(({ value, label }) => {
            const run = data.checkpoints.find((item) => item.date === value && item.buffer_days === buffer)!
            return <div key={value} className={value === date ? 'active' : undefined}>
              <dt>{label}{value === date && <span className="replay-visually-hidden"> (selected checkpoint)</span>}</dt>
              <dd>{points(mae(run))}<small> pts</small></dd>
            </div>
          })}
        </dl>
      </section>
      <section className="replay-charts" aria-label="Forecast charts">
        <ForecastScatter clubs={clubs} selected={highlighted} />
        <div className="replay-detail">
          <label>Highlight club
            <select value={highlighted.club_id} onChange={(event) => setClubId(event.target.value)}>
              {clubs.map((club) => <option key={club.club_id} value={club.club_id}>{club.name}</option>)}
            </select>
          </label>
          <ForecastInterval club={highlighted} />
        </div>
      </section>
      <section className="replay-table-section">
        <h3 id="replay-table-heading">Club earned points</h3>
        <p id="replay-table-note">Error = expected minus final archive points. On narrow screens, focus or swipe the table to scroll.</p>
        <div className="table-scroll replay-table" role="region" aria-labelledby="replay-table-heading" aria-describedby="replay-table-note" tabIndex={0}>
          <table>
            <caption>{dates.find((item) => item.value === date)?.label} · {buffer}-day assumption · 20 clubs</caption>
            <thead><tr>
              {['Club', 'Played', 'Checkpoint pts', 'Expected final pts', '90% interval', 'Final archive pts', 'Error'].map((label) => <th key={label} scope="col">{label}</th>)}
            </tr></thead>
            <tbody>{clubs.map((club) => (
              <tr key={club.club_id}>
                <th scope="row">{club.name}</th>
                <td>{club.played}</td><td>{club.checkpoint_earned_points}</td>
                <td>{points(club.expected_final_earned_points)}</td>
                <td>{club.points_p05}–{club.points_p95}</td><td>{club.final_archive_earned_points}</td>
                <td>{error(club) > 0 ? '+' : ''}{points(error(club))}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </section>
      <aside className="replay-notes" aria-labelledby="replay-source">
        <h3 id="replay-source">Source and limitations</h3>
        <ul>{data.limitations.map((note) => <li key={note}>{note}</li>)}</ul>
        <p><a href={data.source.data_url}>{data.source.name}, 2024/25</a> · <a href={data.source.license_url}>{data.source.license}</a> · Revision <code>{data.source.revision.slice(0, 12)}</code></p>
      </aside>
    </>
  )
}

export default function HistoricalDashboard() {
  const [result, setResult] = useState<DataResult<HistoricalReplay>>()
  useEffect(() => {
    let current = true
    void loadHistoricalReplay().then((value) => {
      if (current) setResult(value)
    })
    return () => { current = false }
  }, [])
  return (
    <section className="historical-replay" aria-labelledby="replay-heading" aria-busy={!result}>
      <header className="replay-heading">
        <h2 id="replay-heading">2024/25 season replay</h2>
        <p>Conditional retrospective replay using assumed result availability and eventual fixture pairings.</p>
      </header>
      {!result && <p role="status">Loading historical replay…</p>}
      {result?.status === 'unavailable' && <p role="status">Verified replay data is unavailable.</p>}
      {result?.status === 'ok' && <Replay data={result.data} />}
    </section>
  )
}
