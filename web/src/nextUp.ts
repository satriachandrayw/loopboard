import { nowSeconds, taskHref } from './format'
import { answerWhere } from './sourceWords'
import type { NextUp } from './types'
import { waitTail } from './waitLabel'

// `owner/app#238` -> `app#238`.
const shortRef = (ref: string) => {
  const at = ref.lastIndexOf('#')
  return at > 0 ? `${ref.slice(0, at).split('/').pop()}#${ref.slice(at + 1)}` : ref
}

export interface NextUpLine { text: string; href: string; external: boolean }

// The epic's Next step as one short line: what to do, the task's key and its goal (or summary, or the question
// asked), and where it links: the task (its answer box), the PR, or the item that asks.
// `said`: the questions the page already shows (the epic page, loopboard#57: under its task's row, in the Decisions
// panel or in the brief's list): Next then names the task and where to answer, not the question again.
export function nextUpLine(n: NextUp, said?: Set<string>, now = nowSeconds()): NextUpLine {
  const task = taskHref(n.task_key)
  const go = (text: string, url?: string | null): NextUpLine =>
    url ? { text, href: url, external: true } : { text, href: task, external: false }
  if (n.wait) return go(`${n.task_key} waits, ${waitTail(n.wait, now)}: ${n.title}`)
  if (n.kind === 'in_progress') return go(`${n.task_key} in progress: ${n.title}`)
  if (n.kind === 'todo') return go(`${n.task_key} is next to do: ${n.title}`)
  const a = n.ask
  if (a?.kind === 'pr') return go(`Review ${a.ref ? shortRef(a.ref) : 'the PR'} for ${n.task_key}: ${n.title}`, a.url)
  if (a?.kind === 'input' || a?.kind === 'card' || a?.kind === 'assigned') {
    const where = answerWhere(a.source)
    const shown = said?.has((a.text ?? n.title).trim())
    return go(`Answer ${n.task_key}${where ? ` ${where}` : ''}${shown ? '' : `: ${a.text ?? n.title}`}`, a.url)
  }
  if (said?.has((a?.text ?? n.title).trim())) return go(`Answer the question on ${n.task_key}`)
  return go(`Answer ${n.task_key}: ${a?.text ?? n.title}`)
}
