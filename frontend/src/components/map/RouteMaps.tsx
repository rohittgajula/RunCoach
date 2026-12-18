import { lazy, Suspense } from 'react'
import { Skeleton } from '../States'

// Leaflet stays in its own chunk: these load it only when a route map is on screen.
const View = lazy(() => import('./RoutePathMap').then((m) => ({ default: m.RoutePathView })))
const Editor = lazy(() => import('./RoutePathMap'))

type P = [number, number]

export function RouteMapView({ path, height = 170 }: { path: P[]; height?: number }) {
  if (!path || path.length < 2) return null
  return <Suspense fallback={<Skeleton height={height} />}><View path={path} height={height} /></Suspense>
}

export function RouteMapEditor(props: { path: P[]; scale: number; saving: boolean; onSave: (p: P[]) => void; onCancel: () => void; near?: P | null }) {
  return <Suspense fallback={<Skeleton height={360} />}><Editor {...props} /></Suspense>
}
