import { useContext, useEffect, useMemo, useState } from 'react'
import { getJson, type Health, type Page, type Run, type Stats } from './api'
import { Card, Empty, ErrorBox, Icon, type IconName, Select } from './components/ui'
import { formatDateTime } from './format'
import { Alerts } from './pages/Alerts'
import { Cameras } from './pages/Cameras'
import { Matches } from './pages/Matches'
import { Overview } from './pages/Overview'
import { People } from './pages/People'
import { Upload } from './pages/Upload'
import { Zones } from './pages/Zones'
import { RunContext, useCameraLabel } from './runs'
import { RefreshContext, useApi } from './useQuery'

const PAGES = {
  overview: { title: 'Overview', icon: 'overview', Component: Overview },
  upload: { title: 'Upload', icon: 'upload', Component: Upload },
  cameras: { title: 'Cameras', icon: 'camera', Component: Cameras },
  people: { title: 'People', icon: 'people', Component: People },
  matches: { title: 'Matches', icon: 'match', Component: Matches },
  zones: { title: 'Zones', icon: 'zone', Component: Zones },
  alerts: { title: 'Alerts', icon: 'alert', Component: Alerts },
} satisfies Record<string, { title: string; icon: IconName; Component: React.FC<{ id?: string }> }>
type PageName = keyof typeof PAGES

/** Read the page from the address, such as #/people/39. */
function readAddress(): { page: PageName; id?: string } {
  const [, name = '', id] = window.location.hash.split('/')
  return name in PAGES ? { page: name as PageName, id } : { page: 'overview' }
}

function useAddress() {
  const [address, setAddress] = useState(readAddress)
  useEffect(() => {
    const update = () => setAddress(readAddress())
    window.addEventListener('hashchange', update)
    return () => window.removeEventListener('hashchange', update)
  }, [])
  return address
}

/** Check the backend every 15 seconds. */
function useHealth(version: number) {
  const [state, setState] = useState<{ ok?: boolean; text: string }>({ text: 'Checking…' })
  useEffect(() => {
    const controller = new AbortController()
    const check = () =>
      getJson<Health>('/api/health', controller.signal).then(
        () => setState({ ok: true, text: 'Backend and database online' }),
        () => !controller.signal.aborted && setState({ ok: false, text: 'Backend or database offline' }),
      )
    check()
    const timer = setInterval(check, 15_000)
    return () => {
      controller.abort()
      clearInterval(timer)
    }
  }, [version])
  return state
}

function Shell() {
  const { page, id } = useAddress()
  const { version, refresh } = useContext(RefreshContext)
  const health = useHealth(version)
  const runs = useApi<Page<Run>>('/runs', { limit: 200 })
  const [choice, setChoice] = useState('') // '': newest run, 'all', or a run ID

  const list = runs.data?.items ?? []
  const run = choice === 'all' ? null : (list.find((item) => item.run_id === choice) ?? list[0] ?? null)
  const selection = useMemo(() => ({ runs: list, run, select: setChoice }), [runs.data, run?.run_id])
  const stats = useApi<Stats>(run || choice === 'all' ? '/stats' : null, { run_id: run?.run_id })
  const { title, Component } = PAGES[page]
  const label = useCameraLabel()

  useEffect(() => {
    document.title = `${title} · AI CCTV Surveillance`
  }, [title])

  return (
    <RunContext value={selection}>
      <div className="layout">
        <aside className="sidebar">
          <div className="brand">
            <span className="brand-mark">
              <Icon name="camera" />
            </span>
            <span>
              AI CCTV
              <small>Surveillance</small>
            </span>
          </div>
          <nav aria-label="Main">
            {Object.entries(PAGES).map(([name, item]) => (
              <a key={name} href={`#/${name}`} aria-current={name === page ? 'page' : undefined}>
                <Icon name={item.icon} />
                <span>{item.title}</span>
                {name === 'alerts' && !!stats.data?.alerts && (
                  <span className="count" aria-label={`${stats.data.alerts} alerts`}>
                    {stats.data.alerts}
                  </span>
                )}
              </a>
            ))}
          </nav>
          <p className="sidebar-note">Shows recorded footage. This is not live CCTV.</p>
        </aside>

        <main>
          <header className="topbar">
            <h1>{title}</h1>
            <span className={`status ${health.ok === undefined ? '' : health.ok ? 'good' : 'critical'}`} role="status">
              <i /> {health.text}
            </span>
            <Select
              label="Run"
              value={choice === 'all' ? 'all' : (run?.run_id ?? '')}
              onChange={setChoice}
              options={[
                ...list.map((item, index) => ({
                  value: item.run_id,
                  label: `${formatDateTime(item.started_at)}${index === 0 ? ' (latest)' : ''} · ${item.cameras.map((camera) => label(camera, item.run_id)).join(', ')}`,
                })),
                { value: 'all', label: 'All runs together' },
              ]}
            />
            <button type="button" className="icon-button" onClick={refresh} aria-label="Refresh" title="Refresh">
              <Icon name="refresh" />
            </button>
          </header>

          {page === 'upload' ? (
            <Upload id={id} />
          ) : runs.error && !runs.loading ? (
            <ErrorBox message={runs.error} />
          ) : !runs.data ? (
            <div className="skeleton" role="status">
              Loading…
            </div>
          ) : list.length === 0 ? (
            <Card title="No recordings analysed yet">
              <Empty>
                <a href="#/upload">Upload a video</a> to start.
              </Empty>
            </Card>
          ) : (
            <Component key={page} id={id} />
          )}
        </main>
      </div>
    </RunContext>
  )
}

export function App() {
  const [version, setVersion] = useState(0)
  const value = useMemo(() => ({ version, refresh: () => setVersion((now) => now + 1) }), [version])
  return (
    <RefreshContext value={value}>
      <Shell />
    </RefreshContext>
  )
}
