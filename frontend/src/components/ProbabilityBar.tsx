import { formatProbability } from '../lib/format'

export function ProbabilityBar({ value, risk = false }: { value: number; risk?: boolean }) {
  return (
    <span className={risk ? 'probability probability-risk' : 'probability'}>
      <span className="probability-track" aria-hidden="true">
        <span style={{ width: `${value * 100}%` }} />
      </span>
      <span>{formatProbability(value)}</span>
    </span>
  )
}
