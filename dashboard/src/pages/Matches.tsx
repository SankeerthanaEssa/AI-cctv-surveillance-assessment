import { useEffect, useState } from 'react'
import type { Match, MatchingSummary, MatchSide, Page } from '../api'
import { Card, Empty, Icon, Loaded, Pager } from '../components/ui'
import { formatDuration, formatNumber, formatTime } from '../format'
import { useRun } from '../runs'
import { useApi } from '../useQuery'

const LIMIT = 10
const score = (value: number | null) => (value === null ? '–' : value.toFixed(2))

function Side({ side, label, time }: { side: MatchSide; label: string; time: string }) {
  return (
    <div className="match-side">
      {side.snapshot_url ? (
        <img
          src={side.snapshot_url}
          alt={`Recorded picture from ${side.camera_name} with track ${side.track_id}`}
          loading="lazy"
        />
      ) : (
        <Empty>No picture</Empty>
      )}
      <strong>
        {side.camera_name}, track {side.track_id}
      </strong>
      <span className="muted">
        <a href={`#/people/${side.person_id}`}>Person {side.person_id}</a> · {label} {formatTime(time)}
      </span>
    </div>
  )
}

function MatchCard({ match }: { match: Match }) {
  return (
    <li className="match">
      <Side side={match.departed} label="last seen" time={match.departed.exited_at} />
      <div className="match-middle">
        <span className="badge">Possible match</span>
        <strong className="score">{score(match.similarity)}</strong>
        <span className="muted">
          similarity (needs {score(match.threshold)})
          <br />
          {formatDuration(match.travel_seconds)} between cameras
        </span>
      </div>
      <Side side={match.arrived} label="first seen" time={match.arrived.entered_at} />
    </li>
  )
}

function Summary({ data }: { data: MatchingSummary }) {
  if (data.tracks_with_appearance === 0) {
    return (
      <Empty>
        This run has no appearance data, so nothing could be compared. Choose a newer run, or run{' '}
        <code>python -m app.pipeline --save-video</code> again.
      </Empty>
    )
  }
  const steps: [string, number, string][] = [
    ['Tracks with appearance data', data.tracks_with_appearance, `of ${data.tracks} tracks`],
    ['Pairs in camera order', data.pairs, 'first camera to second camera'],
    ['Possible travel time', data.pairs_in_time, 'the others are ruled out'],
    ['Look alike', data.pairs_alike, `similarity of ${score(data.threshold)} or more`],
  ]
  return (
    <>
      <dl className="steps">
        {steps.map(([name, value, note]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{formatNumber(value)}</dd>
            <span className="muted">{note}</span>
          </div>
        ))}
        <div>
          <dt>Highest similarity</dt>
          <dd>{score(data.best_similarity)}</dd>
          <span className="muted">among pairs with a possible travel time</span>
        </div>
      </dl>
      <p className="muted">
        Camera order:{' '}
        {data.routes
          .map(
            (route) =>
              `${route.from_camera} → ${route.to_camera} in ${formatDuration(route.min_seconds)} to ${formatDuration(route.max_seconds)}`,
          )
          .join(', ') || 'no routes set'}
        . Lookalikes in view at the same time are not matched.
      </p>
    </>
  )
}

export function Matches() {
  const { run } = useRun()
  const [offset, setOffset] = useState(0)
  useEffect(() => setOffset(0), [run?.run_id])
  const summary = useApi<MatchingSummary>(run ? '/matches/summary' : null, { run_id: run?.run_id })
  const matches = useApi<Page<Match>>('/matches', { run_id: run?.run_id, limit: LIMIT, offset })

  return (
    <>
      <div className="notice caution">
        <Icon name="alert" />
        <span>
          <strong>Possible matches are suggestions, not proven identities.</strong> The model compares
          appearance, mostly clothing, so two people dressed alike can score high. Accuracy between real
          cameras has not been measured.
        </span>
      </div>
      <Card title="How this run was compared" note="Recalculated with the current settings">
        {run?.cameras.length === 1 ? (
          <Empty>
            This run has one camera ({run.cameras[0]}). Matching needs a run with at least two cameras.
          </Empty>
        ) : run ? (
          <Loaded query={summary}>{(data) => <Summary data={data} />}</Loaded>
        ) : (
          <Empty>Choose a single run to see how its tracks were compared.</Empty>
        )}
      </Card>
      <Card title="Possible matches" note="Most similar first">
        <Loaded query={matches}>
          {(data) =>
            data.items.length === 0 ? (
              <Empty>No cross-camera matches{run ? ' in this run' : ''}.</Empty>
            ) : (
              <>
                <ul className="matches">
                  {data.items.map((match) => (
                    <MatchCard key={match.id} match={match} />
                  ))}
                </ul>
                <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
              </>
            )
          }
        </Loaded>
      </Card>
    </>
  )
}
