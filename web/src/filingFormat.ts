// Filing format and change type copy (docs/design-filing-format.md; the worker's filing_format.LABELS says
// the same, and test_web_labels_mirror_the_worker_labels fails if they drift). The *_plain rules are the
// writing standard (docs/design-writing-standard.md). Change type is the kind of change the work makes; it is not the task's `type` (task or bug).
export const CHANGE_TYPES = ['enhancement', 'bug', 'tech-debt', 'chore', 'security'] as const
export type ChangeType = (typeof CHANGE_TYPES)[number]
export type ChangeClass = 'initiative' | 'operational'

export const CLASS_TEXT: Record<ChangeClass, string> = { initiative: 'Initiative', operational: 'Operational' }

export const SOURCE_TEXT: Record<string, string> = {
  label: 'from a label', commit_prefix: 'from the commit prefix', ai: 'set by AI', manual: 'set by hand',
}

// An AI value below this shows as unsure. Mirrors the worker's worktype.DECISIVE (test_web_and_worker_share_the_cut
// fails if they drift).
export const DECISIVE = 0.5

export const classOf = (t: string | null | undefined): ChangeClass | null =>
  t ? (t === 'enhancement' ? 'initiative' : 'operational') : null

export interface ChangeTyped {
  change_type?: string | null
  change_class?: string | null
  change_type_source?: string | null
  change_type_confidence?: number | null
}

export const isUnsure = (v: ChangeTyped) =>
  v.change_type_source === 'ai' && v.change_type != null && (v.change_type_confidence ?? 0) < DECISIVE

// `Operational · bug · from the commit prefix`, `Initiative · enhancement · set by AI (93%)`.
export function changeTypeTitle(v: ChangeTyped): string {
  if (!v.change_type) return 'No type yet'
  const cls = (v.change_class as ChangeClass | null) ?? classOf(v.change_type)
  const src = v.change_type_source ? SOURCE_TEXT[v.change_type_source] ?? v.change_type_source : ''
  const pct = v.change_type_source === 'ai' && v.change_type_confidence != null
    ? ` (${Math.round(v.change_type_confidence * 100)}%)` : ''
  return [cls ? CLASS_TEXT[cls] : null, v.change_type, `${src}${pct}`].filter(Boolean).join(' · ')
}

export const FORMAT_LABELS: Record<string, string> = {
  epic: 'No epic',
  summary: 'No summary: the description is the auto line',
  done_when: 'No done-when',
  owner: 'No owner',
  type: 'No type',
  goal: 'No goal',
  design: 'No design link',
  plan: 'No plan link',
  key: 'No [KEY-n] or closes link',
  goal_plain: 'Goal is not one short sentence',
  description_plain: 'Description is not 2-5 short plain sentences',
  done_plain: 'Done when is not 1-5 short outcomes',
  check: 'No one check at the end',
}

export interface FormatContext extends ChangeTyped {
  likely_duplicate_of?: string | null
}

export function formatLabel(code: string, v: FormatContext = {}): string {
  if (code === 'duplicate') {
    return `Likely duplicate of ${v.likely_duplicate_of ?? 'an older task'}: link recurring upkeep to its standing task`
  }
  if (code === 'type_unsure') {
    return `Type unsure: AI says ${v.change_type} (${Math.round((v.change_type_confidence ?? 0) * 100)}%)`
  }
  return FORMAT_LABELS[code] ?? code.replaceAll('_', ' ')
}

export const FORMAT_KINDS: ['task' | 'epic' | 'pr', string][] = [['task', 'Tasks'], ['epic', 'Epics'], ['pr', 'Pull requests']]

export const FORMAT_EMPTY = 'Everything open is filed in the format.'
