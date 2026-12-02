import { useEffect, useState } from 'react'
import { useAuth } from '../../lib/AuthContext'
import { errorText, useSetAlertHr } from '../../lib/queries'
import type { Workout } from '../../lib/types'

const RUNS = new Set(['EASY', 'RUN_WALK', 'LONG', 'INTERVALS', 'TEMPO'])

/** Workout sheet: this day only, the watch buzzes only when HR goes above a number. */
export function BuzzAbove({ workout, today }: { workout: Workout; today: string }) {
  const { athlete } = useAuth()
  const set = useSetAlertHr()
  const [text, setText] = useState(workout.alert_hr ? String(workout.alert_hr) : '')
  useEffect(() => { setText(workout.alert_hr ? String(workout.alert_hr) : '') }, [workout.alert_hr])
  if (!RUNS.has(workout.kind) || workout.status !== 'planned' || workout.date < today) return null

  const setting = athlete?.watch_alert_high_only ? (athlete.watch_alert_hr ?? athlete.hr_easy_max) : null
  const value = text.trim() === '' ? null : Number(text)
  const bad = value != null && (!Number.isInteger(value) || value < 100 || value > 200)
  const changed = value !== (workout.alert_hr ?? null)
  const save = () => { if (!bad && changed) set.mutate({ id: workout.id, alert_hr: value }) }
  return (
    <section className="detail-section">
      <h3>Watch buzz</h3>
      <div className="row-wrap" style={{ alignItems: 'flex-end', gap: 8 }}>
        <label className="grow">
          <span className="muted small block">Buzz only above (bpm), this day</span>
          <input inputMode="numeric" placeholder={setting ? String(setting) : 'e.g. 150'} value={text}
            onChange={(e) => setText(e.target.value)} aria-invalid={bad} />
        </label>
        <button type="button" className="btn btn-secondary" disabled={!changed || bad || set.isPending} onClick={save}>
          {set.isPending ? 'Saving…' : 'Save'}
        </button>
      </div>
      <p className="muted small">
        {bad ? 'Pick a number between 100 and 200.'
          : workout.alert_hr
            ? <>Quiet until your HR goes above {workout.alert_hr} while running (walks: above your ceiling). <button type="button" className="link-btn" onClick={() => { setText(''); set.mutate({ id: workout.id, alert_hr: null }) }}>Use my setting</button></>
            : setting ? `Following your setting: buzz above ${setting}.`
              : 'Empty: the watch alerts when HR leaves the step’s range (too low or too high).'}
        {workout.garmin_workout_id && workout.alert_hr && !set.isPending ? ' Your watch gets the change.' : ''}
        {!workout.garmin_workout_id && workout.alert_hr ? ' Send to watch to put it on your watch.' : ''}
      </p>
      {set.isError && <p className="bad small">{errorText(set.error, 'Could not save.')}</p>}
    </section>
  )
}
