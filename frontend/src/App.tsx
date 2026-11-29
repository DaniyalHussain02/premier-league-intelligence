import { lazy, Suspense, useEffect, useState } from 'react'
import { Dashboard } from './pages/Dashboard'
import './styles/dashboard.css'

const ProbabilityHistory = lazy(() => import('./components/ProbabilityHistory'))
const Methodology = lazy(() => import('./pages/Methodology'))

function currentView() {
  if (location.hash === '#history') return 'history'
  if (location.hash === '#methodology') return 'methodology'
  return 'forecast'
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
        <div className="brand">
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>
          <h1>Premier League <span>Intelligence Platform</span></h1>
        </div>
        {__SYNTHETIC_DEMO__ && <span className="demo-badge">Synthetic Demo</span>}
        <nav aria-label="Forecast views">
          <a href="#forecast" aria-current={view === 'forecast' ? 'page' : undefined}>Current forecast</a>
          <a href="#history" aria-current={view === 'history' ? 'page' : undefined}>Forecast history</a>
          <a href="#methodology" aria-current={view === 'methodology' ? 'page' : undefined}>Methodology</a>
        </nav>
      </header>
      <main id="main-content" tabIndex={-1}>
        <Suspense fallback={<p role="status">Loading view…</p>}>
          {view === 'forecast' && <Dashboard />}
          {view === 'history' && <ProbabilityHistory />}
          {view === 'methodology' && <Methodology />}
        </Suspense>
      </main>
    </div>
  )
}
