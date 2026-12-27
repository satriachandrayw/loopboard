import { describe, expect, it } from 'vitest'
import { linksText as text } from './format'
import { asServed } from './test/asServed'
import type { LinkSummary } from './types'

const linksText = (links_summary: Record<string, Pick<LinkSummary, 'count' | 'state' | 'states'>>) =>
  text(asServed({ links_summary }).links_summary as Record<string, LinkSummary>)

describe('linksText', () => {
  it('names Orca links', () => {
    expect(linksText({ orca: { count: 2, state: 'done' } })).toBe('◎ 2 Orca links done')
    expect(linksText({ orca: { count: 1, state: 'running' } })).toBe('◎ 1 Orca link running')
  })

  // A link with a scheduled wait (#7) reads waiting, never running, above the card's Waiting line.
  it('says waiting for a link with a scheduled wait', () => {
    expect(linksText({ orca: { count: 1, state: 'waiting' } })).toBe('◎ 1 Orca link waiting')
    expect(linksText({ kanban: { count: 1, state: 'waiting' } })).toBe('🗂 1 card waiting')
  })

  it('names GitHub issue links', () => {
    expect(linksText({ 'github-issues': { count: 1, state: 'todo' } })).toBe('◉ 1 issue todo')
    expect(linksText({ 'github-issues': { count: 2, state: 'done' } })).toBe('◉ 2 issues done')
  })

  it('names Paperclip links', () => {
    expect(linksText({ paperclip: { count: 1, state: 'in_progress' } })).toBe('📎 1 Paperclip item in_progress')
    expect(linksText({ paperclip: { count: 2, state: 'done' } })).toBe('📎 2 Paperclip items done')
  })

  // A source with links in more than one state leads with what is still open (#7, the owner's pick), so an item that
  // waits beside its finished workers never reads "11 Orca links done" above the Waiting line.
  it('leads with what is still open when a source has links in more than one state', () => {
    const live = { count: 11, state: 'done', states: [{ state: 'waiting', count: 1 }, { state: 'done', count: 10 }] }
    expect(linksText({ orca: live })).toBe('◎ 11 Orca links: 1 waiting · 10 done')
    const busy = { count: 3, state: 'done', states: [{ state: 'running', count: 1 }, { state: 'done', count: 2 }] }
    expect(linksText({ kanban: busy, github: { count: 1, state: 'merged' } }))
      .toBe('🗂 3 cards: 1 running · 2 done · ⑂ 1 PR merged')
    // a single state in `states` reads as today
    expect(linksText({ orca: { count: 2, state: 'done', states: [{ state: 'done', count: 2 }] } })).toBe('◎ 2 Orca links done')
  })

  // The same rule across sources: a source with an open link comes before a source whose links are all finished, so
  // a live PR never leads the line of a card whose Orca item waits. Finished sources keep their order.
  it('puts a source with open links before a finished one', () => {
    const orca = { count: 2, state: 'done', states: [{ state: 'waiting', count: 1 }, { state: 'done', count: 1 }] }
    expect(linksText({ github: { count: 1, state: 'live' }, orca })).toBe('◎ 2 Orca links: 1 waiting · 1 done · ⑂ 1 PR live')
    expect(linksText({ kanban: { count: 1, state: 'done' }, github: { count: 2, state: 'merged' } }))
      .toBe('🗂 1 card done · ⑂ 2 PRs merged')
  })

  // A link that waits on the owner reads "needs you", not "blocked" (#7, the owner's pick).
  it('says needs you for a link that waits on the owner', () => {
    const mixed = { count: 11, state: 'done', states: [{ state: 'needs_you', count: 1 }, { state: 'done', count: 10 }] }
    expect(linksText({ orca: mixed })).toBe('◎ 11 Orca links: 1 needs you · 10 done')
    expect(linksText({ orca: { count: 1, state: 'blocked', states: [{ state: 'needs_you', count: 1 }] } }))
      .toBe('◎ 1 Orca link needs you')
    expect(linksText({ orca: { count: 1, state: 'blocked' } })).toBe('◎ 1 Orca link blocked')
    // a needing-you source leads a finished one
    expect(linksText({ github: { count: 1, state: 'live' }, orca: { count: 1, state: 'blocked', states: [{ state: 'needs_you', count: 1 }] } }))
      .toBe('◎ 1 Orca link needs you · ⑂ 1 PR live')
  })

  it('keeps other sources', () => {
    expect(linksText({ github: { count: 1, state: 'merged' }, other: { count: 3, state: 'open' } }))
      .toBe('◎ 3 Other items open · ⑂ 1 PR merged')
  })
})
