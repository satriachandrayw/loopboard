import { agoWords } from '../brief'
import { nowSeconds } from '../format'
import type { Ask } from '../types'

const SHOWN = 4 // in a list row; the task page (`all`) shows every one

// What he needs to answer "Is it?" (loopboard#105): what should be true now, what the agent said about it and what
// proves it. Nothing is made up: with no document linked and no word from the agent it says exactly that.
export default function Proof({ proof, all = false, now = nowSeconds() }: {
  proof: NonNullable<Ask['proof']>; all?: boolean; now?: number
}) {
  const shown = all ? proof.criteria : proof.criteria.slice(0, SHOWN)
  const more = proof.criteria.length - shown.length
  return (
    <dl className="proof">
      {proof.criteria.length > 0 && (
        <div>
          <dt>Should be true now</dt>
          <dd>
            <ul>{shown.map((c, i) => <li key={i}>{c}</li>)}</ul>
            {more > 0 && <span className="proof-none">{`and ${more} more on the task`}</span>}
          </dd>
        </div>
      )}
      {proof.check && (
        <div>
          <dt>One check at the end</dt>
          <dd>{proof.check}</dd>
        </div>
      )}
      <div>
        <dt>What the agent said</dt>
        <dd>{proof.note ? `${proof.note.text} (${agoWords(now - proof.note.at)})` : <span className="proof-none">Nothing written here</span>}</dd>
      </div>
      <div>
        <dt>Proof</dt>
        <dd>
          {proof.links.length === 0 ? <strong>No proof is linked</strong> : (
            <ul>
              {proof.links.map((l) => (
                <li key={l.ref}>{/^https?:\/\//.test(l.ref)
                  ? <a href={l.ref} target="_blank" rel="noopener noreferrer">{`${l.title || l.ref} ↗`}</a> : l.title || l.ref}</li>
              ))}
            </ul>
          )}
        </dd>
      </div>
    </dl>
  )
}
