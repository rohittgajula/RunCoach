/** Route geometry for the map editor: plain maths, no Leaflet (stays in the main bundle). */

export type P = [number, number]

const R = 6_371_000
export function hav(a: P, b: P): number {
  const toR = Math.PI / 180
  const dp = (b[0] - a[0]) * toR
  const dl = (b[1] - a[1]) * toR
  const h = Math.sin(dp / 2) ** 2 + Math.cos(a[0] * toR) * Math.cos(b[0] * toR) * Math.sin(dl / 2) ** 2
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)))
}
export const closed = (p: P[]) => p.length > 2 && hav(p[0], p[p.length - 1]) <= 150
export function pathLength(p: P[]): number {
  let m = 0
  for (let i = 1; i < p.length; i++) m += hav(p[i - 1], p[i])
  if (closed(p)) m += hav(p[p.length - 1], p[0])
  return m
}

