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
      <dl className="football-method">
        <div><dt>Which results go in?</dt><dd>At each 2024/25 checkpoint, we use results dated at least two or seven calendar days earlier. That delay is an assumption about when results could have been available.</dd></div>
        <div><dt>How do we rate clubs?</dt><dd>Clubs gain strength when they do better than expected. The model uses those ratings and home advantage to estimate goals for each remaining match.</dd></div>
        <div><dt>What do the points mean?</dt><dd>We play out the remaining fixtures many times. Expected points are the average final points across those runs. The interval runs from the 5th to the 95th percentile. Points are earned on the pitch, before any official adjustments.</dd></div>
        <div><dt>How close were the forecasts?</dt><dd>We compare expected points with the final points calculated from the archive. The replay uses the eventual fixture pairings and cannot establish what was known on the checkpoint dates.{__HISTORICAL_REPLAY__ && <> <a href="#performance">See model performance</a>.</>}</dd></div>
      </dl>
      <section className="retrospective-report" aria-labelledby="retrospective-heading">
        <h3 id="retrospective-heading">Retrospective evaluation</h3>
        <p>{__SYNTHETIC_DEMO__
          ? 'The separate technical demo uses fictional clubs and results.'
          : 'These reports evaluate reconstructed predictions from completed seasons using information available at each historical cutoff. The season replay is shown separately.'}</p>
        <p>A Brier score measures how close match-outcome probabilities were to what happened. Lower is better on the same set of matches.</p>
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
