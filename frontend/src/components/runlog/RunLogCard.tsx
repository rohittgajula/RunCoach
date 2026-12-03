import { useState } from 'react'
import { dayMonth, pace } from '../../lib/format'
import { Pager, pageCount, pageOf } from '../Pager'
import { useRunLog } from '../../lib/runLog'
import { Skeleton } from '../States'
import { Notes } from './Notes'

/** Health → Progress: every outdoor run (running parts only) and what it means. */
const ROWS_PER_PAGE = 10

export function RunLogCard() {
  const q = useRunLog()
  const log = q.data
  const [page, setPage] = useState<number | null>(null)   // null = the last page (newest runs)
  if (q.isPending) return <section className="card"><Skeleton height={200} /></section>
  if (!log || !log.rows.length) return null
  const rows = log.rows
  const last = rows[rows.length - 1]
  const pages = pageCount(rows.length, ROWS_PER_PAGE)
  const current = page ?? pages
  // Pages run oldest → newest like the table, so the last page holds the latest runs.
  const shown = pageOf(rows, current, ROWS_PER_PAGE)
  return (
    <section className="card stack" aria-label="Every run so far">
      <div>
        <h3 className="habit-sub">Every outdoor run so far</h3>
        <p className="muted small">Running parts only — walking breaks and treadmill runs left out. Newest at the bottom.</p>
      </div>
      <div className="table-wrap">
        <table className="review-table rl-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Running</th>
              <th>Longest block</th>
              <th>Running HR</th>
              <th>Pace</th>
              <th>Above {log.ceiling}</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.id} className={r.id === last.id ? 'is-latest' : ''}>
                <td>{dayMonth(r.date)}{r.part ? ` ${r.part}` : ''}</td>
                <td>{r.running_min.toFixed(1)} min</td>
                <td>{r.longest_min.toFixed(1)} min</td>
                <td className={r.running_hr != null && r.running_hr > log.ceiling ? 'rl-bad' : ''}>{r.running_hr ?? '--'}</td>
                <td>{pace(r.pace)}</td>
                <td className={(r.above_s ?? 0) > 60 ? 'rl-bad' : ''}>{r.above_s == null ? '--' : `${r.above_s} s`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={current} pages={pages} onChange={setPage} label="Run pages" />
      <Notes items={log.story} />
      <details className="rl-help">
        <summary>What do these columns mean?</summary>
        <ul className="small">
          <li><b>Running</b> — minutes you actually ran, walks not counted.</li>
          <li><b>Longest block</b> — your longest stretch of running without a walk.</li>
          <li><b>Running HR</b> — average heart rate while running. Lower at the same pace = fitter.</li>
          <li><b>Pace</b> — minutes per km while running. Slower is fine at this stage.</li>
          <li><b>Above {log.ceiling}</b> — seconds your heart rate spent above your easy ceiling while running. Aim for close to 0.</li>
        </ul>
      </details>
    </section>
  )
}
