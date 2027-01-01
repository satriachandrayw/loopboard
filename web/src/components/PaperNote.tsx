import { useState } from 'react'
import { CircleAlert, Clock } from 'lucide-react'
import { ApiError } from '../api'
import { shortTime } from '../brief'
import { fmtWib, nowSeconds } from '../format'
import { CARD, goesTo, isOver, messageWords, placeWords, sendsAgain, todayReason } from '../cardAnswer'
import { QUEUE, refusal } from '../runnerQueueCopy'
import { CARRIED, siteName } from '../sourceWords'
import { checkReply, checkText, held, helpsAtIssue, issueRef, notSent, PAPER, verdictLine, verdicts } from '../paperNote'
import type { Decision, RunnerMessage } from '../types'
import AskedIn from './AskedIn'
import Panel from './Panel'
import Via from './Via'

const TONE: Record<RunnerMessage['state'], string> = { queued: 'st-todo', delivered: 'st-in_progress', acted: 'st-done', not_sent: 'st-blocked' }

// His newest note to the task's Paperclip issue (loopboard#72) and what became of it: queued (and why it still waits),
// sent with a link to the comment, the agent's reply, or not sent with the reason. Older notes are in the activity.
// His answer to a question card (loopboard#73) reads the same; `asked` is the question it answers.
export default function PaperNote({ note: m, issueUrl, asked = null, now = nowSeconds(), agent, again }: {
  note: RunnerMessage; issueUrl: string | null; asked?: Decision | null; now?: number
  agent?: string // who it was for, by name
  again?: () => Promise<void> // sends the same message once more
}) {
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const answer = m.kind === 'answer'
  const check = m.kind === 'validate' // his Ask to validate (loopboard#111)
  const found = check && m.reply ? verdicts(m.reply) : null
  // Green only when every point is met.
  const badge = m.state === 'acted' && check ? { cls: found && !found.not && !found.unsure ? 'st-done' : found ? 'st-review' : 'st-todo', word: (m.reply && verdictLine(m.reply)) || PAPER.answered } : null
  const over = answer && isOver(m.not_sent_reason)
  const there = answer && (m.not_sent_reason === 'card_answered' || m.not_sent_reason === 'already_answered') && asked?.answer
  const words = placeWords(m.source)
  const message = m.source && !answer ? messageWords(m.source) : null // a nudge, a Send back and so on through the gateway
  const open = m.source ? words.see : PAPER.open
  const ref = m.source ? goesTo(m.source, asked?.answer_at?.ref) : issueRef(m.target)
  const at = (s: number) => <time dateTime={new Date(s * 1000).toISOString()} title={fmtWib(s)}>{shortTime(s, now)}</time>
  const href = m.link ?? (helpsAtIssue(todayReason(m.not_sent_reason)) || there ? issueUrl : null)
  return (
    <Panel title={message ? QUEUE.sentTo(m.kind, agent ?? siteName(m.source!)) : answer ? words.title : check ? PAPER.checkTitle : PAPER.title} aside={<span className={`status ${badge ? badge.cls : m.held_reason ? 'st-review' : over ? 'st-todo' : TONE[m.state]}`}>{badge ? badge.word : over ? CARD.notUsed : PAPER.state[m.state]}</span>} className="pn">
      <div className="panel-body">
        {asked && <p className="pn-asked">{asked.question}</p>}
        <p className="pn-text"><span className="pn-at">{at(m.created_at)}</span>{check && !message ? checkText(m) : m.text ?? QUEUE.kind[m.kind]}</p>
        {m.state === 'queued' && (
          <p className={`pn-line${m.held_reason ? ' pn-warn' : ''}`}>
            {m.held_reason ? <CircleAlert aria-hidden="true" /> : <Clock aria-hidden="true" />}
            <span>{(message ?? (answer ? words : { held: (r: string | null | undefined) => held(r, m.kind) })).held(m.held_reason) ?? (answer ? words.goes : PAPER.queued)(ref)}{m.state === 'queued' && href && <>{' '}<a href={href} target="_blank" rel="noopener noreferrer">{open}</a></>}</span>
          </p>
        )}
        {m.state === 'not_sent' && (
          <p className={`pn-line ${over ? 'pn-over' : 'pn-bad'}`}>
            <CircleAlert aria-hidden="true" />
            <span>{message ? `${agent ?? siteName(m.source!)} did not get it. ${message.notSent(m.not_sent_reason, m.evidence)}` : answer ? words.notSent(m.not_sent_reason, m.evidence) : notSent(m.not_sent_reason, m.kind)}{there && ` ${CARD.there(asked.answer!)}`}{href && <>{' '}<a href={href} target="_blank" rel="noopener noreferrer">{open}</a></>}</span>
          </p>
        )}
        {again && message && m.state === 'not_sent' && sendsAgain(m.not_sent_reason) && (
          <p className="pn-line py-[4px]">
            <button type="button" className="btn g ta-btn" disabled={sending} onClick={() => {
              setSending(true)
              setError(null)
              again().catch((e) => setError(e instanceof ApiError ? refusal(e.status, e.body) : QUEUE.failed)).finally(() => setSending(false))
            }}>{QUEUE.again}</button>
            {error && <span className="error" role="alert">{error}</span>}
          </p>
        )}
        {m.delivered_at !== null && (
          <p className="pn-line">
            <span>
              {PAPER.sent(ref, shortTime(m.delivered_at, now))}
              {href && <>{' '}<a href={href} target="_blank" rel="noopener noreferrer">{open}</a></>}
            </span>
          </p>
        )}
        {m.state === 'delivered' && <p className="pn-line pn-next"><Clock aria-hidden="true" /><span>{m.source && m.source !== CARRIED ? PAPER.replyShows : check ? PAPER.checkWaits : PAPER.waits}</span></p>}
        {m.reply && (
          <section className="pn-reply" aria-label="Reply">
            <h3>{PAPER.replied(m.reply_by ?? 'The agent', shortTime(m.acted_at!, now))}</h3>
            <p>{check ? checkReply(m.reply) : m.reply}</p>
          </section>
        )}
        {m.source && asked?.answer_at?.gateway ? <AskedIn decision={asked} className="pn-via" /> : m.source && <p className="pn-via"><Via at={{ source: m.source, url: issueUrl }} /></p>}
      </div>
    </Panel>
  )
}
