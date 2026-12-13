import { recommendedLine } from '../decisionCopy'
import { optionIndex } from '../decisionPick'
import type { Decision } from '../types'
import { AnswerTag, RecommendedTag } from './DecisionTags'

// A decision's options, read-only: the agent's pick tagged Recommended and, once answered, the option he chose
// tagged Your answer (so going against the pick is plain to see). A pick with no options is a line of its own.
// An agent's answer and an answer in his own words tag nothing: the answer line below shows them.
export default function DecisionOptions({ decision: d }: { decision: Decision }) {
  const options = d.options ?? []
  if (options.length === 0) return d.pick ? <p className="s rec-text">{recommendedLine(d.pick)}</p> : null
  const rec = optionIndex(options, d.pick)
  const byAgent = (d.answered_by ?? '').startsWith('agent:')
  const chosen = d.status === 'open' || byAgent ? null : optionIndex(options, d.answer)
  return (
    <ul className="options">
      {options.map((o, i) => (
        <li key={o} className={i === rec ? 'recommended' : undefined}>
          {o}
          {i === rec && <>{' '}<RecommendedTag /></>}
          {i === chosen && <>{' '}<AnswerTag /></>}
        </li>
      ))}
    </ul>
  )
}
