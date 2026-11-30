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
        <desc id="replay-scatter-desc">The diagonal indicates agreement. Points above it were overestimated. Exact values appear in Season predictions.</desc>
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

type ReplayView = 'replay' | 'clubs' | 'performance'

function ClubHistory({ data, club }: { data: HistoricalReplay; club: ReplayClub }) {
  const runs = data.checkpoints.map((run) => ({
    date: run.date,
    buffer: run.buffer_days,
    club: run.clubs.find((row) => row.club_id === club.club_id)!,
  }))
  const y = (value: number) => 175 - value / 114 * 150
  const x = (index: number) => 48 + index * 145
  return (
    <section aria-labelledby="club-history-heading">
      <h3 id="club-history-heading">Forecast history · {club.name}</h3>
      <div className="club-history-chart">
        <svg viewBox="0 0 390 215" role="img" aria-label={`Expected earned points over three checkpoints for ${club.name}`}>
          {ticks.map((tick) => <g key={tick}>
            <path className="replay-gridline" d={`M48 ${y(tick)}h290`} />
            <text x="39" y={y(tick) + 4} textAnchor="end">{tick}</text>
          </g>)}
          <path className="replay-reference" d={`M48 ${y(club.final_archive_earned_points)}h290`} />
          {([2, 7] as const).map((buffer) => {
            const series = runs.filter((run) => run.buffer === buffer)
            return <g key={buffer} className={`club-series delay-${buffer}`}>
              <polyline points={series.map((run, i) => `${x(i)},${y(run.club.expected_final_earned_points)}`).join(' ')} />
              {series.map((run, i) => <circle key={run.date} cx={x(i)} cy={y(run.club.expected_final_earned_points)} r="4">
                <title>{buffer}-day assumption: {points(run.club.expected_final_earned_points)} expected points</title>
              </circle>)}
            </g>
          })}
          {['October', 'January', 'April'].map((month, i) => <text key={month} x={x(i)} y="199" textAnchor="middle">{month}</text>)}
        </svg>
        <ul className="chart-legend">
          <li className="legend-primary">2-day assumption</li><li className="legend-sensitive">7-day assumption</li>
          <li className="legend-final">Final archive points ({club.final_archive_earned_points})</li>
        </ul>
      </div>
      <div className="table-scroll replay-table" role="region" aria-label="Club history table" tabIndex={0}>
        <table>
          <caption>All six checkpoint and delay combinations <span className="scroll-hint">Scroll across for more columns.</span></caption>
          <thead><tr><th scope="col">Checkpoint</th><th scope="col">Delay</th><th scope="col">Played</th>
            <th scope="col">Earned pts</th><th scope="col">Expected final pts</th><th scope="col">90% interval</th></tr></thead>
          <tbody>{runs.map((run) => <tr key={`${run.date}-${run.buffer}`}>
            <th scope="row">{dates.find((item) => item.value === run.date)?.label}</th>
            <td>{run.buffer} days</td><td>{run.club.played}</td><td>{run.club.checkpoint_earned_points}</td>
            <td>{points(run.club.expected_final_earned_points)}</td><td>{run.club.points_p05}–{run.club.points_p95}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </section>
  )
}

function Replay({ data, view }: { data: HistoricalReplay; view: ReplayView }) {
  const [date, setDate] = useState(dates[0].value)
  const [buffer, setBuffer] = useState(2)
  const [clubId, setClubId] = useState('')
  // Validation guarantees all six pairs and a stable roster.
  const selected = data.checkpoints.find((run) => run.date === date && run.buffer_days === buffer)!
  const alphabetical = [...selected.clubs].sort((a, b) => a.name.localeCompare(b.name, 'en-GB'))
  const ordered = [...alphabetical].sort((a, b) => b.expected_final_earned_points - a.expected_final_earned_points)
  const highlighted = alphabetical.find((club) => club.club_id === clubId) ?? alphabetical[0]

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
        {view !== 'replay' && <label>Club
          <select value={highlighted.club_id} onChange={(event) => setClubId(event.target.value)}>
            {alphabetical.map((club) => <option key={club.club_id} value={club.club_id}>{club.name}</option>)}
          </select>
        </label>}
      </div>
      {view === 'replay' && <section className="replay-table-section">
        <h3 id="replay-table-heading">Expected final earned points</h3>
        {/* Presentation order only. The replay models points and makes no rank assignment. */}
        <p id="replay-table-note">Sorted by expected points. Positions are not predicted ranks. Points exclude official adjustments. <span className="scroll-hint">Scroll across for more columns.</span></p>
        <div className="table-scroll replay-table" role="region" aria-labelledby="replay-table-heading" aria-describedby="replay-table-note" tabIndex={0}>
          <table>
            <caption>{dates.find((item) => item.value === date)?.label} · {buffer}-day assumption · 20 clubs</caption>
            <thead><tr>
              <th scope="col">Club</th><th scope="col" aria-sort="descending">Expected final pts</th>
              <th scope="col">90% interval</th><th scope="col">Played</th><th scope="col">Checkpoint pts</th>
              <th scope="col">Final archive pts</th>
            </tr></thead>
            <tbody>{ordered.map((club) => (
              <tr key={club.club_id}>
                <th scope="row">{club.name}</th>
                <td className="expected-value">{points(club.expected_final_earned_points)}</td>
                <td>{club.points_p05}–{club.points_p95}</td><td>{club.played}</td>
                <td>{club.checkpoint_earned_points}</td><td>{club.final_archive_earned_points}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </section>}
      {view === 'clubs' && <>
        <div className="club-checkpoint">
          <ForecastInterval club={highlighted} />
          <dl>
            <div><dt>Played at checkpoint</dt><dd>{highlighted.played}</dd></div>
            <div><dt>Earned points at checkpoint</dt><dd>{highlighted.checkpoint_earned_points}</dd></div>
          </dl>
        </div>
        <ClubHistory data={data} club={highlighted} />
      </>}
      {view === 'performance' && <>
        <section className="replay-table-section">
          <h3>Delay sensitivity</h3>
          <p>Mean absolute error (MAE) averages the size of each club’s points error, regardless of direction. Lower is closer to the final archive total in this replay.</p>
          <div className="table-scroll replay-table" role="region" aria-label="Mean absolute error by checkpoint" tabIndex={0}>
            <table className="sensitivity-table">
              <caption>Mean absolute error in earned points</caption>
              <thead><tr><th scope="col">Checkpoint</th><th scope="col">2-day assumption</th><th scope="col">7-day assumption</th></tr></thead>
              <tbody>{dates.map(({ value, label }) => <tr key={value}>
                <th scope="row">{label}</th>
                {([2, 7] as const).map((delay) => {
                  const run = data.checkpoints.find((item) => item.date === value && item.buffer_days === delay)!
                  return <td key={delay}>{points(mae(run))}</td>
                })}
              </tr>)}</tbody>
            </table>
          </div>
        </section>
        <div className="replay-charts">
          <ForecastScatter clubs={alphabetical} selected={highlighted} />
          <div className="replay-detail">
            <h3>Selected checkpoint</h3>
            <p>{dates.find((item) => item.value === date)?.label} · {buffer}-day assumption</p>
            <p>MAE: <strong>{points(mae(selected))} points</strong></p>
            <p>{highlighted.name} error: <strong>{error(highlighted) > 0 ? '+' : ''}{points(error(highlighted))} points</strong></p>
            <p>Error is expected points minus final archive points. Results describe this conditional replay.</p>
            <a href="#replay">See club-level values in Season predictions</a>
          </div>
        </div>
      </>}
      <aside className="replay-notes" aria-labelledby="replay-source">
        <h3 id="replay-source">Source and limitations</h3>
        <ul>{data.limitations.map((note) => <li key={note}>{note}</li>)}</ul>
        <p><a href={data.source.data_url}>{data.source.name}, 2024/25</a> · <a href={data.source.license_url}>{data.source.license}</a> · Revision <code>{data.source.revision.slice(0, 12)}</code></p>
      </aside>
    </>
  )
}

export default function HistoricalDashboard({ view = 'replay' }: { view?: ReplayView }) {
  const [result, setResult] = useState<DataResult<HistoricalReplay>>()
  useEffect(() => {
    let current = true
    void loadHistoricalReplay().then((value) => {
      if (current) setResult(value)
    })
    return () => { current = false }
  }, [])
  const title = { replay: '2024/25 season predictions', clubs: '2024/25 club analytics', performance: '2024/25 model performance' }[view]
  return (
    <section className="historical-replay" aria-labelledby="replay-heading" aria-busy={!result}>
      <header className="replay-heading">
        <h2 id="replay-heading">{title}</h2>
        <p>Conditional retrospective replay using assumed result availability and eventual fixture pairings.</p>
      </header>
      {!result && <p role="status">Loading historical replay…</p>}
      {result?.status === 'unavailable' && <p role="status">Verified replay data is unavailable.</p>}
      {result?.status === 'ok' && <Replay view={view} data={result.data} />}
    </section>
  )
}
