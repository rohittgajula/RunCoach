import { useState } from 'react'
import { dayMonth, splitKm } from '../../lib/format'
import { errorText, useCreateRoute, useDeleteRoute, useRoutes, useUpdateRoute } from '../../lib/queries'
import type { RouteShape, RouteSuggestion } from '../../lib/types'
import { RouteMapEditor, RouteMapView } from '../map/RouteMaps'
import { pathLength } from '../../lib/geo'
import { RouteHistorySheet } from '../plan/RouteHistorySheet'
import { Empty, ErrorState, Skeleton } from '../States'

function SaveSuggestion({ s }: { s: RouteSuggestion }) {
  const create = useCreateRoute()
  const [name, setName] = useState('')
  return (
    <div className="route-card">
      <RouteMapView path={s.path} height={150} />
      <div className="route-row">
        <div className="grow">
          <strong>{splitKm(s.lap_m / 1000)} km loop</strong>
          <p className="muted small">Run {s.runs} times{s.last_run ? `, last ${dayMonth(s.last_run)}` : ''}</p>
        </div>
        <input className="route-name" placeholder="Name it" value={name} maxLength={60}
          onChange={(e) => setName(e.target.value)} aria-label="Route name" />
        <button type="button" className="btn btn-secondary btn-sm" disabled={!name.trim() || create.isPending}
          onClick={() => create.mutate({ name, activity_id: s.activity_id })}>Save</button>
      </div>
      {create.isError && <p className="bad small">{errorText(create.error, 'Could not save.')}</p>}
    </div>
  )
}

function RouteCard({ r, onHistory, near }: { r: RouteShape; onHistory: () => void; near: [number, number] | null }) {
  const update = useUpdateRoute()
  const remove = useDeleteRoute()
  const [editing, setEditing] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [name, setName] = useState(r.name)
  // A route from a run keeps its GPS length: the drawn path is a little shorter.
  const drawn = pathLength(r.path)
  const scale = r.from_run && drawn > 0 ? r.lap_m / drawn : 1

  return (
    <div className="route-card">
      {editing ? (
        <RouteMapEditor path={r.path} scale={scale} saving={update.isPending} near={near}
          onCancel={() => setEditing(false)}
          onSave={(path) => update.mutate({ id: r.id, path }, { onSuccess: () => setEditing(false) })} />
      ) : (
        <RouteMapView path={r.path} />
      )}
      <div className="route-row">
        {renaming ? (
          <>
            <input className="grow" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} aria-label="Route name" />
            <button type="button" className="btn btn-secondary btn-sm" disabled={!name.trim() || update.isPending}
              onClick={() => update.mutate({ id: r.id, name }, { onSuccess: () => setRenaming(false) })}>Save</button>
          </>
        ) : (
          <button type="button" className="grow link-row" onClick={onHistory}>
            <strong>{r.name}</strong>
            <span className="muted small block">
              {splitKm(r.lap_m / 1000)} km a lap{r.edited ? ' · edited' : r.from_run ? ' · from your GPS' : ''} · past runs →
            </span>
          </button>
        )}
      </div>
      {!editing && (
        <div className="row-wrap" style={{ gap: 4 }}>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(true)}>
            {r.path.length >= 2 ? 'Edit path' : 'Draw on map'}
          </button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setName(r.name); setRenaming((v) => !v) }}>Rename</button>
          <button type="button" className="btn btn-ghost btn-sm" disabled={remove.isPending}
            onClick={() => { if (window.confirm(`Delete “${r.name}”? Sessions on it keep their times.`)) remove.mutate(r.id) }}>Delete</button>
        </div>
      )}
      {update.isError && <p className="bad small">{errorText(update.error, 'Could not save.')}</p>}
    </div>
  )
}

/** Me → Routes: the loops he runs. Pick one on a run day and the session fits it. */
export function RoutesSection() {
  const q = useRoutes()
  const create = useCreateRoute()
  const [history, setHistory] = useState<number | null>(null)
  const [name, setName] = useState('')
  const [kmText, setKmText] = useState('')
  if (q.isLoading) return <Skeleton lines={4} />
  if (q.isError) return <ErrorState message={errorText(q.error, 'Could not load routes.')} onRetry={() => q.refetch()} />
  const { routes, suggestions } = q.data!
  const kmValue = Number(kmText)
  const near = [...routes.map((r) => r.path[0]), ...suggestions.map((s) => s.path[0])].find(Boolean) ?? null

  return (
    <div className="stack">
      <section className="card">
        <h3>Your routes</h3>
        {routes.length === 0
          ? <Empty title="No routes yet">Save one of the loops below, or any run from its page (Save as route).</Empty>
          : routes.map((r) => <RouteCard key={r.id} r={r} near={near} onHistory={() => setHistory(r.id)} />)}
      </section>

      {suggestions.length > 0 && (
        <section className="card">
          <h3>Loops you keep running</h3>
          <p className="muted small">Found in your GPS from the last 4 months (run at least twice). A one-off route: open that run and tap Save as route.</p>
          {suggestions.map((s) => <SaveSuggestion key={s.activity_id} s={s} />)}
        </section>
      )}

      <section className="card">
        <h3>Add by hand</h3>
        <p className="muted small">A name and a length; draw it on the map afterwards if you like.</p>
        <div className="row-wrap" style={{ gap: 8, alignItems: 'flex-end' }}>
          <input className="grow" placeholder="Name, e.g. Track" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} aria-label="Route name" />
          <input style={{ width: 90 }} inputMode="decimal" placeholder="km" value={kmText} onChange={(e) => setKmText(e.target.value)} aria-label="Lap length in km" />
          <button type="button" className="btn btn-secondary btn-sm"
            disabled={!name.trim() || !(kmValue >= 0.2 && kmValue <= 42) || create.isPending}
            onClick={() => create.mutate({ name, lap_km: kmValue }, { onSuccess: () => { setName(''); setKmText('') } })}>Add</button>
        </div>
        {create.isError && <p className="bad small">{errorText(create.error, 'Could not save.')}</p>}
      </section>
      <RouteHistorySheet routeId={history} onClose={() => setHistory(null)} />
    </div>
  )
}
