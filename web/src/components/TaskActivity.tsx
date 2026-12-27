import { codeName } from '../decisionCopy'
import { useState } from 'react'
import { ArrowRight, ChevronUp, CircleHelp, GitPullRequest, Link2 } from 'lucide-react'
import { rowLine } from '../activityRow'
import { shortTime } from '../brief'
import { shortKey } from '../epicPage'
import { sourceName } from '../sourceWords'
import { fmtWib, nowSeconds, taskHref } from '../format'
import type { ActivityRow } from '../types'
import Panel from './Panel'

interface Props {
  // Every loaded row, newest first (the API's paging order); shown oldest first.
  rows: ActivityRow[]
  // Every row the task has.
  total: number
  // Loads the next older page.
  onEarlier?: () => void
  loading?: boolean
  // The phone and the Needs you split: the newest 4 rows, and the whole log one tap away.
  narrow?: boolean
  // An open question: one system row after the newest, pointing at the answer box above.
  ask?: { code: string; at: number | null; in?: string } | null // `in`: the source of a question without a code to reply with
  // How many repositories the task's PRs come from (a row names the repository only when it is more than one).
  repos?: number
  // The agent the task's links name: a nudge's rows name it (`Delivered to Bot`, the `Bot` tag on its reply).
  agent?: string
  // Sync changes (waiting_on flips, runner status changes) left out of `rows`; a line at the foot shows them.
  syncHidden?: number
  showingSync?: boolean
  onSyncChanges?: (show: boolean) => void
  // The epic page (issue #40): each row names its task (`full` key, or its number when `short`), the log reads
  // newest first, and the newest `fold` rows show at every width with the whole loaded log one tap away.
  keys?: 'full' | 'short'
  // The epic page: the open questions it shows elsewhere (loopboard#57); a row leaves them out of its line.
  said?: Set<string>
  newestFirst?: boolean
  fold?: number
  now?: number
}

const NARROW_ROWS = 4
const rowKey = (row: ActivityRow) => `${row.type === 'event' ? 'e' : row.type === 'progress' ? 'p' : 'd'}${row.id}`

function Icon({ row }: { row: ActivityRow }) {
  const I = row.type === 'decision' ? CircleHelp
    : row.kind.startsWith('item.') ? (row.item?.kind === 'change' ? GitPullRequest : Link2) : ArrowRight
  return <I className="act-icon" aria-hidden="true" />
}

// The task a row of the epic's log is about: its key, linked to the task; an empty cell for the epic's own rows.
function TaskKey({ row, keys }: { row: ActivityRow; keys: 'full' | 'short' }) {
  const k = row.task_key
  if (!k) return <span className="act-key" />
  return <a className="act-key" href={taskHref(k)} title={k}>{keys === 'short' ? shortKey(k) : k}</a>
}

// One row, one line: time, a name tag (a person or an agent wrote it) or an icon, then the text cut with an
// ellipsis. A tap opens the row in full (and the link to its item); the full text is also the pointer's title.
// An answer the owner gave wraps instead of being cut.
function Row({ row, repos, agent, keys, said, now }: {
  row: ActivityRow; repos: number; agent?: string; keys?: 'full' | 'short'; said?: Set<string>; now: number
}) {
  const [open, setOpen] = useState(false)
  const r = rowLine(row, { repos, agent, said })
  const cls = ['act-row', open ? 'open' : r.wrap ? 'wrap' : ''].filter(Boolean).join(' ')
  return (
    <li className={cls} data-id={rowKey(row)}>
      <time className="act-time" dateTime={new Date(row.at * 1000).toISOString()} title={fmtWib(row.at)}>{shortTime(row.at, now)}</time>
      {keys && <TaskKey row={row} keys={keys} />}
      {r.tag ? <span className={`act-tag${r.tag === 'You' ? ' act-you' : ''}`}>{r.tag}</span> : <Icon row={row} />}
      <button type="button" className="act-line" aria-expanded={open} title={[r.line, ...r.detail].join('\n')}
        onClick={() => setOpen(!open)}>{r.line}</button>
      {open && (r.detail.length > 0 || r.href) && (
        <div className="act-detail">
          {r.detail.map((d, i) => <p key={i}>{d}</p>)}
          {r.href && <a href={r.href} target="_blank" rel="noreferrer">{`Open ${r.name ?? 'link'}`}</a>}
        </div>
      )}
    </li>
  )
}

// A task's activity (design F): a timestamped log, oldest first, one line per row. Earlier pages load above.
export default function TaskActivity({ rows, total, onEarlier, loading = false, narrow = false, ask, repos = 1, agent,
  syncHidden = 0, showingSync = false, onSyncChanges, keys, newestFirst = false, fold, said, now = nowSeconds() }: Props) {
  const [all, setAll] = useState(false)
  const limit = fold ?? (narrow ? NARROW_ROWS : undefined)
  const folded = limit !== undefined && !all
  const shown = folded ? rows.slice(0, limit) : rows
  const earlier = Math.max(0, total - shown.length)
  const more = () => {
    if (folded) setAll(true)
    else onEarlier?.()
  }
  const aside = folded && total > shown.length
    ? <button type="button" className="panel-link" onClick={() => setAll(true)}>{`All ${total} updates`}</button>
    : newestFirst ? 'newest first' : 'oldest first'
  return (
    <Panel title="Activity" aside={aside} className={`td-activity${keys ? ' act-keyed' : ''}`}>
      {!newestFirst && earlier > 0 && (folded || onEarlier) && (
        <button type="button" className="act-earlier" disabled={loading} onClick={more}>
          <ChevronUp aria-hidden="true" />{`${earlier} earlier update${earlier === 1 ? '' : 's'}`}
        </button>
      )}
      {rows.length === 0 && !ask ? <p className="panel-body td-none">No activity yet.</p> : (
        <ol className="td-log act-log">
          {(newestFirst ? shown : [...shown].reverse()).map((row) => (
            <Row key={rowKey(row)} row={row} repos={repos} agent={agent} keys={keys} said={said} now={now} />
          ))}
          {ask && (
            <li className="act-row act-ask">
              <span className="act-time">{ask.at ? shortTime(ask.at, now) : ''}</span>
              <CircleHelp className="act-icon" aria-hidden="true" />
              <span className="act-line act-static">{`Asked ${codeName(ask.code) === ask.code ? ask.code : `in ${ask.in ? sourceName(ask.in) : 'Paperclip'}`} (Waiting on you, above)`}</span>
            </li>
          )}
        </ol>
      )}
      {onSyncChanges && syncHidden > 0 && (
        <button type="button" className="act-sync" disabled={loading} onClick={() => onSyncChanges(!showingSync)}>
          {showingSync ? 'Hide sync changes' : `Show sync changes (${syncHidden} hidden)`}
        </button>
      )}
    </Panel>
  )
}
