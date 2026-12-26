import { describe, expect, it } from 'vitest'
import { area, type Corner, crossesItself, freeName, limit, zoneProblem } from './polygon'

const square: Corner[] = [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]
const bowTie: Corner[] = [[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.8]]

describe('drawing zones', () => {
  it('keeps corners inside the picture', () => {
    expect(limit(-0.2, 1.7)).toEqual([0, 1])
    expect(limit(0.123456, 0.5)).toEqual([0.1235, 0.5])
  })

  it('finds crossing lines, but allows a dent', () => {
    expect(crossesItself(square)).toBe(false)
    expect(crossesItself(bowTie)).toBe(true)
    expect(crossesItself([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.5, 0.4], [0.1, 0.9]])).toBe(false)
    expect(crossesItself([[0, 0], [1, 0], [0, 1]])).toBe(false)
  })

  it('measures the area', () => {
    expect(area(square)).toBeCloseTo(0.16)
    expect(area([...square].reverse())).toBeCloseTo(0.16)
  })

  it('explains what must be corrected before saving', () => {
    const zone = { name: 'Bay', polygon: square }
    expect(zoneProblem([])).toBeNull()
    expect(zoneProblem([zone, { ...zone, name: 'Door' }])).toBeNull()
    expect(zoneProblem([{ ...zone, name: ' ' }])).toContain('a name')
    expect(zoneProblem([zone, { ...zone, name: 'Bay ' }])).toContain('different name')
    expect(zoneProblem([{ ...zone, polygon: bowTie }])).toContain('cross')
    expect(zoneProblem([{ ...zone, polygon: [[0, 0], [0.5, 0.5], [1, 1]] }])).toContain('too small')
  })

  it('suggests a free name', () => {
    expect(freeName([])).toBe('Zone 1')
    expect(freeName([{ name: 'Zone 1', polygon: square }])).toBe('Zone 2')
  })
})
