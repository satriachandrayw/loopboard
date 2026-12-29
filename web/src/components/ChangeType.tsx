import { useState } from 'react'
import { apiPatch, AuthError } from '../api'
import { CHANGE_TYPES, changeTypeTitle, classOf, formatLabel, isUnsure } from '../filingFormat'
import type { ChangeTyped, FormatContext } from '../filingFormat'

// A small tag with the change type; its class (Initiative or Operational) is the tone and the tooltip says
// where it came from. An AI value below the cut ends in `?`. Nothing shows while the type is unset.
export function ChangeTypeTag({ v }: { v: ChangeTyped }) {
  if (!v.change_type) return null
  const cls = v.change_class ?? classOf(v.change_type)
  const unsure = isUnsure(v)
  return (
    <span className={`ct ct-${cls}${unsure ? ' ct-unsure' : ''}`} title={changeTypeTitle(v)}>
      {`${v.change_type}${unsure ? '?' : ''}`}
    </span>
  )
}

// What the row misses of the filing template: one muted chip, the gaps as its tooltip. Never refuses.
export function FormatChip({ missing, v }: { missing: string[] | undefined; v?: FormatContext }) {
  const gaps = missing ?? []
  if (!gaps.length) return null
  return (
    <span className="fmt-chip" title={gaps.map((g) => formatLabel(g, v)).join('\n')}>
      {`${gaps.length} to file`}
    </span>
  )
}

// The missing parts as text lines (task and epic pages), then what only agents need to know (loopboard#107).
export function FormatGaps({ missing, notes, v }: { missing: string[] | undefined; notes?: string[]; v?: FormatContext }) {
  const gaps = missing ?? []
  return (
    <>
      {gaps.length ? <ul className="fmt-gaps">{gaps.map((g) => <li key={g}>{formatLabel(g, v)}</li>)}</ul>
        : <span className="fmt-ok">No part is missing</span>}
      {!!notes?.length && <p className="fmt-notes">{`For agents: ${notes.map((g) => formatLabel(g, v)).join(' · ')}`}</p>}
    </>
  )
}

// The editable change type of a task or epic (`PATCH`): a person's choice is stored as manual and never
// overwritten; "Auto" clears it and hands it back to the rules and the AI.
export function ChangeTypeSelect({ path, v, onChanged, onAuth }: {
  path: string
  v: ChangeTyped
  onChanged: () => void | Promise<void>
  onAuth?: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const save = async (value: string) => {
    setBusy(true)
    try {
      await apiPatch(path, { change_type: value || null })
      setError(null)
      await onChanged()
    } catch (e) {
      if (e instanceof AuthError && onAuth) onAuth()
      else setError('Could not save the type.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="ct-edit">
      <select aria-label="Change type" value={v.change_type ?? ''} disabled={busy}
        onChange={(e) => void save(e.target.value)}>
        <option value="">Auto</option>
        {CHANGE_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
      </select>
      <span className="ct-src">{changeTypeTitle(v)}</span>
      {error && <span className="error" role="alert">{error}</span>}
    </div>
  )
}
