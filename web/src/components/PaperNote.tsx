import { CircleAlert, Clock } from 'lucide-react'
import { shortTime } from '../brief'
import { fmtWib, nowSeconds } from '../format'
import { HELD, helpsAtIssue, issueRef, notSent, PAPER } from '../paperNote'
import type { RunnerMessage } from '../types'
import Panel from './Panel'

const TONE: Record<RunnerMessage['state'], string> = { queued: 'st-todo', delivered: 'st-in_progress', acted: 'st-done', not_sent: 'st-blocked' }

// His newest note to the task's Paperclip issue (loopboard#72) and what became of it: queued (and why it still waits),
// sent with a link to the comment, the agent's reply, or not sent with the reason. Older notes are in the activity.
export default function PaperNote({ note: m, issueUrl, now = nowSeconds() }: {
  note: RunnerMessage; issueUrl: string | null; now?: number
}) {
  const ref = issueRef(m.target)
  const at = (s: number) => <time dateTime={new Date(s * 1000).toISOString()} title={fmtWib(s)}>{shortTime(s, now)}</time>
  const href = m.link ?? (helpsAtIssue(m.not_sent_reason) ? issueUrl : null)
  return (
    <Panel title={PAPER.title} aside={<span className={`status ${m.held_reason ? 'st-review' : TONE[m.state]}`}>{PAPER.state[m.state]}</span>} className="pn">
      <div className="panel-body">
        <p className="pn-text"><span className="pn-at">{at(m.created_at)}</span>{m.text}</p>
        {m.state === 'queued' && (
          <p className={`pn-line${m.held_reason ? ' pn-warn' : ''}`}>
            {m.held_reason ? <CircleAlert aria-hidden="true" /> : <Clock aria-hidden="true" />}
            <span>{HELD[m.held_reason ?? ''] ?? PAPER.queued(ref)}</span>
          </p>
        )}
        {m.state === 'not_sent' && (
          <p className="pn-line pn-bad">
            <CircleAlert aria-hidden="true" />
            <span>{notSent(m.not_sent_reason)}{href && <>{' '}<a href={href} target="_blank" rel="noopener noreferrer">{PAPER.open}</a></>}</span>
          </p>
        )}
        {m.delivered_at !== null && (
          <p className="pn-line">
            <span>
              {PAPER.sent(ref, shortTime(m.delivered_at, now))}
              {href && <>{' '}<a href={href} target="_blank" rel="noopener noreferrer">{PAPER.open}</a></>}
            </span>
          </p>
        )}
        {m.state === 'delivered' && <p className="pn-line pn-next"><Clock aria-hidden="true" /><span>{PAPER.waits}</span></p>}
        {m.reply && (
          <section className="pn-reply" aria-label="Reply">
            <h3>{PAPER.replied(m.reply_by ?? 'The agent', shortTime(m.acted_at!, now))}</h3>
            <p>{m.reply}</p>
          </section>
        )}
      </div>
    </Panel>
  )
}
