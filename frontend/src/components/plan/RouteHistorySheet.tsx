import { BottomSheet } from '../BottomSheet'
import { dayMonth, dur, pace, splitKm } from '../../lib/format'
import { useRouteHistory } from '../../lib/queries'

const TREND: Record<string, string> = {
  better: 'Getting easier: fewer heartbeats per km than before.',
  worse: 'Costing more beats per km lately — sleep, heat and stress all show up here.',
  steady: 'Steady: about the same effort per km as before.',
  not_enough: 'A trend needs 4 runs on this route.',
}

/** Every run on one route, newest first. Same loop = the fairest comparison. */
export function RouteHistorySheet({ routeId, onClose }: { routeId: number | null; onClose: () => void }) {
  const q = useRouteHistory(routeId)
  const h = q.data
  return (
    <BottomSheet open={routeId != null} onClose={onClose} label="Route history">
      <div className="detail">
        <h2 className="detail-title">{h?.route.name ?? 'Route'}</h2>
        {h && <p className="muted">{splitKm(h.route.lap_m / 1000)} km a lap · {h.runs.length} runs</p>}
        {q.isLoading && <p className="muted">Loading…</p>}
        {h && (
          <>
            <p>{TREND[h.trend]}{h.change_pct != null && h.trend !== 'not_enough' ? ` (${h.change_pct > 0 ? '+' : ''}${h.change_pct}%)` : ''}</p>
            <p className="muted small">Beats per km = running HR × running pace. Lower means the same km cost your heart less.</p>
            <table className="route-table">
              <thead>
                <tr><th>Date</th><th>Laps</th><th>Running</th><th>Longest</th><th>HR</th><th>Pace</th><th>Beats/km</th></tr>
              </thead>
              <tbody>
                {h.runs.map((r) => (
                  <tr key={r.activity_id} className={r.beats_per_km != null && r.beats_per_km === h.best_beats_per_km ? 'is-best' : ''}>
                    <td>{dayMonth(r.date)}</td>
                    <td>{r.laps}</td>
                    <td>{dur(r.run_s)}</td>
                    <td>{dur(r.longest_s)}</td>
                    <td>{r.run_hr != null ? Math.round(r.run_hr) : '–'}</td>
                    <td>{pace(r.run_pace_s)}</td>
                    <td>{r.beats_per_km ?? '–'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </div>
    </BottomSheet>
  )
}
