// A task's activity row in plain words (issue #12): what changed ("Status: todo → in progress"), the text a
// person wrote (runner messages, agent replies, decision answers) and who did it.
import { codeName } from './decisionCopy'
import { activityText, fmtWib } from './format'
import { notSentShort } from './paperNote'
import type { ActivityRow, Decision } from './types'

export interface ActivityText {
  label?: string
  body: string
}

export interface ActivityLine {
  // The headline; empty when the row is only field changes.
  what: string
  // Where the headline points (the linked item), if anywhere.
  href?: string
  changes: string[]
  texts: ActivityText[]
  by: string | null
}

const NAMES: Record<string, string> = {
  github: 'GitHub', kanban: 'Kanban', orca: 'Orca', hermes: 'Hermes', paperclip: 'Paperclip', ci: 'CI',
  loopboard: 'Loopboard', telegram: 'Telegram',
}
// Loopboard's own jobs, by the actor name they write events as.
const SYSTEM: Record<string, string> = {
  cron: 'Loopboard', migration: 'Loopboard (migration)', 'work-type': 'Loopboard (work type)',
  'auto-file': 'Loopboard (auto-filing)', 'filing-format': 'Loopboard (format check)',
}

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

function words(name: string): string {
  const out = name.split(/[-_\s]+/).filter(Boolean).map((w) => NAMES[w.toLowerCase()] ?? w)
  return out.length ? cap(out.join(' ')) : name
}

// `human:jo` -> you, `agent:hermes` -> Hermes, `source:github` -> GitHub.
export function personName(w: string | null | undefined): string {
  if (!w) return 'nobody'
  if (w.startsWith('human:')) return 'you'
  const i = w.indexOf(':')
  return words(i >= 0 ? w.slice(i + 1) : w)
}

// Who wrote a progress line, as a name tag: `helper` -> Helper, `agent:coder` -> Coder; the owner is You.
export function runnerName(by: string): string {
  if (by.includes('@') || by.startsWith('human:')) return 'You'
  return personName(by)
}

// Who wrote an event: the signed-in owner (an email) is you; `github-sync-1794502819` -> GitHub sync.
export function actorName(actor: string | null | undefined): string | null {
  if (!actor) return null
  if (actor.includes('@')) return 'you'
  if (/^(human|agent|source):/.test(actor)) return personName(actor)
  const name = actor.replace(/-\d{6,}$/, '')
  return SYSTEM[name] ?? words(name)
}

const ITEM_KIND: Record<string, string> = {
  github: 'GitHub PR', 'github-issues': 'GitHub issue', kanban: 'Kanban card', orca: 'Orca item',
  paperclip: 'Paperclip issue', 'hermes-asks': 'Hermes ask', asks: 'Ask', 'hermes-threads': 'Hermes thread',
}

const LABELS: Record<string, string> = {
  status: 'Status', status_category: 'Status', raw_status: 'Source status', waiting_on: 'Waiting on', owner: 'Owner',
  epic_key: 'Epic', summary: 'Title', title: 'Title', description: 'Description', done_when: 'Done when',
  goal: 'Goal', type: 'Type', priority: 'Priority', refs: 'Refs', labels: 'Labels', question: 'Question',
  answer_how: 'How to answer', reply_code: 'Reply code', ask_kind: 'Ask kind', not_before: 'Not before',
  work_kind: 'Work kind', change_type: 'Change type', merged_at: 'Merged', live_at: 'Live', filing: 'Filing',
  next_step: 'Next step', blocked_reason: 'Blocked reason', url: 'Link', closes: 'Closes', named_key: 'Named key',
}
// Long text: the row says "changed" and shows the new text below, clamped.
const LONG = new Set(['description', 'done_when', 'goal', 'question', 'answer_how', 'next_step', 'blocked_reason'])
const PEOPLE = new Set(['waiting_on', 'owner'])
const TIMES = new Set(['merged_at', 'live_at', 'not_before'])
const WORDS = new Set(['status', 'status_category', 'raw_status', 'ask_kind', 'work_kind', 'change_type', 'filing'])
// Bookkeeping that says nothing a person needs, or meta keys read on their own below.
const SKIP = new Set([
  'change_type_source', 'change_type_confidence', 'last_activity_at', 'project_id', 'epic_id', 'task_id',
  'text_from_source', 'from_source', 'merged_from', 'why', 'auto', 'score', 'reasons', 'via_script', 'text_changed',
  'likely_duplicate_of', 'key', 'task_key', 'claimed_by', 'change_scope', 'follows',
])

// What a merged PR changes, in words, when it has nothing to release (#46).
const SCOPE_WORDS: Record<string, string> = { docs: 'docs', tests: 'tests', docs_tests: 'docs and tests' }

type FromTo = { from: unknown; to: unknown }
const isFromTo = (v: unknown): v is FromTo =>
  !!v && typeof v === 'object' && !Array.isArray(v) && 'from' in v && 'to' in v

const same = (a: unknown, b: unknown) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null)

function fmt(field: string, v: unknown): string {
  if (field === 'epic_key') return typeof v === 'string' && v ? v : 'no epic'
  if (v === null || v === undefined || v === '') return 'none'
  if (Array.isArray(v)) return v.length ? v.join(', ') : 'none'
  if (PEOPLE.has(field) && typeof v === 'string' && /^(human|agent|source):/.test(v)) return personName(v)
  if (TIMES.has(field) && typeof v === 'number') return fmtWib(v)
  if (WORDS.has(field) && typeof v === 'string') return v.replaceAll('_', ' ')
  if (typeof v === 'boolean') return v ? 'yes' : 'no'
  return String(v)
}

const str = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)

// A merged PR with nothing to release (#46): say why it counts as finished, in place of its "Live" line.
function noRelease(p: Record<string, unknown>, out: ActivityLine) {
  const scope = isFromTo(p.change_scope) ? p.change_scope.to : p.change_scope
  const live = isFromTo(p.live_at) ? p.live_at.to : p.live_at
  if (typeof scope !== 'string' || !SCOPE_WORDS[scope] || !live) return
  const at = out.changes.findIndex((c) => c.startsWith('Live:'))
  if (at >= 0) out.changes.splice(at, 1)
  out.changes.push(`Done: it only changes ${SCOPE_WORDS[scope]}, so nothing waits for a release`)
}

// One line per changed field; long text goes to `texts`.
function fieldChanges(p: Record<string, unknown>, out: ActivityLine) {
  for (const [field, v] of Object.entries(p)) {
    if (SKIP.has(field)) continue
    const label = LABELS[field] ?? cap(field.replaceAll('_', ' '))
    const known = isFromTo(v)
    if (known && same(v.from, v.to)) continue
    const to = known ? v.to : v
    if (LONG.has(field)) {
      out.changes.push(`${label}: ${to == null || to === '' ? 'removed' : 'changed'}`)
      if (str(to)) out.texts.push({ label, body: to as string })
    } else {
      out.changes.push(known ? `${label}: ${fmt(field, v.from)} → ${fmt(field, to)}` : `${label}: changed to ${fmt(field, to)}`)
    }
  }
  // One text sits right under its own "changed" line, so it needs no label again.
  if (out.texts.length === 1) out.texts = [{ body: out.texts[0].body }]
  if (p.text_changed) out.changes.push('Text: changed')
  // A rewrite (or a person's edit) that stops the task following its source's text.
  const tfs = p.text_from_source
  if (isFromTo(tfs) && tfs.from && !tfs.to) out.changes.push('Text: no longer follows its source')
  if ('likely_duplicate_of' in p) {
    const d = p.likely_duplicate_of
    out.changes.push((isFromTo(d) ? d.to : d) ? 'Flagged as a possible duplicate' : 'No longer flagged as a possible duplicate')
  }
  noRelease(p, out)
  // Why it changed, on the last line: a move of the epic, auto-filing, a merge, the source's own text.
  const why = str(p.why) ?? (p.auto ? 'filed automatically' : null)
  if (why && out.changes.length) out.changes[out.changes.length - 1] += ` (${why})`
  if (str(p.merged_from)) out.changes.push(`Merged in ${p.merged_from}`)
  if (str(p.from_source)) out.changes.push('From the source’s text')
  if (str(p.claimed_by)) out.changes.push(`Claimed by ${p.claimed_by}`)
}

// The rewrite tool's rows (worker/scripts/rewrite_text.py, issue #13): each text field's old value rides in the row,
// so the original text stays readable from the page after a rewrite, and the undo says the original is back.
const TEXT_FIELDS: Record<string, string> = { goal: 'goal', description: 'description', done_when: 'done when' }

export interface Rewrite {
  line: string
  detail: string[]
  // The undo's row: its detail is the rewrite it removed.
  undo: boolean
}

export function rewriteOf(payload: Record<string, unknown> | null | undefined): Rewrite | null {
  const p = payload ?? {}
  const via = typeof p.via_script === 'string' ? p.via_script : ''
  if (via !== 'rewrite_text' && via !== 'rewrite_text undo') return null
  const undo = via === 'rewrite_text undo'
  const detail: string[] = []
  for (const [field, word] of Object.entries(TEXT_FIELDS)) {
    const v = p[field]
    if (!isFromTo(v) || same(v.from, v.to)) continue
    detail.push(`${undo ? `Removed rewrite of the ${word}` : `Original ${word}`}: ${str(v.from) ?? 'none'}`)
  }
  const tfs = p.text_from_source
  if (isFromTo(tfs) && !!tfs.from !== !!tfs.to) detail.push(tfs.to ? 'It follows its source again.' : 'It no longer follows its source.')
  return { line: undo ? 'Rewrite undone · original text back' : 'Text rewritten · original kept', detail, undo }
}

// What a source's item is called: `kanban` -> Kanban card.
export const itemKind = (source: string): string => ITEM_KIND[source] ?? `${words(source)} item`

// A task's origin (`<source>:<external id>`): an Orca item reads in plain words (#9), anything else as stored.
function originName(origin: string): string {
  const m = /^orca:(?:[^#/]+#)?(\d+)(\/.+)?$/.exec(origin)
  return m ? `Orca item ${m[1]}${m[2] ? ', worker' : ''}` : origin
}

function itemName(row: Extract<ActivityRow, { type: 'event' }>): string | null {
  const it = row.item
  if (!it) return null
  const kind = itemKind(it.source)
  const ref = it.external_id ? ` ${it.external_id}` : ''
  return `${kind}${ref}${it.title ? `: ${it.title}` : ''}`
}

const DECISION_VERB: Record<string, string> = {
  open: 'asked', answered: 'answered', picked_up: 'picked up', done: 'done', failed: 'failed', moot: 'closed as moot',
  canceled: 'canceled', expired: 'expired',
}

function decisionLine(d: Decision & { type: 'decision' }): ActivityLine {
  const verb = DECISION_VERB[d.status] ?? d.status.replaceAll('_', ' ')
  const texts: ActivityText[] = [{ label: 'Question', body: d.question }]
  if (str(d.answer)) texts.push({ label: 'Answer', body: d.answer as string })
  if (str(d.outcome_evidence)) texts.push({ label: 'Outcome', body: d.outcome_evidence as string })
  return { what: `Decision ${codeName(d.reply_code, d.answer_at)} ${verb}`, changes: [], texts, by: actorName(d.answered_by) }
}

export function describeActivity(row: ActivityRow): ActivityLine {
  if (row.type === 'decision') return decisionLine(row as Decision & { type: 'decision' })
  // A runner's progress line reads as the runner's own text.
  if (row.type === 'progress') return { what: row.text, changes: [], texts: [], by: runnerName(row.by) }
  const p = (row.payload ?? {}) as Record<string, unknown>
  const out: ActivityLine = { what: '', changes: [], texts: [], by: actorName(row.actor) }
  const item = itemName(row)
  if (item && row.item?.url) out.href = row.item.url
  switch (row.kind) {
    case 'task.created':
      out.what = 'Task created'
      if (str(p.origin)) out.changes.push(`From ${originName(String(p.origin))}`)
      // A question's task made in its card's project, not the asking chat's (#54).
      if (str(p.why) && str(p.project_key)) out.changes.push(`In ${p.project_key} (${p.why})`)
      break
    case 'task.status_changed': {
      const reason = str(p.reason)
      out.changes.push(`Status: ${p.from ? fmt('status', p.from) : 'changed'} → ${fmt('status', p.to)}${reason ? ` (${reason})` : ''}`)
      break
    }
    case 'task.updated':
      fieldChanges(p, out)
      if (!out.changes.length && !out.texts.length) out.what = 'Task updated'
      break
    case 'task.done_confirmed':
      out.what = p.over_links ? 'Confirmed done, over its open links' : 'Confirmed done'
      break
    case 'task.merged':
      out.what = str(p.into) ? `Merged into ${p.into}` : 'Task merged'
      break
    case 'task.moved':
      out.changes.push(`Key: ${p.from} → ${p.to}${str(p.to_project) ? ` (moved to project ${p.to_project}` +
        `${str(p.why) ? `: ${p.why}` : ''})` : ''}`)
      break
    case 'item.created':
      out.what = item ? `New ${item}` : 'New work'
      noRelease(p, out)
      break
    case 'item.linked':
      out.what = item ? `Linked ${item}` : 'Linked work'
      if (p.merge && str(p.from_task_key)) out.changes.push(`Moved here from ${p.from_task_key}`)
      if (p.auto) out.changes.push('Filed automatically')
      break
    case 'item.unlinked':
      out.what = item ? `Unlinked ${item}` : 'Unlinked work'
      break
    case 'item.filed':
      out.what = p.filing === 'ignored' ? (item ? `Ignored ${item}` : 'Ignored work') : item ? `Filed ${item}` : 'Filed work'
      if (str(p.claimed_by)) out.changes.push(`Claimed by ${p.claimed_by}`)
      break
    case 'item.updated':
      out.what = item ?? 'Linked work updated'
      fieldChanges(p, out)
      break
    case 'item.deployed':
      out.what = item ? `${item} went live` : 'Deployed'
      break
    case 'stall.started':
      out.what = 'Marked stalled'
      break
    case 'stall.cleared':
      out.what = 'No longer stalled'
      break
    case 'doc_links.replaced': {
      out.what = 'Doc links changed'
      const added = Array.isArray(p.added) ? p.added : []
      const removed = Array.isArray(p.removed) ? p.removed : []
      if (added.length) out.changes.push(`Added: ${added.join(', ')}`)
      if (removed.length) out.changes.push(`Removed: ${removed.join(', ')}`)
      break
    }
    case 'task.message_queued':
      out.what = activityText(row.kind, p)
      if (str(p.pr)) out.changes.push(`PR: ${p.pr}`)
      if (str(row.message?.text)) out.texts.push({ body: row.message!.text as string })
      break
    case 'task.message_delivered':
      out.what = activityText(row.kind, p)
      if (str(p.evidence) && !str(p.link)) out.texts.push({ label: 'Note', body: p.evidence as string })
      break
    case 'task.message_not_sent':
      out.what = ['Not sent', notSentShort(p.reason)].filter(Boolean).join(': ')
      break
    case 'task.message_acted':
      out.what = str(p.reply) ? 'Agent replied' : 'Agent acted on it'
      if (str(p.reply)) out.texts.push({ body: p.reply as string })
      else if (str(p.evidence)) out.texts.push({ label: 'Note', body: p.evidence as string })
      break
    default:
      out.what = activityText(row.kind, p)
  }
  return out
}
