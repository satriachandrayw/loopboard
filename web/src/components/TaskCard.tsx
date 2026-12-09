import type { CSSProperties, MouseEvent } from 'react'
import { Bug, CheckSquare, ChevronDown, ChevronsUp, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { DECISION_OPEN_MANY, DECISION_OPEN_ONE } from '../decisionCopy'
import { ageSince, FLAG_TEXT, linksText, parkedText, RED_FLAGS, taskHref, waitKind, who } from '../format'
import { labelColor, projectBadgeColor } from '../labelColor'
import type { TaskView } from '../types'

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

// `DEMO-E1` shows as `E1`: the epic title next to it carries the rest.
function shortEpicKey(key: string): string {
  const i = key.lastIndexOf('-')
  return i < 0 ? key : key.slice(i + 1)
}

// `owner` -> `OW`, `jo.doe` -> `JD`.
function initials(owner: string): string {
  const parts = owner.trim().split(/[\s._-]+/).filter(Boolean)
  const letters = parts.length > 1 ? parts[0][0] + parts[1][0] : owner.trim().slice(0, 2)
  return letters.toUpperCase()
}

function linksLine(task: TaskView): string {
  const links = linksText(task.links_summary)
  const base = links || (task.status === 'todo' ? 'no links yet' : 'no links · moved by hand')
  return task.refs.length ? `${base} · ref ${task.refs.join(', ')}` : base
}

function Waiting({ task, nowSeconds }: { task: ParkedTask; nowSeconds: number }) {
  if (task.status === 'done') {
    const age = ageSince(task.last_activity_at, nowSeconds)
    return age ? <span className="wait-done">{`done ${age}`}</span> : null
  }
  if (task.parked) return <span className="wait-parked">{task.waiting_since == null ? 'parked' : parkedText(task.waiting_since, nowSeconds)}</span>
  const age = ageSince(task.waiting_since, nowSeconds)
  const kind = waitKind(task.waiting_on)
  if (!kind) return null
  return (
    <span className={`wait-${kind}${kind === 'human' ? ' text-you' : ''}`}>
      {`${who(task.waiting_on)}${age ? ' · ' : ''}`}
      {age && (task.stalled && !task.parked ? <span className="stl">{age}</span> : age)}
    </span>
  )
}

// One task on the Tasks board: key, coloured type and priority icons, 2-line title, the
// task's own goal line, epic chip, soft label pills, owner and the flags that are set.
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
  const shownLabels = labels.slice(0, MAX_LABELS)
  const moreLabels = labels.length - shownLabels.length
  const onYou = waitKind(task.waiting_on) === 'human'
  const stalled = Boolean(task.stalled && !task.parked)
  const badge = projectBadgeColor(task.project_key)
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
        {priority && (
          <span className={`picon ${priority.tone}`} role="img" aria-label={`${task.priority} priority`}><priority.Icon aria-hidden="true" /></span>
        )}
        <span className="pbadge" style={{ background: badge }} aria-hidden="true">{task.project_key.slice(0, 1)}</span>
      </div>
      <h3 className="ti"><a href={taskHref(task.key)}>{task.summary}</a></h3>
      {goal && <p className="goal">{goal}</p>}
      {(labels.length > 0 || (task.epic_key && epicTitle)) && (
        <div className="meta">
          {task.epic_key && epicTitle && (
            <span className="echip" style={{ '--pb': badge } as CSSProperties}>
              <span className="ekey">{shortEpicKey(task.epic_key)}</span>
              <span className="etitle">{epicTitle}</span>
            </span>
          )}
          {shownLabels.map((name) => (
            <span key={name} className="lbl-soft" style={{ '--lbl': labelColor(name) } as CSSProperties}>{name}</span>
          ))}
          {moreLabels > 0 && <span className="lbl-soft more">{`+${moreLabels}`}</span>}
        </div>
      )}
      <p className="links">{linksLine(task)}</p>
      <div className="w">
        <span />
        <Waiting task={task} nowSeconds={nowSeconds} />
      </div>
      {(task.decisions_open ?? 0) > 0 && <p className="decisions-open">{task.decisions_open === 1 ? DECISION_OPEN_ONE : DECISION_OPEN_MANY.replace('{n}', String(task.decisions_open))}</p>}
      {(task.owner || onYou || stalled || task.flags.length > 0) && (
        <div className="foot">
          {task.owner && (
            <span className="who">
              <span className="av" aria-hidden="true">{initials(task.owner)}</span>
              <span className="own">{task.owner}</span>
            </span>
          )}
          {onYou && <span className="flag flag-you">On you</span>}
          {stalled && <span className="flag flag-stalled">Stalled</span>}
          {task.flags.map((f) => (
            <span key={f} className={`flag flag-${f}${RED_FLAGS.has(f) ? ' flag-red' : ''}`}>
              {FLAG_TEXT[f] ?? f.replaceAll('_', ' ')}
            </span>
          ))}
        </div>
      )}
    </article>
  )
}
