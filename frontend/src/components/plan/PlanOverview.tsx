/**
 * Plan's first view: this week at a glance, then the month as a grid of run days.
 *
 * Two questions, in the order they get asked when the tab opens: "am I on track
 * this week?" and "what has this month looked like?". Every number is what was
 * actually done (from Garmin); planned days show as dashed circles so the gap
 * between the two is visible without reading anything.
 */

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { addDays, parseDate } from '../../lib/format'
import { errorText, fetchCalendarDay, useCalendarMonth } from '../../lib/queries'
import type { ActivityCard, ArcWeek, CalDay, MonthDay, Workout } from '../../lib/types'
import { CheckIcon, ChevronLeft, ChevronRight } from '../Icons'
import { ErrorState, Skeleton } from '../States'
import { DaySheet } from '../calendar/DaySheet'
import { monthCells, monthLabel, monthOf, shiftMonth } from '../calendar/monthUtil'

const DOW = ['M', 'T', 'W', 'T', 'F', 'S', 'S']
const RUN_KINDS = new Set(['EASY', 'LONG', 'RUN_WALK', 'INTERVALS', 'TEMPO', 'RACE'])
const isRun = (sport: string) => sport.includes('run')

type Handlers = {
  onWorkout: (w: Workout) => void
  onActivity: (a: ActivityCard) => void
  onGuide: (w: Workout) => void
  onReview: (a: ActivityCard) => void
}

type DayFacts = { ran: boolean; runs: number; km: number; min: number; planned: boolean }

function facts(day: MonthDay | null | undefined): DayFacts {
  const runs = (day?.activities ?? []).filter((a) => isRun(a.sport))
  return {
    ran: runs.length > 0,
    runs: runs.length,
    km: runs.reduce((t, a) => t + (a.distance_m ?? 0), 0) / 1000,
    min: runs.reduce((t, a) => t + (a.duration_s ?? 0), 0) / 60,
    planned: !!day?.planned && RUN_KINDS.has(day.planned.kind),
  }
}

/** Shade of a done day, by minutes run. */
const level = (min: number) => (min >= 45 ? 4 : min >= 30 ? 3 : min >= 15 ? 2 : 1)

const mondayOf = (iso: string) => {
  const d = parseDate(iso)
  return addDays(iso, -((d.getDay() + 6) % 7))
}

/** Weeks in a row where he ran at least as many days as planned (and at least one). */
function streak(weeks: ArcWeek[] | undefined): number {
  if (!weeks?.length) return 0
  const kept = (w: ArcWeek) => w.done.runs >= Math.max(1, w.planned.runs)
  const settled = weeks.filter((w) => w.past || w.current)
  let n = 0
  for (let i = settled.length - 1; i >= 0; i--) {
    const w = settled[i]
    if (kept(w)) n++
    else if (w.current) continue   // this week isn't over: it can't break the streak yet
    else break
  }
  return n
}

const kmText = (km: number) => `${km.toFixed(km < 10 ? 1 : 0)} km`
const minText = (min: number) => `${Math.round(min)} min`

function ThisWeek({ today, weeks }: { today: string; weeks?: ArcWeek[] }) {
  const start = mondayOf(today)
  const end = addDays(start, 6)
  const a = useCalendarMonth(monthOf(start))
  const b = useCalendarMonth(monthOf(end), monthOf(end) !== monthOf(start))
  if (a.isPending) return <section className="card"><Skeleton height={170} /></section>
  const byDate = new Map([...(a.data?.days ?? []), ...(b.data?.days ?? [])].map((d) => [d.date, d]))
  const days = Array.from({ length: 7 }, (_, i) => addDays(start, i))
  const f = days.map((d) => facts(byDate.get(d)))
  const ranDays = f.filter((x) => x.ran).length
  const plannedDays = f.filter((x) => x.planned).length
  const goal = Math.max(plannedDays, ranDays)
  const left = days.filter((d, i) => d >= today && f[i].planned && !f[i].ran).length
  const km = f.reduce((t, x) => t + x.km, 0)
  const min = f.reduce((t, x) => t + x.min, 0)
  const s = streak(weeks)
  const need = Math.max(0, plannedDays - ranDays)

  return (
    <section className="card po-week" aria-label="This week">
      <div className="po-row">
        <span className="lbl">This week</span>
        {plannedDays > 0 && <span className="po-pill">Plan · {plannedDays} run days</span>}
      </div>
      <div className="po-row po-head">
        <p className="po-big"><b className="num">{ranDays}</b> of {goal || 0} run days</p>
        {s > 0 && <span className="po-streak">{s}-week streak</span>}
      </div>
      <div className="po-days" role="list">
        {days.map((d, i) => {
          const x = f[i]
          const state = x.ran ? 'ran' : x.planned ? (d < today ? 'missed' : 'planned') : 'rest'
          return (
            <div key={d} className="po-day" role="listitem"
              aria-label={`${parseDate(d).toLocaleDateString(undefined, { weekday: 'long' })}: ${state === 'ran' ? `ran ${Math.round(x.min)} minutes` : state}`}>
              <span className="po-dow">{DOW[i]}</span>
              <span className={`po-dot is-${state} ${d === today ? 'is-today' : ''}`}>
                {x.ran ? <CheckIcon size={18} /> : parseDate(d).getDate()}
              </span>
            </div>
          )
        })}
      </div>
      <div className="po-row po-foot">
        <span className="muted small">
          {need === 0 && plannedDays > 0 ? 'Every planned run done this week.'
            : left > 0 ? `${need} more run day${need === 1 ? '' : 's'} by Sunday keeps you on plan.`
              : need > 0 ? `${need} planned run${need === 1 ? '' : 's'} missed this week.`
                : 'No runs planned this week.'}
        </span>
        <span className="po-sum num">{kmText(km)} · {minText(min)}</span>
      </div>
    </section>
  )
}

function Month({ today, ...handlers }: { today: string } & Handlers) {
  const client = useQueryClient()
  const [month, setMonth] = useState(monthOf(today))
  const [openDay, setOpenDay] = useState<CalDay | null>(null)
  const [loadingDate, setLoadingDate] = useState<string | null>(null)
  const [tapError, setTapError] = useState('')
  const query = useCalendarMonth(month)
  const data = query.isPlaceholderData ? undefined : query.data
  const cells = monthCells(month, data?.days)
  const rows = Array.from({ length: cells.length / 7 }, (_, i) => cells.slice(i * 7, i * 7 + 7))
  const all = (data?.days ?? []).map(facts)
  const runDays = all.filter((x) => x.ran).length
  const runs = all.reduce((t, x) => t + x.runs, 0)
  const km = all.reduce((t, x) => t + x.km, 0)
  const min = all.reduce((t, x) => t + x.min, 0)

  const open = async (day: MonthDay) => {
    setTapError('')
    setLoadingDate(day.date)
    try {
      const response = await fetchCalendarDay(client, day.date)
      setOpenDay(response.days.find((d) => d.date === day.date) ?? { date: day.date, items: [], rest: null })
    } catch (error) {
      setTapError(errorText(error, 'Could not open that day.'))
    } finally {
      setLoadingDate(null)
    }
  }

  return (
    <section className="card po-month" aria-label="Month">
      <div className="po-row">
        <div className="po-nav">
          <button type="button" className="icon-btn" aria-label="Previous month" onClick={() => setMonth(shiftMonth(month, -1))}><ChevronLeft /></button>
          <button type="button" className="po-month-label" onClick={() => setMonth(monthOf(today))} title="Back to this month">{monthLabel(month)}</button>
          <button type="button" className="icon-btn" aria-label="Next month" onClick={() => setMonth(shiftMonth(month, 1))}><ChevronRight /></button>
        </div>
        <Link to="/activities" className="po-link">All runs</Link>
      </div>
      <p className="muted small po-summary">
        {runDays} run day{runDays === 1 ? '' : 's'} · {runs} run{runs === 1 ? '' : 's'} · {kmText(km)} · {minText(min)}
      </p>

      <div className="po-grid" aria-busy={query.isFetching}>
        {DOW.map((d, i) => <span key={i} className="po-dow">{d}</span>)}
        <span className="po-dow po-wk" aria-hidden="true" />
        {rows.map((row, r) => {
          const rf = row.map((c) => (c ? facts(c) : null))
          const ran = rf.filter((x) => x?.ran).length
          const planned = rf.filter((x) => x?.planned).length
          return [
            ...row.map((cell, i) => {
              if (!cell) return <span key={`b${r}-${i}`} className="po-cell is-blank" />
              const x = rf[i]!
              const future = cell.date > today
              const cls = x.ran ? `is-ran lv-${level(x.min)}`
                : x.planned ? (cell.date < today ? 'is-missed' : 'is-planned')
                  : future ? 'is-future' : 'is-rest'
              return (
                <button key={cell.date} type="button"
                  className={`po-cell ${cls} ${cell.date === today ? 'is-today' : ''} ${loadingDate === cell.date ? 'is-loading' : ''}`}
                  aria-label={`${parseDate(cell.date).toLocaleDateString(undefined, { day: 'numeric', month: 'long' })}${x.ran ? `, ran ${Math.round(x.min)} minutes, ${x.km.toFixed(1)} km` : x.planned ? `, ${cell.planned?.title ?? 'run'} planned` : ''}`}
                  onClick={() => open(cell)}>
                  {parseDate(cell.date).getDate()}
                </button>
              )
            }),
            <span key={`w${r}`} className={`po-wk num ${planned && ran >= planned ? 'is-kept' : ''}`}
              title={planned ? `${ran} of ${planned} planned run days` : `${ran} run days`}>
              {planned ? `${ran}/${planned}` : ran ? String(ran) : ''}
            </span>,
          ]
        })}
      </div>

      {query.isError && !query.data && <ErrorState message={errorText(query.error, 'The month did not load.')} onRetry={() => query.refetch()} />}
      {tapError && <p className="bad small centered-text">{tapError}</p>}

      <div className="po-legend small muted">
        <span><i className="po-key lv-1" />&lt;15 min</span>
        <span><i className="po-key lv-2" />15–29</span>
        <span><i className="po-key lv-3" />30–44</span>
        <span><i className="po-key lv-4" />45+</span>
        <span><i className="po-key is-planned" />planned</span>
        <span><i className="po-key is-missed" />missed</span>
      </div>
      <p className="muted small">Right column: run days done / planned that week. Tap a day to see or change it.</p>

      <DaySheet day={openDay} onClose={() => setOpenDay(null)} {...handlers} />
    </section>
  )
}

export function PlanOverview({ today, weeks, ...handlers }: { today: string; weeks?: ArcWeek[] } & Handlers) {
  return (
    <div className="stack">
      <ThisWeek today={today} weeks={weeks} />
      <Month today={today} {...handlers} />
    </div>
  )
}
