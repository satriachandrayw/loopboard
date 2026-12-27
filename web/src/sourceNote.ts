// The words of a task whose text no longer follows its source (issue #13): a person's edit or the rewrite tool made
// the board's text its own, so the next sync keeps it. The page says so next to the description, with the source's link.
import { itemKind } from './sourceWords'
import type { SourceStop } from './types'

const DAY = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short', year: 'numeric' })

export function sourceNoteText(note: SourceStop): { text: string; link: string } {
  const kind = itemKind(note.item.source, note.item.kind)
  const how = note.by === 'rewrite' ? 'Rewritten' : 'Edited'
  const text = `${how} on the board on ${DAY.format(new Date(note.at * 1000))}, so it no longer follows its ${kind}.`
    + (note.by === 'rewrite' ? ' The original text is in the activity.' : '')
  return { text, link: `${kind}${note.item.external_id ? ` ${note.item.external_id}` : ''}` }
}
