import { useState } from 'react'
import { ArrowRight, ChevronUp, CircleHelp, GitPullRequest, Link2 } from 'lucide-react'
import { describeActivity, type ActivityText } from '../activity'
import { shortTime } from '../brief'
import { fmtWib, nowSeconds } from '../format'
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
  ask?: { code: string; at: number | null } | null
  now?: number
}

// Text a person wrote shows its first 200 characters; tapping Show all opens the rest.
const CLAMP = 200
const NARROW_ROWS = 4

function ClampText({ text }: { text: ActivityText }) {
  const [open, setOpen] = useState(false)
  const long = text.body.length > CLAMP
  const shown = long && !open ? `${text.body.slice(0, CLAMP)}…` : text.body
  return (
    <div className="td-quote">
      {text.label && <span className="td-quote-label">{`${text.label}: `}</span>}
      <span className="td-text-body">{shown}</span>
      {long && (
        <button type="button" className="td-more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? 'Show less' : 'Show all'}
        </button>
      )}
    </div>
  )
}

const rowKey = (row: ActivityRow) => (row.type === 'event' ? `e${row.id}` : `d${row.id}`)

// A person's own row gets a name tag (You, or the agent's name); a system change gets a small icon.
function Who({ row, by }: { row: ActivityRow; by: string | null }) {
  const agent = row.type === 'event' && row.actor?.startsWith('agent:')
  if (by === 'you' || agent) return <span className={`act-tag${by === 'you' ? ' act-you' : ''}`}>{by === 'you' ? 'You' : by}</span>
  const Icon = row.type === 'decision' ? CircleHelp
    : row.kind.startsWith('item.') ? (row.item?.source === 'github' ? GitPullRequest : Link2) : ArrowRight
  return <Icon className="act-icon" aria-hidden="true" />
}

function Row({ row, now }: { row: ActivityRow; now: number }) {
  const a = describeActivity(row)
  const tagged = a.by === 'you' || (row.type === 'event' && row.actor?.startsWith('agent:'))
  return (
    <li className="act-row" data-id={rowKey(row)}>
      <time className="act-time" dateTime={new Date(row.at * 1000).toISOString()} title={fmtWib(row.at)}>{shortTime(row.at, now)}</time>
      <div className="act-body">
        <div className="act-head">
          <Who row={row} by={a.by} />
          <div className="act-what">
            {a.what && (
              <span className="td-what">
                {a.href ? <a href={a.href} target="_blank" rel="noreferrer">{a.what}</a> : a.what}
              </span>
            )}
            {a.changes.length > 0 && (
              <ul className="td-changes">
                {a.changes.map((c, j) => <li key={j} className={a.what ? undefined : 'td-what'}>{c}</li>)}
              </ul>
            )}
            {a.texts.map((t, j) => <ClampText key={j} text={t} />)}
            {!tagged && a.by && <span className="td-by">{a.by}</span>}
          </div>
        </div>
      </div>
    </li>
  )
}

// A task's activity (design F): a timestamped log, oldest first. Earlier pages load above the shown rows.
export default function TaskActivity({ rows, total, onEarlier, loading = false, narrow = false, ask, now = nowSeconds() }: Props) {
  const [all, setAll] = useState(false)
  const folded = narrow && !all
  const shown = folded ? rows.slice(0, NARROW_ROWS) : rows
  const earlier = Math.max(0, total - shown.length)
  const more = () => {
    if (folded) setAll(true)
    else onEarlier?.()
  }
  const aside = folded && total > shown.length
    ? <button type="button" className="panel-link" onClick={() => setAll(true)}>{`All ${total} updates`}</button>
    : 'oldest first'
  return (
    <Panel title="Activity" aside={aside} className="td-activity">
      {earlier > 0 && (folded || onEarlier) && (
        <button type="button" className="act-earlier" disabled={loading} onClick={more}>
          <ChevronUp aria-hidden="true" />{`${earlier} earlier update${earlier === 1 ? '' : 's'}`}
        </button>
      )}
      {rows.length === 0 && !ask ? <p className="panel-body td-none">No activity yet.</p> : (
        <ol className="td-log act-log">
          {[...shown].reverse().map((row) => <Row key={rowKey(row)} row={row} now={now} />)}
          {ask && (
            <li className="act-row act-ask">
              <span className="act-time">{ask.at ? shortTime(ask.at, now) : ''}</span>
              <div className="act-body">
                <div className="act-head">
                  <CircleHelp className="act-icon" aria-hidden="true" />
                  <span className="act-what">{`Asked ${ask.code} (answer box above)`}</span>
                </div>
              </div>
            </li>
          )}
        </ol>
      )}
    </Panel>
  )
}
