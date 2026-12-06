import { useState } from 'react'
import { useZonesGuide } from '../../lib/runLog'
import { CardHead } from '../Kit'
import { Notes } from '../runlog/Notes'

const range = (r: [number, number] | null) => (r ? `${r[0]}–${r[1]}` : '--')

/** Today, under Food: Garmin's zones and RunCoach's, what each does, where his own
 *  numbers sit, and what to focus on right now (built from his latest runs). */
export function ZonesCard() {
  const q = useZonesGuide()
  const [open, setOpen] = useState<string | null>(null)
  const g = q.data
  if (!g || !g.available) return null
  return (
    <section className="card stack zg" aria-label="Your heart-rate zones">
      <CardHead title="Your heart-rate zones" sub={`Garmin & RunCoach · max HR ${g.max_hr}`} />

      <div>
        <span className="lbl">Focus now · {g.focus.title}</span>
        <Notes items={g.focus.points} />
      </div>

      <div>
        <span className="lbl">Your RunCoach numbers</span>
        <div className="zg-numbers">
          {g.numbers.map((n) => (
            <div key={n.label} className="zg-num">
              <span className="zg-num-label">{n.label}</span>
              <span className="zg-num-value num">{n.value}</span>
              <span className="muted small">{n.text}</span>
            </div>
          ))}
        </div>
      </div>

      <div>
        <span className="lbl">The zones</span>
        <div className="table-wrap">
          <table className="review-table zg-table">
            <thead>
              <tr>
                <th>Zone</th>
                {g.same ? <th>Garmin & RunCoach</th> : <><th>Garmin</th><th>RunCoach</th></>}
                <th>Your numbers</th>
              </tr>
            </thead>
            <tbody>
              {g.rows.map((r) => (
                <tr key={r.name} className={`zg-${r.name.toLowerCase()}`}
                  onClick={() => setOpen(open === r.name ? null : r.name)}>
                  <td><b>{r.name}</b></td>
                  {g.same ? <td className="num">{range(r.garmin)}</td>
                    : <><td className="num">{range(r.garmin)}</td><td className="num">{range(r.app)}</td></>}
                  <td className="small">{r.marks.join(' · ') || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted small">Tap a zone to see what it does.</p>
        {open && (() => {
          const r = g.rows.find((x) => x.name === open)!
          return (
            <div className={`zg-detail zg-${r.name.toLowerCase()}`}>
              <p><b>{r.name}: how it feels.</b> {r.feel}</p>
              <p><b>What it does.</b> {r.does}</p>
              <p><b>For you now.</b> {r.stage}</p>
            </div>
          )
        })()}
      </div>

      {g.explain.map((t) => <p key={t} className="muted small">{t}</p>)}
    </section>
  )
}
