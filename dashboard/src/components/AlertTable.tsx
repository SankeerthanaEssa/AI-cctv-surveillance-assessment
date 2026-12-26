import { useState } from 'react'
import type { Alert } from '../api'
import { formatDateTime } from '../format'
import { Empty, Icon, SnapshotDialog } from './ui'

export function AlertTable({ alerts }: { alerts: Alert[] }) {
  const [open, setOpen] = useState<Alert | null>(null)
  if (alerts.length === 0) return <Empty>No restricted-area alerts.</Empty>
  return (
    <>
      <div className="table-scroll">
        <table className="alerts">
          <thead>
            <tr>
              <th scope="col">Snapshot</th>
              <th scope="col">Alert</th>
              <th scope="col">Zone</th>
              <th scope="col">Camera</th>
              <th scope="col">Person</th>
              <th scope="col">Track</th>
              <th scope="col">Time</th>
            </tr>
          </thead>
          <tbody>
            {alerts.map((alert) => (
              <tr key={alert.id}>
                <td>
                  {alert.snapshot ? (
                    <button
                      type="button"
                      className="thumb"
                      onClick={() => setOpen(alert)}
                      aria-label={`Open the snapshot of alert ${alert.id}`}
                    >
                      <img src={alert.snapshot.url} alt="" loading="lazy" />
                    </button>
                  ) : (
                    <span className="muted">None</span>
                  )}
                </td>
                <td>
                  <span className="badge critical">
                    <Icon name="alert" size={12} /> Alert {alert.id}
                  </span>
                </td>
                <td>{alert.zone_name}</td>
                <td>{alert.camera_name}</td>
                <td>
                  <a href={`#/people/${alert.person_id}`}>Person {alert.person_id}</a>
                </td>
                <td>{alert.track_id}</td>
                <td>{formatDateTime(alert.triggered_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open && <SnapshotDialog alert={open} onClose={() => setOpen(null)} />}
    </>
  )
}
