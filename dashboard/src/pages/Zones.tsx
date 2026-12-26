import { useEffect, useState } from 'react'
import type { Page, Run, Zone, ZoneVisit } from '../api'
import { SERIES, StepChart } from '../components/charts'
import { Card, Empty, Icon, Loaded, Pager, RestrictedBadge, Select } from '../components/ui'
import { formatDateTime, formatDuration, secondsBetween } from '../format'
import { occupancy, peak } from '../occupancy'
import { isInRun, useCameraLabel, useRun } from '../runs'
import { useAll, useApi } from '../useQuery'

const LIMIT = 10

const STATUS: Record<Zone['status'], string> = {
  in_sync: 'Active',
  config_changed: 'Edited, applies on next run',
  config_only: 'New, applies on next run',
  database_only: 'Removed from the settings',
}

/** The shapes of a camera's zones on an empty picture. */
function ZoneMap({ zones }: { zones: Zone[] }) {
  return (
    <svg className="zone-map" viewBox="0 0 160 90" role="img" aria-label="Position of the zones in the picture">
      {zones.map((zone) => {
        const x = zone.polygon.reduce((sum, corner) => sum + corner[0], 0) / zone.polygon.length
        const y = zone.polygon.reduce((sum, corner) => sum + corner[1], 0) / zone.polygon.length
        return (
          <g key={zone.name} className={zone.is_restricted ? 'restricted' : ''}>
            <polygon points={zone.polygon.map((corner) => `${corner[0] * 160},${corner[1] * 90}`).join(' ')} />
            <text x={x * 160} y={y * 90 + 2} textAnchor="middle">
              {zone.name}
            </text>
          </g>
        )
      })}
    </svg>
  )
}

function CameraZones(props: { camera: string; zones: Zone[]; visits: ZoneVisit[]; run: Run | null }) {
  const { camera, zones, visits, run } = props
  const label = useCameraLabel()
  const rows = zones.map((zone, index) => {
    const own = visits.filter((visit) => visit.zone_id === zone.id)
    const times = own.flatMap((visit) => visit.duration_seconds ?? [])
    return {
      zone,
      color: SERIES[index],
      visits: own.length,
      inside: own.filter((visit) => !visit.exited_at).length,
      average: times.length ? times.reduce((sum, time) => sum + time, 0) / times.length : null,
      longest: times.length ? Math.max(...times) : null,
      points: run && occupancy(own, run.started_at),
    }
  })
  const series = rows.flatMap(({ zone, color, points }) => (color && points ? [{ name: zone.name, color, points }] : []))
  return (
    <Card title={label(camera)} note={`${zones.length} ${zones.length === 1 ? 'zone' : 'zones'}`}>
      <div className="zone-top">
        <ZoneMap zones={zones.filter((zone) => zone.status !== 'database_only')} />
        <div className="table-scroll">
          <table className="compact">
            <thead>
              <tr>
                <th scope="col">Zone</th>
                <th scope="col">Inside now</th>
                <th scope="col">Most at once</th>
                <th scope="col">Visits</th>
                <th scope="col">Average time</th>
                <th scope="col">Longest</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.zone.name}>
                  <td>
                    {row.zone.name}
                    <small className="muted">
                      {row.zone.is_restricted && <RestrictedBadge />} {STATUS[row.zone.status]}
                    </small>
                  </td>
                  <td>{row.inside}</td>
                  <td>{row.points ? peak(row.points) : '–'}</td>
                  <td>{row.visits}</td>
                  <td>{formatDuration(row.average)}</td>
                  <td>{formatDuration(row.longest)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <h3>People inside over time</h3>
      {!run ? (
        <Empty>Choose a single run to see occupancy over time.</Empty>
      ) : visits.length === 0 ? (
        <Empty>No visits in this run.</Empty>
      ) : (
        <StepChart
          label={`People inside the zones of ${camera} over time`}
          xLabel="Seconds since the first detection"
          duration={secondsBetween(run.started_at, run.ended_at)}
          series={series}
        />
      )}
    </Card>
  )
}

export function Zones() {
  const { run } = useRun()
  const [zone, setZone] = useState('')
  const [offset, setOffset] = useState(0)
  const zones = useAll<Zone>('/zones')
  const all = useAll<ZoneVisit>('/zone-visits', { run_id: run?.run_id })
  useEffect(() => setZone(''), [run?.run_id])
  useEffect(() => setOffset(0), [run?.run_id, zone])
  const visits = useApi<Page<ZoneVisit>>('/zone-visits', { run_id: run?.run_id, zone_id: zone, limit: LIMIT, offset })

  return (
    <>
      <div className="notice">
        <span>
          Zones are fixed shapes on the picture, so visits and times are only reliable if the camera does not move.
        </span>
      </div>
      <Loaded query={zones}>
        {(everyZone) => {
          const list = everyZone.filter((item) => isInRun(run, item.camera_name))
          const cameras = [...new Set(list.map((item) => item.camera_name))]
          return list.length === 0 ? (
            <Card title="Zones">
              <Empty>
                No zones in this run. For uploaded videos, draw them before processing. For the other
                cameras, add them in <code>config/zones.json</code>.
              </Empty>
            </Card>
          ) : (
            <Loaded query={all}>
              {(everyVisit) => (
                <div className={cameras.length > 1 ? 'columns even' : ''}>
                  {cameras.map((camera) => (
                    <CameraZones
                      key={camera}
                      camera={camera}
                      run={run}
                      zones={list.filter((item) => item.camera_name === camera)}
                      visits={everyVisit.filter((visit) => visit.camera_name === camera)}
                    />
                  ))}
                </div>
              )}
            </Loaded>
          )
        }}
      </Loaded>

      <Card
        title="Zone visits"
        note="Newest first"
        actions={
          <Select
            label="Zone"
            value={zone}
            onChange={setZone}
            options={[
              { value: '', label: 'All zones' },
              ...(zones.data ?? [])
                .filter((item) => item.id !== null && isInRun(run, item.camera_name))
                .map((item) => ({ value: String(item.id), label: `${item.camera_name} · ${item.name}` })),
            ]}
          />
        }
      >
        <Loaded query={visits}>
          {(data) =>
            data.items.length === 0 ? (
              <Empty>No zone visits here.</Empty>
            ) : (
              <>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th scope="col">Zone</th>
                        <th scope="col">Camera</th>
                        <th scope="col">Person</th>
                        <th scope="col">Track ID</th>
                        <th scope="col">Entered</th>
                        <th scope="col">Left</th>
                        <th scope="col">Time spent</th>
                        <th scope="col">Alert</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.items.map((visit) => (
                        <tr key={visit.id}>
                          <td>{visit.zone_name}</td>
                          <td>{visit.camera_name}</td>
                          <td>
                            <a href={`#/people/${visit.person_id}`}>Person {visit.person_id}</a>
                          </td>
                          <td>{visit.track_id}</td>
                          <td>{formatDateTime(visit.entered_at)}</td>
                          <td>
                            {visit.exited_at ? formatDateTime(visit.exited_at) : <span className="badge good">Inside</span>}
                          </td>
                          <td>{formatDuration(visit.duration_seconds)}</td>
                          <td>
                            {visit.alert_id ? (
                              <span className="badge critical">
                                <Icon name="alert" size={12} /> Alert {visit.alert_id}
                              </span>
                            ) : (
                              '–'
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
              </>
            )
          }
        </Loaded>
      </Card>
    </>
  )
}
