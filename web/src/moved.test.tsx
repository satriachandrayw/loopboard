// A source that moved to the gateway reads as it did before, apart from the mark (components/Via.tsx). test/moved.json holds what
// the Worker answers for each of today's eight sources, sent today's way and through the gateway (worker/tests/test_moved_words.py).
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { resetAnswerFlag } from './answerFlag'
import TaskCard from './components/TaskCard'
import PaperNote from './components/PaperNote'
import { VIA } from './components/Via'
import { ANSWER_HELD, ANSWER_NOT_SENT, answerNotSentShort, placeWords } from './cardAnswer'
import NeedsYou from './screens/NeedsYou'
import Sources from './screens/Sources'
import TaskDetail from './screens/TaskDetail'
import { mockWidth, stubApi } from './test/api'
import MOVED from './test/moved.json'
import { clearToken } from './token'
import { resetTopicUrl } from './topicLinks'
import type { Decision, RunnerMessage, TaskView } from './types'

type Reads = Record<string, unknown>
const NOW = 1_800_000_000
const SOURCES = Object.keys(MOVED) as (keyof typeof MOVED)[]
beforeEach(() => {
  clearToken(); resetAnswerFlag(); resetTopicUrl(); mockWidth(390)
  vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

// Every text on the screen, in order, without the mark. The ids of the board's own tasks are not the source's words.
function words(): string[] {
  const page = document.body.cloneNode(true) as HTMLElement
  page.querySelectorAll('.via, .src-route').forEach((e) => e.remove())
  const out: string[] = []
  const walk = document.createTreeWalker(page, NodeFilter.SHOW_TEXT)
  while (walk.nextNode()) if (walk.currentNode.textContent!.trim()) out.push(walk.currentNode.textContent!.trim())
  return out
}
const settled = () => new Promise((done) => setTimeout(done, 30))

async function screens(reads: Reads, keys: string[]): Promise<Record<string, { words: string[]; marks: number }>> {
  const out: Record<string, { words: string[]; marks: number }> = {}
  const keep = (name: string) => {
    out[name] = { words: words(), marks: document.body.textContent!.split(VIA).length - 1 }
    cleanup()
  }
  // As the Worker sends them: nothing is filled in for a fixture.
  const raw = Object.fromEntries(Object.entries(reads).map(([p, v]) => [p, () => new Response(JSON.stringify(v))]))
  const show = () => stubApi({ '/api/health': { ok: true, principal: 'owner', answer_enabled: true, nudge_enabled: true, telegram_topic_url: 'https://t.me/c/1' }, ...raw })
  show()
  render(<NeedsYou />)
  await waitFor(() => expect(document.querySelector('.rows, .none')).toBeTruthy())
  document.querySelectorAll<HTMLElement>('.nr-btn').forEach((b) => fireEvent.click(b))
  await settled()
  keep('needs you')
  for (const key of keys) {
    render(<TaskDetail taskKey={key} />)
    fireEvent.click(await screen.findByRole('button', { name: /^All details/ }))
    await settled()
    keep(key)
  }
  const board = reads['/api/projects/DEMO/tasks'] as { lanes: { tasks: Record<string, TaskView[]> }[] }
  render(<>{board.lanes.flatMap((l) => Object.values(l.tasks).flat()).filter((t) => keys.includes(t.key)).map((t) => <TaskCard key={t.key} task={t} nowSeconds={NOW} draggable={false} />)}</>)
  keep('board')
  render(<Sources />)
  await waitFor(() => expect(document.querySelector('.src-row')).toBeTruthy())
  keep('sources')
  return out
}

// Where the words do differ, and why: [the screen, only before, only after].
type Except = [screen: string, before: string[], after: string[]]
// Until commands go through the gateway (docs/gateway.md, Not yet) nothing can be sent to a moved source, and the page says so by
// its name, where it said to whom a note goes.
const cant = (name: string, what = 'Nudge') => ['Actions on this task', `Not available yet for ${name}: ${what}.`]
const ASK = 'Nudge, Ask to validate'
const EXCEPT: Partial<Record<keyof typeof MOVED, Except[]>> = {
  // The question keeps its place and its answer; the buttons wait. The heading is an ask's, as the panel can't answer it.
  github: [['DEMO-1', ['Waiting on you · Look at PR app#7: the board could not read whether it can be merged.', 'Merge, Send back and Close go to Hermes. Loopboard never merges.'],
    ['Waiting on you · merge app#7', 'Look at PR app#7: the board could not read whether it can be merged.', ...cant('GitHub', 'Merge, Send back, Close, Nudge, Ask to validate'), 'Open in GitHub ↗']]],
  'hermes-asks': [['DEMO-1', ['Send to Hermes', 'Ask to validate', 'Goes to Hermes. Shows Delivered, then Acted.'],
    ['Actions on this task', 'Confirm done', cant('Hermes', ASK)[1]]]],
  kanban: [['DEMO-1', ['Send to Maker', 'Goes to Hermes. Shows Delivered, then Acted.'], cant('Kanban', ASK)]],
  orca: [
    // Work that waits on him is on the Needs you list, also when no question with a code was sent with it.
    ['needs you', ['0 items waiting on you · oldest first', 'Nothing needs you right now.'],
      ['1 to answer now · 0 later · oldest first in each group', 'Decide', '1', 'Pick a color', 'Not running', 'Decide · 14:00', 'Blue or red?', 'Close',
        'task', 'DEMO-2', 'Created from orca:pinot#8', 'Open the Orca item, then finish it or give it back to an agent.', 'Context and details ›']],
    ['DEMO-1', ['Send to Pinot', 'Pinot is working: it reads this on its next step. Shows Delivered, then Acted.'], cant('Orca', ASK)],
    ['DEMO-2', ['Send to Pinot', 'Goes to Orca. Shows Delivered, then Acted.'], cant('Orca', ASK)],
  ],
  paperclip: [
    // A question is a record of its own, so it has a task of its own, as a question with a D-code has.
    ['needs you', [], ['DEMO-2', '· for']],
    // The same question stood a second time under All details.
    ['DEMO-1', ['Send to Builder', 'Sending starts the agent Builder on OPS-12 in Paperclip. Your note is posted there as a comment.',
      'needs you', 'DEMO-1', 'Which day do we send it?', 'Answer in Paperclip'], [...cant('Paperclip'), 'Open in Paperclip ↗']],
  ],
}

it.each(SOURCES)('%s keeps its words', async (source) => {
  const { before, after } = MOVED[source] as { before: Reads; after: Reads }
  const keys = Object.keys(before).flatMap((p) => /^\/api\/tasks\/([^/]+)$/.exec(p)?.[1] ?? [])
  const [a, b] = [await screens(before, keys), await screens(after, keys)]
  const found: Except[] = Object.keys(a).flatMap((name) => {
    const left = [...b[name].words]
    const gone = a[name].words.filter((w) => { const i = left.indexOf(w); if (i >= 0) left.splice(i, 1); return i < 0 })
    return gone.length || left.length ? [[name, gone, left] as Except] : []
  })
  expect(found).toEqual(EXCEPT[source] ?? [])
  // The mark: nowhere before, and after the move only where he looks for a fault.
  expect(Object.values(a).map((x) => x.marks)).toEqual(Object.values(a).map(() => 0))
  expect(b.board.marks).toBe(0)
  expect(b.sources.marks).toBe(1)
  keys.forEach((k) => expect(b[k].marks).toBeGreaterThan(0))
  expect(before['/api/projects/DEMO/context']).toEqual({ ...(after['/api/projects/DEMO/context'] as object) })
})

// The contract's reasons and the words today's script used for the same thing.
const HELD: [string, string][] = [['source_down', 'paperclip_down'], ['login_refused', 'login_refused'], ['agent_busy', 'agent_busy'], ['unsure', 'unsure']]
const NOT_SENT: [string, string][] = [['agent_paused', 'agent_paused'], ['agent_off', 'agent_off'], ['record_paused', 'issue_paused'], ['record_done', 'issue_done'],
  ['record_canceled', 'issue_canceled'], ['already_answered', 'card_answered'], ['question_gone', 'card_gone'], ['question_changed', 'card_changed'],
  ['too_old', 'too_old'], ['refused', 'refused']]

it('what became of an answer to Paperclip reads as before, with the way there', () => {
  const asked = { reply_code: 'q:1', question: 'Which day?', answer: 'Friday', answer_at: { source: 'paperclip', ref: 'OPS-12', url: 'https://p.test/OPS-12', gateway: true } } as unknown as Decision
  const note = { id: 1, runner: 'paperclip', kind: 'answer', target: 'paperclip:OPS-12', text: 'Friday', created_at: NOW - 60, delivered_at: null, acted_at: null, state: 'queued' } as unknown as RunnerMessage
  const draw = (m: Partial<RunnerMessage>) => {
    render(<PaperNote note={{ ...note, ...m }} issueUrl="https://p.test/OPS-12" asked={asked} now={NOW} />)
    const [w, mark] = [words(), document.querySelector('.via')]
    const out = { w, mark: mark?.textContent, href: mark?.querySelector('a')?.getAttribute('href') }
    cleanup()
    return out
  }
  const pairs: [Partial<RunnerMessage>, Partial<RunnerMessage>][] = [
    [{}, {}], ...[{ state: 'delivered', delivered_at: NOW - 30 }, { state: 'acted', delivered_at: NOW - 30, acted_at: NOW, reply: 'Thanks' }].map((x) => [x, x] as [never, never]),
    ...HELD.map(([a, b]) => [{ held_reason: b }, { held_reason: a }] as [never, never]),
    ...NOT_SENT.map(([a, b]) => [{ state: 'not_sent', not_sent_reason: b }, { state: 'not_sent', not_sent_reason: a }] as [never, never]),
  ]
  for (const [was, is] of pairs) {
    const [a, b] = [draw(was), draw({ ...is, source: 'paperclip' })]
    expect(b.w).toEqual(a.w)
    expect(a.mark).toBeUndefined()
    expect([b.mark, b.href]).toEqual([`Paperclip issue OPS-12 ↗, ${VIA}`, 'https://p.test/OPS-12'])
  }
  const w = placeWords('paperclip')
  HELD.forEach(([a, b]) => expect(w.held(a)).toBe(ANSWER_HELD[b]))
  NOT_SENT.forEach(([a, b]) => expect([w.notSent(a), w.short(a)]).toEqual([ANSWER_NOT_SENT[b], answerNotSentShort(b)]))
  // Two reasons today's script did not know still name the tool.
  expect([w.notSent('text_not_allowed'), w.notSent('nobody_knows', 'the page moved')]).toEqual([
    'Paperclip does not allow this text. Say it in other words, then answer again.', 'Paperclip says: the page moved'])
})
