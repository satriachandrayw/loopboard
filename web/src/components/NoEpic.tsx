import { useState } from 'react'
import { apiPatch, AuthError } from '../api'
import { noEpicText } from '../format'

// The Epic property of a task without one, with the button that says it fits none, or takes that back.
export default function NoEpic({ taskKey, noEpic, onChanged, onAuth }: {
  taskKey: string
  noEpic: boolean
  onChanged: () => void | Promise<void>
  onAuth?: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const save = async () => {
    setBusy(true)
    try {
      await apiPatch(`/api/tasks/${taskKey}`, { no_epic: !noEpic })
      setError(null)
      await onChanged()
    } catch (e) {
      if (e instanceof AuthError && onAuth) onAuth()
      else setError('Could not save.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <span className="btns">
      {noEpicText({ no_epic: noEpic })}
      <button type="button" className="btn g" disabled={busy} onClick={() => void save()}>
        {noEpic ? 'It needs an epic' : 'It fits no epic'}
      </button>
      {error && <span className="error" role="alert">{error}</span>}
    </span>
  )
}
