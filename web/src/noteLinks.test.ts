import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { stubApi } from './test/api'
import { noteConfig, obsidianHref, resetNoteConfig } from './noteLinks'

beforeEach(() => resetNoteConfig())
afterEach(() => vi.unstubAllGlobals())

const CFG = { vault: 'team-notes', prefix: 'wiki/' }

it('test_a_note_with_spaces_and_an_apostrophe_encodes_correctly', () => {
  expect(obsidianHref("designs/Ann's Board - Design.md", CFG))
    .toBe('obsidian://open?vault=team-notes&file=wiki%2Fdesigns%2FAnn%27s%20Board%20-%20Design')
})

it('test_the_vault_name_is_encoded_too', () => {
  expect(obsidianHref('X.md', { vault: "Ann's vault", prefix: '' }))
    .toBe('obsidian://open?vault=Ann%27s%20vault&file=X')
})

it('test_prefix_joins_with_one_slash_whatever_its_slashes', () => {
  for (const prefix of ['wiki', 'wiki/', '/wiki/']) {
    expect(obsidianHref('/plans/P.md', { vault: 'v', prefix })).toBe('obsidian://open?vault=v&file=wiki%2Fplans%2FP')
  }
  expect(obsidianHref('plans/P.md', { vault: 'v', prefix: '' })).toBe('obsidian://open?vault=v&file=plans%2FP')
})

it('test_only_a_trailing_md_is_dropped', () => {
  expect(obsidianHref('a.md/notes.MD', { vault: 'v', prefix: '' })).toBe('obsidian://open?vault=v&file=a.md%2Fnotes')
  expect(obsidianHref('data.csv', { vault: 'v', prefix: '' })).toBe('obsidian://open?vault=v&file=data.csv')
})

it('test_no_vault_means_no_link', () => {
  expect(obsidianHref('designs/X.md', null)).toBeNull()
  expect(obsidianHref('designs/X.md', { vault: '', prefix: 'wiki/' })).toBeNull()
  expect(obsidianHref('', CFG)).toBeNull()
})

it('test_note_config_comes_from_health_once', async () => {
  const f = stubApi({ '/api/health': { principal: 'me', obsidian_vault: 'team-notes', obsidian_prefix: 'wiki/' } })
  expect(await noteConfig()).toEqual(CFG)
  expect(await noteConfig()).toEqual(CFG)
  expect(f.mock.calls.filter((c) => String(c[0]).startsWith('/api/health'))).toHaveLength(1)
})

it('test_note_config_is_null_without_a_vault', async () => {
  stubApi({ '/api/health': { principal: 'me' } })
  expect(await noteConfig()).toBeNull()
  resetNoteConfig()
  stubApi({ '/api/health': { principal: 'me', obsidian_vault: '  ', obsidian_prefix: 'wiki/' } })
  expect(await noteConfig()).toBeNull()
})

it('test_a_failed_health_read_is_null_and_retries', async () => {
  stubApi({ '/api/health': new Response('nope', { status: 500 }) })
  expect(await noteConfig()).toBeNull()
  stubApi({ '/api/health': { obsidian_vault: 'v', obsidian_prefix: '' } })
  expect(await noteConfig()).toEqual({ vault: 'v', prefix: '' })
})
