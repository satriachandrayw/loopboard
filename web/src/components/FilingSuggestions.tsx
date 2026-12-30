import { useState } from 'react'
import { ageSince, taskHref } from '../format'
import type { Act } from '../filingSuggestions'
import Menu from './Menu'
import type { AutoFiling, EpicProposal, FilingTarget, ItemSuggestion, QuestionSuggestion, TaskSuggestion } from '../types'

// Auto-filing in Inbox › Unfiled (docs/design-auto-filing.md, docs/design-filing-reader.md): a suggestion per item, what
// tasks still miss, epics to decide on, and the recent auto-filings with Undo. Every action is one POST.

const AUTO_SHOWN = 5

const pct = (score: number) => `${Math.round(score * 100)}%`

interface ItemProps {
  rows: ItemSuggestion[] // this item's suggestions, best first
  busy: boolean
  act: Act
  onFiled: () => void
  onDismissed: (id: number) => void
}

// Why the reader thinks so, in its own sentence. The word rules' reasons stay behind the percentage.
function Why({ s }: { s: { by_reader?: boolean; reasons: string[] } }) {
  return s.by_reader && s.reasons.length > 0 ? <p className="meta sugg-why">{s.reasons.join(' · ')}</p> : null
}

// How alike the words are. The reader's own number says nothing its sentence does not.
const Score = ({ s }: { s: { score: number; reasons: string[]; by_reader?: boolean; by_hand?: boolean } }) => (
  s.score > 0 && !s.by_reader && !s.by_hand ? <span className="sugg-score" title={s.reasons.join('\n')}>{pct(s.score)}</span> : null
)

const ITEM_WORDS: Record<FilingTarget, { label: string; button: (key: string) => string }> = {
  task: { label: 'Looks like', button: (k) => `File to ${k}` },
  epic: { label: 'New work in epic', button: (k) => `Make a task in ${k}` },
  project: { label: 'Belongs to project', button: (k) => `Move to ${k}` },
  note: { label: 'Design note', button: () => 'Link the note' },
}

// The best match of one unfiled item: File to KEY · Not this · Other matches ▾.
export function ItemSuggestionLine({ rows, busy, act, onFiled, onDismissed }: ItemProps) {
  const [top, ...rest] = rows
  if (!top) return null
  const words = ITEM_WORDS[top.target_type ?? 'task']
  const accept = async (s: ItemSuggestion) => { if (await act(s.id, 'accept')) onFiled() }
  return (
    <div className="sugg" role="group" aria-label={top.target_type === 'epic' ? 'Suggested epic' : top.target_type === 'project' ? 'Suggested project' : 'Suggested task'}>
      <p className="sugg-line">
        <span className="sugg-label">{words.label}</span>{' '}
        {(top.target_type ?? 'task') === 'task' ? <a href={taskHref(top.target_key)}>{top.target_key}</a> : top.target_key}
        {` · ${top.target_title}`}
        {top.sure && !top.by_reader && <span className="pill sure">sure</span>}
        <Score s={top} />
      </p>
      <Why s={top} />
      <div className="btns">
        <button type="button" className="btn" disabled={busy} onClick={() => void accept(top)}>
          {words.button(top.target_key)}
        </button>
        <button type="button" className="btn g" disabled={busy}
          onClick={() => void act(top.id, 'dismiss').then((ok) => { if (ok) onDismissed(top.id) })}>
          Not this
        </button>
        {rest.length > 0 && (
          <Menu label="Other matches ▾" className="btn g" disabled={busy}
            items={rest.map((s) => ({ label: `${s.target_key} · ${s.target_title}`, onSelect: () => void accept(s) }))} />
        )}
      </div>
    </div>
  )
}

interface TaskProps {
  rows: TaskSuggestion[]
  busy: boolean
  act: Act
  fitsNone: (taskKey: string) => Promise<boolean>
  onGone: (ids: number[]) => void
}

const GROUPS: { type: FilingTarget; title: string; label: string; button: (key: string) => string }[] = [
  { type: 'epic', title: 'Tasks without an epic', label: 'Epic', button: (k) => `File to ${k}` },
  { type: 'task', title: 'Maybe the same work', label: 'Same as', button: (k) => `Merge into ${k}` },
  { type: 'project', title: 'Maybe another project', label: 'Project', button: (k) => `Move to ${k}` },
  { type: 'note', title: 'Design notes to link', label: 'Design note', button: () => 'Link the note' },
]

// What open tasks still miss, one group per kind. The best two choices are one tap each.
export function TaskSuggestions({ rows, busy, act, fitsNone, onGone }: TaskProps) {
  return GROUPS.map((g) => {
    const byTask = new Map<string, TaskSuggestion[]>()
    for (const r of rows) if ((r.target_type ?? 'epic') === g.type) byTask.set(r.task_key, [...(byTask.get(r.task_key) ?? []), r])
    if (byTask.size === 0) return null
    return (
      <section key={g.type} className="sugg-group" aria-label={g.title}>
        <h2>{`${g.title} · ${byTask.size}`}</h2>
        <ul className="rows">
          {[...byTask.entries()].map(([key, list]) => {
            const none = g.type === 'epic' && !!list[0].by_reader && list[0].score === 0 // it found no epic that fits
            const choices = list.slice(0, list[0].by_reader && !none ? 2 : 1)
            return (
              <li key={key} className="card urow">
                <div className="h">
                  <a className="key" href={taskHref(key)}>{key}</a>
                  <span className="ti">{list[0].task_summary}</span>
                </div>
                {choices.map((s, n) => (
                  <p key={s.id} className="sugg-line">
                    <span className="sugg-label">{none ? 'Nearest epic' : n === 0 ? g.label : 'Or'}</span>{' '}
                    {g.type === 'note' ? s.target_title : g.type === 'task'
                      ? <><a href={taskHref(s.target_key)}>{s.target_key}</a>{` · ${s.target_title}`}</> : `${s.target_key} · ${s.target_title}`}
                    {s.sure && !s.by_reader && <span className="pill sure">sure</span>}
                    {n === 0 && <Score s={s} />}
                  </p>
                ))}
                <Why s={list[0]} />
                {g.type === 'task' && <p className="meta sugg-why">{`Merging closes ${key} and moves its work to ${choices.length > 1 ? 'the one you choose' : list[0].target_key}.`}</p>}
                <div className="btns">
                  {none && (
                    <button type="button" className="btn" disabled={busy}
                      onClick={() => void fitsNone(key).then((ok) => { if (ok) onGone(list.map((x) => x.id)) })}>
                      Fits no epic
                    </button>
                  )}
                  {choices.map((s, n) => (
                    <button key={s.id} type="button" className={n === 0 && !none ? 'btn' : 'btn g'} disabled={busy}
                      onClick={() => void act(s.id, 'accept').then((ok) => { if (ok) onGone(list.map((x) => x.id)) })}>
                      {g.button(s.target_key)}
                    </button>
                  ))}
                  <button type="button" className="btn g" disabled={busy}
                    onClick={() => void dismissAll(choices, act).then((ids) => onGone(ids))}>
                    {choices.length > 1 ? 'Neither' : 'Not this'}
                  </button>
                </div>
              </li>
            )
          })}
        </ul>
      </section>
    )
  })
}

const NEAREST: FilingTarget[] = ['task', 'epic', 'project']

// Questions the reader was not sure about: the best two choices, a task before an epic before a project.
export function QuestionSuggestions({ rows, busy, act, onGone }: { rows: QuestionSuggestion[]; busy: boolean; act: Act; onGone: (ids: number[]) => void }) {
  const [all, setAll] = useState(false)
  const byCode = new Map<string, QuestionSuggestion[]>()
  for (const r of rows) byCode.set(r.reply_code, [...(byCode.get(r.reply_code) ?? []), r])
  if (byCode.size === 0) return null
  const list = [...byCode.entries()].slice(0, all ? undefined : AUTO_SHOWN)
  return (
    <section className="sugg-group sugg-ask" aria-label="What is this question about?">
      <h2>{`What is this question about? · ${byCode.size}`}</h2>
      <ul className="rows">
        {list.map(([code, mine]) => {
          const choices = [...mine].sort((a, b) => NEAREST.indexOf(a.target_type) - NEAREST.indexOf(b.target_type) || a.rank - b.rank).slice(0, 2)
          return (
            <li key={code} className="card urow">
              <div className="h">
                <span className="key">{code}</span>
                <span className="ti">{mine[0].question}</span>
              </div>
              {choices.map((s) => (
                <p key={s.id} className="sugg-line">
                  <span className="sugg-label">{ {task: 'Task', epic: 'Epic', project: 'Project', note: 'Note' }[s.target_type]}</span>{' '}
                  {s.target_type === 'task' ? <><a href={taskHref(s.target_key)}>{s.target_key}</a>{` · ${s.target_title}`}</> : `${s.target_key} · ${s.target_title}`}
                </p>
              ))}
              <Why s={choices[0]} />
              <div className="btns">
                {choices.map((s, n) => (
                  <button key={s.id} type="button" className={n === 0 ? 'btn' : 'btn g'} disabled={busy}
                    onClick={() => void act(s.id, 'accept').then((ok) => { if (ok) onGone(mine.map((x) => x.id)) })}>
                    {`Link to ${s.target_key}`}
                  </button>
                ))}
                <button type="button" className="btn g" disabled={busy} onClick={() => void dismissAll(mine, act).then(onGone)}>
                  {choices.length > 1 ? 'Neither' : 'Not this'}
                </button>
              </div>
            </li>
          )
        })}
      </ul>
      {byCode.size > list.length && (
        <button type="button" className="more" onClick={() => setAll(true)}>{`Show ${byCode.size - list.length} more`}</button>
      )}
    </section>
  )
}

async function dismissAll(rows: { id: number }[], act: Act): Promise<number[]> {
  const gone: number[] = []
  for (const r of rows) if (await act(r.id, 'dismiss')) gone.push(r.id)
  return gone
}

interface ProposalProps {
  rows: EpicProposal[]
  busy: boolean
  act: Act
  onGone: (id: number, made: boolean) => void
}

// Epics for work that fits none. Nothing is made before the owner says so.
export function EpicProposals({ rows, busy, act, onGone }: ProposalProps) {
  if (rows.length === 0) return null
  const answer = (p: EpicProposal, action: 'accept' | 'dismiss') =>
    void act(p.id, action, 'proposals').then((ok) => { if (ok) onGone(p.id, action === 'accept') })
  return (
    <section className="sugg-group" aria-label="New epics to decide">
      <h2>{`New epics to decide · ${rows.length}`}</h2>
      <ul className="rows">
        {rows.map((p) => (
          <li key={p.id} className="card urow">
            <div className="h">
              <span className="key">{p.project_key}</span>
              <span className="ti">{p.title}</span>
            </div>
            <p className="sugg-goal">{p.goal}</p>
            {p.new_project && <p className="meta">{`Also makes the project ${p.project_name} (${p.project_key}).`}</p>}
            {p.why && <p className="meta sugg-why">{p.why}</p>}
            <ul className="sugg-members">
              {p.members.map((m) => (
                <li key={m.key}><a href={taskHref(m.key)}>{m.key}</a>{` · ${m.summary}`}</li>
              ))}
            </ul>
            <div className="btns">
              <button type="button" className="btn" disabled={busy} onClick={() => answer(p, 'accept')}>
                {`Make the epic with ${p.members.length} tasks`}
              </button>
              <button type="button" className="btn g" disabled={busy} onClick={() => answer(p, 'dismiss')}>No epic</button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

interface AutoProps {
  rows: AutoFiling[]
  busy: boolean
  act: Act
  onGone: (id: number) => void
  title?: string
}

// What was done, per kind of target.
function Filed({ a }: { a: AutoFiling }) {
  const to = a.target_type ?? (a.subject_type === 'item' ? 'task' : 'epic')
  const label = a.subject_type === 'decision' ? (to === 'project' ? 'Put in project' : 'Linked to') : to === 'note' ? 'Linked the design note' : to === 'project' ? 'Put in project' : a.subject_type === 'task' && to === 'task' ? 'Merged into'
    : a.subject_type === 'item' && to === 'epic' ? 'New task in epic' : 'Filed to'
  return (
    <p className="sugg-line">
      <span className="sugg-label">{label}</span>{' '}
      {to === 'task' ? <a href={taskHref(a.target_key)}>{`${a.target_key} · ${a.target_title}`}</a>
        : to === 'note' ? a.target_title : `${a.target_key} · ${a.target_title}`}
      <Score s={a} />
    </p>
  )
}

// The auto-filings of the last 14 days, newest first, each with Undo.
// `title`: what a person merged or moved has its own list, with the same Undo.
export function AutoFilings({ rows, busy, act, onGone, title = 'Filed automatically' }: AutoProps) {
  const [all, setAll] = useState(false)
  if (rows.length === 0) return null
  // One card per task: what was done to it stands together, each with its own Undo.
  const cards = new Map<string, AutoFiling[]>()
  for (const a of rows) {
    const k = a.subject_type === 'task' && a.task_key ? a.task_key : `filing ${a.id}`
    cards.set(k, [...(cards.get(k) ?? []), a])
  }
  const shown = [...cards.values()].slice(0, all ? undefined : AUTO_SHOWN)
  const left = rows.length - shown.flat().length
  return (
    <section className="sugg-group" aria-label={title}>
      <h2>{`${title} · ${rows.length}`}</h2>
      <ul className="rows">
        {shown.map((list) => [list[0], list] as const).map(([a, list]) => (
          <li key={a.id} className="card urow auto">
            <div className="h">
              {a.task_key && <a className="key" href={taskHref(a.task_key)}>{a.task_key}</a>}
              {a.reply_code && <span className="key">{a.reply_code}</span>}
              <span className="ti">{a.title}</span>
              {a.url && <a className="ext" href={a.url} target="_blank" rel="noreferrer">open ↗</a>}
            </div>
            {list.map((x) => (
              <div key={x.id} className="sugg-done">
                <div>
                  <Filed a={x} />
                  {x.reasons.length > 0 && <p className="meta">{`${x.reasons[0]} · ${ageSince(x.filed_at) ?? ''}`}</p>}
                </div>
                <button type="button" className="btn g" disabled={busy}
                  onClick={() => void act(x.id, 'undo').then((ok) => { if (ok) onGone(x.id) })}>
                  Undo
                </button>
              </div>
            ))}
          </li>
        ))}
      </ul>
      {left > 0 && (
        <button type="button" className="more" onClick={() => setAll(true)}>{`Show ${left} more`}</button>
      )}
    </section>
  )
}
