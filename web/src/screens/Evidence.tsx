import { useState } from 'react'
import TokenPrompt from '../components/TokenPrompt'
import { EVIDENCE_EMPTY, EVIDENCE_STAGE_PHRASE, EVIDENCE_STAGES } from '../evidence'
import { ageSince, taskHref, who } from '../format'
import { useRoute } from '../project'
import { useApi } from '../useApi'
import type { EvidenceResponse } from '../types'

type Fixer = '' | 'agent' | 'human'
const FIXERS: [Fixer, string][] = [['', 'All'], ['agent', "Agents' tasks"], ['human', 'Your own tasks']]

function path(project: string, fixer: Fixer): string {
  const q = [project && `project=${encodeURIComponent(project)}`, fixer && `fixer=${fixer}`].filter(Boolean).join('&')
  return `/api/evidence${q ? `?${q}` : ''}`
}

// Open tasks missing the evidence their stage needs, grouped by stage (Backlog, Ready, In progress,
// Review), oldest first. Loopboard only lists them; fixing a gap is linking the evidence.
export default function Evidence({ embedded = false }: { embedded?: boolean }) {
  const { project } = useRoute()
  const [fixer, setFixer] = useState<Fixer>('')
  const { data, needsAuth, error, load } = useApi<EvidenceResponse>(path(project, fixer), 'Could not load.')
  if (needsAuth) return <TokenPrompt onSaved={() => void load()} />
  const rows = Array.isArray(data?.rows) ? data.rows : []
  const Wrap = embedded ? 'div' : 'main'
  return (
    <Wrap className="screen list evidence-list">
      <div className="top">
        {!embedded && <h1 className="t">Evidence</h1>}
        <p className="s">Open tasks missing what their stage needs: a tracker issue, a design or plan note, the agent, a pull request or artifact.</p>
      </div>
      <div className="filters">
        <div className="chips" role="group" aria-label="Who fixes it">
          {FIXERS.map(([v, label]) => (
            <button key={label} type="button" className={`chip${fixer === v ? ' on' : ''}`} aria-pressed={fixer === v}
              onClick={() => setFixer(v)}>{label}</button>
          ))}
        </div>
      </div>
      <div className="body">
        {error && <p className="error" role="alert">{error}</p>}
        {data != null && rows.length === 0 && <p className="s none">{EVIDENCE_EMPTY}</p>}
        {EVIDENCE_STAGES.map(([stage, label]) => {
          const group = rows.filter((r) => r.stage === stage)
          if (!group.length) return null
          return (
            <section key={stage} className="ev-group" aria-label={label}>
              <h2>{`${label} · ${group.length}`}</h2>
              <ul className="rows">
                {group.map((r) => (
                  <li key={r.key} className="card erow">
                    <div className="h">
                      <a className="ti" href={taskHref(r.key, r.summary)}><span className="key">{r.key}</span>{` ${r.summary}`}</a>
                    </div>
                    <div className="meta">
                      {`${who(r.owner)} · ${ageSince(r.since) ?? 'now'} ${EVIDENCE_STAGE_PHRASE[stage] ?? `in ${label.toLowerCase()}`}`}
                      <span className="proj">{r.project_key}</span>
                    </div>
                    <div className="ev-missing">
                      {r.labels.map((l) => <span key={l} className="ev-gap">{l}</span>)}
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
