import { useState } from 'react'
import { dur, splitKm } from '../../lib/format'
import { errorText, useRouteFit, useRoutes, useSetWorkoutRoute } from '../../lib/queries'
import type { RouteFill, Workout } from '../../lib/types'
import { RouteHistorySheet } from './RouteHistorySheet'
import { RouteMapView } from '../map/RouteMaps'

const RUNS = new Set(['EASY', 'RUN_WALK', 'LONG', 'RECOVERY'])

const mins = (s: number) => {
  const m = Math.round(Math.abs(s) / 60)
  return `${m} min`
}

const FILLS: Record<RouteFill, string> = {
  walk: 'Only walk more',
  bit: 'Run a bit more',
  longer: 'Longer runs',
  rounds: 'More run + walk rounds',
}

/** "5:00 + 8:30 + 4:30", with equal neighbours folded: "5:00 + 8:30 + 3 × 4:30". */
const runList = (runs: number[]) => {
  const out: Array<[number, number]> = []
  for (const r of runs) {
    const last = out[out.length - 1]
    if (last && last[0] === r) last[1] += 1
    else out.push([r, 1])
  }
  const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
  return out.map(([s, n]) => (n > 1 ? `${n} × ${clock(s)}` : clock(s))).join(' + ')
}

/** Run day: "Which route today?" — the session fits the loop, then goes to the watch.
 *
 * Longer loop: he chooses what the extra is — only walking, a bit more running, longer
 * run blocks, or more run/walk rounds — each shown with its run times. Shorter loop: only walking comes off. */
export function RoutePicker({ workout, today }: { workout: Workout; today: string }) {
  const routes = useRoutes()
  const set = useSetWorkoutRoute()
  const current = workout.route ?? null
  const [pick, setPick] = useState<number | null>(null)
  const [laps, setLaps] = useState<number | null>(null)
  const [fill, setFill] = useState<RouteFill>('bit')
  const [history, setHistory] = useState<number | null>(null)
  const chosen = pick ?? null
  const fit = useRouteFit(workout.id, chosen, laps, fill)

  if (!RUNS.has(workout.kind) || workout.status !== 'planned' || workout.date < today) return null
  const list = routes.data?.routes ?? []
  if (routes.isLoading) return null

  const apply = () => {
    if (chosen == null || !fit.data) return
    set.mutate({ id: workout.id, route_id: chosen, laps: fit.data.laps, fill },
      { onSuccess: () => { setPick(null); setLaps(null) } })
  }

  return (
    <section className="detail-section route-picker">
      <h3>{current ? (workout.date === today ? "Today's route" : 'Route') : workout.date === today ? 'Which route today?' : 'Which route?'}</h3>
      {current && chosen == null && (
        <p className="small">
          On <strong>{current.name}</strong>{current.laps > 1 ? ` × ${current.laps}` : ''}
          {' '}({splitKm(current.lap_m * current.laps / 1000)} km).{' '}
          <button type="button" className="link-btn" onClick={() => setHistory(current.id)}>Past runs here</button>
          {' · '}
          <button type="button" className="link-btn" disabled={set.isPending}
            onClick={() => set.mutate({ id: workout.id, route_id: null })}>No route (back to plan)</button>
          <span className="muted block">Changed your mind? Tap another route, or the same one to change laps or what the extra distance is.</span>
        </p>
      )}
      {list.length === 0 ? (
        <p className="muted small">No routes yet. Save one from a past run in Me → Routes.</p>
      ) : (
        <div className="route-chips" role="radiogroup" aria-label="Route">
          {list.map((r) => (
            <button key={r.id} type="button" role="radio"
              aria-checked={(chosen ?? current?.id) === r.id}
              className={`route-chip ${(chosen ?? current?.id) === r.id ? 'is-active' : ''}`}
              onClick={() => {
                const same = r.id === current?.id
                setPick(r.id); setLaps(same ? current!.laps : null); setFill(same ? current!.fill ?? 'bit' : 'bit')
              }}>
              <span>{r.name}</span>
              <span className="muted small">{splitKm(r.lap_m / 1000)} km</span>
            </button>
          ))}
        </div>
      )}

      {(() => {
        const shown = list.find((r) => r.id === (chosen ?? current?.id))
        return shown && shown.path.length >= 2 ? <RouteMapView path={shown.path} height={200} /> : null
      })()}
      {chosen != null && fit.isLoading && <p className="muted small">Fitting your session…</p>}
      {chosen != null && fit.isError && <p className="bad small">{errorText(fit.error, 'Could not fit it.')}</p>}
      {chosen != null && fit.data && (
        <div className="route-fit">
          <div className="row-wrap" style={{ alignItems: 'center', gap: 8 }}>
            <span className="small">Laps</span>
            <div className="segmented segmented-sm">
              {[1, 2, 3, 4].map((n) => (
                <button key={n} type="button"
                  className={`segmented-option ${fit.data!.laps === n ? 'is-active' : ''}`}
                  onClick={() => setLaps(n)}>{n}</button>
              ))}
            </div>
            <span className="muted small">{splitKm(fit.data.route_m / 1000)} km</span>
          </div>
          {fit.data.route_m > fit.data.planned_m && (
            <div className="route-fill">
              <span className="small">What should the extra distance be?</span>
              <div className="route-fills" role="radiogroup" aria-label="What should the extra distance be?">
                {fit.data.options.map((o) => (
                  <button key={o.fill} type="button" role="radio" aria-checked={fill === o.fill}
                    className={`route-chip ${fill === o.fill ? 'is-active' : ''}`}
                    onClick={() => setFill(o.fill)}>
                    <span>{FILLS[o.fill]}</span>
                    <span className="small">Run {mins(o.run_s)} · walk {mins(o.walk_s)}</span>
                    <span className="muted small">Runs: {runList(o.runs)}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
          <p className="small">
            Plan {dur(fit.data.before.duration_s)} (≈ {splitKm(fit.data.planned_m / 1000)} km)
            {' → '}<strong>{dur(fit.data.after.duration_s)}</strong>.{' '}
            {fit.data.run_added_s > 0 && <>+{mins(fit.data.run_added_s)} running, </>}
            {fit.data.walk_added_s > 0 && <>+{mins(fit.data.walk_added_s)} walking.</>}
            {fit.data.walk_added_s < 0 && <>{mins(fit.data.walk_added_s)} less walking; running unchanged.</>}
            {fit.data.run_added_s === 0 && fit.data.walk_added_s === 0 && <>Fits as planned.</>}
          </p>
          <p className="small">
            Running: {mins(fit.data.before.run_s)} → <strong>{mins(fit.data.after.run_s)}</strong> · Walking: {mins(fit.data.before.walk_s)} → <strong>{mins(fit.data.after.walk_s)}</strong>
          </p>
          {fit.data.much_more_running && (
            <p className="warn small">That's {(fit.data.after.run_s / fit.data.before.run_s).toFixed(1)}× the running planned for this day. If anything is sore, pick less running or fewer laps.</p>
          )}
          {fit.data.short_m > 0 && (
            <p className="muted small">The loop is still ≈ {Math.round(fit.data.short_m)} m short — walk it out at the end, or pick {fit.data.laps + 1} laps.</p>
          )}
          {fit.data.too_long && (
            <p className="warn small">That's a lot of extra walking for today — fewer laps or a shorter route fits the plan better.</p>
          )}
          <div className="row-end" style={{ gap: 8 }}>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setPick(null); setLaps(null) }}>Cancel</button>
            <button type="button" className="btn btn-primary btn-sm" disabled={set.isPending || fit.isPlaceholderData} onClick={apply}>
              {set.isPending ? 'Saving…' : `${current ? 'Switch to this' : 'Use this route'}${workout.garmin_workout_id ? ' (updates watch)' : ''}`}
            </button>
          </div>
        </div>
      )}
      {set.isError && <p className="bad small">{errorText(set.error, 'Could not change it.')}</p>}
      {current && !workout.garmin_workout_id && chosen == null && (
        <p className="muted small">Send to watch to put it on your watch.</p>
      )}
      <RouteHistorySheet routeId={history} onClose={() => setHistory(null)} />
    </section>
  )
}
