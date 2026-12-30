import type { ReactNode } from 'react'
import AskedIn from './AskedIn'
import QuestionLink from './QuestionLink'
import { CONTEXT_DRAFTED, CONTEXT_HEADING, CONTEXT_NONE, CONTEXT_SOURCE_LABEL } from '../decisionCopy'
import type { Decision } from '../types'

// Inline light Markdown: **bold** and `code`. Everything else is text (React escapes it), never HTML.
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).filter(Boolean).map((part, i) => {
    if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) return <strong key={i}>{part.slice(2, -2)}</strong>
    if (part.length > 2 && part.startsWith('`') && part.endsWith('`')) return <code key={i}>{part.slice(1, -1)}</code>
    return part
  })
}

const BULLET = /^\s*[-*]\s+/

// Runs of `- ` lines are lists; the other lines are paragraphs (a blank line starts a new one, a single line
// break is kept). A list may follow a paragraph line directly, with no blank line between.
function LightText({ text }: { text: string }) {
  const blocks: { list: boolean; lines: string[] }[] = []
  let gap = true
  for (const raw of text.split('\n')) {
    if (!raw.trim()) {
      gap = true
      continue
    }
    const list = BULLET.test(raw)
    const last = blocks[blocks.length - 1]
    if (last && !gap && last.list === list) last.lines.push(list ? raw.replace(BULLET, '') : raw.trim())
    else blocks.push({ list, lines: [list ? raw.replace(BULLET, '') : raw.trim()] })
    gap = false
  }
  return (
    <>
      {blocks.map((b, i) => b.list ? (
        <ul key={i}>{b.lines.map((l, j) => <li key={j}>{inline(l)}</li>)}</ul>
      ) : (
        <p key={i}>{b.lines.map((l, j) => <span key={j}>{j > 0 && <br />}{inline(l)}</span>)}</p>
      ))}
    </>
  )
}

// A decision's context, shown above its answer controls: why it is asked, what each option means and where it
// came from. A context drafted afterwards from the chat carries a visible mark and its source line. No context
// says so; nothing is ever made up here. Where the decision was asked shows as the source line when known.
// `here`: the task whose page this is; its own questions name their link in the Decisions panel beside it.
export default function DecisionContext({ decision: d, here }: { decision: Decision; here?: string }) {
  const text = d.context?.trim() ?? ''
  return (
    <section className="dctx" aria-label={CONTEXT_HEADING}>
      <div className="dctx-h">
        <span>{CONTEXT_HEADING}</span>
        {text && d.context_drafted && <span className="dctx-mark">{CONTEXT_DRAFTED}</span>}
      </div>
      {text ? <div className="dctx-body"><LightText text={text} /></div> : <p className="dctx-none">{CONTEXT_NONE}</p>}
      {/* Where it was asked, when known, replaces the source line the context carried (a chat's title, often stale). */}
      {!d.asked_in && text && d.context_source && <p className="dctx-src">{`${CONTEXT_SOURCE_LABEL}: ${d.context_source}`}</p>}
      <AskedIn decision={d} />
      {(!here || d.task_key !== here) && <QuestionLink decision={d} />}
    </section>
  )
}
