import { lazy, Suspense, useEffect, useState } from 'react'
import { Dashboard } from './pages/Dashboard'
import './styles/dashboard.css'

const HistoricalDashboard = lazy(() => import('./pages/HistoricalDashboard'))
const ProbabilityHistory = lazy(() => import('./components/ProbabilityHistory'))
const MonthlyForecast = __SYNTHETIC_DEMO__ ? lazy(() => import('./pages/MonthlyForecast')) : null
const Methodology = lazy(() => import('./pages/Methodology'))

function currentView() {
  if (__SYNTHETIC_DEMO__ && location.hash === '#monthly') return 'monthly'
  if (location.hash === '#demo-history') return 'demo-history'
  if (location.hash === '#methodology') return 'methodology'
  if (location.hash === '#forecast') return 'forecast'
  if (location.hash === '#history') return __HISTORICAL_REPLAY__ ? 'clubs' : 'demo-history'
  if (__HISTORICAL_REPLAY__ && location.hash === '#clubs') return 'clubs'
  if (__HISTORICAL_REPLAY__ && location.hash === '#performance') return 'performance'
  return __HISTORICAL_REPLAY__ ? 'replay' : 'forecast'
}

export function App() {
  const [view, setView] = useState(currentView)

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
        {__SYNTHETIC_DEMO__ && (view === 'forecast' || view === 'demo-history') && <span className="demo-badge">Synthetic Demo</span>}
        <nav aria-label="Forecast views">
          {__HISTORICAL_REPLAY__ && <>
            <a href="#replay" aria-current={view === 'replay' ? 'page' : undefined}>Season predictions</a>
            <a href="#clubs" aria-current={view === 'clubs' ? 'page' : undefined}>Club analytics</a>
            <a href="#performance" aria-current={view === 'performance' ? 'page' : undefined}>Model performance</a>
          </>}
          {__SYNTHETIC_DEMO__ && <a href="#monthly" aria-current={view === 'monthly' ? 'page' : undefined}>Monthly demo</a>}
          <a href="#methodology" aria-current={view === 'methodology' ? 'page' : undefined}>Methodology</a>
          <a href="#forecast" className={__HISTORICAL_REPLAY__ ? 'secondary-nav' : undefined}
            aria-current={view === 'forecast' || (__HISTORICAL_REPLAY__ && view === 'demo-history') ? 'page' : undefined}>
            {__SYNTHETIC_DEMO__ && __HISTORICAL_REPLAY__ ? 'Technical demo' : 'Current forecast'}
          </a>
          {!__HISTORICAL_REPLAY__ && <a href="#demo-history" aria-current={view === 'demo-history' ? 'page' : undefined}>Forecast history</a>}
        </nav>
      </header>
      <main id="main-content" tabIndex={-1}>
        <Suspense fallback={<p role="status">Loading view…</p>}>
          {__HISTORICAL_REPLAY__ && (view === 'replay' || view === 'clubs' || view === 'performance') && <HistoricalDashboard view={view} />}
          {(view === 'forecast' || view === 'demo-history') && <>
            {__HISTORICAL_REPLAY__ && <nav className="demo-views" aria-label="Technical demo views">
              <a href="#forecast" aria-current={view === 'forecast' ? 'page' : undefined}>Demo forecast</a>
              <a href="#demo-history" aria-current={view === 'demo-history' ? 'page' : undefined}>Demo history</a>
            </nav>}
            {view === 'forecast' ? <Dashboard /> : <ProbabilityHistory />}
          </>}
          {MonthlyForecast && view === 'monthly' && <MonthlyForecast />}
          {view === 'methodology' && <Methodology />}
        </Suspense>
      </main>
    </div>
  )
}
