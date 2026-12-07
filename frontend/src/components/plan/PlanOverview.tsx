import { dur, parseDate, todayISO } from '../../lib/format'
import { useActivePlan, useWeek } from '../../lib/queries'
import type { Workout } from '../../lib/types'
import { CalendarIcon, ChevronRight, RefreshIcon, RunIcon, SparkIcon } from '../Icons'
import '../../styles/tiles.css'

const REST_KINDS = new Set(['REST', 'STRENGTH'])
const dayName = (iso: string) => (iso === todayISO() ? 'Today' : parseDate(iso).toLocaleDateString('en-GB', { weekday: 'long' }))

/**
 * Plan opens with an overview: this week, the next session, the plan itself and
 * Refresh plan — solid tiles in the Today style. The calendar follows below.
 */
export function PlanOverview({
  onOpenWorkout, onOpenPlan, onRefresh,
}: { onOpenWorkout: (w: Workout) => void; onOpenPlan: () => void; onRefresh: () => void }) {
  const today = todayISO()
  const week = useWeek(today)
  const plan = useActivePlan()
  if (!plan.data) return null

  const workouts = (week.data?.days ?? []).flatMap((d) => d.items)
    .flatMap((i) => (i.type === 'workout' ? [i.workout] : []))
    .filter((w) => !REST_KINDS.has(w.kind))
  const done = workouts.filter((w) => w.status === 'completed').length
  const live = workouts.filter((w) => w.status !== 'skipped' && w.status !== 'paused').length
  const wk = week.data?.weeks?.[0]
  const next = workouts.find((w) => w.status === 'planned' && w.date >= today)
  const phase = plan.data.phases.find((p) => p.id === plan.data!.current_phase_id)

  return (
    <section className="tile-grid plan-tiles" aria-label="Plan overview">
      <div className="card tile tile-load">
        <span className="tile-head">
          <span className="tile-icon" aria-hidden="true"><CalendarIcon size={18} /></span>
          <span className="tile-title">This week</span>
        </span>
        <span className="tile-value"><b>{done}</b><small>of {live} runs</small></span>
        {wk && <span className="tile-sub">{dur(wk.actual_s)} done · {dur(wk.planned_s)} planned</span>}
      </div>

      <button type="button" className="card tile tile-runs" disabled={!next} onClick={() => next && onOpenWorkout(next)}>
        <span className="tile-head">
          <span className="tile-icon" aria-hidden="true"><RunIcon size={18} /></span>
          <span className="tile-title">Next session</span>
          {next && <ChevronRight size={16} className="muted tile-chev" />}
        </span>
        {next ? (
          <>
            <span className="tile-value"><b>{dayName(next.date)}</b></span>
            <span className="tile-sub">{next.title}</span>
          </>
        ) : <span className="tile-sub">Nothing left this week</span>}
      </button>

      <button type="button" className="card tile tile-recovery" onClick={onOpenPlan}>
        <span className="tile-head">
          <span className="tile-icon" aria-hidden="true"><SparkIcon size={18} /></span>
          <span className="tile-title">Your plan</span>
          <ChevronRight size={16} className="muted tile-chev" />
        </span>
        <span className="tile-sub"><b>{plan.data.name}</b></span>
        {phase && <span className="tile-sub">Phase: {phase.name}</span>}
      </button>

      <button type="button" className="card tile tile-heart" onClick={onRefresh}>
        <span className="tile-head">
          <span className="tile-icon" aria-hidden="true"><RefreshIcon size={18} /></span>
          <span className="tile-title">Refresh plan</span>
          <ChevronRight size={16} className="muted tile-chev" />
        </span>
        <span className="tile-sub">Check your last runs and update the next two weeks</span>
      </button>
    </section>
  )
}
