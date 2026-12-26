import { type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from 'react'
import { countAt, peak, type Point } from '../occupancy'

/** Series colours in fixed order, checked for colour blindness on the card background. */
export const SERIES = Array.from({ length: 8 }, (_, index) => `var(--series-${index + 1})`)

export interface Series {
  name: string
  color: string
  points: Point[]
}

function TableView({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <details className="table-view">
      <summary>View as table</summary>
      <div className="table-scroll short">
        <table>
          <thead>
            <tr>
              {head.map((name) => (
                <th key={name} scope="col">
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index}>
                {row.map((cell, column) => (
                  <td key={column}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(600)
  useEffect(() => {
    if (!ref.current) return
    const observer = new ResizeObserver(([entry]) => entry && setWidth(entry.contentRect.width))
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])
  return [ref, width] as const
}

/** The smallest of 1, 2, 5, 10, 20, 50... that gives at most this many steps. */
function niceStep(range: number, steps: number): number {
  for (let scale = 1; ; scale *= 10) {
    for (const factor of [1, 2, 5]) {
      if (range / (factor * scale) <= steps) return factor * scale
    }
  }
}

const HEIGHT = 220
const MARGIN = { top: 10, right: 12, bottom: 38, left: 32 }

/** Whole numbers that change at certain moments, such as the number of people in view. */
export function StepChart(props: { series: Series[]; duration: number; label: string; xLabel: string }) {
  const { series, label, xLabel } = props
  const duration = Math.max(props.duration, 1)
  const [ref, width] = useWidth()
  const [cursor, setCursor] = useState<number | null>(null) // seconds

  const highest = Math.max(1, ...series.map((item) => peak(item.points)))
  const yStep = niceStep(highest, 4)
  const top = Math.ceil(highest / yStep) * yStep
  const plotWidth = Math.max(50, width - MARGIN.left - MARGIN.right)
  const bottom = HEIGHT - MARGIN.bottom
  const x = (seconds: number) => MARGIN.left + (seconds / duration) * plotWidth
  const y = (count: number) => bottom - (count / top) * (bottom - MARGIN.top)
  const xStep = niceStep(duration, Math.max(2, Math.floor(plotWidth / 70)))
  const ticks = (step: number, end: number) =>
    Array.from({ length: Math.floor(end / step) + 1 }, (_, index) => index * step)

  // The pointer snaps to the 5 frames per second that were analysed.
  const snap = (seconds: number) => Math.min(duration, Math.max(0, Math.round(seconds * 5) / 5))
  const onKeyDown = (event: KeyboardEvent) => {
    const move = { ArrowLeft: -0.2, ArrowRight: 0.2, PageDown: -5, PageUp: 5 }[event.key]
    if (move === undefined) return
    event.preventDefault()
    setCursor((now) => snap((now ?? 0) + move))
  }

  const moments = [...new Set(series.flatMap((item) => item.points.map(([at]) => at)))].sort(
    (a, b) => a - b,
  )
  return (
    <figure className="chart">
      {series.length > 1 && (
        <ul className="legend">
          {series.map((item) => (
            <li key={item.name}>
              <i className="line-key" style={{ background: item.color }} />
              {item.name}
            </li>
          ))}
        </ul>
      )}
      <div className="plot" ref={ref}>
        <svg
          width="100%"
          height={HEIGHT}
          role="img"
          aria-label={`${label}. Use the arrow keys to read values.`}
          tabIndex={0}
          onFocus={() => setCursor((now) => now ?? 0)}
          onBlur={() => setCursor(null)}
          onKeyDown={onKeyDown}
          onPointerMove={(event) => {
            const left = event.currentTarget.getBoundingClientRect().left
            setCursor(snap(((event.clientX - left - MARGIN.left) / plotWidth) * duration))
          }}
          onPointerLeave={() => setCursor(null)}
        >
          {ticks(yStep, top).map((value) => (
            <g key={value}>
              <line
                className={value === 0 ? 'axis' : 'grid'}
                x1={MARGIN.left}
                x2={MARGIN.left + plotWidth}
                y1={y(value)}
                y2={y(value)}
              />
              <text x={MARGIN.left - 8} y={y(value) + 4} textAnchor="end">
                {value}
              </text>
            </g>
          ))}
          {ticks(xStep, duration).map((value) => (
            <text key={value} x={x(value)} y={bottom + 17} textAnchor="middle">
              {value}
            </text>
          ))}
          <text x={MARGIN.left + plotWidth / 2} y={HEIGHT - 4} textAnchor="middle">
            {xLabel}
          </text>
          {series.map((item, index) => (
            <path
              key={item.name}
              className="line"
              // Dashes keep the line below visible where two lines have the same value.
              strokeDasharray={index ? '7 5' : undefined}
              stroke={item.color}
              d={
                item.points
                  .map(([at, count], index) => (index ? `H${x(at)}V${y(count)}` : `M${x(at)},${y(count)}`))
                  .join('') + `H${x(duration)}`
              }
            />
          ))}
          {cursor !== null && (
            <g>
              <line className="crosshair" x1={x(cursor)} x2={x(cursor)} y1={MARGIN.top} y2={bottom} />
              {series.map((item) => (
                <circle
                  key={item.name}
                  className="dot"
                  r={5}
                  cx={x(cursor)}
                  cy={y(countAt(item.points, cursor))}
                  fill={item.color}
                />
              ))}
            </g>
          )}
        </svg>
        {cursor !== null && (
          <div
            className="tooltip"
            role="status"
            style={
              x(cursor) > width / 2
                ? { right: width - x(cursor) + 12 }
                : { left: x(cursor) + 12 }
            }
          >
            <div className="muted">{cursor.toFixed(1)} s</div>
            {series.map((item) => (
              <div key={item.name}>
                <i className="line-key" style={{ background: item.color }} />
                <strong>{countAt(item.points, cursor)}</strong> {item.name}
              </div>
            ))}
          </div>
        )}
      </div>
      <TableView
        head={['From (seconds)', ...series.map((item) => item.name)]}
        rows={moments.map((at) => [at.toFixed(1), ...series.map((item) => countAt(item.points, at))])}
      />
    </figure>
  )
}

export interface Bar {
  key: string
  name: string
  tag?: ReactNode
  value: number
  detail: string
}

/** Compare one number between a few things. Every bar shows its value. */
export function BarChart({ bars, valueName }: { bars: Bar[]; valueName: string }) {
  const highest = Math.max(1, ...bars.map((bar) => bar.value))
  return (
    <figure className="chart">
      <ul className="bars">
        {bars.map((bar) => (
          <li key={bar.key} tabIndex={0} aria-label={`${bar.name}: ${bar.value} ${valueName}. ${bar.detail}`}>
            <span className="bar-name">
              {bar.name} {bar.tag}
            </span>
            <span className="bar-track">
              <i style={{ width: `calc((100% - 48px) * ${bar.value / highest})` }} />
              <b>{bar.value}</b>
            </span>
            <span className="tooltip" aria-hidden="true">
              <strong>{bar.value}</strong> {valueName}
              <span className="muted"> · {bar.detail}</span>
            </span>
          </li>
        ))}
      </ul>
      <TableView
        head={['Name', valueName, 'Detail']}
        rows={bars.map((bar) => [bar.name, bar.value, bar.detail])}
      />
    </figure>
  )
}
