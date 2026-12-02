import { useState } from 'react'
import { pace } from '../../lib/format'
import { useTodayRunOverview, type WindowStats } from '../../lib/runLog'
import { CardHead } from '../Kit'
import { Notes, mmss } from './Notes'

const KIND: Record<string, string> = { run: 'Run', walk: 'Walk', stop: 'Pause' }

/** Today, after a run: the blocks, anything unusual, and last 7 / 15 / 30 days. */
export function RunOverviewCard() {
  const q = useTodayRunOverview()
  const [open, setOpen] = useState(false)
  const o = q.data
  if (!o || !o.available) return null
  const t = o.this_run
  const runNo = { n: 0 }
  const windows = o.windows
  const cell = (w: WindowStats, v: string) => (w.runs ? v : '--')
  return (
    <section className="card stack rl-overview" aria-label="Today's run, explained">
      <CardHead
        title="Today’s run, explained"
        sub={`${t.running_min.toFixed(1)} min running · running HR ${t.running_hr ?? '--'} · ${pace(t.pace)} /km`}
      />
      <div>
        <span className="lbl">Anything unusual?</span>
        <Notes items={o.checks} />
      </div>
      <div>
        <span className="lbl">Against your recent runs</span>
        <Notes items={o.compared} />
      </div>
      <div className="table-wrap">
        <table className="review-table rl-table">
          <thead>
            <tr>
              <th />
              <th>Today</th>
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
      <p className="muted small">Averages of your outdoor runs in the days before today. Minutes for time, bpm for HR, min/km for pace.</p>
      {open && (
        <div className="table-wrap">
          <table className="review-table rl-table">
            <thead><tr><th>Block</th><th>Time</th><th>HR start → end</th><th>Peak</th><th>Pace</th></tr></thead>
            <tbody>
              {o.blocks.map((b, i) => (
                <tr key={i} className={b.kind === 'run' ? 'is-run' : ''}>
                  <td>{b.kind === 'run' ? `${KIND.run} ${++runNo.n}` : KIND[b.kind] ?? b.kind}</td>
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
    </section>
  )
}
