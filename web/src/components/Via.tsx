import { itemName, sourceName } from '../sourceWords'

// The mark of a source that reports through the gateway: `Paperclip issue OPS-12, via gateway`. Only where he looks for a
// fault: a task's Links rows, where a question was asked, what became of an answer, and the Sources page. Once every source
// has moved it says nothing new: delete this file and its four uses.
export const VIA = 'via gateway'

// `name`: what the record is called here, when its row already says which tool it is in. `after`: something else stands before it.
export default function Via({ at, name, after = false }: { at: { source: string; ref?: string | null; url?: string | null }; name?: string; after?: boolean }) {
  const text = name ?? (at.ref ? itemName(at.source, at.ref) : sourceName(at.source))
  return (
    <span className="via">
      {after && ' · '}
      {at.url ? <a href={at.url} target="_blank" rel="noopener noreferrer">{`${text} ↗`}</a> : text}, {VIA}
    </span>
  )
}
