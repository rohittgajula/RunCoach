import { errorText, useSetFreeRun, useWorkout } from '../../lib/queries'
import type { Workout } from '../../lib/types'

/** Day sheet, done run: "I didn't follow the plan". On, the run gets no plan score and
 *  is compared with his own runs so far instead (positives and negatives). */
export function FreeRunToggle({ workout }: { workout: Workout }) {
  const set = useSetFreeRun()
  if (!workout.actual) return null
  const on = !!workout.free_run
  return (
    <section className="detail-section">
      <div className="switch-row">
        <div className="grow">
          <p className="check-label">I didn’t follow the plan</p>
          <p className="muted small">
            {on ? 'Not scored against the plan. Judged against your own runs instead.'
              : 'Turn on if you ran your own way. The plan score goes away and you get positives and negatives against your own runs.'}
          </p>
        </div>
        <button type="button" role="switch" aria-checked={on} aria-label="I didn't follow the plan"
          disabled={set.isPending} className={`switch ${on ? 'is-on' : ''}`}
          onClick={() => set.mutate({ id: workout.id, free_run: !on })} />
      </div>
      {set.isError && <p className="bad small">{errorText(set.error, 'Could not save.')}</p>}
    </section>
  )
}

/** The same switch where only the workout id is known (run sheet, run page, Today). */
export function FreeRunToggleFor({ workoutId }: { workoutId: number }) {
  const w = useWorkout(workoutId).data
  return w ? <FreeRunToggle workout={w} /> : null
}
