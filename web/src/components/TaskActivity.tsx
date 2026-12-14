import { useState } from 'react'
import { describeActivity, type ActivityText } from '../activity'
import { fmtWib } from '../format'
import type { ActivityRow } from '../types'

interface Props {
  rows: ActivityRow[]
  total: number
  offset: number
  limit: number
  // Called with the new `activity_offset`.
  onPage: (offset: number) => void
}

// Text a person wrote shows its first 200 characters; tapping Show all opens the rest.
const CLAMP = 200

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

// One page of a task's activity, newest first: what changed, the words a person wrote, who did it, when (WIB).
export default function TaskActivity({ rows, total, offset, limit, onPage }: Props) {
  const first = total === 0 ? 0 : offset + 1
  const last = Math.min(offset + rows.length, total)
  return (
    <section className="td-activity">
      <h2 className="td-h">Activity</h2>
      {rows.length === 0 ? <p className="td-none">No activity yet.</p> : (
        <ol className="td-log">
          {rows.map((row, i) => {
            const a = describeActivity(row)
            return (
              <li key={row.type === 'event' ? `e${row.id}` : `d${row.id}-${i}`}>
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
                <div className="td-meta">
                  {a.by && <span className="td-by">{`${a.by} · `}</span>}
                  <time dateTime={new Date(row.at * 1000).toISOString()}>{fmtWib(row.at)}</time>
                </div>
              </li>
            )
          })}
        </ol>
      )}
      {total > 0 && (
        <div className="td-pager">
          <span>{`Showing ${first}–${last} of ${total}`}</span>
          <button type="button" className="btn g" disabled={offset <= 0}
            onClick={() => onPage(Math.max(0, offset - limit))}>Newer</button>
          <button type="button" className="btn g" disabled={offset + limit >= total}
            onClick={() => onPage(offset + limit)}>Older</button>
        </div>
      )}
    </section>
  )
}
