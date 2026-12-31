import { useState } from 'react'
import Breadcrumb from '../components/Breadcrumb'
import TokenPrompt from '../components/TokenPrompt'
import { epicHref, formatAge, nowSeconds, taskHref, who } from '../format'
import { useProjects, useRoute, withProject } from '../project'
import { useApi } from '../useApi'
import type { StalledRow, WaitingGroup } from '../types'
import { wakeWhen } from '../waitLabel'

const GROUPS: [WaitingGroup, string][] = [
  ['agent', 'Waiting on agent'],
  ['human', 'Waiting on you'],
  ['source', 'Waiting on source'],
  ['nobody', 'Waiting on nobody'],
]
// Pill colour per group: teal agent, orange you, red source.
const PILL: Record<WaitingGroup, string> = { agent: 'agent', human: 'you', source: 'red', nobody: 'red' }

function Row({ r }: { r: StalledRow }) {
  const g = r.waiting_group
  const name = who(r.waiting_on) ?? (g === 'human' ? 'you' : g)
  return (
    <li className="card">
      <div className="h">
        <span className="ti">
          {r.kind === 'epic' ? (
            <a href={epicHref(r.ref, r.title)}>{r.title}</a>
          ) : r.kind === 'task' ? (
            <a href={taskHref(r.ref, r.title)}>{r.title}</a>
          ) : r.url ? (
            <a href={r.url} target="_blank" rel="noreferrer">{r.title}</a>
          ) : (
            r.title
          )}
        </span>
        <span className={r.untouched ? 'wait-quiet' : `pill ${PILL[g]}`}>
          {`${r.untouched ? 'quiet' : name} · ${formatAge(r.stalled_for_hours * 3600)}`}
        </span>
      </div>
      <div className="meta">
        <span className="src">{r.kind === 'item' ? (r.source ?? r.ref.split(':')[0]) : r.kind}</span>
        {` ${r.kind === 'item' ? (r.external_id ?? r.ref) : r.ref}${r.kind === 'task' && r.epic_key ? ` · ${r.epic_key}` : ''}`}
      </div>
      {r.no_question && <span className="flag nq">waiting on you, no question</span>}
      {r.check_due_at != null && (
        <span className="flag check-due">{`check was due ${wakeWhen(r.check_due_at, nowSeconds())}`}</span>
      )}
    </li>
  )
}

const Rows = ({ rows }: { rows: StalledRow[] }) => (
  <ul className="rows">{rows.map((r) => <Row key={`${r.kind}:${r.id}`} r={r} />)}</ul>
)

export default function Stalled() {
  const { project } = useRoute()
  const projects = useProjects()
  const [open, setOpen] = useState(false)
  const { data, needsAuth, error, load } = useApi<StalledRow[]>(withProject('/api/stalled', project), 'Could not load.')
  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const all = Array.isArray(data) ? data : []
  // Issues nobody has started fold under one count (loopboard#64), so they never bury work that stopped.
  const rows = all.filter((r) => !r.untouched)
  const untouched = all.filter((r) => r.untouched)
  return (
    <main className="screen list">
      <div className="top">
        <h1 className="t">Stalled</h1>
        <p className="s">{`No activity past the stall threshold${rows.some((r) => r.no_question) ? ', or waiting on you with no question' : ''} · ${rows.length} ${rows.length === 1 ? 'item' : 'items'}`}</p>
      </div>
      <Breadcrumb screen="stalled" project={project} projects={projects} />
      <div className="body">
        {error && <p className="error" role="alert">{error}</p>}
        {data != null && rows.length === 0 && <p className="s none">Nothing is stalled.</p>}
        {GROUPS.map(([g, label]) => {
          const rs = rows.filter((r) => r.waiting_group === g)
          return rs.length === 0 ? null : (
            <section key={g}>
              <h2 className="sec">{label}</h2>
              <Rows rows={rs} />
            </section>
          )
        })}
        {untouched.length > 0 && (
          <section>
            <h2 className="sec">Issues nobody has started</h2>
            <button type="button" className="chip mb-[8px]" aria-expanded={open} onClick={() => setOpen(!open)}>
              {`${open ? 'Hide' : 'Show'} ${untouched.length} quiet ${untouched.length === 1 ? 'issue' : 'issues'}`}
            </button>
            {open && <Rows rows={untouched} />}
          </section>
        )}
      </div>
    </main>
  )
}
