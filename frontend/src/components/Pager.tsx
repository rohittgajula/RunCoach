/** Prev / "Page x of y" / Next under a long list. Renders nothing for one page. */
export function Pager({ page, pages, onChange, label = 'Pages' }: {
  page: number; pages: number; onChange: (page: number) => void; label?: string
}) {
  if (pages <= 1) return null
  return (
    <nav className="pager" aria-label={label}>
      <button type="button" className="btn btn-secondary btn-sm" disabled={page <= 1} onClick={() => onChange(page - 1)}>‹ Prev</button>
      <span className="muted small num">Page {page} of {pages}</span>
      <button type="button" className="btn btn-secondary btn-sm" disabled={page >= pages} onClick={() => onChange(page + 1)}>Next ›</button>
    </nav>
  )
}

/** The rows on `page` (1-based) of `size` each. */
export const pageOf = <T,>(rows: T[], page: number, size: number): T[] =>
  rows.slice((page - 1) * size, page * size)

export const pageCount = (rows: number, size: number) => Math.max(1, Math.ceil(rows / size))
