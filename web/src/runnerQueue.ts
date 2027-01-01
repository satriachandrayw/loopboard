// The runner queue's reads and rules (components/RunnerQueue.tsx renders them).
import { useCallback, useEffect, useState } from 'react'
import { apiGet, AuthError } from './api'
import type { SendKind } from './runnerQueueCopy'
import type { TaskMessagesResponse } from './types'

// The queue of a task: what was sent back and who would get a new message. `on` false makes no read (a task
// no agent or PR owns has no queue). `settled`: the first read answered (or failed), so the task page's actions do not
// show reasons from a queue still on its way.
export function useQueue(taskKey: string, on = true) {
  const k = encodeURIComponent(taskKey)
  const [data, setData] = useState<TaskMessagesResponse | null>(null)
  const [read, setRead] = useState<string | null>(null)
  const [needsAuth, setNeedsAuth] = useState(false)
  const load = useCallback(async () => {
    if (!on) return
    try {
      setData(await apiGet<TaskMessagesResponse>(`/api/tasks/${k}/messages`))
    } catch (e) {
      if (e instanceof AuthError) setNeedsAuth(true)
    } finally {
      setRead(k)
    }
  }, [k, on])
  useEffect(() => { void load() }, [load])
  const q = data && !Array.isArray(data) ? data : null
  return { q, load, needsAuth, setNeedsAuth, settled: !on || read === k }
}

export const REVIEW_KINDS: SendKind[] = ['merge', 'send_back', 'close']
// What the nudge box replaces on the task page while it is switched on (design F § The nudge).
export const NUDGE_REPLACES: SendKind[] = ['send_back', 'revise']

// What the owner may send. An open PR waiting on him: Merge, Send back and Close first; the task's own actions when
// an agent owns it. Ask to validate goes to whoever would get the task's messages: its agent, else the review's runner.
// `part`: `review` the PR row's three, `task` the rest (the actions panel of the task page), `all` both; `menu` the
// task's own actions left beside the nudge box (Ask to validate, Cancel), in the Details sheet.
// A task with no agent record (the bump box's `unlinked`) takes only the nudge: the rest needs a record to act on.
export function queueKinds(q: TaskMessagesResponse, part: 'all' | 'task' | 'review' | 'menu' = 'all'): SendKind[] {
  const runner = !!q.runner && !q.unlinked
  // Of a source on the gateway only what it said it takes; the review may go to another one than the rest.
  const takes = (said: string[] | undefined) => (k: SendKind) => !said || said.includes(k)
  const mine = takes(q.declared)
  const all: SendKind[] = q.review
    ? [...REVIEW_KINDS.filter(takes(q.review.declared)), ...(['validate', ...(runner ? ['revise', 'cancel'] : [])] as SendKind[]).filter(mine)]
    : runner ? (['validate', 'send_back', 'revise', 'cancel'] as SendKind[]).filter(mine) : []
  if (part === 'all') return all
  if (part === 'review') return q.review ? all.filter((x) => REVIEW_KINDS.includes(x)) : []
  const task = q.review ? all.filter((x) => !REVIEW_KINDS.includes(x)) : all
  return part === 'menu' ? task.filter((x) => !NUDGE_REPLACES.includes(x)) : task
}

// Whether a queue has anything to show at all (the bump box: an agent no runner reaches says why).
export const queueShown = (q: TaskMessagesResponse | null): q is TaskMessagesResponse =>
  !!q && !!(q.runner || q.tracked_only || q.review || q.no_runner || q.declared?.length || q.messages.length > 0)


// The task page's actions panel shows only when it holds something: an action this session may send, what was
// already sent, or (an item tracked only) the link to answer at its source. A bare caption is not rendered.
export const actionsShown = (q: TaskMessagesResponse | null): q is TaskMessagesResponse =>
  queueShown(q) && (q.messages.length > 0 || (q.can_send && queueKinds(q, 'task').length > 0)
    || (q.tracked_only && !q.review && !!q.source_url))

// With the nudge on, the Details sheet's queue panel shows on the same terms, with the actions the nudge left.
export const menuShown = (q: TaskMessagesResponse | null): q is TaskMessagesResponse =>
  queueShown(q) && (q.messages.length > 0 || (q.can_send && queueKinds(q, 'menu').length > 0))
