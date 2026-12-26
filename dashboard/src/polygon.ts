// Shapes drawn on a picture. Positions are fractions of the picture, from 0 to 1.

export type Corner = [x: number, y: number]

export interface DrawnZone {
  name: string
  polygon: Corner[]
}

/** Keep a position inside the picture, rounded to a sensible number of digits. */
export function limit(x: number, y: number): Corner {
  const keep = (value: number) => Math.round(Math.min(1, Math.max(0, value)) * 10_000) / 10_000
  return [keep(x), keep(y)]
}

const turn = (a: Corner, b: Corner, c: Corner) =>
  Math.sign((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))

/** Do any two sides of the closed shape cross each other? */
export function crossesItself(polygon: Corner[]): boolean {
  const sides = polygon.map((corner, index) => [corner, polygon[(index + 1) % polygon.length]!] as const)
  return sides.some(([a, b], first) =>
    sides.some(([c, d], second) => {
      if (second < first + 2 || (first === 0 && second === sides.length - 1)) return false // neighbours
      return turn(a, b, c) !== turn(a, b, d) && turn(c, d, a) !== turn(c, d, b)
    }),
  )
}

export function area(polygon: Corner[]): number {
  const twice = polygon.reduce((sum, [x, y], index) => {
    const [nextX, nextY] = polygon[(index + 1) % polygon.length]!
    return sum + x * nextY - nextX * y
  }, 0)
  return Math.abs(twice) / 2
}

/** What is wrong with the zones, or null if they can be saved. */
export function zoneProblem(zones: DrawnZone[]): string | null {
  const names = zones.map((zone) => zone.name.trim())
  if (names.includes('')) return 'Give every zone a name.'
  if (new Set(names).size !== names.length) return 'Give every zone a different name.'
  for (const zone of zones) {
    if (crossesItself(zone.polygon)) return `The lines of "${zone.name}" cross. Move its corners.`
    if (area(zone.polygon) < 0.0001) return `"${zone.name}" is too small.`
  }
  return null
}

/** The first free name: Zone 1, Zone 2... */
export function freeName(zones: DrawnZone[]): string {
  const names = new Set(zones.map((zone) => zone.name.trim()))
  let number = 1
  while (names.has(`Zone ${number}`)) number += 1
  return `Zone ${number}`
}
