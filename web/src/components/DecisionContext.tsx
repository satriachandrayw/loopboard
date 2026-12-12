import type { ReactNode } from 'react'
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

// Blocks split on blank lines: a block whose lines are all `- ` items is a list, any other a paragraph
// keeping its line breaks.
function LightText({ text }: { text: string }) {
  const blocks = text.split(/\n\s*\n/).map((b) => b.split('\n').filter((l) => l.trim())).filter((b) => b.length)
  return (
    <>
      {blocks.map((lines, i) => lines.every((l) => BULLET.test(l)) ? (
        <ul key={i}>{lines.map((l, j) => <li key={j}>{inline(l.replace(BULLET, ''))}</li>)}</ul>
      ) : (
        <p key={i}>{lines.map((l, j) => <span key={j}>{j > 0 && <br />}{inline(l.trim())}</span>)}</p>
      ))}
    </>
  )
}

// A decision's context, shown above its answer controls: why it is asked, what each option means and where it
// came from. A context drafted afterwards from the chat carries a visible mark and its source line. No context
// says so; nothing is ever made up here.
export default function DecisionContext({ decision: d }: { decision: Decision }) {
  const text = d.context?.trim() ?? ''
  return (
    <section className="dctx" aria-label={CONTEXT_HEADING}>
      <div className="dctx-h">
        <span>{CONTEXT_HEADING}</span>
        {text && d.context_drafted && <span className="dctx-mark">{CONTEXT_DRAFTED}</span>}
      </div>
      {text ? <div className="dctx-body"><LightText text={text} /></div> : <p className="dctx-none">{CONTEXT_NONE}</p>}
      {text && d.context_source && <p className="dctx-src">{`${CONTEXT_SOURCE_LABEL}: ${d.context_source}`}</p>}
    </section>
  )
}
