import { useEffect, useState } from 'react'
import { dur, monthDay, parseDate } from '../../lib/format'
import { errorText } from '../../lib/queries'
import { useApplyRefresh, usePlanRefresh, type RefreshChange } from '../../lib/planRefresh'
import { BottomSheet } from '../BottomSheet'
import { Notes } from '../runlog/Notes'
import { Skeleton } from '../States'
import { DurationStepper } from '../edit/Steppers'
import '../../styles/r16edit.css'

const shortDay = (iso: string) => parseDate(iso).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })

const ACTION: Record<RefreshChange['action'], string> = {
  swap_easy: 'Easy + strides instead',
  lengthen: 'A little longer',
  shorten: 'Shorter',
}

/**
 * Plan → "Refresh plan": what the last runs say, and the changes it would make to the
 * next two weeks. Nothing is saved until "Apply"; each change can be switched off and
 * its running time adjusted (the preview follows), and every applied change can be
 * undone from the session itself ("Undo my edits").
 */
export function PlanRefreshSheet({
  open, onClose, onDone,
}: { open: boolean; onClose: () => void; onDone: (message: string) => void }) {
  const [values, setValues] = useState<Record<number, number>>({})
  const [off, setOff] = useState<Set<number>>(new Set())
  const [debounced, setDebounced] = useState<Record<number, number>>({})
  useEffect(() => {
    const t = setTimeout(() => setDebounced(values), 350)
    return () => clearTimeout(t)
  }, [values])
  useEffect(() => {
    if (!open) { setValues({}); setDebounced({}); setOff(new Set()) }
  }, [open])

  const review = usePlanRefresh(open, debounced)
  const apply = useApplyRefresh()
  const data = review.data
  const picked = (data?.changes ?? []).filter((c) => !off.has(c.workout_id))

  const run = () => {
    apply.mutate(picked.map((c) => ({ workout_id: c.workout_id, value_s: values[c.workout_id] ?? c.value_s })), {
      onSuccess: (r) => {
        const n = r.applied.length
        const watch = r.watch.updated ? ` · ${r.watch.updated} updated on watch ✓` : r.watch.pending ? ' · updating your watch…' : r.watch.failed ? ' · watch not updated' : ''
        const failed = r.failed.length ? ` · ${r.failed.length} could not change` : ''
        onDone(`Plan refreshed: ${n} ${n === 1 ? 'session' : 'sessions'} changed${watch}${failed}`)
      },
    })
  }

  return (
    <BottomSheet open={open} onClose={onClose} title="Refresh plan" label="Refresh plan" full>
      <div className="ed">
        {review.isPending && <Skeleton lines={4} />}
        {review.isError && <p className="bad small">{errorText(review.error, 'Could not check your runs.')}</p>}
        {data && !data.has_plan && <p className="muted">No active plan to refresh.</p>}
        {data && data.has_plan && (
          <>
            <section className="stack-sm">
              <span className="lbl">From your last runs</span>
              <p className="pr-headline">{data.headline}</p>
              <p className="muted small">{data.advice}</p>
              <Notes items={data.findings} />
            </section>

            <section className="ed-preview" aria-live="polite" aria-label="Changes">
              <span className="lbl">
                What changes · {monthDay(data.window.start)} – {monthDay(data.window.end)}
              </span>
              {data.changes.length === 0 && (
                <p className="muted small">Nothing to change in the next two weeks. Your plan already fits.</p>
              )}
              <ul className="pr-list">
                {data.changes.map((c) => {
                  const on = !off.has(c.workout_id)
                  const value = values[c.workout_id] ?? c.value_s
                  const d = c.after.duration_s - c.before.duration_s
                  return (
                    <li key={c.workout_id} className={`card pr-item ${on ? '' : 'is-off'}`}>
                      <label className="pr-head">
                        <input
                          type="checkbox"
                          checked={on}
                          onChange={() => {
                            const next = new Set(off)
                            if (on) next.add(c.workout_id)
                            else next.delete(c.workout_id)
                            setOff(next)
                          }}
                        />
                        <span className="grow">
                          <b>{shortDay(c.date)} · {ACTION[c.action]}</b>
                          <span className="muted small">{c.reason}</span>
                        </span>
                      </label>
                      <div className="pr-diff">
                        <div><span className="pr-tag">Now</span> <b>{c.before.title}</b> · {dur(c.before.duration_s)}<br /><span className="muted small">{c.before.summary}</span></div>
                        <div><span className="pr-tag is-new">New</span> <b>{c.after.title}</b> · {dur(c.after.duration_s)}
                          {d !== 0 && <small className={d > 0 ? 'is-up' : 'is-down'}> {d > 0 ? '+' : '−'}{dur(Math.abs(d))}</small>}
                          <br /><span className="muted small">{c.after.summary}</span></div>
                      </div>
                      {on && (
                        <div className="ed-range-row">
                          <span className="ed-range-lbl">{c.action === 'swap_easy' ? 'Easy running' : 'Running time'}</span>
                          <DurationStepper
                            label={`Running time for ${shortDay(c.date)}`}
                            value={value}
                            min={c.min_s}
                            max={c.max_s}
                            onChange={(s) => setValues({ ...values, [c.workout_id]: s })}
                          />
                        </div>
                      )}
                      {on && value !== c.proposed_s && (
                        <button type="button" className="link-btn small pr-reset" onClick={() => {
                          const next = { ...values }
                          delete next[c.workout_id]
                          setValues(next)
                        }}>Back to suggested ({dur(c.proposed_s)})</button>
                      )}
                    </li>
                  )
                })}
              </ul>
              {data.kept.length > 0 && (
                <ul className="ed-days">
                  {data.kept.map((k) => (
                    <li key={k.workout_id} className="is-skipped">
                      <span className="ed-day">{shortDay(k.date)}</span>
                      <span className="ed-day-title">{k.title}</span>
                      <span className="ed-day-dur">{k.reason}</span>
                    </li>
                  ))}
                </ul>
              )}
              {data.changes.length > 0 && (
                <p className="muted small">After applying you can still open any session to edit it step by step, or use “Undo my edits” to get the original back.</p>
              )}
            </section>
          </>
        )}

        <div className="ed-sticky">
          {apply.isError && <p className="bad small">{errorText(apply.error, 'Could not refresh the plan.')}</p>}
          <div className="ed-foot">
            <button type="button" className="btn btn-secondary" onClick={onClose}>{picked.length ? 'Cancel' : 'Close'}</button>
            {picked.length > 0 && (
              <button type="button" className="btn btn-primary btn-grow" disabled={apply.isPending || review.isFetching} onClick={run}>
                {apply.isPending ? 'Applying…' : `Apply ${picked.length} ${picked.length === 1 ? 'change' : 'changes'}`}
              </button>
            )}
          </div>
        </div>
      </div>
    </BottomSheet>
  )
}
