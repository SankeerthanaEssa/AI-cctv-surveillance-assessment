import { type ReactNode, useContext, useEffect, useRef, useState } from 'react'
import {
  getJson,
  sendJson,
  sendVideo,
  type Stats,
  type Upload as UploadItem,
  type UploadLimits,
  type UploadList,
  url,
} from '../api'
import { Card, Empty, ErrorBox, Icon, Loaded } from '../components/ui'
import { ZoneEditor } from '../components/ZoneEditor'
import { formatDateTime, formatDuration } from '../format'
import { type Corner, type DrawnZone, zoneProblem } from '../polygon'
import { zoneNotes } from '../zoneNotes'
import { useRun } from '../runs'
import { RefreshContext, useApi } from '../useQuery'

const megabytes = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)} MB`
const message = (error: unknown) => (error instanceof Error ? error.message : String(error))
const isActive = (upload: UploadItem) => upload.state === 'starting' || upload.state === 'processing'

const STATES: Record<UploadItem['state'], string> = {
  uploaded: 'Ready to process',
  starting: 'Starting',
  processing: 'Processing',
  finished: 'Finished',
  failed: 'Failed',
}

function Problem({ children }: { children: ReactNode }) {
  return (
    <div className="error" role="alert">
      <Icon name="alert" />
      <span>{children}</span>
    </div>
  )
}

function Progress({ percent, label }: { percent: number; label: string }) {
  return (
    <div className="progress">
      <div className="progress-text">
        <span>{label}</span>
        <strong>{percent}%</strong>
      </div>
      <div role="progressbar" aria-label={label} aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
        <i style={{ width: `${percent}%` }} />
      </div>
    </div>
  )
}

function Picker({ limits }: { limits: UploadLimits }) {
  const { refresh } = useContext(RefreshContext)
  const [percent, setPercent] = useState<number | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const sending = useRef<AbortController | null>(null)
  useEffect(() => () => sending.current?.abort(), []) // leaving the page stops the upload

  const send = async (file: File | undefined) => {
    if (!file) return
    if (!file.name.toLowerCase().endsWith('.mp4')) return setProblem('Choose an MP4 video.')
    if (file.size > limits.max_megabytes * 1024 * 1024)
      return setProblem(`The video is larger than ${limits.max_megabytes} MB.`)
    setProblem(null)
    setPercent(0)
    sending.current = new AbortController()
    try {
      const upload = await sendVideo(file, setPercent, sending.current.signal)
      refresh()
      window.location.hash = `#/upload/${upload.id}`
    } catch (error) {
      if (!sending.current.signal.aborted) setProblem(message(error))
    }
    setPercent(null)
    if (input.current) input.current.value = '' // allows choosing the same file again
  }

  return (
    <Card title="1. Choose a video" note={`MP4, up to ${limits.max_megabytes} MB and ${limits.max_minutes} minutes`}>
      {problem && <Problem>{problem}</Problem>}
      {percent === null ? (
        <label
          className={`drop ${over ? 'over' : ''}`}
          onDragOver={(event) => {
            event.preventDefault()
            setOver(true)
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(event) => {
            event.preventDefault()
            setOver(false)
            void send(event.dataTransfer.files[0])
          }}
        >
          <Icon name="upload" size={28} />
          <strong>Select an MP4 video</strong>
          <span className="muted">or drop it here</span>
          <input
            ref={input}
            type="file"
            accept="video/mp4,.mp4"
            onChange={(event) => void send(event.target.files?.[0])}
          />
        </label>
      ) : (
        <>
          <Progress percent={percent} label={percent < 100 ? 'Uploading' : 'Checking the video'} />
          <button type="button" onClick={() => sending.current?.abort()}>
            Cancel
          </button>
        </>
      )}
      <p className="muted">
        The video stays on the computer that runs this project. Only upload footage you are allowed to use.
      </p>
    </Card>
  )
}

/** Draw zones on a picture of the video, save them, then start processing. */
function Prepare({ upload, onChange }: { upload: UploadItem; onChange: (upload: UploadItem) => void }) {
  const [zones, setZones] = useState<DrawnZone[]>(upload.zones)
  const [draft, setDraft] = useState<Corner[]>([])
  const [seconds, setSeconds] = useState(0)
  const [shown, setShown] = useState(0) // follows the slider after a short pause
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  useEffect(() => {
    const timer = setTimeout(() => setShown(seconds), 200)
    return () => clearTimeout(timer)
  }, [seconds])

  const saved = JSON.stringify(zones) === JSON.stringify(upload.zones)
  const mistake = draft.length > 0 ? 'Finish the zone you are drawing, or undo its corners.' : zoneProblem(zones)
  const act = async (action: () => Promise<UploadItem>) => {
    setBusy(true)
    setProblem(null)
    try {
      const result = await action()
      setZones(result.zones)
      onChange(result)
    } catch (error) {
      setProblem(message(error))
    }
    setBusy(false)
  }

  return (
    <>
      <Card
        title="2. Draw restricted zones"
        note={
          upload.zones_locked
            ? 'These zones are fixed, because processing has already started once'
            : 'Only feet inside a zone you draw here can raise an alert. This step is optional'
        }
      >
        <label className="slider">
          <span>Picture at {formatDuration(seconds)}</span>
          <input
            type="range"
            min={0}
            max={Math.max(0, upload.duration_seconds - 0.5)}
            step={0.1}
            value={seconds}
            onChange={(event) => setSeconds(Number(event.target.value))}
          />
        </label>
        <ZoneEditor
          picture={url(`/uploads/${upload.id}/frame`, { seconds: shown })}
          ratio={upload.height / upload.width}
          zones={zones}
          draft={draft}
          disabled={upload.zones_locked || busy}
          onChange={(newZones, newDraft) => {
            setZones(newZones)
            setDraft(newDraft)
          }}
        />
        {!upload.zones_locked && (
          <div className="save">
            <button
              type="button"
              className="primary"
              disabled={busy || saved || mistake !== null}
              onClick={() => void act(() => sendJson(`/uploads/${upload.id}/zones`, 'PUT', { zones }))}
            >
              Save zones
            </button>
            <span className="muted" role="status">
              {mistake ?? (!saved ? 'Not saved yet.' : zones.length > 0 ? 'All zones are saved.' : '')}
            </span>
          </div>
        )}
      </Card>
      <Card title="3. Start processing" note="Takes roughly as long as the video, plus start-up">
        {upload.zones.length === 0 && saved && draft.length === 0 && (
          <p className="notice">No zones are saved, so there will be no zone visits and no alerts.</p>
        )}
        {problem && <Problem>{problem}</Problem>}
        <button
          type="button"
          className="primary"
          disabled={busy || !saved || draft.length > 0}
          onClick={() => void act(() => sendJson(`/uploads/${upload.id}/start`, 'POST'))}
        >
          {upload.state === 'failed'
            ? 'Try again'
            : upload.zones.length === 0
              ? 'Start without zones'
              : 'Start processing'}
        </button>
        {(!saved || draft.length > 0) && <span className="muted"> Save the zones first.</span>}
      </Card>
    </>
  )
}

function Results({ upload }: { upload: UploadItem }) {
  const { runs, select } = useRun()
  const stats = useApi<Stats>('/stats', { run_id: upload.run_id })
  const show = () => select(upload.run_id!)
  const notes = zoneNotes(upload.zone_checks)
  return (
    <Card title="Results" note="Saved in the database">
      <Loaded query={stats}>
        {(data) =>
          data.persons === 0 ? (
            <Empty>No people were found in this video.</Empty>
          ) : (
            <>
              <dl className="facts">
                <div>
                  <dt>Tracks</dt>
                  <dd>{data.persons}</dd>
                </div>
                <div>
                  <dt>Zone visits</dt>
                  <dd>{data.zone_visits}</dd>
                </div>
                <div className={data.alerts ? 'critical-text' : ''}>
                  <dt>Restricted-area alerts</dt>
                  <dd>{data.alerts}</dd>
                </div>
              </dl>
              {notes.map((note) => (
                <p key={note.text} className={note.warning ? 'zone-warning' : 'muted'} role={note.warning ? 'alert' : undefined}>
                  {note.warning && <Icon name="alert" size={16} />} <span>{note.text}</span>
                </p>
              ))}
              {upload.zone_checks === null && upload.zones.length > 0 && data.zone_visits === 0 && (
                <p className="zone-warning" role="alert">
                  <Icon name="alert" size={16} />{' '}
                  <span>
                    No feet entered a zone. If people seem to pass through it in the video, it may be drawn on a wall.
                    Upload the video again and draw the zone on the floor.
                  </span>
                </p>
              )}
              {runs.some((run) => run.run_id === upload.run_id) && (
                <div className="buttons results">
                  <a className="button primary" href="#/cameras" onClick={show}>
                    Watch the marked video
                  </a>
                  <a className="button" href="#/people" onClick={show}>
                    People and track IDs
                  </a>
                  <a className="button" href="#/zones" onClick={show}>
                    Zone visits
                  </a>
                  <a className="button" href="#/alerts" onClick={show}>
                    Alerts
                  </a>
                </div>
              )}
              <p className="muted">
                A track ID is a temporary number, not a person's identity. The same person can have several, and an ID can
                still move to someone else when people cross.
              </p>
            </>
          )
        }
      </Loaded>
    </Card>
  )
}

function Details({ id }: { id: string }) {
  const { refresh, version } = useContext(RefreshContext)
  const [upload, setUpload] = useState<UploadItem | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const active = upload !== null && isActive(upload)

  useEffect(() => {
    const controller = new AbortController()
    const load = () =>
      getJson<UploadItem>(url(`/uploads/${encodeURIComponent(id)}`), controller.signal).then(
        (data) => {
          setUpload(data)
          setProblem(null)
        },
        (error) => !controller.signal.aborted && setProblem(message(error)),
      )
    void load()
    const timer = active ? setInterval(load, 1000) : undefined
    return () => {
      controller.abort()
      clearInterval(timer)
    }
  }, [id, active, version])

  // When processing ends, the other pages need the new run.
  const wasActive = useRef(false)
  useEffect(() => {
    if (wasActive.current && !active) refresh()
    wasActive.current = active
  }, [active, refresh])

  if (!upload) return problem ? <ErrorBox message={problem} /> : <div className="skeleton">Loading…</div>
  return (
    <>
      <div className="notice">
        <span>
          <strong>{upload.file_name}</strong>{' '}
          <span className="muted">
            {formatDuration(upload.duration_seconds)} · {upload.width}×{upload.height} · {megabytes(upload.size_bytes)}
          </span>
        </span>
        <a href="#/upload">Upload another video</a>
      </div>
      {problem && <Problem>{problem}</Problem>}
      {upload.state === 'failed' && <Problem>Processing failed. {upload.error}</Problem>}
      {active && (
        <Card title="Processing" note="You can leave this page. Processing continues">
          <Progress
            percent={upload.progress}
            label={upload.state === 'starting' ? 'Starting the AI models' : 'Finding and following people'}
          />
        </Card>
      )}
      {upload.state === 'finished' && <Results upload={upload} />}
      {(upload.state === 'uploaded' || upload.state === 'failed') && (
        <Prepare key={upload.id} upload={upload} onChange={setUpload} />
      )}
    </>
  )
}

function DeleteDialog({ upload, onClose }: { upload: UploadItem; onClose: () => void }) {
  const { refresh } = useContext(RefreshContext)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  const confirm = async () => {
    setBusy(true)
    try {
      await sendJson(`/uploads/${upload.id}`, 'DELETE')
      onClose()
      refresh()
    } catch (error) {
      setProblem(message(error))
      setBusy(false)
    }
  }

  return (
    <dialog ref={dialog} className="confirm" onCancel={onClose} aria-labelledby="delete-title">
      <h2 id="delete-title">Delete upload?</h2>
      <p>
        <strong>{upload.file_name}</strong> and its results will be deleted. This cannot be undone.
      </p>
      {problem && <Problem>{problem}</Problem>}
      <div className="buttons">
        <button type="button" onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button type="button" className="delete" onClick={() => void confirm()} disabled={busy}>
          Delete
        </button>
      </div>
    </dialog>
  )
}

export function Upload({ id }: { id?: string }) {
  const list = useApi<UploadList>('/uploads')
  const [deleting, setDeleting] = useState<UploadItem | null>(null)
  if (id) return <Details key={id} id={id} />
  return (
    <Loaded query={list}>
      {({ limits, items }) => (
        <div className="stack">
          <Picker limits={limits} />
          <Card title="Uploaded videos" note="Newest first">
            {items.length === 0 ? (
              <Empty>Nothing uploaded yet.</Empty>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Video</th>
                      <th scope="col">Status</th>
                      <th scope="col">Length</th>
                      <th scope="col">Restricted zones</th>
                      <th scope="col">Uploaded</th>
                      <th scope="col">
                        <span className="hidden">Delete</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => (
                      <tr key={item.id}>
                        <td>
                          <a href={`#/upload/${item.id}`}>{item.file_name}</a>
                        </td>
                        <td>
                          <span
                            className={`badge ${item.state === 'failed' ? 'critical' : item.state === 'finished' ? 'good' : ''}`}
                          >
                            {STATES[item.state]}
                            {item.state === 'processing' && ` ${item.progress}%`}
                          </span>
                        </td>
                        <td>{formatDuration(item.duration_seconds)}</td>
                        <td>{item.zones.length}</td>
                        <td>{formatDateTime(item.created_at)}</td>
                        <td>
                          <button
                            type="button"
                            className="delete"
                            disabled={items.some(isActive)}
                            title={items.some(isActive) ? 'Wait until processing is finished' : undefined}
                            onClick={() => setDeleting(item)}
                          >
                            Delete<span className="hidden"> {item.file_name}</span>
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
          {deleting && <DeleteDialog upload={deleting} onClose={() => setDeleting(null)} />}
        </div>
      )}
    </Loaded>
  )
}
