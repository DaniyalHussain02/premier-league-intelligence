import type { ForecastTeam } from '../lib/types'
import { ProbabilityBar } from './ProbabilityBar'

export function ForecastHighlights({ teams }: { teams: ForecastTeam[] }) {
  return (
    <div className="forecast-highlights">
      {([
        { label: 'Title contenders', key: 'title_probability', risk: false },
        { label: 'Relegation risk', key: 'relegation_probability', risk: true },
      ] as const).map(({ label, key, risk }) => {
        const leaders = [...teams].sort((a, b) => b[key] - a[key] || a.team_id.localeCompare(b.team_id))
          .filter((club) => club[key] > 0).slice(0, 4)
        return (
          <section className="panel odds-panel" aria-label={label} key={key}>
            <h2>{label}</h2>
            <ol>
              {leaders.map((club) => (
                <li key={club.team_id}><span>{club.name}</span><ProbabilityBar value={club[key]} risk={risk} /></li>
              ))}
            </ol>
          </section>
        )
      })}
    </div>
  )
}
