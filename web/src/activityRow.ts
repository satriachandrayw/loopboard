// One activity row as one line (task page F; the owner, 14 Dec 2026: "make the activity to be one-liner as possible").
// `line` is what the row shows, cut by CSS with an ellipsis; `detail` is what opens on a tap (and the pointer's title);
// `tag` names a person or an agent who wrote the row, null for system and connector rows (they get an icon).
// `wrap`: an answer the owner gave is never cut, so its row may wrap.
import { canReply, codeName } from './decisionCopy'
import { actorName, describeActivity, personName, rewriteOf, runnerName } from './activity'
import { isCardAnswerRow, messageWords, placeWords } from './cardAnswer'
import { isNudge } from './nudge'
import { checkReply, notSent, notSentShort, verdictLine } from './paperNote'
import { toolName, toTaskItself, UNLINKED_GOES } from './runnerQueueCopy'
import { CARRIED, plainItem, shortKind, sourceName } from './sourceWords'
import type { ActivityRow, MessageAbout, RecordKind, TaskLink } from './types'

export interface RowLine {
  line: string
  detail: string[]
  tag: string | null
  wrap: boolean
  href?: string
  // What the link in the opened row is called (`PR #5`), when there is one.
  name?: string
}

// A change or a request is named by its number when its id has one (`owner/repo#7`).
const numbered = (kind: RecordKind | undefined) => kind === 'change' || kind === 'request'
const REPO_NUM = /^(.+)#(\d+)$/

// How many repositories the task's pull requests come from: the row names the repository only when it is more than one.
export function prRepos(links: TaskLink[]): number {
  return new Set(links.filter((l) => l.kind === 'change').map((l) => REPO_NUM.exec(l.external_id)?.[1] ?? l.external_id)).size
}

function shortName(source: string, kind: RecordKind | undefined, externalId: string | null | undefined, repos: number): string {
  if (!externalId) return shortKind(source, kind)
  const m = numbered(kind) ? REPO_NUM.exec(externalId) : null
  return plainItem(source, externalId) ?? `${shortKind(source, kind)} ${m && repos <= 1 ? `#${m[2]}` : externalId}`
}

const toValue = (v: unknown) => (v && typeof v === 'object' && 'to' in v ? (v as { to: unknown }).to : v)
const join = (parts: (string | null | undefined)[]) => parts.filter((p) => p && p.trim()).join(' · ')

function tagOf(actor: string | null | undefined): string | null {
  if (!actor) return null
  if (actor.includes('@') || actor.startsWith('human:')) return 'You'
  if (actor.startsWith('agent:')) return personName(actor)
  return null
}

const DECISION_VERB: Record<string, string> = {
  open: 'asked', answered: 'answered', picked_up: 'picked up', done: 'done', failed: 'failed', moot: 'closed as moot',
  canceled: 'canceled', expired: 'expired',
}

const PROGRESS_KIND: Record<string, string> = { comment: 'Comment', report: 'Report', result: 'Result', blocked: 'Blocked' }

// A nudge (a runner-queue `comment`) is three one-line rows: `You` and its text, then `Delivered to <agent>`, then
// the agent's row `Acted · <reply>`. `agent` names the agent the task's links name; without it, the runner.
function nudgeLine(row: Extract<ActivityRow, { type: 'event' }>, agent: string | undefined): RowLine {
  const m = row.message!
  if (m.about) return aboutLine(row, m.about, agent)
  const p = (row.payload ?? {}) as Record<string, unknown>
  const text = m.text?.trim() ?? ''
  const runner = m.runner ? toolName(m.runner) : 'the agent'
  const who = agent || runner
  const said = (v: unknown) => (typeof v === 'string' && v.trim() ? v.trim() : null)
  // A note to Paperclip (loopboard#72): sent with a link to its comment, not sent and why, or the agent's reply.
  if (m.runner === CARRIED && row.kind === 'task.message_not_sent') {
    return { line: join(['Not sent', notSentShort(p.reason)]), detail: [notSent(said(p.reason)), `Note: ${text}`], tag: null, wrap: false }
  }
  if (m.runner === CARRIED && row.kind === 'task.message_delivered') {
    return { line: 'Sent to Paperclip', detail: [`Note: ${text}`], tag: null, wrap: false, href: said(p.link) ?? undefined, name: 'the comment' }
  }
  if (m.runner === CARRIED && row.kind === 'task.message_acted') {
    const reply = said(p.reply)
    return { line: join(['Replied', reply]), detail: [reply, `Note: ${text}`].filter((d): d is string => !!d), tag: said(p.reply_by) ?? who, wrap: false }
  }
  // One through the gateway that still waits, or did not go.
  if (m.source && row.kind === 'task.message_not_sent') {
    return { line: join(['Nudge not sent', messageWords(m.source).short(p.reason)]), detail: [messageWords(m.source).notSent(p.reason, said(p.evidence)), `Nudge: ${text}`], tag: null, wrap: false }
  }
  if (m.source && row.kind === 'task.message_waits') {
    return { line: 'Nudge still waits', detail: [messageWords(m.source).held(said(p.reason)) ?? '', `Nudge: ${text}`].filter(Boolean), tag: null, wrap: false }
  }
  if (row.kind === 'task.message_delivered') {
    return { line: join([`Delivered to ${who}`, said(p.evidence)]), detail: [`Nudge: ${text}`], tag: null, wrap: false }
  }
  if (row.kind === 'task.message_acted') {
    const reply = said(p.reply)
    return { line: join(['Acted', reply ?? said(p.evidence)]), detail: [reply, `Nudge: ${text}`].filter((d): d is string => !!d),
      tag: who, wrap: false }
  }
  // Only a human may send one, so the queued row is always the owner's. Opened, it says where it went and, until the
  // agent acted, what it waits for (the delivered and acted rows follow it in the log).
  // Where it went in plain words: the runner, or for a task with no agent record what happens to the note (issue #77);
  // never the record's id (loopboard#55).
  const target = said(p.target)
  const goes = toTaskItself(target) ? UNLINKED_GOES : target || m.source ? `Goes to ${runner}` : null
  const waits = m.acted_at ? null : m.not_sent_reason ? `Not sent: ${m.source ? messageWords(m.source).notSent(m.not_sent_reason) : notSent(m.not_sent_reason)}`
    : m.source && m.held_reason ? messageWords(m.source).held(m.held_reason)
    : m.runner === CARRIED && m.delivered_at ? 'Sent, waiting for a reply' : m.delivered_at ? `Delivered, waiting for ${who} to act` : 'Waiting to be delivered'
  return { line: join(['Nudge', text]), detail: [text, goes, waits].filter((d): d is string => !!d), tag: 'You', wrap: false }
}

// His answer to a question in words, or what he asked back about one (loopboard#130): his words, never the whole message.
function aboutLine(row: Extract<ActivityRow, { type: 'event' }>, about: MessageAbout, agent: string | undefined): RowLine {
  const p = (row.payload ?? {}) as Record<string, unknown>
  const what = about.kind === 'answer' ? 'Answer' : 'Message'
  const detail = [`Question: ${about.question}`]
  const reply = typeof p.reply === 'string' && p.reply.trim() ? p.reply.trim() : null
  const by = typeof p.reply_by === 'string' ? p.reply_by : agent ?? null
  if (row.kind === 'task.message_delivered') return { line: `${what} delivered`, detail: [`${what}: ${about.text}`, ...detail], tag: null, wrap: false }
  if (row.kind === 'task.message_acted') return { line: join(['Replied', reply]), detail: [...(reply ? [reply] : []), `${what}: ${about.text}`, ...detail], tag: by, wrap: false }
  if (row.kind === 'task.message_not_sent') return { line: `${what} not delivered`, detail: [notSent(p.reason as string), `${what}: ${about.text}`, ...detail], tag: null, wrap: false }
  if (row.kind === 'task.message_waits') return { line: `${what} still waits`, detail: [`${what}: ${about.text}`, ...detail], tag: null, wrap: false }
  return { line: join([about.kind === 'answer' ? 'Answered' : 'Asked back', about.text]), detail, tag: 'You', wrap: about.kind === 'answer' }
}

// His Ask to validate to a Paperclip agent (loopboard#111), step by step; the panel above has the whole answer.
function checkLine(row: Extract<ActivityRow, { type: 'event' }>): RowLine {
  const m = row.message!
  const p = (row.payload ?? {}) as Record<string, unknown>
  const said = (v: unknown) => (typeof v === 'string' && v.trim() ? v.trim() : null)
  if (row.kind === 'task.message_not_sent') {
    return { line: join(['Ask to validate not sent', notSentShort(p.reason)]), detail: [notSent(said(p.reason), m.kind)], tag: null, wrap: false }
  }
  if (row.kind === 'task.message_delivered') {
    return { line: 'Ask to validate sent to Paperclip', detail: [], tag: null, wrap: false, href: said(p.link) ?? undefined, name: 'the comment' }
  }
  if (row.kind === 'task.message_acted') {
    const reply = said(p.reply)
    return { line: join(['Checked', reply && (verdictLine(reply) ?? checkReply(reply))]), detail: reply ? [checkReply(reply)] : [], tag: said(p.reply_by), wrap: false }
  }
  return { line: join(['Asked to validate', m.text]), detail: [], tag: 'You', wrap: false }
}

// His answer to a question card (loopboard#73): queued, sent, not sent and why, or the agent's reply. The decision's own
// row beside it says what he answered, so these name it only when opened.
function cardAnswerLine(row: Extract<ActivityRow, { type: 'event' }>): RowLine {
  const p = (row.payload ?? {}) as Record<string, unknown>
  const detail = [`Your answer: ${row.message!.text?.trim() ?? ''}`]
  const words = placeWords(row.message!.source)
  const said = (v: unknown) => (typeof v === 'string' && v.trim() ? v.trim() : null)
  if (row.kind === 'task.message_not_sent') {
    return { line: join(['Answer not sent', words.short(p.reason)]), detail: [words.notSent(p.reason, said(p.evidence)), ...detail], tag: null, wrap: false }
  }
  if (row.kind === 'task.message_waits') {
    return { line: 'Answer still waits', detail: [words.held(p.reason as string) ?? '', ...detail].filter(Boolean), tag: null, wrap: false }
  }
  if (row.kind === 'task.message_delivered') {
    return { line: words.sent, detail, tag: null, wrap: false, href: said(p.link) ?? undefined, name: 'the question' }
  }
  if (row.kind === 'task.message_acted') {
    const reply = said(p.reply)
    return { line: join(['Replied', reply]), detail: [...(reply ? [reply] : []), ...detail], tag: said(p.reply_by), wrap: false }
  }
  return { line: words.queued, detail, tag: 'You', wrap: false }
}

// `said`: the open questions the page already shows (the epic page, loopboard#57): a row's line leaves such a question
// out (`D-12 asked`, `D-12 added`), so the page says it once. Opened, the row still shows it.
export function rowLine(row: ActivityRow, opts: { repos?: number; agent?: string; said?: Set<string> } = {}): RowLine {
  const r = lineOf(row, opts)
  const said = opts.said
  if (!said?.size) return r
  const line = r.line.split(' · ').filter((part) => !said.has(part.trim())).join(' · ')
  return line === r.line ? r : { ...r, line, detail: [...said].some((q) => r.line.includes(q)) && !r.detail.length ? [r.line] : r.detail }
}

function lineOf(row: ActivityRow, { repos = 1, agent }: { repos?: number; agent?: string } = {}): RowLine {
  if (row.type === 'progress') {
    // The runner's sentence as written, tagged with the runner's name; opened, it says where it was written.
    const name = shortName(row.source, row.item?.kind, row.external_id, repos)
    const where = `${PROGRESS_KIND[row.kind] ?? 'Line'} on ${join([name, row.item?.title])}`
    return { line: row.text, detail: [where], tag: runnerName(row.by), wrap: false, href: row.item?.url ?? undefined, name }
  }
  if (row.type === 'decision') {
    const answer = row.answer?.trim()
    const yours = actorName(row.answered_by) === 'you' || (!row.answered_by && !!row.answered_via && !!answer)
    // An answer that reached a source on the gateway reads as today's do; its own line says that it arrived.
    const verb = row.status === 'done' && row.answer_at?.gateway && yours ? DECISION_VERB.answered : DECISION_VERB[row.status] ?? row.status.replaceAll('_', ' ')
    const detail = [answer || row.status !== 'open' ? `Question: ${row.question}` : '',
      row.outcome_evidence?.trim() ? `Outcome: ${row.outcome_evidence.trim()}` : ''].filter(Boolean)
    // A question card he answered, here or there: `Paperclip OPS-1 done` beside `You` would read as Paperclip's own act.
    const card = yours && answer && row.status !== 'open' && !canReply(row.reply_code) && row.answer_at
      ? `Answered ${row.answer_at.ref}${row.answered_via === 'loopboard' ? '' : ` in ${sourceName(row.answer_at.source)}`}` : null
    return {
      line: join([card ?? `${codeName(row.reply_code, row.answer_at)} ${verb}`, answer || (row.status === 'open' ? row.question : null)]),
      detail, tag: yours ? 'You' : null, wrap: !!answer,
    }
  }
  if (isCardAnswerRow(row)) return cardAnswerLine(row as Extract<ActivityRow, { type: 'event' }>)
  if (row.type === 'event' && row.message?.kind === 'validate' && row.message.runner === CARRIED) return checkLine(row)
  if (row.type === 'event' && (row.kind === 'epic.question_answered' || row.kind === 'epic.question_asked')) {
    const e = (row.payload ?? {}) as Record<string, string>
    return { line: join([row.kind === 'epic.question_answered' ? 'Answered' : 'Asked back', e.text]), detail: [`Question: ${e.about}`], tag: 'You', wrap: true }
  }
  if (isNudge(row)) return nudgeLine(row as Extract<ActivityRow, { type: 'event' }>, agent)
  // A rewrite's row says so; opened, it shows the original text of each field it changed.
  const rewrite = row.kind === 'task.updated' ? rewriteOf(row.payload as Record<string, unknown> | null) : null
  if (rewrite) return { line: rewrite.line, detail: rewrite.detail, tag: null, wrap: false }
  const p = (row.payload ?? {}) as Record<string, unknown>
  const d = describeActivity(row)
  const texts = d.texts.map((t) => (t.label ? `${t.label}: ${t.body}` : t.body))
  const tag = tagOf(row.actor)
  const it = row.item
  if (it && row.kind.startsWith('item.')) {
    const name = shortName(it.source, it.kind, it.external_id, repos)
    const opened = numbered(it.kind) ? 'opened' : 'added'
    let head: string
    switch (row.kind) {
      case 'item.created': head = `${name} ${opened}`; break
      case 'item.linked': head = `${name} linked`; break
      case 'item.unlinked': head = `${name} unlinked`; break
      case 'item.filed': head = `${name} ${p.filing === 'ignored' ? 'ignored' : 'filed'}`; break
      case 'item.deployed': head = `${name} went live`; break
      default:
        head = toValue(p.live_at) && !d.changes.some((c) => c.startsWith('Done: it only changes ')) ? `${name} went live`
          : toValue(p.merged_at) || toValue(p.live_at) ? `${name} merged` : join([name, d.changes[0]])
    }
    const extra = row.kind === 'item.updated' && !toValue(p.live_at) && !toValue(p.merged_at) ? d.changes.slice(1) : d.changes
    return {
      line: join([head, it.title]), detail: [...extra.filter((c) => !c.startsWith('Merged:') && !c.startsWith('Live:')), ...texts],
      tag, wrap: false, href: it.url ?? undefined, name,
    }
  }
  return { line: join([d.what, ...d.changes, d.texts[0]?.body]), detail: texts, tag, wrap: false, href: d.href }
}
