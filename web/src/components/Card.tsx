import type { CSSProperties, MouseEvent } from 'react'
import { DECISION_OPEN_MANY, DECISION_OPEN_ONE } from '../decisionCopy'
import { ageSince, epicHref, FLAG_TEXT, initials, parkedText, RED_FLAGS, waitKind, who } from '../format'
import { projectBadgeColor } from '../labelColor'
import type { Card as CardT } from '../types'
import CardGoal from './CardGoal'
import { ChangeTypeTag, FormatChip } from './ChangeType'
import Menu from './Menu'
import NeedsInput from './NeedsInput'
import { EPIC_MOVES as MOVES } from '../boardList'

const RED_BADGE = '#ef4444'
const EDGE_FALLBACK = '#64748b'

interface Props {
  card: CardT
  nowSeconds: number
  onMove: (column: string) => void
}

export function Waiting({ card, nowSeconds }: { card: CardT; nowSeconds: number }) {
  const age = ageSince(card.waiting_since, nowSeconds)
  if (card.column === 'backlog') return <span className="wait-parked">{card.waiting_since == null ? 'parked' : parkedText(card.waiting_since, nowSeconds)}</span>
  if (card.column === 'done') return age ? <span className="wait-done">{`done ${age}`}</span> : null
  const kind = waitKind(card.waiting_on)
  // Its next task is one nobody has taken (loopboard#64), whatever waiter was set by hand.
  if (!card.waiting_on && card.waiting_on_set) return <span className="wait-quiet">nobody yet</span>
  if (!kind) return null
  return (
    <span className={`wait-${kind}${kind === 'human' ? ' text-you' : ''}`}>
      {`${who(card.waiting_on)}${age ? ' · ' : ''}`}
      {age && (card.stalled ? <span className="stl">{age}</span> : age)}
    </span>
  )
}

export default function Card({ card, nowSeconds, onMove }: Props) {
  const moves = MOVES[card.column] ?? []
  const { done, total } = card.progress
  const open = (e: MouseEvent) => {
    // The title link, the Move menu and its items handle their own clicks.
    if ((e.target as HTMLElement).closest('a, button, [role="menu"]')) return
    window.location.hash = epicHref(card.key)
  }
  const pills = [
    ...card.flags.map((f) => ({ id: f, text: FLAG_TEXT[f] ?? f.replaceAll('_', ' '), red: RED_FLAGS.has(f) })),
    ...(card.review_owner ? [{ id: 'review_owner', text: `review · ${card.review_owner === 'human' ? 'you' : 'agent'}`, red: false }] : []),
  ]
  // Same look as the task card: the project colour is the edge, the goal is up to 3 lines, the owner
  // sits in the foot. Only a human wait gets the amber "On you" tag. Backlog is never stalled.
  const onYou = card.column !== 'backlog' && card.column !== 'done' && waitKind(card.waiting_on) === 'human'
  const stalled = card.stalled && card.column !== 'backlog'
  const badge = projectBadgeColor(card.project_key)
  // Red means stalled, so a project whose badge hash is red gets a slate edge instead.
  const edge = badge === RED_BADGE ? EDGE_FALLBACK : badge
  const owner = card.owner?.trim() ?? ''
  return (
    <article
      className={`card task-card epic-card${stalled ? ' stalled' : ''}${card.column === 'done' ? ' done' : ''}`}
      style={{ '--pb': edge } as CSSProperties}
      draggable={card.column === 'backlog'}
      onClick={open}
      onDragStart={(e) => {
        e.dataTransfer?.setData('text/plain', card.key)
        e.dataTransfer?.setData('application/x-loopboard-column', card.column)
      }}
    >
      <div className="top">
        <span className="key">{card.key}</span>
        {card.stage && card.column !== 'done' && <span className="lbl">{card.stage}</span>}
        <ChangeTypeTag v={card} />
        <span className="pbadge" style={{ background: badge }} aria-hidden="true">{card.project_key.slice(0, 1)}</span>
      </div>
      <h3 className="ti"><a href={epicHref(card.key, card.title)}>{card.title}</a></h3>
      {card.goal?.trim() && <CardGoal goal={card.goal} />}
      {(card.format_missing ?? []).length > 0 && <div className="meta"><FormatChip missing={card.format_missing} v={card} /></div>}
      {total > 0 && (
        <div className="pb" aria-hidden="true"><i style={{ width: `${Math.round((100 * done) / total)}%` }} /></div>
      )}
      <div className="w">
        <span>{`${done}/${total}`}</span>
        <Waiting card={card} nowSeconds={nowSeconds} />
      </div>
      {(card.decisions_open ?? 0) > 0 && <p className="decisions-open">{card.decisions_open === 1 ? DECISION_OPEN_ONE : DECISION_OPEN_MANY.replace('{n}', String(card.decisions_open))}</p>}
      {(owner || onYou || pills.length > 0 || moves.length > 0) && (
        <div className="foot">
          {owner && (
            <span className="who">
              <span className="av" aria-hidden="true">{initials(owner)}</span>
              <span className="own">{owner}</span>
            </span>
          )}
          {onYou && <span className="flag flag-you">On you</span>}
          {pills.map((p) => (
            <span key={p.id} className={`flag flag-${p.id}${p.red ? ' flag-red' : ''}`}>{p.text}</span>
          ))}
          {moves.length > 0 && (
            <Menu label="Move" className="move" items={moves.map((m) => ({ label: m.label, onSelect: () => onMove(m.column) }))} />
          )}
        </div>
      )}
      {card.flags.includes('blocked_needs_input') && <NeedsInput asks={card.needs_input} />}
    </article>
  )
}
