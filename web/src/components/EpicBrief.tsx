import { Fragment, useState } from 'react'
import { Bot, CircleAlert, Hourglass, User } from 'lucide-react'
import { rowLine } from '../activityRow'
import { lastOf, shortTime } from '../brief'
import { awaitingConfirm, COLUMN_WORD, confirmButtonWords, confirmWords, dayTime, dayWords, type EpicTask, GROUP_WORD, GROUPS, KEYS_SHOWN, noProgress, noProgressWords,
  type QuestionPlaces, shortKey, stalledTasks, stalledWords, statusCounts, waitingOnYou, waitsWords } from '../epicPage'
import { FLAG_TEXT, nowSeconds, RED_FLAGS, taskHref } from '../format'
import { nextUpLine } from '../nextUp'
import { rowAgent } from '../rowSign'
import type { EpicDetailResponse } from '../types'
import { waitWhen } from '../waitLabel'
import ColumnIcon from './ColumnIcon'
import NeedsInput from './NeedsInput'
import Panel from './Panel'
import { BriefRow, What } from './TaskBrief'

type Epic = EpicDetailResponse['epic']

// Flags another line of the brief already says: the asks (the waits line and its list), the confirm (its line).
const SAID = new Set(['blocked_needs_input', 'awaiting_confirmation'])
// Past this many tasks the bar is one green part and one grey part, not one segment per task.
const SEGMENTS_MAX = 24

// Task numbers, each a link to its task, at most KEYS_SHOWN, then how many more.
function Keys({ tasks }: { tasks: EpicTask[] }) {
  const shown = tasks.slice(0, KEYS_SHOWN)
  const more = tasks.length - shown.length
  return (
    <>
      {shown.map((t, i) => (
        <Fragment key={t.key}>{i ? ', ' : ''}<a href={taskHref(t.key)} title={`${t.key}: ${t.summary}`}>{shortKey(t.key)}</a></Fragment>
      ))}
      {more > 0 && ` and ${more} more`}
    </>
  )
}

// The tasks as a bar: green for done, grey for the rest.
function TaskBar({ done, total }: { done: number; total: number }) {
  if (!total) return null
  const segs = total <= SEGMENTS_MAX
    ? Array.from({ length: total }, (_, i) => <span key={i} className={`prseg ${i < done ? 'eb-done' : 'eb-rest'}`} />)
    : [<span key="d" className="prseg eb-done" style={{ flex: done }} />, <span key="r" className="prseg eb-rest" style={{ flex: total - done }} />]
  return (
    <div className="prbar epic-bar">
      <div className="prbar-track" aria-hidden="true">{segs}</div>
      <span className="prbar-label">{`${done} of ${total} done`}</span>
    </div>
  )
}

// The epic's brief (design F, issue #40): its column and stage with since when it is stalled on the header line,
// then What, Now (the tasks per status, what waits on him, what is stalled and which tasks have had no progress),
// Next (worked out from its tasks) and Last (its newest move). Every line comes from the epic read.
export default function EpicBrief({ epic, tasks, last, narrow = false, onConfirm, places, asks = false, now = nowSeconds() }: {
  epic: Epic; tasks: EpicTask[]; last: EpicDetailResponse['last']; narrow?: boolean
  // Where the page shows each open question (loopboard#57): the brief names the ones a row shows, never repeats them.
  places?: QuestionPlaces
  asks?: boolean // the epic itself asks him, in the card under the brief (loopboard#130)
  // Confirms the tasks the line above the button names (their keys).
  onConfirm?: (keys: string[]) => void; now?: number
}) {
  const [lastOpen, setLastOpen] = useState(false)
  const counts = statusCounts(tasks)
  const you = waitingOnYou(tasks)
  // A PR whose Merge, Close or Send back is already with its agent (loopboard#57) asks nothing more: its row says so,
  // or names the question the agent asked since.
  const sent = new Set(tasks.filter((t) => t.pending).map((t) => t.key))
  const asking = (places ? places.brief : epic.needs_input)?.filter((a) => !(a.kind === 'pr' && sent.has(a.task_key)))
  const stalled = stalledTasks(tasks)
  const quiet = noProgress(tasks)
  // Confirm done shows while the epic carries the flag, and names the tasks that put it there.
  const confirm = epic.flags.includes('awaiting_confirmation') ? awaitingConfirm(tasks) : []
  const [before, after] = confirmWords(confirm.length)
  // The confirm flag shows as a chip only when no task to confirm is in the list (the line says it otherwise).
  const flags = epic.flags.filter((f) => !SAID.has(f) || (f === 'awaiting_confirmation' && !confirm.length))
  const column = COLUMN_WORD[epic.column] ?? epic.column
  const stage = epic.column === 'done' || epic.column === 'canceled' || !epic.stage ? null
    : epic.stage.charAt(0).toUpperCase() + epic.stage.slice(1)

  const title = <><ColumnIcon column={epic.column} />{[column, stage].filter(Boolean).join(' · ')}</>
  const aside = epic.stalled && (
    <span className="eb-stalled"><CircleAlert aria-hidden="true" />
      {epic.stalled_since ? `Stalled since ${dayTime(epic.stalled_since, now)}` : 'Stalled'}</span>
  )
  const next = epic.next_up ? nextUpLine(epic.next_up, places?.said, now) : null
  const nextTask = epic.next_up ? tasks.find((t) => t.key === epic.next_up!.task_key) : undefined
  const nextAgent = epic.next_up?.kind !== 'ask' && nextTask ? rowAgent(nextTask, now) : null
  const nextWait = epic.next_up?.wait // its next task only waits: for what, and who goes on then (loopboard#133)
  const lastTask = last?.task_key ?? null
  // The task page's Last words, except where they speak of one task ("No progress since it opened"): on the epic,
  // that row names its task and says what happened.
  const ownWords = last?.type === 'event' && (last.kind === 'item.created' || last.kind === 'stall.started')
  const l = ownWords ? { at: last.at, text: rowLine(last, { said: places?.said }).line, plain: false } : lastOf(last, null, 1, undefined, now, places?.said)
  const lastText = [l.plain || l.at === null ? null : shortTime(l.at, now), l.plain ? null : lastTask, l.text]
    .filter(Boolean).join(' · ')
  const lastCls = `brief-last${narrow ? ' two' : ''}${l.plain ? ' td-muted' : ''}`
  return (
    <Panel title={title} aside={aside || undefined} label="Brief" className="td-brief epic-brief">
      <dl className="brief">
        <BriefRow name="What"><What text={epic.goal?.trim() || null} /></BriefRow>
        <BriefRow name="Now">
          <TaskBar done={epic.progress.done} total={epic.progress.total} />
          <span className="eb-counts">
            {GROUPS.map((g) => <span key={g}>{`${GROUP_WORD[g]} `}<b>{counts[g]}</b></span>)}
          </span>
          <span className="eb-line">
            {you.length ? <span className="eb-you">{`${waitsWords(you.length)}: `}<Keys tasks={you} /></span>
              : asks ? <span className="eb-you">Its question waits on you</span> : <span className="td-muted">{waitsWords(0)}</span>}
            <span className="td-muted">{' · '}</span>
            {stalled.length ? <span className="eb-red">{`${stalledWords(stalled.length)}: `}<Keys tasks={stalled} /></span>
              : <span className="td-muted">{stalledWords(0)}</span>}
          </span>
          {quiet && (
            <span className="eb-line eb-red eb-quiet">
              {`${noProgressWords(quiet.tasks.length, dayWords(quiet.since))}: `}<Keys tasks={quiet.tasks} />
            </span>
          )}
          {/* Stalled with no task to point at (no open task, or only its links went quiet): the epic's own clock. */}
          {epic.stalled && !stalled.length && !quiet && epic.waiting_since != null && (
            <span className="eb-line eb-red eb-quiet">{`Nothing in this epic has moved since ${dayWords(epic.waiting_since)}`}</span>
          )}
          {flags.length > 0 && (
            <span className="foot eb-flags">
              {flags.map((f) => <span key={f} className={`flag flag-${f}${RED_FLAGS.has(f) ? ' flag-red' : ''}`}>{FLAG_TEXT[f] ?? f}</span>)}
            </span>
          )}
          {epic.flags.includes('blocked_needs_input') && <NeedsInput asks={asking} />}
        </BriefRow>
        <BriefRow name="Next">
          {next ? (
            <span className="eb-next">
              {epic.next_up!.kind === 'ask'
                ? <span className="npill tone-you"><User aria-hidden="true" />You</span>
                : nextWait ? <span className="npill tone-waiting"><Hourglass aria-hidden="true" />Waiting</span>
                : nextAgent && <span className="npill tone-agent"><Bot aria-hidden="true" />{nextAgent}</span>}
              {' '}
              <a href={next.href} title={next.text} {...(next.external ? { target: '_blank', rel: 'noreferrer' } : {})}>{next.text}</a>
              {nextWait && <span className="next-for"><b>Waits for:</b> {nextWait.what} · {waitWhen(nextWait, now, nextAgent)}</span>}
            </span>
          ) : asks ? <span className="eb-next"><span className="npill tone-you"><User aria-hidden="true" />You</span>{' answer the question below'}</span>
            : <span className="td-none">Nothing next</span>}
        </BriefRow>
        <BriefRow name="Last">
          {narrow
            ? <button type="button" className={lastCls} title={lastText} aria-expanded={lastOpen}
                onClick={() => setLastOpen((o) => !o)}>{lastText}</button>
            : <span className={lastCls} title={lastText}>{lastText}</span>}
        </BriefRow>
      </dl>
      {confirm.length > 0 && (
        <div className="panel-body eb-action">
          <p className="eb-confirm-q">{before}<Keys tasks={confirm} />{after}</p>
          <button type="button" className="btn" onClick={() => onConfirm?.(confirm.map((t) => t.key))}>{confirmButtonWords(confirm.length)}</button>
        </div>
      )}
    </Panel>
  )
}
