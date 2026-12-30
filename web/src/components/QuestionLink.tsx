import { useState } from 'react'
import { ApiError, apiPost } from '../api'
import { announceChange, epicHref, taskHref } from '../format'
import type { Decision } from '../types'

// What a question is linked to, why, and Undo when nobody linked it by hand (loopboard#108). `here`: the task whose page this is,
// which needs no link to itself. Nothing from an older server.
export default function QuestionLink({ decision, here, className = 'dctx-src' }: { decision: Decision; here?: string | null; className?: string }) {
  const [undone, setUndone] = useState<Decision | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const d = undone ?? decision
  if (!d.link) return null
  const undo = async () => {
    setBusy(true)
    setError(null)
    try {
      setUndone(await apiPost<Decision>(`/api/decisions/${encodeURIComponent(d.reply_code)}/link/undo`))
      announceChange()
    } catch (e) {
      setError(e instanceof ApiError && e.status === 403 ? 'Undo needs a signed-in session.' : 'Could not undo.')
    } finally {
      setBusy(false)
    }
  }
  const at = d.task_key ?? d.epic_key
  const where = at ? (at === here ? 'Linked here' : <>Linked to <a href={d.task_key ? taskHref(at) : epicHref(at)}>{at}</a></>)
    : d.project_key ? `In project ${d.project_key}` : 'In no project'
  return (
    <p className={`${className} qlink`}>
      <span>{where}{`: ${d.link.why}`}</span>
      {d.link.undo && <button type="button" className="qlink-undo" disabled={busy} onClick={() => void undo()} aria-label={`Undo the link of ${d.reply_code}`}>Undo link</button>}
      {error && <span role="alert">{error}</span>}
    </p>
  )
}
