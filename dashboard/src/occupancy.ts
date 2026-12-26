import { secondsBetween } from './format'

export interface Stay {
  entered_at: string
  exited_at: string | null // null: still inside
}

export type Point = [seconds: number, count: number]

/**
 * How many people were present over time, as [seconds since start, count].
 * There is a point for each moment at which the number changed.
 */
export function occupancy(stays: Stay[], start: string): Point[] {
  const changes = new Map<number, number>()
  const change = (iso: string, amount: number) => {
    const at = Math.max(0, secondsBetween(start, iso))
    changes.set(at, (changes.get(at) ?? 0) + amount)
  }
  for (const stay of stays) {
    change(stay.entered_at, 1)
    if (stay.exited_at) change(stay.exited_at, -1)
  }
  const points: Point[] = [[0, 0]]
  let count = 0
  for (const [at, amount] of [...changes].sort((a, b) => a[0] - b[0])) {
    if (amount === 0) continue
    count += amount
    if (at === 0) points[0] = [0, count]
    else points.push([at, count])
  }
  return points
}

/** The number of people present at a moment. */
export function countAt(points: Point[], seconds: number): number {
  let count = 0
  for (const [at, value] of points) {
    if (at > seconds) break
    count = value
  }
  return count
}

export const peak = (points: Point[]) => Math.max(...points.map(([, count]) => count))
