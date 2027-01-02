import { useState, type ReactNode } from 'react'
import { Bot, Hourglass, Package, User } from 'lucide-react'
import { prRepos } from '../activityRow'
import { agentMarker, beatWords, lastOf, markerNote, nextOf, NOTHING_RUNS, nowOf, pendingHoldsNext, prBar, shortTime, stageWord,
  waitMarker, whatOf } from '../brief'
import { nowSeconds } from '../format'
import { noteBy, waitTail, waitWhen } from '../waitLabel'
import { agentName } from '../nudge'
import type { TaskDetailResponse, TaskPending } from '../types'
import AgentMarker from './AgentMarker'
import Panel from './Panel'
import PrBar from './PrBar'

// A What longer than this shows its first part and a Show all toggle, so the brief stays one screen tall.
const WHAT_MAX = 280

export function BriefRow({ name, children }: { name: string; children: ReactNode }) {
  return <div className="brief-row"><dt>{name}</dt><dd>{children}</dd></div>
}

export function What({ text }: { text: string | null }) {
  const [open, setOpen] = useState(false)
  if (!text) return <span className="td-none">No goal yet</span>
  const long = text.length > WHAT_MAX
  return (
    <span className="brief-what">
      {long && !open ? `${text.slice(0, WHAT_MAX).trimEnd()}…` : text}
      {long && (
        <button type="button" className="td-more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? 'Show less' : 'Show all'}
        </button>
      )}
    </span>
  )
}

// The brief (design § The task page): the stage and the agent marker on the header line, then What, Now (with the
// PR bar and the marker's note), Next and Last. Every line comes from the task, its links or its activity.
export default function TaskBrief({ task: t, narrow = false, now = nowSeconds(), pending = null, sent = [], asked = 'below' }: {
  task: TaskDetailResponse; narrow?: boolean; now?: number
  pending?: TaskPending | null // a Merge, Close or Send back still with the agent (loopboard#57): it holds Next
  asked?: 'above' | 'below' // where his question's card stands
  sent?: TaskPending[] // every such send, for the PR bar's colours (PrList's tags)
}) {
  const [lastOpen, setLastOpen] = useState(false)
  const links = t.links ?? []
  // A booked check (#7) shows Waiting in place of Not working.
  const marker = waitMarker(agentMarker(links, t.agent_state, now), t.wait, now, t.status)
  const bar = prBar(links, sent)
  const next = nextOf(t, links, pending, now)
  // An idle or quiet agent (the heartbeat) words Now and Next itself, so the page never says it is working (#28).
  // Not over a review action in flight: Next then names the runner that has it, not the agent's run.
  const beat = pendingHoldsNext(t, pending) ? null : beatWords(marker, next, now)
  const nowText = beat?.now ?? (next.who === 'waiting' ? NOTHING_RUNS : nowOf(t, links))
  // The agent's one next-step note already reads as Now: Next does not say it twice.
  const nextText = (beat?.next ?? (next.who === 'agent' && next.text === nowText ? 'is working on it' : next.text))?.replace(/ below$/, ` ${asked}`)
  // A scheduled wait (#7, loopboard#133): when the next check is, then all of what it waits for. A release keeps its
  // own words and the wait stands beside them.
  const wait = next.who === 'waiting' || next.who === 'release' ? t.wait : null
  const waiter = t.waiting_on?.startsWith('agent:') ? t.waiting_on.slice(6) : null
  const waitText = wait ? waitWhen(wait, now, waiter)
    : next.who === 'source' && (t.waits_for?.length || t.pr_need) ? next.text : null
  const last = lastOf(t.last, t.created_at, prRepos(links), agentName(marker), now)
  const note = markerNote(marker, now)
  return (
    <Panel title={stageWord(t.status, t.flags)} aside={t.status === 'waiting' && marker?.state === 'waiting' && t.wait ? waitTail(t.wait, now) : <AgentMarker marker={marker} now={now} />} label="Brief" className="td-brief">
      <dl className="brief">
        <BriefRow name="What"><What text={whatOf(t)} /></BriefRow>
        <BriefRow name="Now">
          <span className="brief-now">{nowText}</span>
          {bar && <PrBar bar={bar} />}
          {note && <span className="marker-note">{note}</span>}
        </BriefRow>
        <BriefRow name="Next">
          {next.who === 'nobody' ? <span className="td-none">{next.text ? `${next.name}: ${next.text}` : next.name}</span> : (
            <>
              <span className={`npill tone-${next.who}`}>
                {next.who === 'you' || next.who === 'owner' ? <User aria-hidden="true" />
                  : next.who === 'agent' ? <Bot aria-hidden="true" />
                  : next.who === 'release' ? <Package aria-hidden="true" />
                  : next.who === 'waiting' ? <Hourglass aria-hidden="true" /> : null}
                {next.who === 'source' ? (waitText ? 'Waiting' : next.text) : next.name}
              </span>
              {next.who !== 'source' && !waitText && nextText && <>{' '}<span className="next-text">{nextText}</span></>}
              {waitText && <>{' '}<span className="next-text">{waitText}</span></>}
              {wait && <span className="next-for"><b>{noteBy(wait, waiter)}</b> {wait.what}</span>}
              {next.who === 'release' && <span className="brief-sub">Asked once in Needs you, for all merged work</span>}
            </>
          )}
        </BriefRow>
        <BriefRow name="Last">
          {(() => {
            // Wide: one line, like the activity rows; the whole line is the pointer's title and is in the activity.
            // Narrow (the phone): up to two lines, the owner's pick, since this row says where the task stands; a
            // tap shows the whole line. When nothing moved, the plain words carry their own age and read muted.
            const text = last.plain || last.at === null ? last.text : `${shortTime(last.at, now)} · ${last.text}`
            const cls = `brief-last${narrow ? ' two' : ''}${last.plain ? ' td-muted' : ''}`
            return narrow
              ? <button type="button" className={cls} title={text} aria-expanded={lastOpen}
                  onClick={() => setLastOpen((o) => !o)}>{text}</button>
              : <span className={cls} title={text}>{text}</span>
          })()}
        </BriefRow>
      </dl>
    </Panel>
  )
}
