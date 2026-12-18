import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { useEffect, useRef, useState } from 'react'
import { splitKm } from '../../lib/format'
import { TILE_URL } from './RouteMap'
import { closed, pathLength, type P } from '../../lib/geo'

/**
 * A saved route's path on the map — its own lazy chunk, like the run map.
 *
 * View: the loop and its start. Edit: every point is a handle you drag; tap a small
 * dot halfway along a stretch to add a point there; tap a handle, then "Remove
 * point", to take one out. The length updates as you go. Straight lines between
 * points: it does not snap to roads, so add a point at each turn.
 */

const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>'

function baseMap(host: HTMLDivElement, interactive: boolean): L.Map {
  const map = L.map(host, {
    zoomControl: interactive, attributionControl: true, scrollWheelZoom: false,
    dragging: interactive, touchZoom: interactive, doubleClickZoom: false, boxZoom: false,
    keyboard: interactive, tapTolerance: 20, zoomSnap: 0.25,
  })
  map.attributionControl.setPrefix(false)
  L.tileLayer(TILE_URL, {
    maxZoom: 19, attribution: ATTRIBUTION, referrerPolicy: 'strict-origin-when-cross-origin',
  } as L.TileLayerOptions).addTo(map)
  return map
}

const startIcon = () => L.divIcon({ className: 'map-pin is-start', html: '<span aria-hidden="true">▶</span>', iconSize: [26, 26], iconAnchor: [13, 13] })

/** Read-only: the loop and where it starts. */
export function RoutePathView({ path, height = 170 }: { path: P[]; height?: number }) {
  const host = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!host.current || path.length < 2) return
    const map = baseMap(host.current, false)
    const line = closed(path) ? [...path, path[0]] : path
    L.polyline(line, { color: '#0b0d10', weight: 7, opacity: 0.6 }).addTo(map)
    L.polyline(line, { color: '#2f6bff', weight: 4 }).addTo(map)
    L.marker(path[0], { icon: startIcon(), interactive: false, keyboard: false }).addTo(map)
    const fit = () => map.fitBounds(L.latLngBounds(path), { padding: [14, 14], animate: false })
    fit()
    // Sized after the sheet / card settles: fit again, or it stays zoomed out.
    const t = setTimeout(() => { map.invalidateSize(); fit() }, 320)
    return () => { clearTimeout(t); map.remove() }
  }, [path])
  return <div ref={host} className="route-path-map" style={{ height }} role="img" aria-label="Route map" />
}

/** Edit by dragging points. `scale` turns path metres into lap metres (GPS calibration). */
export default function RoutePathEditor({ path, scale, onSave, onCancel, saving, near }: {
  path: P[]; scale: number; saving: boolean; near?: P | null
  onSave: (path: P[]) => void; onCancel: () => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const mapRef = useRef<L.Map | null>(null)
  const layer = useRef<L.LayerGroup | null>(null)
  const [pts, setPts] = useState<P[]>(path)
  const [picked, setPicked] = useState<number | null>(null)
  const history = useRef<P[][]>([])

  useEffect(() => {
    if (!host.current) return
    const map = baseMap(host.current, true)
    const fit = () => {
      if (path.length >= 2) map.fitBounds(L.latLngBounds(path), { padding: [24, 24], animate: false })
      else map.setView(near ?? [20.59, 78.96], near ? 15 : 5)   // drawing: start where he runs
    }
    fit()
    layer.current = L.layerGroup().addTo(map)
    mapRef.current = map
    const t = setTimeout(() => { map.invalidateSize(); fit() }, 320)
    return () => { clearTimeout(t); map.remove(); mapRef.current = null }
  }, [path, near])

  // Tap on empty map with fewer than 2 points = start drawing (hand-made routes).
  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    const onClick = (e: L.LeafletMouseEvent) => {
      setPicked(null)
      setPts((cur) => {
        if (cur.length >= 2 && !drawing) return cur
        history.current.push(cur)
        return [...cur, [e.latlng.lat, e.latlng.lng]]
      })
    }
    const drawing = pts.length < 2
    map.on('click', onClick)
    return () => { map.off('click', onClick) }
  }, [pts.length])

  useEffect(() => {
    const group = layer.current
    if (!group) return
    group.clearLayers()
    const loop = closed(pts)
    const line = loop ? [...pts, pts[0]] : pts
    L.polyline(line, { color: '#0b0d10', weight: 7, opacity: 0.5, interactive: false }).addTo(group)
    L.polyline(line, { color: '#2f6bff', weight: 4, interactive: false }).addTo(group)
    // Midpoint dots: tap to add a point there.
    for (let i = 0; i < line.length - 1; i++) {
      const a = line[i], b = line[i + 1]
      const mid: P = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
      const m = L.marker(mid, {
        icon: L.divIcon({ className: 'route-mid', html: '<span>+</span>', iconSize: [18, 18], iconAnchor: [9, 9] }),
        keyboard: false, title: 'Add a point here',
      }).addTo(group)
      m.on('click', (e) => {
        L.DomEvent.stopPropagation(e)
        history.current.push(pts)
        setPts((cur) => [...cur.slice(0, i + 1), mid, ...cur.slice(i + 1)])
        setPicked(i + 1)
      })
    }
    pts.forEach((p, i) => {
      const m = L.marker(p, {
        draggable: true, keyboard: false, title: i === 0 ? 'Start' : `Point ${i + 1}`,
        icon: L.divIcon({
          className: `route-handle${i === 0 ? ' is-start' : ''}${picked === i ? ' is-picked' : ''}`,
          html: '<span></span>', iconSize: [22, 22], iconAnchor: [11, 11],
        }),
      }).addTo(group)
      m.on('dragstart', () => { history.current.push(pts) })
      m.on('dragend', () => {
        const ll = m.getLatLng()
        setPts((cur) => cur.map((q, j) => (j === i ? [ll.lat, ll.lng] : q)))
        setPicked(i)
      })
      m.on('click', (e) => { L.DomEvent.stopPropagation(e); setPicked(i) })
    })
  }, [pts, picked])

  const metres = pathLength(pts) * scale
  const original = pathLength(path) * scale
  const remove = () => {
    if (picked == null || pts.length <= 2) return
    history.current.push(pts)
    setPts((cur) => cur.filter((_, j) => j !== picked))
    setPicked(null)
  }
  const undo = () => {
    const prev = history.current.pop()
    if (prev) { setPts(prev); setPicked(null) }
  }

  return (
    <div className="route-editor">
      <div ref={host} className="route-path-map" style={{ height: 360 }} />
      <p className="small">
        <strong>{splitKm(metres / 1000)} km</strong> a lap
        {path.length >= 2 && Math.abs(metres - original) >= 10 && (
          <span className="muted"> (was {splitKm(original / 1000)} km, {metres > original ? '+' : '−'}{Math.round(Math.abs(metres - original))} m)</span>
        )}
      </p>
      <p className="muted small">
        {pts.length < 2 ? 'Tap the map to put down the start, then each turn in order.'
          : 'Drag a point to move the line. Tap a + to add a point there; tap a point, then Remove point. Lines are straight, so put a point at each turn.'}
      </p>
      <div className="row-wrap" style={{ gap: 8 }}>
        <button type="button" className="btn btn-ghost btn-sm" onClick={undo} disabled={!history.current.length}>Undo</button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={remove} disabled={picked == null || pts.length <= 2}>Remove point</button>
        <span className="grow" />
        <button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button>
        <button type="button" className="btn btn-primary btn-sm" disabled={saving || pts.length < 2} onClick={() => onSave(pts)}>
          {saving ? 'Saving…' : 'Save route'}
        </button>
      </div>
    </div>
  )
}
