import { Fragment, useRef, useState, type ReactNode } from 'react'
import { Ban, ChevronDown, ChevronUp, CircleCheck, GitMerge, GitPullRequestClosed, Info, ListChecks, Pencil, Send, Undo2,
  User } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { apiPost, ApiError, AuthError } from '../api'
import { nowSeconds, TASK_COLUMNS } from '../format'
import { ACTIONS, QUEUE, TEXT_MAX, type SendKind } from '../runnerQueueCopy'
import { reasonsOf, type Action, type ActionId, type ActionPlan } from '../taskActions'
import type { TaskDetailResponse, TaskMessagesResponse } from '../types'
import { runnerName, sentStep } from '../pendingSend'
import FollowUpAsk from './FollowUpAsk'
import Menu from './Menu'
import NudgeForm from './NudgeForm'
import Panel from './Panel'
import Proof from './Proof'

const ICON: Record<ActionId, LucideIcon> = {
  nudge: Send, validate: ListChecks, send_back: Undo2, revise: Pencil, merge: GitMerge, close: GitPullRequestClosed,
  confirm: CircleCheck, confirm_linked: CircleCheck, move: ChevronDown, cancel: Ban,
}
// The actions that open a note under the row before anything is sent (merge and close: an optional note, and the
// tap that sends is the one more ask); the rest act on their tap (validate, confirm) or open a menu (move).
const NOTE_KINDS: Record<string, SendKind> = { send_back: 'send_back', revise: 'revise', merge: 'merge', close: 'close' }

// One queue message with a note (Send back, Ask for revision: the note is required; Merge, Close: optional), sent
// from the panel. A refusal replaces the label, and the text stays to try again.
function NoteForm({ taskKey, kind, onSent, onAuth, onClose }: {
  taskKey: string; kind: SendKind; onSent: () => Promise<void>; onAuth: () => void; onClose: () => void
}) {
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const needsText = kind === 'send_back' || kind === 'revise'
  const ready = !sending && (!needsText || text.trim().length > 0) && text.length <= TEXT_MAX
  const send = async () => {
    if (!ready) return
    setSending(true)
    try {
      await apiPost(`/api/tasks/${encodeURIComponent(taskKey)}/messages`, text.trim() ? { kind, text: text.trim() } : { kind })
      setError(null)
      await onSent()
      onClose()
    } catch (e) {
      if (e instanceof AuthError) onAuth()
      else if (e instanceof ApiError && e.status === 403) setError(QUEUE.forbidden)
      else if (e instanceof ApiError && e.status === 409) {
        const why = (e.body as { detail?: string } | null)?.detail ?? ''
        setError(QUEUE.refused[why] ?? QUEUE.failed)
      } else setError(QUEUE.failed)
    } finally {
      setSending(false)
    }
  }
  const label = QUEUE.textLabel[kind]
  return (
    <form className="ta-form" aria-label={QUEUE.kind[kind]} onSubmit={(e) => { e.preventDefault(); void send() }}>
      <textarea className="nudge-text" aria-label={label} placeholder={label} rows={2} maxLength={TEXT_MAX} value={text}
        disabled={sending} onChange={(e) => { setText(e.target.value); setError(null) }} />
      <div className="ta-line">
        <button type="submit" className="btn ta-btn ta-main" disabled={!ready}>{QUEUE.send[kind]}</button>
        <button type="button" className="btn g ta-btn" onClick={onClose}>{ACTIONS.keep}</button>
      </div>
      {error && <p className="nudge-hint nudge-refused" role="alert">{error}</p>}
    </form>
  )
}

// The task page's actions (loopboard#55, design A3): one panel under the brief with the main action, a second one and
// More, which opens the rest in place under the row, Cancel task apart at its right end. Nothing sits in a sheet or a
// floating menu (Move keeps its short column menu). An action that cannot be used now stays, disabled, with its
// reason in plain words under the row. `plan` comes from taskActions.ts.
export default function TaskActions({ taskKey, task: t, plan, question, q, agent, nudgeHint, offerContinue, missing, busy, act,
  onSent, onAuth, proof = true }: {
  taskKey: string
  task: TaskDetailResponse
  plan: ActionPlan
  question: string | null // the review question the panel answers (folded from the question card)
  q: TaskMessagesResponse | null
  agent: string
  nudgeHint: string | null
  offerContinue: boolean
  missing: boolean
  busy: boolean
  act: (path: string, body: unknown, failure: string) => Promise<void>
  onSent: () => Promise<void>
  onAuth: () => void
  proof?: boolean // false beside the Needs you list, whose row already shows it
}) {
  const k = encodeURIComponent(taskKey)
  const [more, setMore] = useState(false)
  const [open, setOpen] = useState<ActionId | null>(null)
  const [sending, setSending] = useState<ActionId | null>(null)
  const [error, setError] = useState<string | null>(null)
  const inFlight = useRef(false) // a second tap before the first send ends sends nothing
  const named = agent !== 'the agent'

  const refused = (e: unknown, fallback: string) => {
    if (e instanceof AuthError) { onAuth(); return }
    if (e instanceof ApiError && e.status === 403) setError(QUEUE.forbidden)
    else if (e instanceof ApiError && e.status === 409) setError(QUEUE.refused[(e.body as { detail?: string } | null)?.detail ?? ''] ?? fallback)
    else setError(fallback)
  }
  const once = async (id: ActionId, run: () => Promise<void>) => {
    if (inFlight.current) return
    inFlight.current = true
    setSending(id)
    try { await run() } finally { inFlight.current = false; setSending(null) }
  }

  // Ask to validate: one tap queues it; the page reloads, so its queued row shows and the button waits.
  const validate = () => once('validate', async () => {
    try {
      await apiPost(`/api/tasks/${k}/messages`, { kind: 'validate' })
      setError(null)
      await onSent()
    } catch (e) { refused(e, QUEUE.failed) }
  })

  // One Cancel task (asked once more first): tell the agent, when one takes a cancel and none is on its way, then set
  // the status. If telling fails nothing changes; if the status fails after the agent was told, it says so, and a
  // second press only sets the status (the cancel already sent is not sent again).
  const cancelTask = () => once('cancel', async () => {
    const who = named ? agent : 'The agent'
    if (plan.tellsOnCancel) {
      try {
        await apiPost(`/api/tasks/${k}/messages`, { kind: 'cancel' })
      } catch (e) {
        if (e instanceof AuthError) { onAuth(); return }
        setError(ACTIONS.cancelNotTold(named ? agent : 'the agent'))
        return
      }
    }
    try {
      await apiPost(`/api/tasks/${k}/status`, { status: 'canceled' })
      setError(null)
      setOpen(null)
    } catch (e) {
      if (e instanceof AuthError) { onAuth(); return }
      setError(plan.tellsOnCancel ? ACTIONS.cancelHalf(who) : ACTIONS.cancelFailed)
    }
    await onSent()
  })

  const press = (a: Action) => {
    setError(null)
    if (a.id === 'validate') void validate()
    else if (a.id === 'confirm') void act('confirm-done', undefined, 'Confirm failed.')
    else setOpen(open === a.id ? null : a.id)
  }

  const button = (a: Action, main = false) => {
    const Icon = ICON[a.id]
    const cls = `btn ta-btn${main ? ' ta-main' : ' g'}${a.id === 'cancel' ? ' danger ta-cancel' : ''}`
    if (a.id === 'move') {
      return (
        <Menu key={a.id} label={`${a.label} ▾`} className={cls} disabled={busy || !!a.why}
          items={TASK_COLUMNS.filter(([s]) => s !== t.status).map(([s, label]) => ({
            label, onSelect: () => void act('status', { status: s }, 'Move failed.'),
          }))} />
      )
    }
    const disabled = !!a.why || busy || sending !== null || (a.id === 'cancel' && open === 'cancel')
    return (
      <button key={a.id} type="button" className={cls} disabled={disabled} aria-pressed={open === a.id ? true : undefined}
        title={a.why} onClick={() => press(a)}>
        <Icon aria-hidden="true" />{a.label}
      </button>
    )
  }

  const shown = [...plan.row, ...(more ? [...plan.more, ...(plan.cancel ? [plan.cancel] : [])] : [])]
  const why = reasonsOf(shown)
  let form: ReactNode = null
  if (open === 'nudge' && q) {
    form = <NudgeForm taskKey={taskKey} q={q} agent={agent} hint={nudgeHint} offerContinue={offerContinue}
      missing={missing} onSent={async () => { await onSent(); setOpen(null) }} onAuth={onAuth} />
  } else if (open && NOTE_KINDS[open]) {
    form = <NoteForm key={open} taskKey={taskKey} kind={NOTE_KINDS[open]} onSent={onSent} onAuth={onAuth}
      onClose={() => setOpen(null)} />
  } else if (open === 'confirm_linked') {
    form = (
      <div className="ta-form ta-confirm">
        <p className="ta-ask">{ACTIONS.linkedConfirm}</p>
        <div className="ta-line">
          <button type="button" className="btn ta-btn ta-main" disabled={busy}
            onClick={() => void act('confirm-done', undefined, 'Confirm failed.').then(() => setOpen(null))}>
            {ACTIONS.confirmYes(t.key)}
          </button>
          <button type="button" className="btn g ta-btn" onClick={() => setOpen(null)}>{ACTIONS.keepOpen}</button>
        </div>
      </div>
    )
  } else if (open === 'cancel') {
    form = (
      <div className="ta-form ta-confirm">
        <p className="ta-ask">{ACTIONS.cancelAsk(plan.tellsOnCancel ? (named ? agent : 'The agent') : null)}</p>
        <div className="ta-line">
          <button type="button" className="btn danger ta-btn" disabled={sending !== null} onClick={() => void cancelTask()}>
            {ACTIONS.cancelYes(t.key)}
          </button>
          <button type="button" className="btn g ta-btn" onClick={() => setOpen(null)}>{ACTIONS.keep}</button>
        </div>
      </div>
    )
  }
  const text = question ? `${plan.heading} · ${question}` : plan.heading
  // A heading that names a question's code keeps each part whole when it wraps (never `D-` on one line, `12` on the next).
  const title = plan.follow.length
    ? <span>{text.split(' · ').map((part, i) => <Fragment key={i}>{i > 0 && ' · '}<span className="ta-nw">{part}</span></Fragment>)}</span>
    : text
  return (
    <Panel title={plan.you ? <><User aria-hidden="true" />{title}</> : title} label="Actions" tone={plan.you ? 'you' : undefined}
      className="td-acts">
      <div className="panel-body">
        {/* The agent's question after his Merge (loopboard#57 part 2, design A): the panel asks it first, as that
            merge's next step, then the actions left. */}
        {plan.pending && plan.follow.length > 0 && (
          <div className="fu-step">
            <p className="ta-step">{sentStep(plan.pending, nowSeconds())}</p>
            {plan.follow.map((d) => (
              <FollowUpAsk key={d.reply_code} decision={d} agent={runnerName(plan.pending!.runner)} onAnswered={onSent} onAuth={onAuth} />
            ))}
          </div>
        )}
        {proof && plan.you && t.ask?.proof && <Proof proof={t.ask.proof} all />}
        <div className="ta-line ta-row" role="group" aria-label="Main actions">
          {/* Under a question the panel asks, its recommended answer is the one main button. */}
          {plan.row.map((a, i) => button(a, i === 0 && !plan.follow.length))}
          {(plan.more.length > 0 || plan.cancel) && (
            <button type="button" className="btn g ta-btn" aria-expanded={more} onClick={() => setMore(!more)}>
              {more ? ACTIONS.less : ACTIONS.more}{more ? <ChevronUp aria-hidden="true" /> : <ChevronDown aria-hidden="true" />}
            </button>
          )}
        </div>
        {/* With both lines, each stands under the buttons it is about. */}
        {more && plan.moreHint && plan.hint && open !== 'nudge' && <p className="ta-hint">{plan.hint}</p>}
        {more && (
          <div className="ta-line ta-more" role="group" aria-label="More actions">
            {plan.more.map((a) => button(a))}
            {plan.cancel && button(plan.cancel)}
          </div>
        )}
        {form}
        {why.map((a) => (
          <Fragment key={a.why}>
            <p className="ta-why">
              <Info aria-hidden="true" />
              <span>
                {a.why}
                {a.link && <>{' '}<a href={a.link.href} target="_blank" rel="noopener noreferrer">{a.link.label}</a></>}
              </span>
            </p>
            {a.source && <p className="ta-source">{a.source}</p>}
          </Fragment>
        ))}
        {more && plan.moreHint && open !== 'nudge' && <p className="ta-hint">{plan.moreHint}</p>}
        {error && <p className="ta-why nudge-refused" role="alert">{error}</p>}
        {/* Where a send goes, once: not while a reason above already says it, nor under an open note (it has its own). */}
        {/* Not under a question the panel asks (design A): its line already says where the Merge went. */}
        {plan.hint && !(more && plan.moreHint) && open !== 'nudge' && why.length === 0 && !error && !plan.follow.length && <p className="ta-hint">{plan.hint}</p>}
      </div>
    </Panel>
  )
}
