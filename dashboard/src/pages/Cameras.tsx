import { useRef, useState } from 'react'
import type { Alert, Camera, Page, Person, Run, Video } from '../api'
import { Card, Empty, ErrorBox, Icon, Loaded } from '../components/ui'
import { formatDateTime } from '../format'
import { isInRun, useCameraLabel, useRun } from '../runs'
import { useAll, useApi } from '../useQuery'

function Panel(props: { camera: Camera; run: Run; video?: Video; loading: boolean }) {
  const { camera, run, video, loading } = props
  const [failed, setFailed] = useState(false)
  const filter = { run_id: run.run_id, camera_id: camera.id, limit: 1 }
  const people = useApi<Page<Person>>('/persons', filter)
  const alerts = useApi<Page<Alert>>('/alerts', filter)
  const label = useCameraLabel()
  return (
    <section className="card camera">
      <header className="card-head">
        <div>
          <h2>{label(camera.name)}</h2>
          <p className="muted">{camera.source}</p>
        </div>
        <span className="badge recorded">Recorded playback</span>
      </header>
      <div className="screen">
        {video?.url && !failed ? (
          <video
            src={video.url}
            controls
            muted
            playsInline
            preload="metadata"
            aria-label={`Recorded video of ${camera.name} with boxes, track IDs and zones`}
            onError={() => setFailed(true)}
          />
        ) : (
          <Empty>
            {loading ? (
              'Loading…'
            ) : failed ? (
              'The video could not be played.'
            ) : (
              <>
                No playable video for this run. Run the pipeline with <code>--save-video</code>.
              </>
            )}
          </Empty>
        )}
      </div>
      <dl className="facts">
        <div>
          <dt>Analysed</dt>
          <dd>{formatDateTime(run.started_at)}</dd>
        </div>
        <div>
          <dt>Tracked persons</dt>
          <dd>{people.data?.total ?? '–'}</dd>
        </div>
        <div className={alerts.data?.total ? 'critical-text' : ''}>
          <dt>Alerts</dt>
          <dd>
            {!!alerts.data?.total && <Icon name="alert" size={14} />} {alerts.data?.total ?? '–'}
          </dd>
        </div>
      </dl>
    </section>
  )
}

export function Cameras() {
  const { run, runs } = useRun()
  const shown = run ?? runs[0]! // "all runs" has no single recording, so show the newest
  const cameras = useAll<Camera>('/cameras')
  const videos = useApi<Video[]>('/videos', { run_id: shown.run_id })
  const wall = useRef<HTMLDivElement>(null)
  const each = (action: (video: HTMLVideoElement) => void) =>
    wall.current?.querySelectorAll('video').forEach(action)

  return (
    <>
      <div className="notice">
        <span>
          <strong>Recorded videos, not live CCTV.</strong> They show the pictures that were analysed (5 per
          second), with boxes, track IDs and zones.
          {!run && ' Each run has its own recording, so this page shows the latest run.'}
        </span>
        <div className="buttons">
          <button type="button" onClick={() => each((video) => void video.play().catch(() => {}))}>
            Play all
          </button>
          <button type="button" onClick={() => each((video) => video.pause())}>
            Pause all
          </button>
          <button type="button" onClick={() => each((video) => (video.currentTime = 0))}>
            Back to start
          </button>
        </div>
      </div>
      {videos.error && <ErrorBox message={videos.error} />}
      <Loaded query={cameras}>
        {(all) => {
          // A camera that saw nobody is not listed in the run, but it can still have a video.
          const recorded = (name: string) =>
            videos.data?.some((video) => video.run_id === shown.run_id && video.camera_name === name && video.url)
          const list = all.filter((camera) => isInRun(shown, camera.name) || recorded(camera.name))
          return list.length === 0 ? (
            <Card title="Cameras">
              <Empty>No cameras registered.</Empty>
            </Card>
          ) : (
            <div className={list.length > 1 ? 'columns even' : 'single'} ref={wall}>
              {list.map((camera) => (
                <Panel
                  key={`${camera.id} ${shown.run_id}`}
                  camera={camera}
                  run={shown}
                  loading={videos.loading}
                  // While another run is loading, the list still holds the previous run's videos.
                  video={videos.data?.find(
                    (video) => video.run_id === shown.run_id && video.camera_name === camera.name,
                  )}
                />
              ))}
            </div>
          )
        }}
      </Loaded>
    </>
  )
}
