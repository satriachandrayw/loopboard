import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import Stalled from './Stalled'
import { clearToken } from '../token'
import { stubApi } from '../test/api'
import { wakeWhen } from '../waitLabel'

// A scheduled wait (#7): a task stalled because its booked check is overdue says when the check was due.
beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.location.hash = '' })

it('test_stalled_row_says_when_the_check_was_due', async () => {
  const due = Math.floor(Date.now() / 1000) - 3 * 3600
  stubApi({ '/api/stalled': [
    { kind: 'task', id: 1, ref: 'DEMO-1', title: 'Readout', waiting_on: 'source:orca', waiting_group: 'source', waiting_since: 1, stalled_for_hours: 4, check_due_at: due },
    { kind: 'task', id: 2, ref: 'DEMO-2', title: 'Slow', waiting_on: 'agent:a', waiting_group: 'agent', waiting_since: 1, stalled_for_hours: 30 },
  ] })
  render(<Stalled />)
  await screen.findByText('Readout')
  const flag = screen.getByText('Readout').closest('li')!.querySelector('.flag.check-due')!
  expect(flag.textContent).toBe(`check was due ${wakeWhen(due, Math.floor(Date.now() / 1000))}`)
  expect(screen.getByText('Slow').closest('li')!.querySelector('.flag.check-due')).toBeNull()
})
