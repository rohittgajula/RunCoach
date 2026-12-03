/**
 * The Plan tab's first answer: where this is going, and where it came from.
 *
 * Every other screen in the app answers "what do I do now". That question gets
 * answered five times over and the one it leaves out is whether any of it is
 * working — which cannot be answered by a single day, or by a month of future
 * dates with nothing behind them. It needs both halves at once.
 *
 * In the order the question gets asked: how far along am I (in plain numbers,
 * not charts — the two charts that used to be here were hard to read), the last
 * four weeks against the four before, and then week by week what happened.
 */

import { useState } from 'react'
import { duration, dur, monthDay } from '../../lib/format'
import { Loading } from '../States'
import type { ArcWeek, TrainingArc } from '../../lib/types'
import { Pager, pageCount, pageOf } from '../Pager'
import { ArcProgress } from './ArcProgress'

const pct = (value: number, of: number) => (of > 0 ? Math.min(100, (value / of) * 100) : 0)

function Standing({ arc }: { arc: TrainingArc }) {
  const best = arc.weeks.length ? arc.weeks[arc.weeks.length - 1].best_run_s : 0
  const target = arc.goal.target_s ?? 0
  const recent = [...arc.weeks].reverse().find((w) => (w.past || w.current) && w.done.longest_run_s > 0)
  const now = recent?.done.longest_run_s ?? 0
  // Below your own record is the normal state after time off, and it is the one
  // thing a progress bar built only on "best ever" would hide completely.
  const regaining = best > 0 && now > 0 && now < best * 0.95

  return (
    <section className="card arc-standing">
      <p className="arc-standing-lab">Longest run without a walk break</p>
      <p className="arc-standing-big num">
        {best > 0 ? duration(best) : '—'}
        {target > 0 && <span className="arc-standing-of"> of {duration(target)}</span>}
      </p>

      {target > 0 && (
        <div className="arc-meter" role="img"
          aria-label={`${duration(best)} of a ${duration(target)} target`}>
          <i className="arc-meter-fill" style={{ width: `${pct(best, target)}%` }} />
          {regaining && (
            <i className="arc-meter-now" style={{ left: `${pct(now, target)}%` }}
              aria-hidden="true" />
          )}
        </div>
      )}

      <p className="arc-standing-sub muted small">
        {arc.goal.kind === 'race'
          ? <>Target: {arc.goal.label}{arc.goal.date ? ` on ${monthDay(arc.goal.date)}` : ''}</>
          : <>Next milestone: {arc.goal.label}
              {arc.goal.rung ? ` · rung ${arc.goal.rung} of ${arc.goal.rungs}` : ''}</>}
      </p>
      <p className="arc-standing-note muted small">
        Your best stretch of running before you had to walk{target > 0 ? `, against the ${duration(target)} the plan builds toward` : ''}.
        {now > 0 ? ` Your latest week's longest stretch was ${duration(now)}.` : ''} It grows mostly on
        the long run, a little at a time; you don't need to chase it on every run.
      </p>
      {regaining && (
        <p className="arc-standing-note">
          Your last run held {duration(now)}. That is below your own best, so the plan is
          getting it back rather than pushing past it.
        </p>
      )}
    </section>
  )
}

/** The last four finished weeks, against the four before them.
 *
 *  Four because it is long enough that one missed Tuesday does not swing it and
 *  short enough to still be about now. Every figure is running only — the
 *  walking is already out, which is why these numbers are lower than the
 *  watch's and why they are the ones worth comparing. */
function Totals({ weeks }: { weeks: ArcWeek[] }) {
  const settled = weeks.filter((w) => w.past || w.current)
  if (settled.length < 2) return null
  const recent = settled.slice(-4)
  const before = settled.slice(-8, -4)

  const sum = (rows: ArcWeek[], pick: (w: ArcWeek) => number) =>
    rows.reduce((total, w) => total + pick(w), 0)

  const stats = [
    {
      key: 'distance',
      label: 'Distance run',
      value: `${(sum(recent, (w) => w.done.run_m) / 1000).toFixed(1)} km`,
      prev: before.length ? sum(before, (w) => w.done.run_m) : null,
      now: sum(recent, (w) => w.done.run_m),
    },
    {
      key: 'time',
      label: 'Time running',
      value: dur(sum(recent, (w) => w.done.run_s)),
      prev: before.length ? sum(before, (w) => w.done.run_s) : null,
      now: sum(recent, (w) => w.done.run_s),
    },
    {
      key: 'runs',
      label: 'Runs',
      value: String(sum(recent, (w) => w.done.runs)),
      prev: before.length ? sum(before, (w) => w.done.runs) : null,
      now: sum(recent, (w) => w.done.runs),
    },
    {
      key: 'gym',
      label: 'Gym sessions',
      value: String(sum(recent, (w) => w.done.gym)),
      prev: before.length ? sum(before, (w) => w.done.gym) : null,
      now: sum(recent, (w) => w.done.gym),
    },
  ]

  return (
    <section className="card arc-card">
      <h2 className="arc-h">Last four weeks</h2>
      <div className="arc-tiles">
        {stats.map((s) => {
          const delta = s.prev != null && s.prev > 0
            ? Math.round(((s.now - s.prev) / s.prev) * 100)
            : null
          return (
            <div className="arc-tile" key={s.key}>
              <span className="arc-tile-label">{s.label}</span>
              <span className="arc-tile-value num">{s.value}</span>
              {delta != null && delta !== 0 && (
                <span className={`arc-tile-delta ${delta > 0 ? 'is-up' : 'is-down'}`}>
                  {delta > 0 ? '+' : ''}{delta}% vs the four before
                </span>
              )}
              {delta === 0 && <span className="arc-tile-delta">level</span>}
            </div>
          )
        })}
      </div>
    </section>
  )
}

const WEEKS_PER_PAGE = 6

/** Finished weeks, newest first, as plain numbers: what was planned and what was done. */
function WeekTable({ weeks }: { weeks: ArcWeek[] }) {
  const [page, setPage] = useState(1)
  const pages = pageCount(weeks.length, WEEKS_PER_PAGE)
  if (!weeks.length) return null
  return (
    <section className="card arc-card">
      <h2 className="arc-h">Week by week</h2>
      <p className="muted small">Running only, walks left out. Newest first.</p>
      <div className="table-wrap">
        <table className="review-table rl-table">
          <thead>
            <tr><th>Week of</th><th>Runs</th><th>Running</th><th>Km</th><th>Longest stretch</th></tr>
          </thead>
          <tbody>
            {pageOf(weeks, page, WEEKS_PER_PAGE).map((w) => (
              <tr key={w.start} className={w.current ? 'is-latest' : ''}>
                <td>{monthDay(w.start)}{w.current ? ' (now)' : ''}</td>
                <td className={w.missed > 0 ? 'rl-bad' : ''}>{w.planned.runs ? `${w.done.runs}/${w.planned.runs}` : w.done.runs}</td>
                <td>{w.done.run_s > 0 ? dur(w.done.run_s) : '--'}</td>
                <td>{w.done.run_m > 0 ? (w.done.run_m / 1000).toFixed(1) : '--'}</td>
                <td>{w.done.longest_run_s > 0 ? duration(w.done.longest_run_s) : '--'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager page={page} pages={pages} onChange={setPage} label="Weeks" />
    </section>
  )
}

export function ArcView({
  arc, loading, error,
}: { arc?: TrainingArc; loading: boolean; error: unknown }) {
  if (loading) return <div className="arc-loading"><Loading block /></div>
  if (error || !arc) {
    return (
      <section className="card">
        <p className="banner-title">Could not load the arc</p>
        <p className="muted small">Pull down to try again.</p>
      </section>
    )
  }
  if (!arc.weeks.length) {
    return (
      <section className="card">
        <p className="banner-title">Nothing to draw yet</p>
        <p className="muted small">
          One run or one planned week is enough to start this. It fills in from your
          Garmin history as soon as there is any.
        </p>
      </section>
    )
  }

  // Newest first: what you did last week is what you want to see first.
  const past = arc.weeks.filter((w) => w.past || w.current).slice().reverse()

  return (
    <div className="arc">
      <Standing arc={arc} />

      <Totals weeks={arc.weeks} />

      {arc.notes.length > 0 && (
        <section className="card arc-card">
          <ul className="arc-notes">
            {arc.notes.map((note) => <li key={note}>{note}</li>)}
          </ul>
        </section>
      )}

      <ArcProgress />

      <WeekTable weeks={past} />
    </div>
  )
}
