import type { MouseEvent, ReactNode } from 'react'
import { CONFIRM_WORDS, EPIC_MOVES, epicOnYou, epicYouSign, orderGroups, taskOnYou, useListFold, YOU_FLAGS } from '../boardList'
import type { PhoneView } from '../boardList'
import { ageSince, epicHref, FLAG_TEXT, onYou, RED_FLAGS, REVIEW_LIMIT, taskHref, waitKind } from '../format'
import { sentToAgent } from '../pendingSend'
import { rowSign } from '../rowSign'
import type { Card, ColumnData, TaskLane, TaskView } from '../types'
import { Waiting as EpicWaiting } from './Card'
import Menu from './Menu'
import { QuietMark } from './QuietSources'
import RowSign from './RowSign'
import { Waiting as TaskWaiting } from './TaskCard'

// The phone's boards as one list (GitHub issue #52): a plain section header per column with its count and how many
// rows wait on him, then two-line rows edge to edge. A row carries what the board card carries: key, title, its
// sign and what it waits on.

const shortKey = (key: string) => key.slice(key.lastIndexOf('-') + 1)

// After an On you sign the waiting line drops the "you" it would repeat and keeps only how long (the mockup's rule).
function YouAge({ since, stalled, nowSeconds }: { since: number | null | undefined; stalled: boolean; nowSeconds: number }) {
  const age = ageSince(since, nowSeconds)
  if (!age) return null
  return <span className="wait-human text-you">{stalled ? <span className="stl">{age}</span> : age}</span>
}

// The task card's waiting line reads "you · age" exactly here (TaskCard's Waiting): a decision ask, or a human waiter
// with a question of its own, on open work that is neither parked nor on a scheduled wait.
// A Merge, Close or Send back already with its agent (loopboard#57) is not his, as on the card.
const taskSaysYou = (t: TaskView & { parked?: boolean }) =>
  t.status !== 'done' && !sentToAgent(t) && (!!t.decision_ask || (!t.parked && !t.wait && waitKind(t.waiting_on) === 'human' && onYou(t)))

function open(href: string) {
  return (e: MouseEvent) => {
    if ((e.target as HTMLElement).closest('a, button, [role="menu"]')) return
    window.location.hash = href
  }
}

// The phone's Board | List switch (round 3), in the board's title bar; wide screens have no switch.
export function ViewSwitch({ view, onChange }: { view: PhoneView; onChange: (v: PhoneView) => void }) {
  const options: [PhoneView, string][] = [['board', 'Board'], ['list', 'List']]
  return (
    <div role="radiogroup" aria-label="Show as" className="view-switch">
      {options.map(([v, label]) => (
        <button key={v} type="button" role="radio" aria-checked={view === v} className={view === v ? 'on' : undefined}
          onClick={() => onChange(v)}>
          {label}
        </button>
      ))}
    </div>
  )
}

function Group({ column, label, count, you, folded, onToggle, children }: {
  column: string; label: string; count: ReactNode; you: number; folded: boolean; onToggle: () => void; children: ReactNode
}) {
  return (
    <section className="blist-g" data-column={column}>
      <h2 className="blist-h">
        <button type="button" aria-expanded={!folded} onClick={onToggle}>
          <span className="blist-caret" aria-hidden="true">{folded ? '▸' : '▾'}</span>
          <span>{label}</span>
          <span className="count">{count}</span>
        </button>
        {you > 0 && <span className="blist-you">{`${you} waiting on you`}</span>}
      </h2>
      {!folded && children}
    </section>
  )
}

function EpicRow({ card, nowSeconds, onMove }: { card: Card; nowSeconds: number; onMove: (column: string) => void }) {
  const moves = EPIC_MOVES[card.column] ?? []
  // The chips that say it is his become the one amber sign; what is left is not his (blocked, merged not live, an
  // agent's review).
  const you = epicYouSign(card)
  const pills = [
    ...card.flags.filter((f) => !YOU_FLAGS.has(f))
      .map((f) => ({ id: f, text: FLAG_TEXT[f] ?? f.replaceAll('_', ' '), red: RED_FLAGS.has(f) })),
    ...(card.review_owner === 'agent' ? [{ id: 'review_owner', text: 'review · agent', red: false }] : []),
  ]
  const { done, total } = card.progress
  return (
    <article className="blist-r" onClick={open(epicHref(card.key))}>
      <div className="blist-main">
        <p className="blist-t"><a href={epicHref(card.key, card.title)}>{card.title}</a></p>
        <div className="blist-m">
          <span className="key" title={card.key}>{shortKey(card.key)}</span>
          {total > 0 && <span className="blist-pg">{`${done}/${total}`}</span>}
          {you && <span className="flag flag-you">{you}</span>}
          {card.stalled && card.column !== 'backlog' && <span className="flag flag-red">Stalled</span>}
          {pills.map((p) => <span key={p.id} className={`flag flag-${p.id}${p.red ? ' flag-red' : ''}`}>{p.text}</span>)}
          {you && waitKind(card.waiting_on) === 'human'
            ? <YouAge since={card.waiting_since} stalled={card.stalled} nowSeconds={nowSeconds} />
            : <EpicWaiting card={card} nowSeconds={nowSeconds} />}
        </div>
      </div>
      {moves.length > 0 && (
        <Menu label="Move" className="move" items={moves.map((m) => ({ label: m.label, onSelect: () => onMove(m.column) }))} />
      )}
    </article>
  )
}

function TaskRow({ task, nowSeconds }: { task: TaskView & { parked?: boolean }; nowSeconds: number }) {
  const sign = rowSign(task, nowSeconds)
  return (
    <article className="blist-r" onClick={open(taskHref(task.key))}>
      <div className="blist-main">
        <p className="blist-t"><a href={taskHref(task.key, task.summary)}>{task.summary}</a></p>
        <div className="blist-m">
          <span className="key" title={task.key}>{shortKey(task.key)}</span>
          {/* a scheduled wait's sign says until when and for what, and a stalled one when its check was: no line beside it */}
          {sign && <RowSign sign={sign.kind === 'confirm' ? { ...sign, text: CONFIRM_WORDS } : sign} />}
          {sign?.kind === 'waiting' || (sign?.kind === 'stalled' && task.wait?.state === 'overdue') ? null
            : (sign?.kind === 'you' || sign?.kind === 'confirm') && taskSaysYou(task)
            ? <YouAge since={task.decision_ask ? task.decision_ask.asked_at : task.waiting_since} stalled={!task.decision_ask && task.stalled && !task.parked} nowSeconds={nowSeconds} />
            : <TaskWaiting task={task} nowSeconds={nowSeconds} />}
        </div>
        <QuietMark task={task} />
      </div>
    </article>
  )
}

export function EpicsList({ columns, nowSeconds, onMove }: {
  columns: ColumnData[]; nowSeconds: number; onMove: (key: string, column: string) => void
}) {
  const [folded, toggle] = useListFold('epics')
  const groups = orderGroups(columns.filter((c) => c.count > 0 || c.cards.length > 0)
    .map((c) => ({ ...c, you: c.cards.filter(epicOnYou).length })))
  return (
    <div className="blist">
      {groups.map((c) => (
        <Group key={c.column} column={c.column} label={c.label} you={c.you} folded={folded.includes(c.column)}
          onToggle={() => toggle(c.column)}
          count={c.column === 'review' ? <span className={c.warn ? 'warn' : undefined}>{`${c.count} / ${REVIEW_LIMIT} limit`}</span> : c.count}>
          {c.cards.map((card) => (
            <EpicRow key={card.key} card={card} nowSeconds={nowSeconds} onMove={(col) => onMove(card.key, col)} />
          ))}
        </Group>
      ))}
    </div>
  )
}

export function TasksList({ columns, lanes, cell, nowSeconds }: {
  columns: [string, string][]; lanes: TaskLane[]; cell: (lane: TaskLane, column: string) => TaskView[]; nowSeconds: number
}) {
  const [folded, toggle] = useListFold('tasks')
  const named = lanes.length > 1
  const groups = orderGroups(columns.map(([column, label]) => {
    const parts = lanes.map((lane) => ({ lane, tasks: cell(lane, column) })).filter((p) => p.tasks.length > 0)
    const all = parts.flatMap((p) => p.tasks)
    return { column, label, parts, count: all.length, you: all.filter((t) => taskOnYou(t, nowSeconds)).length }
  }).filter((g) => g.count > 0))
  return (
    <div className="blist">
      {groups.map((g) => (
        <Group key={g.column} column={g.column} label={g.label} count={g.count} you={g.you}
          folded={folded.includes(g.column)} onToggle={() => toggle(g.column)}>
          {g.parts.map(({ lane, tasks }) => (
            <div key={lane.epic?.key ?? 'none'}>
              {named && <h3 className="blist-lane">{lane.epic ? `${lane.epic.key} · ${lane.epic.title}` : 'No epic'}</h3>}
              {tasks.map((t) => <TaskRow key={t.key} task={t} nowSeconds={nowSeconds} />)}
            </div>
          ))}
        </Group>
      ))}
    </div>
  )
}
