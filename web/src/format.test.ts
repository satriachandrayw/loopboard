import { describe, expect, it } from 'vitest'
import { linksText } from './format'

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

  it('keeps other sources', () => {
    expect(linksText({ github: { count: 1, state: 'merged' }, other: { count: 3, state: 'open' } }))
      .toBe('⑂ 1 PR merged · 3 other open')
  })
})
