import { useEffect, useState } from 'react'
import { useAuth } from '../../lib/AuthContext'
import { pace, parsePaceLoose } from '../../lib/format'
import { errorText, useSetPaceAlert } from '../../lib/queries'
import type { Workout } from '../../lib/types'

const RUNS = new Set(['EASY', 'RUN_WALK', 'LONG', 'INTERVALS', 'TEMPO'])

/** Workout sheet: this day only, warn when slower or faster than a pace range. */
export function PaceWarning({ workout, today }: { workout: Workout; today: string }) {
  const { athlete } = useAuth()
  const set = useSetPaceAlert()
  const own = workout.pace_alert ?? null
  const [slow, setSlow] = useState(own ? pace(own.slow_s) : '')
  const [fast, setFast] = useState(own ? pace(own.fast_s) : '')
  useEffect(() => {
    setSlow(own ? pace(own.slow_s) : '')
    setFast(own ? pace(own.fast_s) : '')
  }, [own?.slow_s, own?.fast_s])  // eslint-disable-line react-hooks/exhaustive-deps
  if (!RUNS.has(workout.kind) || workout.status !== 'planned' || workout.date < today) return null

  const setting = athlete?.watch_pace_alerts && athlete.watch_pace_slow_s && athlete.watch_pace_fast_s
    ? { slow: athlete.watch_pace_slow_s, fast: athlete.watch_pace_fast_s } : null
  const s = parsePaceLoose(slow)
  const f = parsePaceLoose(fast)
  const empty = !slow.trim() && !fast.trim()
  const bad = !empty && (s == null || f == null || s - f < 15)
  const changed = empty ? own != null : !(own && own.slow_s === s && own.fast_s === f)
  const save = () => { if (!bad && changed) set.mutate({ id: workout.id, slow_s: empty ? null : s, fast_s: empty ? null : f }) }
  return (
    <section className="detail-section">
      <h3>Pace warnings</h3>
      <div className="row-wrap" style={{ alignItems: 'flex-end', gap: 8 }}>
        <label className="grow">
          <span className="muted small block">Slowest (min/km)</span>
          <input inputMode="decimal" placeholder={setting ? pace(setting.slow) : '12:30'} value={slow} onChange={(e) => setSlow(e.target.value)} aria-invalid={bad} />
        </label>
        <label className="grow">
          <span className="muted small block">Fastest (min/km)</span>
          <input inputMode="decimal" placeholder={setting ? pace(setting.fast) : '10:30'} value={fast} onChange={(e) => setFast(e.target.value)} aria-invalid={bad} />
        </label>
        <button type="button" className="btn btn-secondary" disabled={!changed || bad || set.isPending} onClick={save}>
          {set.isPending ? 'Saving…' : 'Save'}
        </button>
      </div>
      <p className="muted small">
        {bad ? 'Type minutes and seconds (12.30 or 12:30), with the slowest at least 15 s/km slower than the fastest.'
          : own
            ? <>Run blocks warn outside {pace(own.fast_s)}–{pace(own.slow_s)} /km, on top of the HR alerts. <button type="button" className="link-btn" onClick={() => { setSlow(''); setFast(''); set.mutate({ id: workout.id, slow_s: null, fast_s: null }) }}>Use my setting</button></>
            : setting ? `Following your setting: ${pace(setting.fast)}–${pace(setting.slow)} /km.`
              : 'Empty: no pace warnings on this run.'}
        {own && workout.garmin_workout_id && !set.isPending ? ' Your watch gets the change.' : ''}
        {own && !workout.garmin_workout_id ? ' Send to watch to put it on your watch.' : ''}
      </p>
      {set.isError && <p className="bad small">{errorText(set.error, 'Could not save.')}</p>}
    </section>
  )
}
