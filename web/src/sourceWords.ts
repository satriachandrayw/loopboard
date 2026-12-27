// What the screens call each source and its records: the one file here that knows a source by name, and only for words.
// No rule may ask it what a record is: the Worker says that (`kind`, `agent`, `acts` on a link; worker/src/loopboard/
// kinds.py). A source keeps its words when it moves to the gateway. One without words of its own reads by its kind. sourceWords.test.ts refuses a source's name elsewhere.
import type { AskedInPlace, RecordKind } from './types'

interface Words {
  name: string // the source, on the Sources page
  link: [icon: string, one: string, many: string] | null // a card's links line; null: the source's own name
  row?: [icon: string, word: string] // the task page's Links rows
  item: string // one record: `Kanban card`
  short: string // the same in an activity row
  answer?: string // `Answer in ...`
  where?: string // the epic's Next line: `Answer DEMO-1 in Orca`
  at?: string // `Answer this at its source: ...`
  status?: string // where the work stands at its source
  site?: string // the same in a sentence, when the name says which records: `Open in GitHub`
  ours?: true // it asks in Orca chats and Telegram topics, and takes a reply in Telegram with the question's code
}

const TODAY: Record<string, Words> = {
  orca: { name: 'Orca', link: ['◎', 'Orca link', 'Orca links'], row: ['◎', 'Orca'], item: 'Orca item', short: 'Orca', answer: 'Orca', where: 'in Orca',
    ours: true },
  kanban: { name: 'Kanban', link: ['🗂', 'card', 'cards'], row: ['🗂', 'Kanban card'], item: 'Kanban card', short: 'Card', answer: 'Kanban card',
    where: 'on its Kanban card', at: 'Kanban card' },
  github: { name: 'GitHub pull requests', link: ['⑂', 'PR', 'PRs'], row: ['⑂', 'PR'], item: 'GitHub PR', short: 'PR', answer: 'PR', at: 'GitHub',
    status: 'GitHub PR', site: 'GitHub' },
  'github-issues': { name: 'GitHub issues', link: ['◉', 'issue', 'issues'], row: ['◉', 'Issue'], item: 'GitHub issue', short: 'Issue', answer: 'issue',
    where: 'on its issue', status: 'GitHub issue', site: 'GitHub' },
  paperclip: { name: 'Paperclip', link: ['📎', 'Paperclip item', 'Paperclip items'], row: ['📎', 'Paperclip'], item: 'Paperclip issue', short: 'Paperclip',
    answer: 'Paperclip', where: 'in Paperclip', at: 'Paperclip', status: 'Paperclip issue' },
  'hermes-asks': { name: 'Hermes asks', link: null, item: 'Hermes ask', short: 'Ask', ours: true, site: 'Hermes' },
  asks: { name: 'Asks', link: null, item: 'Ask', short: 'Ask', ours: true },
  'hermes-threads': { name: 'Hermes threads', link: null, item: 'Hermes thread', short: 'Thread', site: 'Hermes' },
  wiki: { name: 'Wiki', link: null, item: 'Wiki item', short: 'wiki' },
}
// A record of any other source, by its kind.
const KIND: Record<RecordKind, [icon: string, one: string, many: string]> = {
  work: ['◎', 'item', 'items'], run: ['◎', 'run', 'runs'], change: ['⑂', 'change', 'changes'], request: ['◉', 'request', 'requests'],
  question: ['?', 'question', 'questions'], follow_up: ['↳', 'follow-up', 'follow-ups'], context: ['▤', 'note', 'notes'],
}

// The queues a message waits in, as the Worker names them. CARRIED has a delivery script that says why a note waits;
// FALLBACK takes a note about work nobody holds.
export const CARRIED = 'paperclip'
export const FALLBACK = 'hermes'

const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
const own = (source: string): Words | undefined => (Object.hasOwn(TODAY, source) ? TODAY[source] : undefined)

// A source with no name of its own here reads as it calls itself: `my-tracker` -> `My tracker`.
export const sourceName = (source: string): string => own(source)?.name ?? cap(source).replace(/[-_]/g, ' ')

// Its name in a sentence: `Open in GitHub`, `Your answer to Hermes`.
export const siteName = (source: string): string => own(source)?.site ?? sourceName(source)

// `['⑂', '2 PRs']`, `['⑂', '2 Desk changes']`; no icon for one of today's sources without words for its links.
export function linkWords(source: string, kind: RecordKind | undefined, count: number): string {
  const w = own(source)
  const link = w ? w.link : KIND[kind ?? 'work'].map((x, i) => (i ? `${sourceName(source)} ${x}` : x))
  return link ? `${link[0]} ${count} ${count === 1 ? link[1] : link[2]}` : `${count} ${source}`
}

export function linkRow(source: string, kind: RecordKind | undefined): [icon: string, word: string] {
  const w = own(source)
  if (w) return w.row ?? ['', source]
  const [icon, one] = KIND[kind ?? 'work']
  return [icon, `${sourceName(source)} ${one}`]
}

export const itemKind = (source: string, kind?: RecordKind): string => own(source)?.item ?? `${sourceName(source)} ${KIND[kind ?? 'work'][1]}`
export const shortKind = (source: string, kind?: RecordKind): string => own(source)?.short ?? itemKind(source, kind)
export const answerPlace = (source: string | null): string => (source ? (own(source) ? own(source)!.answer ?? source : sourceName(source)) : 'its source')
export const answerWhere = (source: string | null | undefined): string | undefined =>
  source ? (own(source) ? own(source)!.where : `in ${sourceName(source)}`) : undefined
export const answerAt = (source: string): string => (own(source) ? own(source)!.at ?? source : sourceName(source))
export const statusAt = (source: string): string => (own(source) ? own(source)!.status ?? source : sourceName(source))

export const repliesInTelegram = (source: string): boolean => !!own(source)?.ours
// The place a question was asked in, in the words its source had before it moved: the contract says only `chat` or `topic`.
const OURS: Partial<Record<AskedInPlace['kind'], AskedInPlace['kind']>> = { chat: 'orca_chat', run: 'orca_worker', topic: 'telegram' }
export const placeKind = (kind: AskedInPlace['kind'], source: string | undefined): AskedInPlace['kind'] =>
  (source && own(source)?.ours && OURS[kind]) || kind
// The next step on a card for a question without a code: `answer in Paperclip`.
export const answerIn = (source: string | undefined): string => (source && own(source) ? `answer in ${own(source)!.name}` : 'answer its question')

// One source's items are named in plain words by their number: `<bot>#<n>`, or `<bot>#<n>/<session>` for a worker.
const ITEM_ID = /^(?:[^#/]+#)?(\d+)(\/.+)?$/
export function plainItem(source: string, externalId: string): string | null {
  const m = source === 'orca' ? ITEM_ID.exec(externalId) : null
  return m ? `Orca item ${m[1]}${m[2] ? ', worker' : ''}` : null
}

// One record by the id its source knows it by: `Paperclip issue OPS-12`, `Orca item 7`, `Desk W-1`.
export const itemName = (source: string, ref: string): string => plainItem(source, ref) ?? `${own(source)?.item ?? sourceName(source)} ${ref}`

// A task's origin (`<source>:<external id>`): in plain words where there are some, else as stored.
export function originName(origin: string): string {
  const at = origin.indexOf(':')
  return plainItem(origin.slice(0, at), origin.slice(at + 1)) ?? origin
}

// The page of a change its source sent no address for, where the id says it.
export function changePage(source: string | null, ref: string): string | null {
  const at = ref.lastIndexOf('#')
  return source === 'github' && at > 0 && ref.slice(0, at).includes('/') ? `https://github.com/${ref.slice(0, at)}/pull/${ref.slice(at + 1)}` : null
}
