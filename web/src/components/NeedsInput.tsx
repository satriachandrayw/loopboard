import { taskHref } from '../format'
import { answerPlace, changePage } from '../sourceWords'
import type { NeedsInputAsk } from '../types'

// `owner/app#238` -> `app#238`.
const shortRef = (ref: string) => {
  const at = ref.lastIndexOf('#')
  return at > 0 ? `${ref.slice(0, at).split('/').pop()}#${ref.slice(at + 1)}` : ref
}

const external = (href: string, text: string) => <a className="ni-where" href={href} target="_blank" rel="noreferrer">{text}</a>

// Where to answer: the task's answer box, the PR, or the item that asks. An item with no web address
// (an Orca item) is named, not linked; its task key stays the link.
function Where({ ask, here }: { ask: NeedsInputAsk; here: boolean }) {
  if (ask.kind === 'question') {
    if (!here) return <a className="ni-where" href={taskHref(ask.task_key)}>Answer on the task</a>
    const jump = () => document.querySelector('.box.ans')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    return <button type="button" className="ni-where" onClick={jump}>Answer in the box above</button>
  }
  if (ask.kind === 'pr') {
    const href = ask.url ?? changePage(ask.source, ask.ref ?? '')
    const text = `Review ${ask.ref ? shortRef(ask.ref) : 'the PR'}`
    return href ? external(href, text) : <span className="ni-where">{text}</span>
  }
  const text = `Answer in ${answerPlace(ask.source)}${ask.ref ? ` · ${ask.ref}` : ''}`
  return ask.url ? external(ask.url, text) : <span className="ni-where">{text}</span>
}

// What the "needs you" label (flag blocked_needs_input) stands for: each asking task, its question (or PR, or the
// item's ask) and one place to answer it. `here` is the task whose page this is (its key is not linked);
// `keys` false drops the task keys (a task's own card, where the key is the card's).
export default function NeedsInput({ asks, here, keys = true }: { asks: NeedsInputAsk[] | undefined; here?: string; keys?: boolean }) {
  if (!asks?.length) return null
  return (
    <ul className="needs-input" aria-label="Needs your input">
      {asks.map((a) => (
        <li key={`${a.task_key}:${a.kind}:${a.ref ?? ''}`}>
          <p className="ni-q">
            {keys && (a.task_key === here ? <span className="key">{a.task_key}</span>
              : <a className="key" href={taskHref(a.task_key)}>{a.task_key}</a>)}
            {keys && ' '}
            <span className="ni-text">{a.text}</span>
          </p>
          <Where ask={a} here={a.task_key === here} />
        </li>
      ))}
    </ul>
  )
}
