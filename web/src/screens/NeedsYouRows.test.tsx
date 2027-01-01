// Needs you rows in design F (docs/design-task-page-f.md § The Needs you row): a grey strip naming the task, then the
// question; Answer opens the form in the row.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NeedsYou from './NeedsYou'
import { resetAnswerFlag } from '../answerFlag'
import { clearToken } from '../token'
import { mockWidth, needsRow, openRow, stubApi, taskView } from '../test/api'

const NOW = Date.UTC(2026, 11, 22, 12, 0) / 1000 // 19:00 WIB
beforeEach(() => { clearToken(); resetAnswerFlag(); vi.useFakeTimers({ toFake: ['Date'], now: NOW * 1000 }) })
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); window.location.hash = '' })

const ON = { '/api/health': { answer_enabled: true } }
const decision = (code: string, extra = {}) => ({ id: 1, reply_code: code, question: 'Merge it?', status: 'open', task_key: 'DEMO-1', options: [],
  pick: null, target: null, answer: null, answered_by: null, answered_via: null, answered_at: null, outcome_evidence: null, seq: 3,
  asked_at: NOW - 3600, asked_in: { kind: 'orca_chat', name: 'Demo chat' }, ...extra })
const card = (extra = {}) => ({ key: 'DEMO-1', title: 'Card form', links_summary: { github: { count: 3, state: 'live' } }, last_activity_at: 1,
  pr_counts: { live: 1, merged: 0, you: 1, checks: 0, agent: 0, draft: 1 },
  agent_state: { state: 'not_working', agent: 'bot', beat_at: 1 }, ...extra })
const row = (extra = {}) => needsRow('DEMO-1', 'decide', { reply_code: 'D-12', question: 'Merge it?', decision: decision('D-12'), card: card(), ...extra })
const li = async () => (await screen.findByText('Merge it?')).closest('li') as HTMLElement

it('test_task_row_strip_and_question', async () => {
  mockWidth(390)
  stubApi({ '/api/needs-you': [row()], ...ON })
  render(<NeedsYou />)
  const r = await li()
  const strip = r.querySelector('.nr-strip')!
  expect([...strip.querySelectorAll('.prseg')].map((s) => s.className)).toEqual(['prseg tone-live', 'prseg tone-you', 'prseg tone-draft'])
  expect(strip.textContent).toBe('Card form· 1/3 liveNot working')
  expect(strip.querySelector('a')!.getAttribute('href')).toBe('#/task/DEMO-1')
  expect(r.querySelector('.nr-by')!.textContent).toBe('D-12 · Demo chat · 18:00')
  // closed: no form, no context, one Answer
  expect(r.querySelector('form')).toBeNull()
  expect(within(r).getAllByRole('button').map((b) => b.textContent)).toEqual(['Answer'])
})

it('test_answer_opens_the_form_in_the_row_and_keeps_what_he_typed', async () => {
  mockWidth(390)
  stubApi({ '/api/needs-you': [row()], ...ON })
  render(<NeedsYou />)
  const r = openRow(await li())
  await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).type(await within(r).findByRole('textbox'), 'Yes, go')
  expect(window.location.hash).toBe('') // still in the list
  const close = within(r).getByRole('button', { name: 'Close' })
  expect(close.getAttribute('aria-expanded')).toBe('true')
  fireEvent.click(close)
  expect(within(r).queryByRole('textbox')).toBeNull()
  openRow(r)
  expect((within(r).getByRole('textbox') as HTMLTextAreaElement).value).toBe('Yes, go')
})

it('test_the_strip_names_the_card_the_decision_is_about', async () => {
  // the ask's own task is DEMO-1; its decision is linked to DEMO-9
  mockWidth(390)
  stubApi({ '/api/needs-you': [row({ title: 'Merge it, says the bot', decision: decision('D-12', { task_key: 'DEMO-9' }),
    card: card({ key: 'DEMO-9', title: 'The work' }) })], ...ON })
  render(<NeedsYou />)
  const a = (await li()).querySelector('.nr-strip a')!
  expect([a.textContent, a.getAttribute('href')]).toEqual(['The work', '#/task/DEMO-9'])
})

it('test_release_row_strip_and_review', async () => {
  mockWidth(390)
  const items = [1, 2, 3].map((n) => ({ ref: `github:acme/app#${n}`, title: `change ${n}`, url: null, project_key: 'DEMO' }))
  stubApi({ '/api/needs-you': [needsRow('release:DEMO', 'release', { kind: 'release', title: 'Demo: 3 merged, waiting for the release', epic_key: null,
    question: 'Release Demo to its live branch?', reply_code: 'release demo', waiting_since: NOW - 13 * 86400, items })] })
  render(<NeedsYou />)
  const r = (await screen.findByText('Demo release')).closest('li') as HTMLElement
  expect(r.querySelector('.nr-strip')!.textContent).toBe('Demo release· 0 of 3 live')
  expect(r.querySelectorAll('.prseg.tone-merged')).toHaveLength(3)
  expect(r.querySelector('.nr-by')!.textContent).toBe('Release · oldest merged 9 Dec')
  expect(r.querySelector('.q')!.textContent).toBe('3 merged, waiting for the release')
  openRow(r)
  expect(within(r).getByText('change 2')).toBeTruthy()
})

it('test_wide_leaves_the_selected_row_to_the_panel_and_answer_opens_and_selects', async () => {
  mockWidth(1133)
  const two = row({ ref: 'DEMO-2', id: 2, reply_code: 'D-13', question: 'Second?', decision: decision('D-13'), card: card({ key: 'DEMO-2', title: 'Second card' }) })
  const detail = (n: number) => ({ ...taskView(n, 'todo'), merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [], ask: null })
  stubApi({ '/api/needs-you': [row(), two], ...ON, '/api/tasks/DEMO-1': detail(1), '/api/tasks/DEMO-2': detail(2) })
  render(<NeedsYou selected="DEMO-1" />)
  const first = await li()
  // the panel beside the list answers the selected one (loopboard#130)
  expect(within(first).getByRole('button', { name: 'Answer' }).getAttribute('aria-expanded')).toBe('false')
  const second = screen.getByText('Second?').closest('li') as HTMLElement
  expect(document.querySelector('.l form')).toBeNull()
  openRow(second)
  expect(window.location.hash).toContain('sel=DEMO-2')
  await waitFor(() => expect(second.querySelector('form')).not.toBeNull())
})
