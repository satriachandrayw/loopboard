import { useEffect, useId, useState } from 'react'
import { X } from 'lucide-react'
import { apiGet, apiPatch, apiPut, ApiError, AuthError } from '../api'
import { DOC_ROLE_NAME, DOC_ROLES } from '../docRoles'
import { type NoteConfig, obsidianHref } from '../noteLinks'
import type { DocLink, TaskEvidence } from '../types'
import { localPart } from './NewEpicForm'

const ROLE_NAME = DOC_ROLE_NAME
type Kind = 'note' | 'url'
type Link = Pick<DocLink, 'kind' | 'ref' | 'title' | 'role'>

// The missing doc rule this task most needs, as the form's starting role.
const NEEDS: Record<string, string> = { design: 'design', plan: 'plan', artifact: 'artifact', pr_or_artifact: 'artifact' }
const firstNeed = (missing: string[]) => missing.map((m) => NEEDS[m]).find(Boolean) ?? 'design'

// A note under `designs/` or `plans/` names its role, unless the role was picked by hand.
const ROLE_OF_FOLDER: Record<string, string> = { designs: 'design', plans: 'plan' }
const roleOfPath = (ref: string) => ROLE_OF_FOLDER[ref.trim().split('/')[0]]

// A writer as people read it: the local part of an email, a token's name as is.
const writerName = (w: string) => (w.includes('@') ? w.split('@')[0] : w)

function badRef(kind: Kind, ref: string): string | null {
  if (!ref) return 'Add the note path or URL.'
  if (kind === 'url') return /^https?:\/\/\S+$/i.test(ref) ? null : 'A URL starts with http:// or https://.'
  const ok = ref.endsWith('.md') && !ref.startsWith('/') && !ref.split(/[\\/]/).includes('..')
  return ok ? null : 'A note path is relative, ends in .md and has no .. part.'
}

// A blank title is taken from the link: the note's file name, or the URL without its scheme.
function titleOf(kind: Kind, ref: string): string {
  const t = kind === 'note' ? (ref.split('/').pop() ?? ref).replace(/\.md$/, '') : ref.replace(/^https?:\/\//i, '').replace(/\/$/, '')
  return (t || ref).slice(0, 200)
}

function failure(e: unknown, what: string, forbidden: string): string {
  if (e instanceof AuthError) return 'Not signed in: reload and sign in again.'
  if (e instanceof ApiError && e.status === 403) return forbidden
  if (e instanceof ApiError && e.status === 404) return 'This task is gone: reload the page.'
  if (e instanceof ApiError && e.status === 422) return 'The server refused it: check the path or URL.'
  return what
}

interface Props {
  taskKey: string
  owner: string
  evidence: TaskEvidence
  docs: DocLink[]
  // Where wiki notes open (null: note titles stay plain text).
  cfg?: NoteConfig | null
  onChanged: () => Promise<void> | void
}

// Fills evidence gaps from the task page: doc links through PUT /api/doc-links (which replaces only this
// writer's links, so the body is my links plus or minus one), and "This is mine" through PATCH owner.
export default function EvidenceForm({ taskKey, owner, evidence, docs, cfg = null, onChanged }: Props) {
  const id = useId()
  const [me, setMe] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [role, setRole] = useState(() => firstNeed(evidence.missing))
  const [kind, setKind] = useState<Kind>(() => (firstNeed(evidence.missing) === 'artifact' ? 'url' : 'note'))
  const [ref, setRef] = useState('')
  const [title, setTitle] = useState('')
  const [formError, setFormError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [undoOwner, setUndoOwner] = useState<string | null>(null)
  const [rolePicked, setRolePicked] = useState(false)

  useEffect(() => {
    let live = true
    apiGet<{ principal?: string }>('/api/health')
      .then((h) => { if (live && typeof h?.principal === 'string') setMe(h.principal) })
      .catch(() => {})
    return () => { live = false }
  }, [])

  const mine: Link[] = me === null ? [] : docs.filter((d) => d.added_by === me)
    .map(({ kind: k, ref: r, title: t, role: ro }) => ({ kind: k, ref: r, title: t, role: ro }))

  const put = async (links: Link[]) => {
    const res = await apiPut<{ links: Link[] }>('/api/doc-links', { subject: taskKey, links })
    return res.links ?? []
  }

  const save = async () => {
    const r = ref.trim()
    const bad = badRef(kind, r)
    if (bad) return setFormError(bad)
    if (me === null) return setFormError('Could not tell who you are: reload and try again.')
    setFormError(null)
    setNotice(null)
    const held = docs.find((d) => d.role === role && d.ref === r)
    if (held && held.added_by !== me) {
      return setNotice(`${writerName(held.added_by)} already linked this as ${role}: it stays theirs.`)
    }
    if (held) return setNotice('You already linked this.')
    const link: Link = { kind, ref: r, title: title.trim() || titleOf(kind, r), role }
    setBusy(true)
    try {
      const saved = await put([...mine, link])
      if (!saved.some((l) => l.role === role && l.ref === r)) setNotice('Another writer already holds this link: it stays theirs.')
      setOpen(false)
      setRef('')
      setTitle('')
      await onChanged()
    } catch (e) {
      setFormError(failure(e, 'Could not save the link.', 'This sign-in cannot edit doc links.'))
    } finally {
      setBusy(false)
    }
  }

  const remove = async (d: DocLink) => {
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await put(mine.filter((l) => !(l.role === d.role && l.ref === d.ref)))
      await onChanged()
    } catch (e) {
      setError(failure(e, 'Could not remove the link.', 'This sign-in cannot edit doc links.'))
    } finally {
      setBusy(false)
    }
  }

  const setOwner = async (next: string, undo: string | null) => {
    setBusy(true)
    setError(null)
    try {
      await apiPatch(`/api/tasks/${encodeURIComponent(taskKey)}`, { owner: next })
      setUndoOwner(undo)
      await onChanged()
    } catch (e) {
      setError(failure(e, 'Could not change the owner.', 'This sign-in cannot change the owner.'))
    } finally {
      setBusy(false)
    }
  }

  const human = owner.startsWith('human:')
  const canClaim = evidence.missing.includes('agent') && !human
  return (
    <div className="ev-edit">
      {docs.length > 0 && (
        <ul className="ev-docs" aria-label="Doc links">
          {docs.map((d) => {
            const own = me !== null && d.added_by === me
            const note = d.kind === 'note' ? obsidianHref(d.ref, cfg) : null
            return (
              <li key={`${d.role} ${d.ref}`} className="ev-doc">
                <span className="ev-doc-text">
                  <span className="ev-doc-head">
                    <span className="ev-role">{ROLE_NAME[d.role] ?? d.role}</span>
                    {d.kind === 'url'
                      ? <a href={d.ref} target="_blank" rel="noopener noreferrer">{d.title}</a>
                      : note
                        ? <a className="ev-doc-title" href={note} title={`Open ${d.ref} in Obsidian`}>{d.title}</a>
                        : <span className="ev-doc-title" title={d.ref}>{d.title}</span>}
                  </span>
                  {d.kind === 'note' && <span className="ev-doc-ref">{d.ref}</span>}
                  {!own && me !== null && (
                    <span className="ev-doc-by">{`added by ${writerName(d.added_by)}: only they can remove it`}</span>
                  )}
                </span>
                {own && (
                  <button type="button" className="ev-x" aria-label={`Remove ${d.title}`} disabled={busy}
                    onClick={() => void remove(d)}><X aria-hidden="true" /></button>
                )}
              </li>
            )
          })}
        </ul>
      )}
      {notice && <p className="ev-notice" role="status">{notice}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {open ? (
        <form className="ev-form" aria-label="Add link" noValidate onSubmit={(e) => { e.preventDefault(); void save() }}>
          <div className="field">
            <label htmlFor={`${id}-role`}>Role</label>
            <select id={`${id}-role`} value={role} onChange={(e) => { setRole(e.target.value); setRolePicked(true) }}>
              {DOC_ROLES.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-kind`}>Kind</label>
            <select id={`${id}-kind`} value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
              <option value="note">Wiki note path</option>
              <option value="url">URL</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-ref`}>{kind === 'url' ? 'URL' : 'Note path'}</label>
            <input id={`${id}-ref`} value={ref} maxLength={500} placeholder={kind === 'url' ? 'https://…' : 'plans/Checkout - Plan.md'}
              onChange={(e) => {
                setRef(e.target.value)
                const r = kind === 'note' && !rolePicked ? roleOfPath(e.target.value) : undefined
                if (r) setRole(r)
              }} autoFocus />
          </div>
          <div className="field">
            <label htmlFor={`${id}-title`}>Title <em>(optional)</em></label>
            <input id={`${id}-title`} value={title} maxLength={200} placeholder="Taken from the link"
              onChange={(e) => setTitle(e.target.value)} />
          </div>
          {formError && <p className="error" role="alert">{formError}</p>}
          <div className="btns">
            <button type="submit" className="btn" disabled={busy}>Save link</button>
            <button type="button" className="btn g" onClick={() => { setOpen(false); setFormError(null) }}>Cancel</button>
          </div>
        </form>
      ) : (
        <div className="ev-actions">
          <button type="button" className="btn g" disabled={busy} onClick={() => {
              const need = firstNeed(evidence.missing)
              setRole(need)
              setKind(need === 'artifact' ? 'url' : 'note')
              setRolePicked(false)
              setOpen(true)
              setNotice(null)
            }}>Add link</button>
          {canClaim && (
            <button type="button" className="btn g" disabled={busy}
              title="You do this work yourself: no agent needed"
              onClick={() => void setOwner(`human:${localPart(me)}`, owner)}>This is mine</button>
          )}
        </div>
      )}
      {human && undoOwner !== null && (
        <p className="ev-undo">
          {'Marked as yours. '}
          <button type="button" className="ev-link" disabled={busy} onClick={() => void setOwner(undoOwner, null)}>Undo</button>
        </p>
      )}
    </div>
  )
}
