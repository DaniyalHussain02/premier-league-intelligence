import { lazy, Suspense, useEffect, useState } from 'react'
import MonthlyForecast from './pages/MonthlyForecast'
import './styles/dashboard.css'

const HistoricalDashboard = lazy(() => import('./pages/HistoricalDashboard'))
const Methodology = lazy(() => import('./pages/Methodology'))

const views = [
  ['forecast', 'Season Forecast'],
  ['clubs', 'Club Analytics'],
  ['history', 'Forecast History'],
  ['performance', 'Model Performance'],
  ['methodology', 'Methodology'],
] as const

function currentView() {
  const hash = location.hash.slice(1)
  if (hash === 'replay' || hash === 'replay-clubs') return hash
  return views.find(([view]) => view === hash)?.[0] ?? 'forecast'
}

export function App() {
  const [view, setView] = useState(currentView)
  const replayView = view === 'replay' ? 'replay' : view === 'replay-clubs' ? 'clubs' : 'performance'
  const showReplay = view === 'performance' || view === 'replay' || view === 'replay-clubs'
  const privateView = view === 'forecast' || view === 'clubs' || view === 'history' ? view : null

  useEffect(() => {
    const update = () => setView(currentView())
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])

  return (
    <div className="dashboard">
      <a className="skip-link" href="#main-content" onClick={(event) => {
        event.preventDefault()
        document.getElementById('main-content')?.focus()
      }}>Skip to content</a>
      <header className="site-header">
        <div className="brand"><h1>Football Intelligence</h1></div>
        <nav aria-label="Forecast views">
          {views.map(([id, label]) => (
            <a key={id} href={`#${id}`} aria-current={(showReplay ? 'performance' : view) === id ? 'page' : undefined}>
              {label}
            </a>
          ))}
        </nav>
      </header>
      <main id="main-content" tabIndex={-1}>
        <MonthlyForecast view={privateView} />
        <Suspense fallback={<p role="status">Loading view…</p>}>
          {showReplay && <>
            <nav className="replay-navigation" aria-label="Historical replay views">
              <a href="#performance" aria-current={replayView === 'performance' ? 'page' : undefined}>Replay performance</a>
              <a href="#replay" aria-current={replayView === 'replay' ? 'page' : undefined}>Replay checkpoints</a>
              <a href="#replay-clubs" aria-current={replayView === 'clubs' ? 'page' : undefined}>Replay club history</a>
            </nav>
            <HistoricalDashboard view={replayView} />
          </>}
          {view === 'methodology' && <Methodology />}
        </Suspense>
      </main>
    </div>
  )
}
