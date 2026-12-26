import { describe, expect, it } from 'vitest'
import { formatDuration } from './format'
import { countAt, occupancy, peak } from './occupancy'

const START = '2026-01-01T10:00:00+05:30'
const at = (seconds: number) => new Date(Date.parse(START) + seconds * 1000).toISOString()

describe('occupancy', () => {
  it('counts overlapping stays', () => {
    const points = occupancy(
      [
        { entered_at: at(0), exited_at: at(4) },
        { entered_at: at(2), exited_at: at(6) },
      ],
      START,
    )
    expect(points).toEqual([[0, 1], [2, 2], [4, 1], [6, 0]])
    expect(peak(points)).toBe(2)
    expect([1, 2, 3.9, 4, 7].map((seconds) => countAt(points, seconds))).toEqual([1, 2, 2, 1, 0])
  })

  it('keeps counting someone who has not left', () => {
    expect(occupancy([{ entered_at: at(3), exited_at: null }], START)).toEqual([[0, 0], [3, 1]])
  })

  it('shows no change when one leaves as another enters', () => {
    const stays = [
      { entered_at: at(0), exited_at: at(2) },
      { entered_at: at(2), exited_at: at(5) },
    ]
    expect(occupancy(stays, START)).toEqual([[0, 1], [5, 0]])
  })

  it('is zero without stays', () => {
    expect(peak(occupancy([], START))).toBe(0)
  })
})

describe('formatDuration', () => {
  it('uses minutes from 60 seconds', () => {
    expect([null, 0.4, 59.94, 59.97, 125].map(formatDuration)).toEqual([
      '–',
      '0.4 s',
      '59.9 s',
      '1 min 0 s',
      '2 min 5 s',
    ])
  })
})
