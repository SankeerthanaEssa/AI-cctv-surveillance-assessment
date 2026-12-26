import { type ReactNode, useContext, useEffect, useRef } from 'react'
import type { Alert } from '../api'
import { formatDateTime } from '../format'
import { type Query, RefreshContext } from '../useQuery'

const ICONS = {
  overview: 'M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z',
  upload: 'M12 16V4M7 9l5-5 5 5M4 15v5h16v-5',
  camera: 'M3 7h12v10H3zM15 11l6-3v8l-6-3z',
  people: 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20c0-4 3-6 6.500-6s6.500 2 6.500 6M16 4.500a3.500 3.500 0 0 1 0 6.500M18 14.500c2.200.8 3.500 2.700 3.500 5.500',
  zone: 'M5 5l14 3-3 11-10-2z',
  match: 'M10 14a4 4 0 0 0 6 .4l3-3a4 4 0 0 0-5.700-5.700l-1.500 1.500M14 10a4 4 0 0 0-6-.4l-3 3a4 4 0 0 0 5.700 5.700l1.500-1.500',
  alert: 'M12 3l10 17.500H2zM12 10v5M12 17.500v.5',
  refresh: 'M20 11a8 8 0 1 0-2.300 6.300M20 5v6h-6',
  events: 'M3 12h4l3-8 4 16 3-8h4',
  enter: 'M10 4h9v16h-9M3 12h11M10 8l4 4-4 4',
  exit: 'M14 4H5v16h9M10 12h11M17 8l4 4-4 4',
  close: 'M5 5l14 14M19 5L5 19',
}
export type IconName = keyof typeof ICONS

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <path d={ICONS[name]} />
    </svg>
  )
}

export function Card(props: {
  title: string
  note?: ReactNode
  actions?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={`card ${props.className ?? ''}`}>
      <header className="card-head">
        <div>
          <h2>{props.title}</h2>
          {props.note && <p className="muted">{props.note}</p>}
        </div>
        {props.actions}
      </header>
      {props.children}
    </section>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="empty">{children}</p>
}

export function ErrorBox({ message }: { message: string }) {
  const { refresh } = useContext(RefreshContext)
  return (
    <div className="error" role="alert">
      <Icon name="alert" />
      <span>{message}</span>
      <button type="button" onClick={refresh}>
        Try again
      </button>
    </div>
  )
}

/** Shows the loading and error states of a query, and otherwise its data. */
export function Loaded<T>({ query, children }: { query: Query<T>; children: (data: T) => ReactNode }) {
  if (query.data !== undefined) {
    return (
      <div className={query.loading ? 'reloading' : ''} aria-busy={query.loading}>
        {children(query.data)}
      </div>
    )
  }
  if (query.error && !query.loading) return <ErrorBox message={query.error} />
  return (
    <div className="skeleton" role="status">
      Loading…
    </div>
  )
}

export function RestrictedBadge() {
  return (
    <span className="badge critical">
      <Icon name="alert" size={12} /> Restricted
    </span>
  )
}

export function Pager(props: {
  total: number
  limit: number
  offset: number
  onChange: (offset: number) => void
}) {
  const { total, limit, offset, onChange } = props
  if (total <= limit && offset === 0) return null
  return (
    <nav className="pager" aria-label="Pages">
      <button type="button" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
        Previous
      </button>
      <span>
        {Math.min(offset + 1, total)}–{Math.min(offset + limit, total)} of {total}
      </span>
      <button type="button" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
        Next
      </button>
    </nav>
  )
}

export function Select(props: {
  label: string
  value: string
  onChange: (value: string) => void
  options: { value: string; label: string }[]
}) {
  return (
    <label className="select">
      <span>{props.label}</span>
      <select value={props.value} onChange={(event) => props.onChange(event.target.value)}>
        {props.options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  )
}

/** The picture of an alert in a large window. */
export function SnapshotDialog({ alert, onClose }: { alert: Alert; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return (
    <dialog
      ref={dialog}
      onCancel={onClose}
      onClick={(event) => event.target === dialog.current && onClose()}
      aria-label={`Snapshot of alert ${alert.id}`}
    >
      <header className="card-head">
        <div>
          <h2>
            Track {alert.track_id} entered restricted zone {alert.zone_name}
          </h2>
          <p className="muted">
            Alert {alert.id} · {alert.camera_name} · person {alert.person_id} · track {alert.track_id} ·{' '}
            {formatDateTime(alert.triggered_at)}
          </p>
        </div>
        <button type="button" className="icon-button" onClick={onClose} aria-label="Close">
          <Icon name="close" />
        </button>
      </header>
      {alert.snapshot && <img src={alert.snapshot.url} alt={`Recorded picture of alert ${alert.id}`} />}
    </dialog>
  )
}
