import { activityText, fmtWib } from '../format'
import type { ActivityRow } from '../types'
import DecisionRow from './DecisionRow'

interface Props {
  rows: ActivityRow[]
  total: number
  offset: number
  limit: number
  // Called with the new `activity_offset`.
  onPage: (offset: number) => void
}

// An event row, or a decision row seen as one: the decision's own status is its kind.
function asEvent(row: ActivityRow) {
  if (row.type === 'event') return row
  return { kind: 'decision.updated', at: row.at, actor: row.answered_by ?? row.task_key ?? 'decision', payload: null }
}

// One page of a task's activity, newest first: what happened, who did it, when (WIB).
export default function TaskActivity({ rows, total, offset, limit, onPage }: Props) {
  const first = total === 0 ? 0 : offset + 1
  const last = Math.min(offset + rows.length, total)
  return (
    <section className="td-activity">
      <h2 className="td-h">Activity</h2>
      {rows.length === 0 ? <p className="td-none">No activity yet.</p> : (
        <ol className="td-log">
          {rows.map((row, i) => {
            const r = asEvent(row)
            return (
              <li key={row.type === 'event' ? `e${row.id}` : `d${row.id}-${i}`}>
                <span className="td-what">{row.type === 'decision' ? 'Decision' : activityText(r.kind, r.payload)}</span>
                <span className="td-by">{` · ${r.actor} · `}</span>
                <time dateTime={new Date(r.at * 1000).toISOString()}>{fmtWib(r.at)}</time>
                {row.type === 'decision' && <DecisionRow decision={row} compact />}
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
