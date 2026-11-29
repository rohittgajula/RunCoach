import type { HrModeShape } from '../../lib/types'

const min = (s: number) => Math.max(1, Math.round(s / 60))

/** A planned session in heart-rate run/walk mode: the rules instead of time blocks. */
export function HrModeCard({ mode, totalS }: { mode: HrModeShape; totalS: number }) {
  return (
    <section className="detail-section hrm">
      <h3>Run by heart rate</h3>
      <ol className="hrm-steps">
        {mode.warm_s > 0 && <li><b>Walk {min(mode.warm_s)} min</b> to warm up.</li>}
        <li><b>Run until {mode.run_to}</b> or until you feel tired. Press lap to walk early.</li>
        <li><b>Walk until {mode.walk_to}</b>, then run again.</li>
        <li><b>Stop running at {min(mode.run_cap_s)} min</b> of running (plan: about {min(mode.run_s)}).</li>
        {mode.cool_s > 0 && <li><b>Walk {min(mode.cool_s)} min</b> to cool down.</li>}
      </ol>
      <p className="muted small">About {min(totalS)} min in all. Your watch counts the switches; up to {mode.reps} run/walk rounds.</p>
    </section>
  )
}
