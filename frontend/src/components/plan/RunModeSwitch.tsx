import { errorText, useSetRunMode } from '../../lib/queries'
import type { Workout } from '../../lib/types'

const KINDS = new Set(['EASY', 'RUN_WALK', 'LONG'])

/** Workout sheet: run this one session by the clock or by heart rate. */
export function RunModeSwitch({ workout, today }: { workout: Workout; today: string }) {
  const set = useSetRunMode()
  if (!KINDS.has(workout.kind) || workout.status !== 'planned' || workout.date < today) return null
  const byHr = !!workout.hr_mode
  const own = workout.run_mode === 'hr' || workout.run_mode === 'time'
  const pick = (mode: 'hr' | 'time') => { if ((mode === 'hr') !== byHr || !own) set.mutate({ id: workout.id, mode }) }
  return (
    <section className="detail-section">
      <h3>How to run it</h3>
      <div className="segmented segmented-full" role="group" aria-label="Run this session by">
        <button type="button" className={`segmented-option ${!byHr ? 'is-active' : ''}`} aria-pressed={!byHr}
          disabled={set.isPending} onClick={() => pick('time')}>By time</button>
        <button type="button" className={`segmented-option ${byHr ? 'is-active' : ''}`} aria-pressed={byHr}
          disabled={set.isPending} onClick={() => pick('hr')}>By heart rate</button>
      </div>
      <p className="muted small">
        {set.isPending ? 'Updating…'
          : own ? <>Just this session. <button type="button" className="link-btn" onClick={() => set.mutate({ id: workout.id, mode: 'default' })}>Use my setting</button></>
            : 'Following your Run by heart rate setting.'}
        {workout.garmin_workout_id && !set.isPending ? ' Your watch gets the change.' : ''}
      </p>
      {set.isError && <p className="bad small">{errorText(set.error, 'Could not switch this session.')}</p>}
    </section>
  )
}
