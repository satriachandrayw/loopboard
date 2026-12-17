import { useState } from 'react'
import { ageSince, taskHref } from '../format'
import type { Act } from '../filingSuggestions'
import Menu from './Menu'
import type { AutoFiling, ItemSuggestion, TaskSuggestion } from '../types'

// Auto-filing in Inbox › Unfiled (docs/design-auto-filing.md): a suggestion per item, tasks without an
// epic, and the recent auto-filings with Undo. Every action is one POST to /api/filing-suggestions/{id}/….

const AUTO_SHOWN = 5

const pct = (score: number) => `${Math.round(score * 100)}%`

interface ItemProps {
  rows: ItemSuggestion[] // this item's suggestions, best first
  busy: boolean
  act: Act
  onFiled: () => void
  onDismissed: (id: number) => void
}

// The best match of one unfiled item: File to KEY · Not this · Other matches ▾.
export function ItemSuggestionLine({ rows, busy, act, onFiled, onDismissed }: ItemProps) {
  const [top, ...rest] = rows
  if (!top) return null
  const accept = async (s: ItemSuggestion) => { if (await act(s.id, 'accept')) onFiled() }
  return (
    <div className="sugg" role="group" aria-label="Suggested task">
      <p className="sugg-line">
        <span className="sugg-label">Looks like</span>{' '}
        <a href={taskHref(top.target_key)}>{top.target_key}</a>
        {` · ${top.target_title}`}
        {top.sure && <span className="pill sure">sure</span>}
        <span className="sugg-score" title={top.reasons.join('\n')}>{pct(top.score)}</span>
      </p>
      <div className="btns">
        <button type="button" className="btn" disabled={busy} onClick={() => void accept(top)}>
          {`File to ${top.target_key}`}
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
  onGone: (ids: number[]) => void
}

// Open tasks without an epic that have a suggested epic.
export function TasksWithoutEpic({ rows, busy, act, onGone }: TaskProps) {
  const byTask = new Map<string, TaskSuggestion[]>()
  for (const r of rows) byTask.set(r.task_key, [...(byTask.get(r.task_key) ?? []), r])
  if (byTask.size === 0) return null
  return (
    <section className="sugg-group" aria-label="Tasks without an epic">
      <h2>{`Tasks without an epic · ${byTask.size}`}</h2>
      <ul className="rows">
        {[...byTask.entries()].map(([key, list]) => {
          const top = list[0]
          return (
            <li key={key} className="card urow">
              <div className="h">
                <a className="key" href={taskHref(key)}>{key}</a>
                <span className="ti">{top.task_summary}</span>
              </div>
              <p className="sugg-line">
                <span className="sugg-label">Epic</span>{` ${top.target_key} · ${top.target_title}`}
                {top.sure && <span className="pill sure">sure</span>}
                <span className="sugg-score" title={top.reasons.join('\n')}>{pct(top.score)}</span>
              </p>
              <div className="btns">
                <button type="button" className="btn" disabled={busy}
                  onClick={() => void act(top.id, 'accept').then((ok) => { if (ok) onGone(list.map((s) => s.id)) })}>
                  {`File to ${top.target_key}`}
                </button>
                <button type="button" className="btn g" disabled={busy}
                  onClick={() => void act(top.id, 'dismiss').then((ok) => { if (ok) onGone([top.id]) })}>
                  Not this
                </button>
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

interface AutoProps {
  rows: AutoFiling[]
  busy: boolean
  act: Act
  onGone: (id: number) => void
}

// The auto-filings of the last 14 days, newest first, each with Undo.
export function AutoFilings({ rows, busy, act, onGone }: AutoProps) {
  const [all, setAll] = useState(false)
  if (rows.length === 0) return null
  const shown = all ? rows : rows.slice(0, AUTO_SHOWN)
  return (
    <section className="sugg-group" aria-label="Filed automatically">
      <h2>{`Filed automatically · ${rows.length}`}</h2>
      <ul className="rows">
        {shown.map((a) => (
          <li key={a.id} className="card urow auto">
            <div className="h">
              {a.task_key && <a className="key" href={taskHref(a.task_key)}>{a.task_key}</a>}
              <span className="ti">{a.title}</span>
              {a.url && <a className="ext" href={a.url} target="_blank" rel="noreferrer">open ↗</a>}
            </div>
            <p className="sugg-line">
              <span className="sugg-label">Filed to</span>{' '}
              {a.subject_type === 'item'
                ? <a href={taskHref(a.target_key)}>{`${a.target_key} · ${a.target_title}`}</a>
                : `${a.target_key} · ${a.target_title}`}
              <span className="sugg-score" title={a.reasons.join('\n')}>{pct(a.score)}</span>
            </p>
            {a.reasons.length > 0 && <p className="meta">{`${a.reasons[0]} · ${ageSince(a.filed_at) ?? ''}`}</p>}
            <div className="btns">
              <button type="button" className="btn g" disabled={busy}
                onClick={() => void act(a.id, 'undo').then((ok) => { if (ok) onGone(a.id) })}>
                Undo
              </button>
            </div>
          </li>
        ))}
      </ul>
      {rows.length > shown.length && (
        <button type="button" className="more" onClick={() => setAll(true)}>{`Show ${rows.length - shown.length} more`}</button>
      )}
    </section>
  )
}
