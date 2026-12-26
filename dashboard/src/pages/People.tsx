import { useEffect, useState } from 'react'
import type { Page, Person, Timeline, TimelineType } from '../api'
import { Card, Empty, Icon, type IconName, Loaded, Pager, Select } from '../components/ui'
import { formatDateTime, formatDuration, formatTime, secondsBetween } from '../format'
import { useCameraOptions, useRun } from '../runs'
import { useApi } from '../useQuery'

const LIMIT = 15

const STEPS: Record<TimelineType, { icon: IconName; text: (camera: string, zone: string) => string }> = {
  camera_entry: { icon: 'enter', text: (camera) => `Appeared on ${camera}` },
  zone_entry: { icon: 'zone', text: (_, zone) => `Entered zone ${zone}` },
  alert: { icon: 'alert', text: (_, zone) => `Restricted-area alert: ${zone}` },
  zone_exit: { icon: 'zone', text: (_, zone) => `Left zone ${zone}` },
  camera_exit: { icon: 'exit', text: (camera) => `Last seen on ${camera}` },
}

function PersonTimeline({ id }: { id: string }) {
  const query = useApi<Timeline>(`/persons/${encodeURIComponent(id)}/timeline`)
  return (
    <Card
      title={`Person ${id}`}
      className="timeline-card"
      actions={
        <a className="icon-button" href="#/people" aria-label="Close timeline">
          <Icon name="close" />
        </a>
      }
    >
      <Loaded query={query}>
        {({ person, timeline, zone_visits }) => (
          <>
            <p className="muted">
              {person.tracks.map((track) => `${track.camera_name}, track ${track.track_id}`).join(' · ')}
              {' · '}
              {person.in_view ? 'still in view' : formatDuration(secondsBetween(person.first_seen_at, person.last_seen_at))}
              {' · '}
              {zone_visits.length} zone {zone_visits.length === 1 ? 'visit' : 'visits'}
            </p>
            <ol className="timeline">
              {timeline.map((item, index) => (
                <li key={index} className={item.type === 'alert' ? 'critical' : ''}>
                  <span className="timeline-icon">
                    <Icon name={STEPS[item.type].icon} size={14} />
                  </span>
                  <span>{STEPS[item.type].text(item.camera_name, item.zone_name ?? '')}</span>
                  <span className="muted">
                    {formatTime(item.time)} (+{secondsBetween(person.first_seen_at, item.time).toFixed(1)} s)
                  </span>
                </li>
              ))}
            </ol>
          </>
        )}
      </Loaded>
    </Card>
  )
}

export function People({ id }: { id?: string }) {
  const { run } = useRun()
  const [camera, setCamera] = useState('')
  const [offset, setOffset] = useState(0)
  const cameraOptions = useCameraOptions()
  useEffect(() => setCamera(''), [run?.run_id])
  useEffect(() => setOffset(0), [run?.run_id, camera])
  const people = useApi<Page<Person>>('/persons', { run_id: run?.run_id, camera_id: camera, limit: LIMIT, offset })

  return (
    <>
      <div className="filters">
        <Select
          label="Camera"
          value={camera}
          onChange={setCamera}
          options={cameraOptions}
        />
      </div>
      <div className={id ? 'columns' : ''}>
        <Card
          title="Tracked persons"
          note="One record is one track. The same real person can have several. Select one to see the timeline."
        >
          <Loaded query={people}>
            {(data) =>
              data.items.length === 0 ? (
                <Empty>No person records here.</Empty>
              ) : (
                <>
                  <div className="table-scroll">
                    <table className="selectable">
                      <thead>
                        <tr>
                          <th scope="col">Person</th>
                          <th scope="col">Camera</th>
                          <th scope="col">Track ID</th>
                          <th scope="col">Entry</th>
                          <th scope="col">Exit</th>
                          <th scope="col">Time in view</th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.items.map((person) => {
                          const address = `#/people/${person.id}`
                          return (
                            <tr
                              key={person.id}
                              className={String(person.id) === id ? 'selected' : ''}
                              onClick={() => (window.location.hash = address)}
                            >
                              <td>
                                <a href={address}>Person {person.id}</a>
                              </td>
                              <td>{person.tracks.map((track) => track.camera_name).join(', ')}</td>
                              <td>{person.tracks.map((track) => track.track_id).join(', ')}</td>
                              <td>{formatDateTime(person.first_seen_at)}</td>
                              <td>
                                {person.in_view ? (
                                  <span className="badge good">In view</span>
                                ) : (
                                  formatDateTime(person.last_seen_at)
                                )}
                              </td>
                              <td>{formatDuration(secondsBetween(person.first_seen_at, person.last_seen_at))}</td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                  <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
                </>
              )
            }
          </Loaded>
        </Card>
        {id && <PersonTimeline key={id} id={id} />}
      </div>
    </>
  )
}
