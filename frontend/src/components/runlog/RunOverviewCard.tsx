import { useState } from 'react'
import { pace } from '../../lib/format'
import { useRunOverview, useTodayRunOverview, type RunOverview, type WindowStats } from '../../lib/runLog'
import { CardHead } from '../Kit'
import { Notes, mmss } from './Notes'
import { FreeRunToggleFor } from '../plan/FreeRunToggle'

const KIND: Record<string, string> = { run: 'Run', walk: 'Walk', stop: 'Pause' }
type Ready = Extract<RunOverview, { available: true }>

/** The analysis itself: how it went block by block, anything unusual, what to change,
 *  and this run against the last 7 / 15 / 30 days. Shared by Today and the run screens. */
export function RunOverviewBody({ o, thisLabel = 'Today' }: { o: Ready; thisLabel?: string }) {
  const [open, setOpen] = useState(false)
  const t = o.this_run
  const windows = o.windows
  const cell = (w: WindowStats, v: string) => (w.runs ? v : '--')
  let runNo = 0
  const free = o.free_run_review
  return (
    <div className="stack">
      {free && (
        <div>
          <span className="lbl">Your own run, against your {free.runs_compared} run{free.runs_compared === 1 ? '' : 's'} so far</span>
          <p className="small">{free.verdict}</p>
          {free.positives.length > 0 && <>
            <span className="lbl">Positives</span>
            <Notes items={free.positives.map((p) => ({ ...p, tone: 'good' as const }))} />
          </>}
          {free.negatives.length > 0 && <>
            <span className="lbl">Negatives</span>
            <Notes items={free.negatives.map((p) => ({ ...p, tone: 'bad' as const }))} />
          </>}
        </div>
      )}
      {(o.coach?.length ?? 0) > 0 && (
        <div>
          <span className="lbl">How it went</span>
          <Notes items={o.coach!} />
        </div>
      )}
      <div>
        <span className="lbl">Anything unusual?</span>
        <Notes items={o.checks} />
      </div>
      {(o.tips?.length ?? 0) > 0 && (
        <div>
          <span className="lbl">What to change</span>
          <ol className="rl-tips">
            {o.tips!.map((tip, i) => <li key={i}><b>{tip.title}</b>{tip.text ? ` ${tip.text}` : ''}</li>)}
          </ol>
        </div>
      )}
      <div>
        <span className="lbl">Against your recent runs</span>
        <Notes items={o.compared} />
      </div>
      <div className="table-wrap">
        <table className="review-table rl-table">
          <thead>
            <tr>
              <th />
              <th>{thisLabel}</th>
              {windows.map((w) => <th key={w.days}>{w.days} days<span className="muted block rl-runs">{w.runs} run{w.runs === 1 ? '' : 's'}</span></th>)}
            </tr>
          </thead>
          <tbody>
            <tr><td>Running HR</td><td><b>{t.running_hr ?? '--'}</b></td>{windows.map((w) => <td key={w.days}>{cell(w, w.running_hr != null ? String(Math.round(w.running_hr)) : '--')}</td>)}</tr>
            <tr><td>Pace</td><td><b>{pace(t.pace)}</b></td>{windows.map((w) => <td key={w.days}>{cell(w, pace(w.pace))}</td>)}</tr>
            <tr><td>Running time</td><td><b>{t.running_min.toFixed(1)}</b></td>{windows.map((w) => <td key={w.days}>{cell(w, w.running_min != null ? w.running_min.toFixed(1) : '--')}</td>)}</tr>
            <tr><td>Longest block</td><td><b>{t.longest_min.toFixed(1)}</b></td>{windows.map((w) => <td key={w.days}>{cell(w, w.longest_min != null ? w.longest_min.toFixed(1) : '--')}</td>)}</tr>
            <tr><td>Above {o.ceiling}</td><td><b>{mmss(t.above_s)}</b></td>{windows.map((w) => <td key={w.days}>{cell(w, mmss(w.above_s))}</td>)}</tr>
          </tbody>
        </table>
      </div>
      <p className="muted small">Averages of your outdoor runs in the days before this one. Minutes for time, bpm for HR, min/km for pace.</p>
      {open && (
        <div className="table-wrap">
          <table className="review-table rl-table">
            <thead><tr><th>Block</th><th>Time</th><th>HR start → end</th><th>Peak</th><th>Pace</th></tr></thead>
            <tbody>
              {o.blocks.map((b, i) => (
                <tr key={i} className={b.kind === 'run' ? 'is-run' : ''}>
                  <td>{b.kind === 'run' ? `${KIND.run} ${++runNo}` : KIND[b.kind] ?? b.kind}</td>
                  <td>{mmss(b.duration_s)}</td>
                  <td>{b.hr_start ?? '--'} → {b.hr_end ?? '--'}</td>
                  <td className={b.kind === 'run' && (b.hr_max ?? 0) > o.ceiling ? 'rl-bad' : ''}>{b.hr_max ?? '--'}</td>
                  <td>{b.kind === 'stop' ? '--' : pace(b.pace)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <button type="button" className="see-details" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? 'Hide the blocks' : 'Show every run and walk block'}
      </button>
    </div>
  )
}

/** Today, after a run. */
export function RunOverviewCard() {
  const q = useTodayRunOverview()
  const o = q.data
  if (!o || !o.available) return null
  const t = o.this_run
  return (
    <section className="card stack rl-overview" aria-label="Today's run, explained">
      <CardHead
        title="Today’s run, explained"
        sub={`${t.running_min.toFixed(1)} min running · running HR ${t.running_hr ?? '--'} · ${pace(t.pace)} /km`}
      />
      {o.workout_id != null && <FreeRunToggleFor workoutId={o.workout_id} />}
      <RunOverviewBody o={o} />
    </section>
  )
}

/** A run screen (activity page or sheet): the same analysis for that run. */
export function RunAnalysisSection({ activityId, page = false }: { activityId: number; page?: boolean }) {
  const q = useRunOverview(activityId)
  const o = q.data
  if (!o || !o.available) return null
  const Heading = page ? 'h2' : 'h3'
  return (
    <section className={page ? 'card stack rl-overview' : 'detail-section rl-overview'}>
      <Heading className={page ? 'kit-title' : undefined}>This run, explained</Heading>
      {o.workout_id != null && <FreeRunToggleFor workoutId={o.workout_id} />}
      <RunOverviewBody o={o} thisLabel="This run" />
    </section>
  )
}
