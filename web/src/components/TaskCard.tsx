import type { MouseEvent, ReactNode } from 'react'
import { cardLast, cardMarker, cardNext, noPrs, prBarFromCounts } from '../cardFacts'
import { ageSince, FLAG_TEXT, onYou as waitsOnYou, parkedText, quietWait, RED_FLAGS, taskHref, waitKind, who } from '../format'
import { sentToAgent } from '../pendingSend'
import { CARD_SIGN, rowSign } from '../rowSign'
import type { TaskView, TaskWait } from '../types'
import { waitLabel, waitTail } from '../waitLabel'
import AgentMarker from './AgentMarker'
import CardGoal from './CardGoal'
import MiniPrBar from './MiniPrBar'
import { QuietMark } from './QuietSources'
import RowSign from './RowSign'

// `parked`: the task's epic is in Backlog (set by the worker); such a task never shows as stalled.
type ParkedTask = TaskView & { parked?: boolean }

interface Props {
  task: ParkedTask
  nowSeconds: number
  draggable: boolean
}

// A scheduled wait (#7): what it waits on and when the next check is, in place of the waiter and its age. The what is
// cut to one line; the when sits on its own line and is never cut.
function WaitLine({ wait, stalled, nowSeconds }: { wait: TaskWait; stalled: boolean; nowSeconds: number }) {
  return (
    <span className="wait-sched" title={waitLabel(wait, nowSeconds)}>
      <span className="wait-what">{`Waiting: ${wait.what}`}</span>
      <span className="wait-sep">{' · '}</span>
      <span className={stalled ? 'wait-when stl' : 'wait-when'}>{waitTail(wait, nowSeconds)}</span>
    </span>
  )
}

// The phone list row's waiting line (BoardList).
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
  if (task.wait) return <WaitLine wait={task.wait} stalled={task.stalled} nowSeconds={nowSeconds} />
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

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return <div className="fact"><dt>{name}</dt><dd>{children}</dd></div>
}

// Said elsewhere on the card: the needs you chip, or the PR bar and Next.
const SAID = new Set(['awaiting_confirmation', 'blocked_needs_input', 'merged_not_live'])

// One task on the Tasks board (design F, docs/design-task-page-f.md § The board card): the key with the needs you chip
// and the agent marker, the title, the task's own goal (up to 3 lines), then three facts: PRs, Next and Last. Its type,
// priority, labels, owner and evidence are on the task page. Only a task without links is dragged between columns.
export default function TaskCard({ task, nowSeconds, draggable }: Props) {
  const open = (e: MouseEvent) => {
    if ((e.target as HTMLElement).closest('a, button')) return
    window.location.hash = taskHref(task.key)
  }
  // The goal is the task's own field: it is never derived from the description.
  const goal = task.goal?.trim() ?? ''
  const sent = sentToAgent(task)
  const next = cardNext(task, nowSeconds)
  // Red is for work that stopped: a task nobody has taken says Not started instead (loopboard#64).
  const stalled = Boolean(task.stalled && !task.parked && !task.not_started)
  const sign = rowSign(task, nowSeconds)
  const bar = prBarFromCounts(task.pr_counts, sent)
  const last = cardLast(task, nowSeconds)
  const flags = task.flags.filter((f) => !SAID.has(f))
  return (
    <article
      className={`card task-card f-card${stalled ? ' stalled' : ''}${task.status === 'done' ? ' done' : ''}`}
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
        <span className="top-r">
          {next.tone === 'you' && <span className="you-chip"><i aria-hidden="true" />{FLAG_TEXT.blocked_needs_input}</span>}
          <AgentMarker marker={cardMarker(task, nowSeconds)} now={nowSeconds} />
        </span>
      </div>
      <h3 className="ti"><a href={taskHref(task.key, task.summary)}>{task.summary}</a></h3>
      <QuietMark task={task} />
      {goal && <CardGoal goal={goal} />}
      <dl className="card-facts">
        <Fact name="PRs">
          <span className="fact-prs"><MiniPrBar segments={bar?.segments ?? []} />{bar?.label ?? noPrs(task.links_summary)}</span>
        </Fact>
        <Fact name="Next">
          {next.tone !== 'you' && sign && CARD_SIGN.has(sign.kind) ? <RowSign sign={sign} />
            : next.tone !== 'you' && task.wait && task.status !== 'done' && !task.parked
              ? <WaitLine wait={task.wait} stalled={task.stalled} nowSeconds={nowSeconds} />
              : (
                <span className={`fact-next next-${next.tone}`} title={next.title ?? next.text}>
                  {next.who && <b>{next.who}</b>}{next.who ? ` ${next.text}` : next.text}
                </span>
              )}
        </Fact>
        <Fact name="Last">
          <span className="fact-line" title={last.text}>
            <span className={stalled ? 'stl' : undefined}>{last.age}</span>{` · ${last.text}`}
          </span>
        </Fact>
      </dl>
      {(stalled || flags.length > 0) && (
        <div className="foot">
          {stalled && <span className="flag flag-red flag-stalled">Stalled</span>}
          {flags.map((f) => (
            <span key={f} className={`flag flag-${f}${RED_FLAGS.has(f) ? ' flag-red' : ''}`}>
              {FLAG_TEXT[f] ?? f.replaceAll('_', ' ')}
            </span>
          ))}
        </div>
      )}
    </article>
  )
}

const LEGEND: [string, string, string][] = [
  ['working', 'Working', 'a beat in the last hour'],
  ['quiet', 'Quiet', 'running, no beat for over an hour'],
  ['not-working', 'Not working', 'the agent stopped'],
  ['waiting', 'Waiting', 'nothing runs until a date or an event'],
]

// The line under the Tasks board that explains the marker words.
export function MarkerLegend() {
  return (
    <p className="board-legend">
      {LEGEND.map(([cls, word, means]) => (
        <span key={cls} className={`marker ${cls}`}><span className="marker-dot" aria-hidden="true" />{`${word}: ${means}`}</span>
      ))}
      <span>No marker: no agent linked</span>
    </p>
  )
}
