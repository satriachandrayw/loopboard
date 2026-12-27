// What the Worker adds to a record of today's sources (worker/src/loopboard/kinds.py `for_screen`), for fixtures that name
// only the source. worker/tests/test_kinds.py keeps the table equal.
import type { RecordKind } from '../types'

type Said = { kind: RecordKind; agent?: true; acts?: true; queue?: string }
const SAYS: Record<string, Said> = {
  github: { kind: 'change', acts: true },
  'github-issues': { kind: 'request' },
  kanban: { kind: 'work', agent: true, acts: true, queue: 'hermes' },
  orca: { kind: 'work', agent: true, acts: true, queue: 'orca' },
  paperclip: { kind: 'work', acts: true },
  'hermes-asks': { kind: 'question', acts: true, queue: 'hermes' },
  asks: { kind: 'question' },
  'hermes-threads': { kind: 'follow_up' },
  wiki: { kind: 'context' },
}

const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)

// The same value with `kind` and the rest on every link, activity item and links summary in it, and `page` on a question
// answered on its card.
export function asServed<T>(v: T): T {
  if (Array.isArray(v)) return v.map(asServed) as T
  if (!isObject(v)) return v
  const out: Record<string, unknown> = {}
  for (const [k, x] of Object.entries(v)) {
    if (k === 'links_summary' && isObject(x)) {
      out[k] = Object.fromEntries(Object.entries(x).map(([s, l]) => [s, { ...(SAYS[s] ?? { kind: 'work', agent: true, acts: true }), ...(l as object) }]))
    } else if (k === 'answer_at' && isObject(x)) out[k] = x.source === 'paperclip' ? { page: true, ...x } : x
    else out[k] = asServed(x)
  }
  if (typeof v.source === 'string' && 'external_id' in v && !('kind' in v)) {
    const { queue: _, ...said } = SAYS[v.source] ?? { kind: 'work', agent: true, acts: true }
    return { ...said, ...out } as T
  }
  return out as T
}
