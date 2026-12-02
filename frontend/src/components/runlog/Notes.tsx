import type { Note } from '../../lib/runLog'

/** Bold headline + plain explanation, one coloured dot per note. */
export function Notes({ items }: { items: Note[] }) {
  if (!items.length) return null
  return (
    <ul className="bullets rl-notes">
      {items.map((n, i) => (
        <li key={i} className={`bullet is-${n.tone}`}>
          <span className="bullet-dot" aria-hidden="true" />
          <span><b>{n.title}</b> {n.text}</span>
        </li>
      ))}
    </ul>
  )
}

export const mmss = (s: number | null | undefined): string => {
  if (s == null) return '--'
  const v = Math.round(s)
  return v >= 60 ? `${Math.floor(v / 60)}:${String(v % 60).padStart(2, '0')}` : `${v} s`
}
