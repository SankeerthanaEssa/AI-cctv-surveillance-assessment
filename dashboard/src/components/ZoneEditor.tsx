import { type KeyboardEvent, type PointerEvent, useRef, useState } from 'react'
import { type Corner, type DrawnZone, freeName, limit } from '../polygon'
import { Icon } from './ui'

const WIDTH = 1000 // units of the drawing; the height follows from the shape of the picture

interface Props {
  picture: string // address of the picture to draw on
  ratio: number // height divided by width
  zones: DrawnZone[]
  draft: Corner[] // corners of the zone that is not finished yet
  disabled: boolean
  onChange: (zones: DrawnZone[], draft: Corner[]) => void
}

/** Click corners on the picture to draw zones. Finished corners can be moved. */
export function ZoneEditor({ picture, ratio, zones, draft, disabled, onChange }: Props) {
  const svg = useRef<SVGSVGElement>(null)
  const [dragged, setDragged] = useState<{ zone: number; corner: number } | null>(null)
  const height = WIDTH * ratio
  const points = (polygon: Corner[]) => polygon.map(([x, y]) => `${x * WIDTH},${y * height}`).join(' ')

  const position = (event: PointerEvent): Corner => {
    const box = svg.current!.getBoundingClientRect()
    return limit((event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height)
  }
  const finish = () => onChange([...zones, { name: freeName(zones), polygon: draft }], [])
  const moveCorner = (zone: number, corner: number, to: Corner) =>
    onChange(
      zones.map((item, index) =>
        index === zone ? { ...item, polygon: item.polygon.map((old, i) => (i === corner ? to : old)) } : item,
      ),
      draft,
    )
  const onCornerKey = (event: KeyboardEvent, zone: number, corner: number, [x, y]: Corner) => {
    const step = event.shiftKey ? 0.05 : 0.01
    const move = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[event.key]
    if (!move || disabled) return
    event.preventDefault()
    moveCorner(zone, corner, limit(x + move[0]!, y + move[1]!))
  }

  return (
    <div className="editor">
      {!disabled && (
        <div className="floor-help">
          <strong>Draw on the floor, not on walls or people.</strong>
          <ul>
            <li>Imagine tape on the ground around the area where people must not stand.</li>
            <li>Only feet count. Someone who walks past in front of the zone raises no alert.</li>
            <li>To guard a door or a shelf, draw the piece of floor in front of it.</li>
          </ul>
        </div>
      )}
      <div className="editor-picture" style={{ aspectRatio: `1 / ${ratio}` }}>
        <img src={picture} alt="One picture of the uploaded video" />
        <svg
          ref={svg}
          viewBox={`0 0 ${WIDTH} ${height}`}
          className={disabled ? '' : 'drawing'}
          role="group"
          aria-label="Restricted zones. Click to add corners."
          onClick={(event) => {
            if (!disabled) onChange(zones, [...draft, position(event as unknown as PointerEvent)])
          }}
          onPointerMove={(event) => dragged && moveCorner(dragged.zone, dragged.corner, position(event))}
          onPointerUp={() => setDragged(null)}
          onPointerCancel={() => setDragged(null)}
        >
          {zones.map((zone, index) => (
            <g key={index}>
              <polygon className="zone" points={points(zone.polygon)} />
              <text
                x={(zone.polygon.reduce((sum, corner) => sum + corner[0], 0) / zone.polygon.length) * WIDTH}
                y={(zone.polygon.reduce((sum, corner) => sum + corner[1], 0) / zone.polygon.length) * height}
                textAnchor="middle"
              >
                {zone.name}
              </text>
              {!disabled &&
                zone.polygon.map((corner, number) => (
                  <circle
                    key={number}
                    className="corner"
                    cx={corner[0] * WIDTH}
                    cy={corner[1] * height}
                    r={11}
                    tabIndex={0}
                    role="button"
                    aria-label={`Corner ${number + 1} of ${zone.name}. Move it with the arrow keys.`}
                    onKeyDown={(event) => onCornerKey(event, index, number, corner)}
                    onClick={(event) => event.stopPropagation()} // moving a corner must not add one
                    onPointerDown={(event) => {
                      event.currentTarget.setPointerCapture(event.pointerId)
                      setDragged({ zone: index, corner: number })
                    }}
                  />
                ))}
            </g>
          ))}
          {draft.length > 0 && (
            <g>
              <polyline className="draft" points={points(draft)} />
              {draft.map((corner, number) => (
                <circle
                  key={number}
                  className={number === 0 && draft.length >= 3 ? 'corner first' : 'corner'}
                  cx={corner[0] * WIDTH}
                  cy={corner[1] * height}
                  r={number === 0 && draft.length >= 3 ? 15 : 8}
                  onClick={(event) => {
                    event.stopPropagation()
                    if (number === 0 && draft.length >= 3) finish() // back at the start: the zone is closed
                  }}
                />
              ))}
            </g>
          )}
        </svg>
      </div>

      {!disabled && (
        <>
          <div className="buttons">
            <button type="button" disabled={draft.length < 3} onClick={finish}>
              Finish zone
            </button>
            <button type="button" disabled={draft.length === 0} onClick={() => onChange(zones, draft.slice(0, -1))}>
              Undo corner
            </button>
            <button
              type="button"
              disabled={draft.length > 0}
              onClick={() =>
                onChange(
                  [...zones, { name: freeName(zones), polygon: [[0.35, 0.7], [0.65, 0.7], [0.65, 0.95], [0.35, 0.95]] }],
                  [],
                )
              }
            >
              Add rectangle
            </button>
          </div>
          <p className="muted" role="status">
            {draft.length === 0
              ? 'Click on the floor to place the first corner of a restricted zone.'
              : draft.length < 3
                ? `${draft.length} of at least 3 corners placed.`
                : 'Click the first corner again, or press Finish zone.'}
          </p>
        </>
      )}

      {zones.length > 0 && (
        <ul className="zone-list">
          {zones.map((zone, index) => (
            <li key={index}>
              <span className="badge critical">
                <Icon name="alert" size={12} /> Restricted
              </span>
              <input
                aria-label={`Name of zone ${index + 1}`}
                value={zone.name}
                maxLength={100}
                disabled={disabled}
                onChange={(event) =>
                  onChange(
                    zones.map((item, i) => (i === index ? { ...item, name: event.target.value } : item)),
                    draft,
                  )
                }
              />
              {!disabled && (
                <button type="button" onClick={() => onChange(zones.filter((_, i) => i !== index), draft)}>
                  Delete<span className="hidden"> {zone.name}</span>
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
