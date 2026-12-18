import type { MouseEvent } from 'react'
import { Bug, CheckSquare, ChevronDown, ChevronsUp, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { DECISION_OPEN_MANY, DECISION_OPEN_ONE } from '../decisionCopy'
import { evidenceLabel } from '../evidence'
import { ageSince, FLAG_TEXT, initials, linksText, onYou as waitsOnYou, parkedText, quietWait, RED_FLAGS, taskHref, waitKind, who } from '../format'
import { projectBadgeColor } from '../labelColor'
import { pastSentReview, sentToAgent } from '../pendingSend'
import type { DecisionAsk as DecisionAskView, TaskView } from '../types'
import { waitLabel, waitTail } from '../waitLabel'
import CardGoal from './CardGoal'
import { ChangeTypeTag, FormatChip } from './ChangeType'
import NeedsInput from './NeedsInput'
import RowSign from './RowSign'
import { CARD_SIGN, rowSign } from '../rowSign'
import { EpicChip, LabelPills } from './TaskChips'

// `parked`: the task's epic is in Backlog (set by the worker); such a task never shows as stalled.
type ParkedTask = TaskView & { parked?: boolean }

interface Props {
  task: ParkedTask
  nowSeconds: number
  draggable: boolean
  // The lane's epic title; `TaskView` carries only the epic key.
  epicTitle?: string | null
}

// A card shows at most this many label pills, then `+N` for the rest.
const MAX_LABELS = 2

// Type icons are coloured: task blue, bug red. The `typ` text stays for the accessible name
// and is visually hidden by CSS. `Zap` covers a type this build does not know.
const TYPE_ICON: Partial<Record<TaskView['type'], LucideIcon>> = { task: CheckSquare, bug: Bug }

// Medium is the default priority, so only High and Low are shown on a card.
const PRIORITY: Partial<Record<TaskView['priority'], { Icon: LucideIcon; tone: string }>> = {
  high: { Icon: ChevronsUp, tone: 'high' },
  low: { Icon: ChevronDown, tone: 'low' },
}

function linksLine(task: TaskView): string {
  const links = linksText(task.links_summary)
  const base = links || (task.status === 'todo' ? 'no links yet' : 'no links · moved by hand')
  return task.refs.length ? `${base} · ref ${task.refs.join(', ')}` : base
}

export function Waiting({ task, nowSeconds }: { task: ParkedTask; nowSeconds: number }) {
  if (task.status === 'done') {
    const age = ageSince(task.last_activity_at, nowSeconds)
    return age ? <span className="wait-done">{`done ${age}`}</span> : null
  }
  // An open decision for the owner (#35): the task waits on him, whatever its stored waiter or booked check.
  if (task.decision_ask) {
    const asked = ageSince(task.decision_ask.asked_at, nowSeconds)
    return <span className="wait-human text-you">{`you${asked ? ` · ${asked}` : ''}`}</span>
  }
  if (task.parked) return <span className="wait-parked">{task.waiting_since == null ? 'parked' : parkedText(task.waiting_since, nowSeconds)}</span>
  // A scheduled wait (#7): what it waits on and when the next check is, in place of the waiter and its age.
  if (task.wait) {
    const tail = waitTail(task.wait, nowSeconds)
    return (
      // The what is cut to one line; the when sits on its own line and is never cut.
      <span className="wait-sched" title={waitLabel(task.wait, nowSeconds)}>
        <span className="wait-what">{`Waiting: ${task.wait.what}`}</span>
        <span className="wait-sep">{' · '}</span>
        <span className={task.stalled ? 'wait-when stl' : 'wait-when'}>{tail}</span>
      </span>
    )
  }
  const age = ageSince(task.waiting_since, nowSeconds)
  const kind = waitKind(task.waiting_on)
  if (!kind) return null
  // A stored human waiter with no question of its own is not "on you" (quiet board): say what it waits for.
  if (kind === 'human' && !waitsOnYou(task)) return <span className="wait-quiet">{quietWait(task.flags)}</span>
  // His Merge, Close or Send back is with its agent (loopboard#57): the card's sign says so, and nothing here is his.
  if (kind === 'human' && sentToAgent(task)) return null
  return (
    <span className={`wait-${kind}${kind === 'human' ? ' text-you' : ''}`}>
      {`${who(task.waiting_on)}${age ? ' · ' : ''}`}
      {age && (task.stalled && !task.parked ? <span className="stl">{age}</span> : age)}
    </span>
  )
}

// The decision the task waits on the owner for (#35), in place of the open-decisions count: its code (and how many
// more are open) on their own line, so the clamp on the question never cuts them.
function DecisionAsk({ ask }: { ask: DecisionAskView }) {
  return (
    <p className="dec-ask" title={`${ask.reply_code}: ${ask.question}`}>
      <span className="dec-code">{ask.reply_code}</span>
      {ask.open > 1 && <span className="dec-more">{`+${ask.open - 1} more`}</span>}
      <span className="dec-q">{ask.question}</span>
    </p>
  )
}

// One task on the Tasks board: key, coloured type and priority icons, 2-line title, the
// task's own goal (up to 3 lines), epic chip, soft label pills, owner and the flags that are set.
// Only a task without links is dragged between columns.
export default function TaskCard({ task, nowSeconds, draggable, epicTitle }: Props) {
  const open = (e: MouseEvent) => {
    if ((e.target as HTMLElement).closest('a, button')) return
    window.location.hash = taskHref(task.key)
  }
  const TypeIcon = TYPE_ICON[task.type] ?? Zap
  const priority = PRIORITY[task.priority]
  // The goal is the task's own field: it is never derived from the description.
  const goal = task.goal?.trim() ?? ''
  const labels = task.labels ?? []
  // A Merge, Close or Send back he sent is with its agent (loopboard#57): not his turn until a question is asked after it.
  const onYou = waitsOnYou(task) && !sentToAgent(task)
  // ...and its "PR #n waiting for your review" (with the "needs you" chip, when nothing else is asked) goes too.
  const { flags, needs_input: asks } = pastSentReview(task)
  const stalled = Boolean(task.stalled && !task.parked)
  const badge = projectBadgeColor(task.project_key)
  // The epic row's sign (#37), where the card does not already say it in the same words.
  const sign = rowSign(task, nowSeconds)
  const cardSign = sign && CARD_SIGN.has(sign.kind) ? sign : null
  // Missing evidence: one muted chip (never amber, never the stalled red), the rules as its tooltip.
  const missing = task.evidence_missing ?? []
  const evChip = missing.length > 0 && (
    <span className="ev-chip" title={missing.map(evidenceLabel).join('\n')}>{`${missing.length} missing`}</span>
  )
  return (
    <article
      className={`card task-card${task.stalled && !task.parked ? ' stalled' : ''}${task.status === 'done' ? ' done' : ''}`}
      draggable={draggable}
      onClick={open}
      onDragStart={(e) => {
        if (!draggable) return
        e.dataTransfer?.setData('text/plain', task.key)
        e.dataTransfer?.setData('application/x-loopboard-task', task.status)
      }}
    >
      <div className="top">
        <span className="key">{task.key}</span>
        <span className={`typ${task.type === 'bug' ? ' bug' : ''}`}>{task.type}</span>
        <span className={`ticon${task.type === 'bug' ? ' bug' : ''}`} aria-hidden="true"><TypeIcon /></span>
        <ChangeTypeTag v={task} />
        {priority && (
          <span className={`picon ${priority.tone}`} role="img" aria-label={`${task.priority} priority`}><priority.Icon aria-hidden="true" /></span>
        )}
        <span className="pbadge" style={{ background: badge }} aria-hidden="true">{task.project_key.slice(0, 1)}</span>
      </div>
      <h3 className="ti"><a href={taskHref(task.key)}>{task.summary}</a></h3>
      {goal && <CardGoal goal={goal} />}
      {(labels.length > 0 || (task.epic_key && epicTitle) || evChip || (task.format_missing ?? []).length > 0) && (
        <div className="meta">
          {task.epic_key && epicTitle && <EpicChip epicKey={task.epic_key} title={epicTitle} color={badge} />}
          <LabelPills labels={labels} max={MAX_LABELS} />
          {evChip}
          <FormatChip missing={task.format_missing} v={task} />
        </div>
      )}
      <p className="links">{linksLine(task)}</p>
      <div className="w">
        {cardSign ? <RowSign sign={cardSign} /> : <span />}
        <Waiting task={task} nowSeconds={nowSeconds} />
      </div>
      {task.decision_ask ? <DecisionAsk ask={task.decision_ask} />
        : (task.decisions_open ?? 0) > 0 && <p className="decisions-open">{task.decisions_open === 1 ? DECISION_OPEN_ONE : DECISION_OPEN_MANY.replace('{n}', String(task.decisions_open))}</p>}
      {(task.owner || onYou || stalled || flags.length > 0) && (
        <div className="foot">
          {task.owner && (
            <span className="who">
              <span className="av" aria-hidden="true">{initials(task.owner)}</span>
              <span className="own">{task.owner}</span>
            </span>
          )}
          {onYou && <span className="flag flag-you">On you</span>}
          {stalled && <span className="flag flag-stalled">Stalled</span>}
          {flags.map((f) => (
            <span key={f} className={`flag flag-${f}${RED_FLAGS.has(f) ? ' flag-red' : ''}`}>
              {FLAG_TEXT[f] ?? f.replaceAll('_', ' ')}
            </span>
          ))}
        </div>
      )}
      {flags.includes('blocked_needs_input') && <NeedsInput asks={asks} keys={false} />}
    </article>
  )
}
