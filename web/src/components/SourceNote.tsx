import { sourceNoteText } from '../sourceNote'
import type { SourceStop } from '../types'

// Under a task's description: its text no longer follows its source, and the source is one tap away.
export default function SourceNote({ note }: { note: SourceStop }) {
  const { text, link } = sourceNoteText(note)
  return (
    <p className="td-source">
      <span>{text}</span>
      {note.item.url
        ? <a href={note.item.url} target="_blank" rel="noopener noreferrer">{`Open ${link}`}</a>
        : <span className="td-source-ref">{link}</span>}
    </p>
  )
}
