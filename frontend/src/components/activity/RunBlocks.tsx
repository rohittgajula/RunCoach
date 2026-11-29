import { useAuth } from '../../lib/AuthContext'
import type { ActivityDetail } from '../../lib/queries'

type Segment = NonNullable<ActivityDetail['segments']>[number]

const pace = (s: number | null | undefined) =>
  s == null ? '—' : `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`

/**
 * Run blocks: one row per running block — how long, how fast, and where heart rate
 * started and ended. A block whose HR keeps climbing at the same pace is the one that
 * ran out of easy; the walk after it shows how fast you came back down.
 */
export function RunBlocks({ segments, avgRunHr, page = false }: { segments: Segment[]; avgRunHr: number | null; page?: boolean }) {
  const { athlete } = useAuth()
  const runs = segments.filter((s) => s.kind === 'run')
  if (!runs.length) return null
  const cap = athlete?.hr_easy_custom ? athlete.hr_easy_max : athlete?.zones?.zones?.find((z) => z.name === 'Z2')?.high ?? null
  const lo = Math.min(...runs.map((s) => s.hr_start ?? s.hr_avg ?? 200)) - 5
  const hi = Math.max(...runs.map((s) => s.hr_max ?? s.hr_end ?? 0), cap ?? 0) + 5
  const x = (v: number) => `${Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100))}%`

  return (
    <section className={page ? 'stack' : 'detail-section'}>
      {page ? <h2>Run blocks</h2> : <h3>Run blocks</h3>}
      <p className="muted small">
        {runs.length} running {runs.length === 1 ? 'block' : 'blocks'}
        {avgRunHr ? `, ${avgRunHr} bpm on average while running` : ''}
        {cap ? `. Line = your easy top, ${cap}.` : '.'}
      </p>
      <ol className="rb-list">
        {runs.map((s, i) => {
          const start = s.hr_start ?? null
          const end = s.hr_end ?? null
          const rise = start != null && end != null ? end - start : null
          const over = cap != null && (s.hr_max ?? end ?? 0) > cap
          return (
            <li key={s.index} className="rb-row">
              <div className="rb-head">
                <b>Block {i + 1}</b>
                <span className="num">{mmss(s.duration_s)}</span>
                <span className="num muted">{pace(s.avg_pace_s_per_km)} /km</span>
                {s.hr_recovery_60s != null && s.hr_recovery_60s > 0 && (
                  <span className="num muted rb-rec" title="How far HR fell in the first minute of walking after this block">↓{s.hr_recovery_60s} in 60 s</span>
                )}
              </div>
              {start != null && end != null ? (
                <div className="rb-hr">
                  <span className="num rb-from">{start}</span>
                  <div className="rb-track" aria-hidden="true">
                    {cap != null && <span className="rb-cap" style={{ left: x(cap) }} />}
                    <span className={`rb-fill${over ? ' is-over' : ''}`} style={{ left: x(Math.min(start, end)), width: `calc(${x(Math.max(start, end))} - ${x(Math.min(start, end))})` }} />
                  </div>
                  <span className={`num rb-to${over ? ' bad' : ''}`}>{end}</span>
                  <span className="num muted small rb-meta">
                    {rise != null && `${rise >= 0 ? '+' : ''}${rise}`}{s.hr_max ? ` · peak ${s.hr_max}` : ''}
                  </span>
                </div>
              ) : (
                <p className="muted small">{s.hr_avg ? `${s.hr_avg} bpm average` : 'No heart rate for this block.'}</p>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
