import { Link } from 'react-router-dom'
import { monthDay } from '../../lib/format'
import { errorText } from '../../lib/queries'
import { useRunProgress, type ProgressType } from '../../lib/tiles'
import { Notes } from '../runlog/Notes'
import { ErrorState, Skeleton } from '../States'
import '../../styles/tiles.css'

const pace = (s: number | null) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : '–')

function TypeCard({ t }: { t: ProgressType }) {
  const long = t.type === 'long'
  return (
    <section className="card rp-type">
      <span className="lbl">{t.label}</span>
      <p className="rp-verdict">{t.verdict}</p>
      <p className="muted small">
        {t.goal}
        {t.compared_with > 0 && ` Your last one (${monthDay(t.last.date)}) against the ${t.compared_with} before it.`}
      </p>
      <Notes items={t.points} />
      <div className="rp-scroll">
        <table className="rp-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Running</th>
              <th>Longest</th>
              <th>HR</th>
              {long ? <th>Drift</th> : <th>Beats/km</th>}
              <th>Pace</th>
              <th>Z3+</th>
            </tr>
          </thead>
          <tbody>
            {t.runs.map((r, i) => (
              <tr key={`${r.id}-${r.date}`} className={i === 0 ? 'is-last' : ''}>
                <td>{r.id ? <Link to={`/activities/${r.id}`}>{monthDay(r.date)}</Link> : monthDay(r.date)}</td>
                <td>{r.running_min}m</td>
                <td>{r.longest_min}m</td>
                <td>{r.running_hr ?? '–'}</td>
                {long ? <td>{r.drift != null ? `${r.drift}%` : '–'}</td> : <td>{r.beats_per_km ?? '–'}</td>}
                <td>{pace(r.pace_s)}</td>
                <td>{r.hard_pct != null ? `${r.hard_pct}%` : '–'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/**
 * Run progress by run type: a Sunday long run is compared with earlier long runs, a short
 * relaxed run/walk with earlier run/walks — never one against the other.
 */
export function RunProgressSection() {
  const q = useRunProgress()
  if (q.isPending) return <section className="card"><Skeleton lines={6} /></section>
  if (q.isError) return <ErrorState message={errorText(q.error, 'Run progress did not load.')} onRetry={() => q.refetch()} />
  if (!q.data.types.length) return <section className="card"><p className="muted">No runs yet. Your first run starts the comparison.</p></section>
  return (
    <div className="stack">
      <p className="muted small">
        Each run is judged against earlier runs of the same kind. Long runs: how long you hold and how steady
        the heart stays. Easy runs: the same running at a lower heart rate.
      </p>
      {q.data.types.map((t) => <TypeCard key={t.type} t={t} />)}
    </div>
  )
}
