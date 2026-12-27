import { expect, it } from 'vitest'
import { quietFor, quietLines, quietText, sinceTime, sourceName } from './sources'
import { asServed } from './test/asServed'
import type { Source } from './types'

const NOW = Date.UTC(2026, 11, 25, 5, 0) / 1000 // 12:00 WIB
const AT_4 = Date.UTC(2026, 11, 24, 21, 0) / 1000 // 04:00 WIB the same day
const src = (name: string, state: Source['state'] = 'quiet', last_good_at: number | null = AT_4): Source => ({ name, state, last_good_at })

it('test_the_bar_reads_as_designed', () => {
  expect(quietText(src('orca'), NOW)).toBe('Orca: no good update since 04:00. Its tasks may be out of date.')
  expect(quietText(src('orca'), NOW + 86400)).toBe('Orca: no good update since 25 Dec 04:00. Its tasks may be out of date.')
  expect(quietText(src('orca', 'quiet', null), NOW)).toBe('Orca: no good update yet. Its tasks may be out of date.')
  expect(quietText({ ...src('wiki'), notes_only: true }, NOW)).toBe('Wiki: no good update since 04:00. Project notes may be out of date.')
})

it('test_three_quiet_sources_share_one_line', () => {
  expect(quietLines([src('orca'), src('kanban')], NOW)).toHaveLength(2)
  expect(quietLines([src('orca'), src('kanban'), src('my-tracker')], NOW)).toEqual([
    '3 sources have no good update: Orca, Kanban and My tracker. Their tasks may be out of date.'])
})

it('test_names_and_times', () => {
  expect(sourceName('github-issues')).toBe('GitHub issues')
  expect(sourceName('my-tracker')).toBe('My tracker')
  expect(sinceTime(AT_4, NOW)).toBe('04:00')
})

it('test_only_open_tasks_with_an_open_link_of_a_quiet_source_are_marked', () => {
  const s = [src('orca'), src('kanban', 'good'), src('github', 'partly_good'), src('paperclip', 'off')]
  const names = (status: string, links_summary: unknown) =>
    quietFor(asServed({ status, links_summary }) as Parameters<typeof quietFor>[0], s).map((x) => x.name)
  expect(names('in_progress', { orca: { count: 1, state: 'running' } })).toEqual(['orca'])
  expect(names('review', { orca: { count: 2, state: 'done', states: [{ state: 'running', count: 1 }, { state: 'done', count: 1 }] } })).toEqual(['orca'])
  expect(names('in_progress', { orca: { count: 1, state: 'done' } })).toEqual([])
  expect(names('done', { orca: { count: 1, state: 'running' } })).toEqual([])
  expect(names('todo', { kanban: { count: 1, state: 'todo' }, github: { count: 1, state: 'open' }, paperclip: { count: 1, state: 'todo' } })).toEqual([])
  expect(names('todo', {})).toEqual([])
})
