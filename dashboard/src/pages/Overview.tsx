import { type Alert, type Page, type Person, type Stats, type Zone, type ZoneVisit } from '../api'
import { AlertTable } from '../components/AlertTable'
import { BarChart, SERIES, StepChart } from '../components/charts'
import { Card, Empty, Icon, type IconName, Loaded, RestrictedBadge } from '../components/ui'
import { formatDuration, formatNumber, secondsBetween } from '../format'
import { occupancy } from '../occupancy'
import { isInRun, useRun } from '../runs'
import { useAll, useApi } from '../useQuery'

function Tile(props: { icon: IconName; label: string; value: number; note: string; critical?: boolean }) {
  return (
    <div className={`card tile ${props.critical ? 'critical' : ''}`}>
      <span className="tile-label">
        <Icon name={props.icon} /> {props.label}
      </span>
      <strong>{formatNumber(props.value)}</strong>
      <span className="muted">{props.note}</span>
    </div>
  )
}

export function Overview() {
  const { run } = useRun()
  const filter = { run_id: run?.run_id }
  const stats = useApi<Stats>('/stats', filter)
  const people = useAll<Person>(run ? '/persons' : null, filter)
  const visits = useAll<ZoneVisit>('/zone-visits', filter)
  const zones = useAll<Zone>('/zones')
  const alerts = useApi<Page<Alert>>('/alerts', { ...filter, limit: 5 })
  const scope = run ? 'In this run' : 'All runs together'

  return (
    <>
      <Loaded query={stats}>
        {(data) => (
          <div className="tiles">
            <Tile icon="camera" label="Cameras" value={data.cameras} note={run ? `Registered, ${run.cameras.length} in this run` : 'Registered. Each processed upload counts as one'} />
            <Tile icon="people" label="Tracked persons" value={data.persons} note={`${scope}, one per track`} />
            <Tile icon="events" label="Tracking events" value={data.events} note={scope} />
            <Tile icon="alert" label="Restricted-area alerts" value={data.alerts} note={scope} critical={data.alerts > 0} />
          </div>
        )}
      </Loaded>

      <div className="columns">
        <Card title="People in view" note="Tracks visible on each camera during the recording">
          {run ? (
            <Loaded query={people}>
              {(data) => {
                const cameras = [...new Set(data.map((person) => person.tracks[0]?.camera_name ?? ''))].sort()
                if (data.length === 0) return <Empty>This run has no person records.</Empty>
                return (
                  <StepChart
                    label="People in view over time"
                    xLabel="Seconds since the first detection"
                    duration={secondsBetween(run.started_at, run.ended_at)}
                    series={cameras.slice(0, SERIES.length).map((camera, index) => ({
                      name: camera,
                      color: SERIES[index]!,
                      points: occupancy(
                        data
                          .filter((person) => person.tracks[0]?.camera_name === camera)
                          .map((person) => ({
                            entered_at: person.first_seen_at,
                            exited_at: person.in_view ? null : person.last_seen_at,
                          })),
                        run.started_at,
                      ),
                    }))}
                  />
                )
              }}
            </Loaded>
          ) : (
            <Empty>Choose a single run to see how it changed over time.</Empty>
          )}
        </Card>

        <Card title="Visits by zone" note={scope}>
          <Loaded query={zones}>
            {(zoneList) => (
              <Loaded query={visits}>
                {(data) =>
                  data.length === 0 ? (
                    <Empty>No zone visits recorded.</Empty>
                  ) : (
                    <BarChart
                      valueName="visits"
                      bars={zoneList
                        .filter((zone) => zone.id !== null && isInRun(run, zone.camera_name))
                        .map((zone) => {
                          const own = data.filter((visit) => visit.zone_id === zone.id)
                          const total = own.reduce((sum, visit) => sum + (visit.duration_seconds ?? 0), 0)
                          return {
                            key: String(zone.id),
                            name: `${zone.camera_name} · ${zone.name}`,
                            tag: zone.is_restricted && <RestrictedBadge />,
                            value: own.length,
                            detail: `${formatDuration(own.length ? total / own.length : null)} on average`,
                          }
                        })
                        .sort((a, b) => b.value - a.value)}
                    />
                  )
                }
              </Loaded>
            )}
          </Loaded>
        </Card>
      </div>

      <Card title="Latest alerts" note={scope} actions={<a href="#/alerts">View all</a>}>
        <Loaded query={alerts}>{(data) => <AlertTable alerts={data.items} />}</Loaded>
      </Card>
    </>
  )
}
