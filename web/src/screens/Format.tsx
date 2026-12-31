import { useState } from 'react'
import TokenPrompt from '../components/TokenPrompt'
import { FORMAT_EMPTY, FORMAT_KINDS } from '../filingFormat'
import { ageSince, epicHref, taskHref, who } from '../format'
import { useRoute } from '../project'
import { useApi } from '../useApi'
import type { FormatResponse, FormatRow } from '../types'

function path(project: string, notes: boolean): string {
  const q = [project && `project=${encodeURIComponent(project)}`, notes && 'notes=true'].filter(Boolean).join('&')
  return `/api/format${q ? `?${q}` : ''}`
}

function Title({ r }: { r: FormatRow }) {
  if (r.kind === 'pr') {
    const text = <><span className="key">{r.ref}</span>{` ${r.title}`}</>
    return r.url ? <a className="ti" href={r.url} target="_blank" rel="noreferrer">{text}</a> : <span className="ti">{text}</span>
  }
  return <a className="ti" href={r.kind === 'epic' ? epicHref(r.ref, r.title) : taskHref(r.ref, r.title)}><span className="key">{r.ref}</span>{` ${r.title}`}</a>
}

// Open tasks, epics and pull requests that miss part of the filing template, newest first per kind.
// Loopboard only flags them; nothing is refused. Fixing a gap is filling the field or linking the work.
export default function Format({ embedded = false }: { embedded?: boolean }) {
  const { project } = useRoute()
  const [notes, setNotes] = useState(false)
  const { data, needsAuth, error, load } = useApi<FormatResponse>(path(project, notes), 'Could not load.')
  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const rows = Array.isArray(data?.rows) ? data.rows : []
  const Wrap = embedded ? 'div' : 'main'
  return (
    <Wrap className="screen list format-list">
      <div className="top">
        {!embedded && <h1 className="t">Format</h1>}
        <p className="s">Open work missing part of the filing template: a task needs an epic, a goal, a summary, a done-when and a type; an epic a goal, a design or plan link and a type; a pull request a [KEY-n] or a closes link.</p>
      </div>
      <div className="filters">
        <div className="chips" role="group" aria-label="What to list">
          <button type="button" className={`chip${notes ? '' : ' on'}`} aria-pressed={!notes} onClick={() => setNotes(false)}>Missing parts</button>
          <button type="button" className={`chip${notes ? ' on' : ''}`} aria-pressed={notes} onClick={() => setNotes(true)}>Also style, owner and unsure type</button>
        </div>
      </div>
      <div className="body">
        {error && <p className="error" role="alert">{error}</p>}
        {data != null && rows.length === 0 && <p className="s none">{FORMAT_EMPTY}</p>}
        {FORMAT_KINDS.map(([kind, label]) => {
          const group = rows.filter((r) => r.kind === kind)
          if (!group.length) return null
          return (
            <section key={kind} className="ev-group" aria-label={label}>
              <h2>{`${label} · ${group.length}`}</h2>
              <ul className="rows">
                {group.map((r) => (
                  <li key={`${r.kind}:${r.ref}`} className="card erow">
                    <div className="h"><Title r={r} /></div>
                    <div className="meta">
                      {`${r.owner ? who(r.owner) : 'no owner'} · filed ${ageSince(r.created_at) ?? 'now'} ago`}
                      {r.project_key && <span className="proj">{r.project_key}</span>}
                    </div>
                    <div className="ev-missing">
                      {r.labels.map((l) => <span key={l} className="ev-gap">{l}</span>)}
                      {notes && (r.note_labels ?? []).map((l) => <span key={l} className="ev-gap ev-note">{l}</span>)}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          )
        })}
      </div>
    </Wrap>
  )
}
