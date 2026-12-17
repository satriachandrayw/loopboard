import { useState, type ReactNode } from 'react'
import { rewriteOf, type Rewrite } from '../activity'
import { formatAge, nowSeconds } from '../format'
import type { Decision, EpicEvent } from '../types'
import DecisionRow from './DecisionRow'

// A decision entry carries the decision view in its payload.
function decisionOf(e: EpicEvent): Decision | null {
  const d = e.payload?.decision as Decision | undefined
  return e.kind.startsWith('decision') && d && typeof d === 'object' && typeof d.question === 'string' ? d : null
}

// An epic's rewrite (issue #13) says so, and its original text opens on a tap.
// Same order as the other rows: who, what, when; then the button.
function RewriteLine({ rewrite, time }: { rewrite: Rewrite; time: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <span className="log-what">{rewrite.line}</span>
      {' · '}{time}
      {rewrite.detail.length > 0 && (
        <>
          {' '}
          <button type="button" className="log-open" aria-expanded={open} onClick={() => setOpen(!open)}>
            {`${open ? 'Hide' : 'Show'} the ${rewrite.undo ? 'removed rewrite' : 'original'}`}
          </button>
          {open && <div className="log-orig">{rewrite.detail.map((d, i) => <p key={i}>{d}</p>)}</div>}
        </>
      )}
    </>
  )
}

// Events arrive newest first from the server; rendered in that order.
export default function ActivityLog({ events }: { events: EpicEvent[] }) {
  const now = nowSeconds()
  return (
    <section className="activity">
      <h2 className="sec">Activity</h2>
      <ol>
        {events.map((e) => {
          const rewrite = e.kind === 'epic.updated' ? rewriteOf(e.payload) : null
          const time = (
            <time dateTime={new Date(e.at * 1000).toISOString()} title={new Date(e.at * 1000).toISOString().slice(0, 16).replace('T', ' ')}>
              {formatAge(now - e.at)}
            </time>
          )
          return (
            <li key={e.id} className="log">
              <b>{e.actor}</b>
              {rewrite ? (
                <>
                  {' '}
                  <RewriteLine rewrite={rewrite} time={time} />
                </>
              ) : (
                <>
                  <span>{` ${e.kind.replaceAll('_', ' ')} · `}</span>
                  {time}
                </>
              )}
              {decisionOf(e) && <DecisionRow decision={decisionOf(e)!} compact />}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
