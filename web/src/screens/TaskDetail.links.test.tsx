import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TaskDetail from './TaskDetail'
import { clearToken } from '../token'
import { stubApi, taskView } from '../test/api'

// The task page's Links row leads with what is still open (#7): a live Orca task carries its item and every finished
// worker, so the counting line comes first and the open link heads the rows.
beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const link = (id: number, title: string, category: string) => ({
  id, ref: `orca:${id}`, source: 'orca', external_id: `demo#5/ctx_${id}`, title, url: null, status_category: category,
  category, owner: null, waiting_on: null, last_activity_at: 1, merged_at: null, live_at: null, stalled: false,
})

function detail() {
  return {
    ...taskView(41, 'in_progress', {
      summary: 'Gateway restart', reason: 'Linked work in progress', waiting_on: 'source:orca',
      links_summary: { orca: { count: 3, state: 'done', states: [{ state: 'waiting', count: 1 }, { state: 'done', count: 2 }] } },
    }),
    merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1,
    links: [link(1, 'Worker run 1', 'done'), link(2, 'Worker run 2', 'done'), link(3, 'Gateway restart', 'in_progress')],
    events: [{ id: 1, at: 1, actor: 'owner', via: 'api', kind: 'task.created', payload: {} }],
  }
}

it('test_the_links_row_leads_with_the_count_line_and_the_open_link', async () => {
  stubApi({ '/api/tasks/DEMO-41': detail() })
  render(<TaskDetail taskKey="DEMO-41" />)
  await userEvent.click(await screen.findByRole('button', { name: 'Details' }))
  const sheet = await screen.findByRole('dialog', { name: 'Details' })
  const row = within(sheet).getByText('Links').closest('div')!
  expect(row.querySelector('.links-count')!.textContent).toBe('◎ 3 Orca links: 1 waiting · 2 done')
  const titles = [...row.querySelectorAll('tr')].map((tr) => tr.textContent)
  expect(titles[0]).toContain('Gateway restart')
  expect(titles.slice(1).every((t) => t!.includes('Worker run'))).toBe(true)
})

it('test_a_link_row_that_waits_on_the_owner_reads_needs_you', async () => {
  const d = detail()
  const mine = { ...link(3, 'Gateway restart', 'blocked'), waiting_on: 'human:owner' }
  const theirs = { ...link(4, 'Agent stuck', 'blocked'), waiting_on: 'agent:bot' }
  stubApi({ '/api/tasks/DEMO-41': { ...d, links: [d.links[0], mine, theirs], links_summary: { orca: { count: 3, state: 'done',
    states: [{ state: 'needs_you', count: 1 }, { state: 'blocked', count: 1 }, { state: 'done', count: 1 }] } } } })
  render(<TaskDetail taskKey="DEMO-41" />)
  await userEvent.click(await screen.findByRole('button', { name: 'Details' }))
  const sheet = await screen.findByRole('dialog', { name: 'Details' })
  expect(sheet.querySelector('.links-count')!.textContent).toBe('◎ 3 Orca links: 1 needs you · 1 blocked · 1 done')
  const rows = [...sheet.querySelectorAll('tr')].map((tr) => tr.textContent)
  expect(rows.find((r) => r!.includes('Gateway restart'))).toContain('needs you')
  expect(rows.find((r) => r!.includes('Agent stuck'))).toContain('blocked')
})

it('test_links_in_one_state_show_no_count_line', async () => {
  const d = detail()
  stubApi({ '/api/tasks/DEMO-41': { ...d, links_summary: { orca: { count: 2, state: 'done' } }, links: d.links.slice(0, 2) } })
  render(<TaskDetail taskKey="DEMO-41" />)
  await userEvent.click(await screen.findByRole('button', { name: 'Details' }))
  const sheet = await screen.findByRole('dialog', { name: 'Details' })
  expect(sheet.querySelector('.links-count')).toBeNull()
  expect(sheet.querySelectorAll('tr').length).toBe(2)
})
