import { useState } from 'react'
import { errorText } from '../../lib/queries'
import { downloadFile } from '../../lib/download'
import { DownloadIcon } from '../Icons'

type Item = { as: string; ext: string; type: string; title: string; sub: string }

/** Rows for a list of downloads; each shows its own progress and error. */
export function DownloadRows({ base, stem, items }: { base: string; stem: string; items: Item[] }) {
  const [busy, setBusy] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const [error, setError] = useState('')
  const go = async (it: Item) => {
    setBusy(it.as); setError(''); setDone(null)
    try {
      const how = await downloadFile(`${base}?as=${it.as}`, `${stem}.${it.ext}`, it.type)
      if (how !== 'cancelled') setDone(it.as)
    } catch (e) {
      setError(errorText(e, 'Could not download it.'))
    } finally {
      setBusy(null)
    }
  }
  return (
    <>
      {items.map((it) => (
        <button key={it.as} type="button" className="row" disabled={busy != null} onClick={() => void go(it)}>
          <span className="row-icon" aria-hidden="true"><DownloadIcon size={20} /></span>
          <span className="grow row-text">
            <span className="row-title">{it.title}</span>
            <span className="row-sub">{busy === it.as ? 'Preparing…' : done === it.as ? 'Done' : it.sub}</span>
          </span>
        </button>
      ))}
      {error && <p className="bad small" style={{ padding: '0 16px' }}>{error}</p>}
    </>
  )
}
