import { useState } from 'react'
import { Link } from 'react-router-dom'
import { errorText, useCreateRoute } from '../../lib/queries'

/** Under a run's map: keep this loop as a route (even one run once). */
export function SaveAsRoute({ activityId }: { activityId: number }) {
  const create = useCreateRoute()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  if (create.isSuccess) {
    return <p className="small">Saved as “{create.data.name}”. <Link to="/me/routes">See your routes</Link></p>
  }
  if (!open) {
    return <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(true)}>Save as route</button>
  }
  return (
    <div className="row-wrap" style={{ gap: 8, alignItems: 'center' }}>
      <input className="grow" placeholder="Name this route" value={name} maxLength={60} autoFocus
        onChange={(e) => setName(e.target.value)} aria-label="Route name" />
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>Cancel</button>
      <button type="button" className="btn btn-secondary btn-sm" disabled={!name.trim() || create.isPending}
        onClick={() => create.mutate({ name, activity_id: activityId })}>Save</button>
      {create.isError && <p className="bad small">{errorText(create.error, 'Could not save.')}</p>}
    </div>
  )
}
