// The bump box (issue #30): where the work of a task no runner reaches stands at its source (components/NudgeBox.tsx).
import { agoWords } from './brief'
import { nowSeconds } from './format'
import { NUDGE } from './runnerQueueCopy'
import { statusAt } from './sourceWords'
import type { SourceStatus, TaskMessagesResponse } from './types'

// Where the work stands at its source, in one line; null while the bump is off (no `source_status` key).
export function sourceLine(q: Pick<TaskMessagesResponse, 'source_status'>, now = nowSeconds()): string | null {
  if (!('source_status' in q) || q.source_status === undefined) return null
  const s: SourceStatus | null = q.source_status
  if (!s) return NUDGE.noSource
  const where = `${statusAt(s.source)} ${s.ref}`
  const word = s.status.replace(/[-_]+/g, ' ').trim()
  const status = word ? word[0].toUpperCase() + word.slice(1) : s.category
  return NUDGE.sourceStatus(where, status, s.synced_at ? agoWords(now - s.synced_at) : null)
}
