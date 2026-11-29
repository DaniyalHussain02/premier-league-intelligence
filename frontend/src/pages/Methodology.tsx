import { useEffect, useState } from 'react'
import { loadBacktest, loadBacktestIndex } from '../lib/dataClient'
import { formatCount, formatUtc } from '../lib/format'
import type { BacktestIndex, BacktestSummary } from '../lib/types'
import '../styles/history.css'

type ReportState = { status: 'loading' | 'unavailable' } | { status: 'ready'; report: BacktestSummary }
type IndexState = { status: 'loading' | 'unavailable' } | { status: 'ready'; index: BacktestIndex }
const score = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 6 })

function Evaluation({ index, id }: { index: BacktestIndex; id: string }) {
  const [state, setState] = useState<ReportState>({ status: 'loading' })
  useEffect(() => {
    let active = true
    void loadBacktest(index, id).then((result) => {
      if (active) setState(result.status === 'ok'
        ? { status: 'ready', report: result.data }
        : { status: 'unavailable' })
    }).catch(() => { if (active) setState({ status: 'unavailable' }) })
    return () => { active = false }
  }, [index, id])

  if (state.status !== 'ready') {
    return <p role="status">{state.status === 'loading'
      ? 'Loading retrospective evaluation…' : 'This retrospective report is unavailable.'}</p>
  }
  const { report } = state

  return (
    <>
      <dl className="forecast-metadata">
        <div><dt>Evaluation season</dt><dd>{report.season_id}</dd></div>
        <div>
          <dt>Training period</dt>
          <dd>{report.training_period
            ? <><time dateTime={report.training_period[0]}>{formatUtc(report.training_period[0])}</time>
              {' to '}<time dateTime={report.training_period[1]}>{formatUtc(report.training_period[1])}</time></>
            : 'Unavailable in this report'}</dd>
        </div>
        <div><dt>Sample size</dt><dd>{formatCount(report.sample_size)} matches</dd></div>
        <div><dt>Model version</dt><dd>{report.model_version}</dd></div>
        <div><dt>Historical cutoff policy</dt><dd>{report.cutoff_policy}</dd></div>
        <div><dt>Baseline</dt><dd>{report.baseline}</dd></div>
        <div><dt>Model multiclass Brier score</dt><dd>{score.format(report.multiclass_brier_model)}</dd></div>
        <div><dt>Baseline multiclass Brier score</dt><dd>{score.format(report.multiclass_brier_baseline)}</dd></div>
      </dl>
      <h4>Report limitations</h4>
      <ul>{report.limitations.map((limitation, i) => <li key={i}>{limitation}</li>)}</ul>
    </>
  )
}

export default function Methodology() {
  const [state, setState] = useState<IndexState>({ status: 'loading' })
  const [selection, setSelection] = useState('')
  useEffect(() => {
    let active = true
    void loadBacktestIndex().then((result) => {
      if (active) setState(result.status === 'ok'
        ? { status: 'ready', index: result.data }
        : { status: 'unavailable' })
    }).catch(() => { if (active) setState({ status: 'unavailable' }) })
    return () => { active = false }
  }, [])

  const index = state.status === 'ready' ? state.index : undefined
  const selected = selection || index?.reports[0]?.backtest_id

  return (
    <section aria-labelledby="methodology-heading">
      <div className="view-heading"><h2 id="methodology-heading">Methodology</h2></div>
      <div className="method-grid">
        <section className="panel">
          <h3>Team strength</h3>
          <p>{__SYNTHETIC_DEMO__
            ? 'Fictional match results update Elo ratings.'
            : 'Verified match results update Elo ratings.'} An Elo–Poisson model
            uses those ratings to estimate match score probabilities.</p>
        </section>
        <section className="panel">
          <h3>Season simulations</h3>
          <p>Repeated simulations of remaining fixtures estimate finishing positions,
            title chances, and relegation chances. Projected points are averages across trials.</p>
        </section>
        <section className="panel">
          <h3>Representative table</h3>
          <p>Each club gets one unique finishing position. The assignment maximizes the sum
            of finishing-position probabilities across all clubs.</p>
        </section>
        <section className="panel">
          <h3>Uncertainty and coverage</h3>
          <p>Forecasts depend on source coverage, result availability at the data cutoff,
            and model assumptions. One evaluation cannot establish performance in other seasons.</p>
        </section>
      </div>
      <section className="retrospective-report" aria-labelledby="retrospective-heading">
        <h3 id="retrospective-heading">Retrospective evaluation</h3>
        <p>{__SYNTHETIC_DEMO__
          ? 'This demo includes no historical results or model evaluation scores.'
          : 'These reports evaluate reconstructed predictions from completed seasons using information available at each historical cutoff. Live published forecasts are available in Forecast history.'}</p>
        <p>The multiclass Brier score averages the summed squared probability errors for home win, draw,
          and away win across the same matches. Scores range from 0 to 2, with lower scores indicating
          better predictions on that sample.</p>
        {state.status === 'loading' && <p role="status">Loading retrospective reports…</p>}
        {state.status === 'unavailable' &&
          <p role="status">Retrospective reports could not be loaded.</p>}
        {index?.reports.length === 0 &&
          <p role="status">No verified retrospective report is available.</p>}
        {index && selected && (
          <>
            {index.reports.length > 1 && (
              <label className="history-control">
                Retrospective report
                <select value={selected} onChange={(event) => setSelection(event.target.value)}>
                  {index.reports.map((entry) => (
                    <option key={entry.backtest_id} value={entry.backtest_id}>
                      {entry.season_id} · {entry.model_version} · {entry.backtest_id}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <Evaluation key={selected} index={index} id={selected} />
          </>
        )}
      </section>
    </section>
  )
}
