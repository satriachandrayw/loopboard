import { RECOMMENDED, YOUR_ANSWER } from '../decisionCopy'

// The small tags on a decision's options. Words, not colours, so they read the same in light and dark and to a
// screen reader (inside a radio's label the tag becomes part of the radio's name).
export function RecommendedTag() {
  return <span className="rec-tag">{RECOMMENDED}</span>
}

export function AnswerTag() {
  return <span className="ans-tag">{YOUR_ANSWER}</span>
}
